"""Saved photos of every shooting scene, and the scenes of the ordinary account.

The client uploads all chosen shots first (photo_store.py) and then sends one
create request. It uses ``user.nextPhotoImageIds`` in order, so every check
before a scene sends the user row, and a create moves the used ids into the new
photos and refills the list in the same transaction. Everything here is off
until the game client has shown that it can save pictures.

The masters give the abilities, their values and the qualities that a film
states; captured accounts give names, places and the idol's reliability. The
other odds are local rules, see docs/photo-saving.md.

Story photos, outings and the goods case answer their own requests and use the
same three steps: ``open_scene``, ``create_photos`` and, for a preview,
``save_preview``. The daily report asks ``check_album`` and draws with ``traits``.
"""
from __future__ import annotations

from collections import Counter
import random
import re
from typing import NamedTuple
from uuid import uuid4

from . import grants
from .client_errors import ClientError, ClientRefusal
from .feature_context import Feature
from .media_panorama import MediaPanorama, prepare_media_panorama
from .media_scenes import prepare_media_scenes
from .panorama_rules import UNLOCK_CONDITION as PANORAMA_CONDITION
from .photo_rules import ability_value
from .photo_shooting import RESERVED_IMAGE_COUNT, PhotoSceneAccess, PhotoShootings, reserve_photo_image_ids
from .photo_store import MAX_PICTURES, SHOOTING_RESERVE, THUMBNAIL, USER_IMAGE, album, names, picture_urls
from .rpc import RpcCode, RpcFailure
from .runtime_facts import Text

_LIST, _PANORAMA_LIST = "/api.Photo/ListShooting", "/api.PhotoPanorama/List"
_CHECK, _CREATE = "/api.Photo/CheckShooting", "/api.Photo/CreateShootings"
_POSE_CHECK, _POSE_CREATE = "/api.Photo/CheckExpressionShooting", "/api.Photo/CreateExpressionShootings"
_PANORAMA_CHECK, _PANORAMA_CREATE = "/api.PhotoPanorama/CheckShooting", "/api.PhotoPanorama/CreateShootings"
_OUTING_CHECK, _OUTING_CREATE = "/api.Photo/CheckExcursionShooting", "/api.Photo/CreateExcursionShootings"
_TUTORIAL_CREATE = "/api.Tutorial/CreateShooting"
_CREATES = frozenset((_CREATE, _POSE_CREATE, _PANORAMA_CREATE, _OUTING_CREATE, _TUTORIAL_CREATE))
_SCENES = frozenset((_CHECK, _POSE_CHECK, _PANORAMA_CHECK, _CREATE, _POSE_CREATE, _PANORAMA_CREATE))
# The media account lists its open scenes elsewhere. outings.py answers the outings of the ordinary one.
_ROUTES = {False: _SCENES | {_LIST, _PANORAMA_LIST, _TUTORIAL_CREATE}, True: _SCENES | {_OUTING_CHECK, _OUTING_CREATE}}
# FunctionLock types of the photo, pose and 360 LIVE scenes.
_LOCKS = {_CHECK: 16, _CREATE: 16, _TUTORIAL_CREATE: 16, _POSE_CHECK: 47, _POSE_CREATE: 47,
          _PANORAMA_CHECK: 49, _PANORAMA_CREATE: 49}
_TUTORIAL, _POSE_TUTORIAL, _PANORAMA_TUTORIAL = 2, 46, 48
_TUTORIAL_VISITS = 4
_MASTERS = ("Setting", "Item", "Character", "Condition", "FunctionLock", "Music", "Stage", "PhotoActivity",
            "PhotoQuestMusic", "PhotoQuestStage", "PhotoExpression", "PhotoExpressionStagePosition", "PhotoPose",
            "PhotoAbility", "PhotoAbilitySet")

_DOCUMENT = "photos"
MAX_PHOTOS = 2000
_FILM, _LEVEL_FILM = 11, 13  # ItemType PhotoShooting and PhotoShootingLevelChange
_MEDIA_FILMS = 99
_POSE_REWARD = "rd-photo_expression-start"
_IDOL_MISSION = "ms-photo-manager_level_achievement-80"
_PASSIVE_SKILL = 13  # PhotoAbilityType
_LEVEL_FILM_BEST = 165
# "★5確定で品質…" in the text of these films.
STATED_QUALITY = {
    "item-photo_shooting-03-21-0721": 60, "item-photo_shooting-04-21-0831": 90, "item-photo_shooting-04-21-1031": 100,
    "item-photo_shooting-04-22-0212": 120, "item-photo_shooting-04-22-0606": 140, "item-photo_shooting-08-23-0101": 150,
    "item-photo_shooting-08-character_only-01": 150, "item-photo_shooting-09-25-0318": 160,
}
# Local rules. The best quality of a film level is the highest one that a film of this level states.
QUALITIES = {1: (10, 25), 2: (20, 40), 3: (35, 60), 4: (60, 100), 5: (90, 120), 6: (105, 130), 7: (115, 140),
             8: (125, 150), 9: (135, 160)}
RARITY_WEIGHTS = {1: 50, 2: 25, 3: 15, 4: 7, 5: 3}
# The official server put photos over the limit into the gift box. The one here cannot hold them, so an album
# at its limit opens no scene. Photos of a scene that has begun are kept, and a larger album stays as it is.
_FULL = Text("フォトの所持数が上限に達しています。フォトを売却するか、所持数の上限を増やしてください。",
             "포토 보유 수가 한도에 도달했습니다. 포토를 판매하거나 보유 한도를 늘려 주세요.",
             "Your album is full. Sell photos or raise its limit.")
_TOO_LARGE = Text("フォトの画像がアカウントのバックアップ(ZIP)に入る大きさの上限に近づいています。フォトを売却してください。",
                  "포토 이미지가 계정 백업(ZIP)에 담을 수 있는 크기에 거의 찼습니다. 포토를 판매해 주세요.",
                  "The pictures of your photos are about to outgrow an account backup (ZIP). Sell some photos.")


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local photo: " + reason)


def refuse(context, text: Text, reason: str, code=RpcCode.FAILED_PRECONDITION):
    """Refuse what the game offers although it cannot be done: it shows the text and returns to Home (0x4771bc4).

    The action "continue" would not do: the game then enters the scene (0x59b902c), or reports a sale that did
    not happen (0x594ec94).
    """
    raise ClientRefusal(code, "Local photo: " + reason, ClientError.CONDITION_INVALID,
                        message=context.runtime.text(text))


def album_limit(context, user) -> int | None:
    """How many photos the album may have, as the game shows it (0x47991a8), or None where no master says it."""
    setting = context.catalog.setting()
    if "photoDefaultLimit" not in setting:
        return None
    return setting["photoDefaultLimit"] + setting["photoLimitExtendAmount"] * user.photoLimitExtendedCount


def check_photos(document) -> None:
    if document.get("version") != 1 or set(document) != {"version", "slot"}:
        raise ValueError("unknown photo document")
    if type(document["slot"]) is not str or re.fullmatch(r"[0-9a-f]{32}", document["slot"]) is None:
        raise ValueError("invalid photo slot")


class Shot(NamedTuple):
    """One uploaded picture that becomes a photo, as the request names it."""

    image: str
    film: str  # Empty for the tutorial, whose request names none.
    idol: str  # The idol who takes most of the picture. Empty means the first of the cast, if there is one.


class Scene(NamedTuple):
    """What the photos of one request share."""

    place: str
    event: str
    cast: tuple[str, ...]  # The idols who are in every picture, for the missions about them.


def _shots(request, path) -> list[Shot]:
    if path == _TUTORIAL_CREATE:
        return [Shot(request.photoImageId, "", request.mainCharacterId)]
    if path == _OUTING_CREATE:
        return [Shot(row.photoImageId, row.itemId, request.characterId) for row in request.createExcursionShootingParams]
    rows = request.createExpressionShootingParams if path == _POSE_CREATE else request.createShootingParams
    return [Shot(row.photoImageId, row.itemId, row.mainCharacterId) for row in rows]


class PhotoCreation(Feature):
    """Scene lists and checks of the ordinary account, and the five RPCs that create photos."""

    media = True
    documents = {_DOCUMENT: check_photos}
    emits = frozenset({"photo_shoot"})

    def __init__(self, context):
        super().__init__(context)
        # An older payload lacks some of them. Then nothing opens and no tutorial waits for a photo.
        self._complete = context.master_dir is not None and context.catalog.available(*_MASTERS)
        if context.runtime.photo_pictures is None or not self._complete:
            self.emits = frozenset()  # Keep the photo missions hidden where no photo can be saved.
        self.rng = random.SystemRandom()
        self._visits = 0
        self._shootings = PhotoShootings(context.schema, context.state, context.profile, context.master_dir,
                                         media_mode=context.media_mode)
        self._panorama = MediaPanorama(context.schema, context.state, context.profile, context.master_dir)
        self._shootings.catalog = self._panorama.catalog = context.catalog
        self._panorama_scenes = self._media_scenes = self._outings = None

    @property
    def _pictures(self):
        pictures = self.context.runtime.photo_pictures
        return pictures if self._complete and pictures is not None and pictures.ready else None

    @property
    def can_save(self) -> bool:
        """Whether the game client can save pictures. Without that no photo can be made, whatever it costs."""
        return self._pictures is not None

    @property
    def tutorials(self):
        """The photo tutorials, once the running client can finish them.

        Home restarts an unfinished one every time. So the shot tutorial is given
        up for this start when its scene was opened again and again without a photo.
        """
        pictures = self._pictures
        if pictures is None or not pictures.asked:
            return frozenset()
        return frozenset({_POSE_TUTORIAL, _PANORAMA_TUTORIAL}
                         | ({_TUTORIAL} if self._visits <= _TUTORIAL_VISITS else set()))

    # Requests.

    def handle(self, path, plain, request_id):
        if path not in _ROUTES[self.context.media_mode] or path not in self.context.schema.methods:
            return None
        if path in _CREATES:
            return self.create_photos(path, plain, request_id, lambda request: _shots(request, path), self._scene)
        if path == _PANORAMA_LIST:  # Opens no scene, so it needs no ids.
            return self.context.mutate(path, plain, self._list) if self._pictures is not None else None
        if path == _LIST:
            return self.open_scene(path, plain, self._list, shooting=False)
        return self.open_scene(path, plain, self._scene)

    # What every feature with photos shares. All three answer None while the game client cannot save pictures.

    def open_scene(self, path, plain, check, *, shooting=True) -> bytes | None:
        """Answer the request before a scene with the ids of its next pictures.

        ``check(tx)`` refuses a scene that is not open and fills the reply. With
        ``shooting=False`` it is only a page that must know the ids, as the list
        of scenes and the first page of the goods case: a full album opens it.
        """
        pictures = self._pictures
        if pictures is None:
            return None
        slot = self._slot(pictures)

        def change(tx):
            check(tx)
            if shooting:
                self.check_album(tx, RESERVED_IMAGE_COUNT)
                self._room(tx, pictures, RESERVED_IMAGE_COUNT, SHOOTING_RESERVE)
            self._reserve(tx, pictures, slot)
            if self.context.media_mode:
                self._stock(tx)

        with pictures.lock:
            return self.context.mutate(path, plain, change)

    def create_photos(self, path, plain, request_id, shots, scene) -> bytes | None:
        """Turn uploads into photos of the album, each for its film.

        ``shots(request)`` lists the Shot rows of the request. ``scene(tx)``
        checks it as ``check`` did before the scene, also the films it does not
        allow, and names the Scene. The reply needs ``photos``.
        """
        pictures = self._pictures
        if pictures is None:
            return None
        slot = self._slot(pictures)
        with pictures.lock:
            reply = self.context.mutate(path, plain, lambda tx: self._create(tx, pictures, slot, shots, scene),
                                        request_id=request_id, receipt=True)
            # Also for the stored reply of a repeated request: the first try may have ended before this.
            pictures.finish([shot.image for shot in shots(self.context.request(path, plain))])
        return reply

    def save_preview(self, path, plain, request_id, image, change) -> bytes | None:
        """Save something whose preview the game has uploaded, as a goods case.

        ``image(request)`` is the reserved id of a first preview, or empty when
        the picture under the old id was replaced. ``change(tx)`` puts the id into
        ``thumbnailAssetId``, which makes it one of the pictures of the account.
        """
        pictures = self._pictures
        if pictures is None:
            return None
        slot = self._slot(pictures)
        images = [identity] if (identity := image(self.context.request(path, plain))) else []

        def run(tx):
            if images:
                self._arrived(tx, pictures, images)
                self._room(tx, pictures, 0, 0, images)
            change(tx)
            if images:
                self._used(tx, pictures, slot, images)

        with pictures.lock:
            reply = self.context.mutate(path, plain, run, request_id=request_id, receipt=True)
            pictures.finish(images)
        return reply

    @staticmethod
    def _slot(pictures) -> str:
        try:
            return pictures.folder.slot()
        except (OSError, ValueError):
            _fail("the picture storage is unavailable")

    def fill_home(self, home, snapshot):
        """The pose screen reads its scenes from here, as in the official Home reply."""
        if self.context.media_mode or self._pictures is None:
            return
        listing = self.context.schema.response_type(_LIST)()
        self._shootings._list(listing, self._access(snapshot, self.context.now_ms()))
        for source, target in (("activities", "photoActivities"), ("musics", "photoMusics"),
                               ("stages", "photoStages"), ("expressions", "photoExpressions")):
            home.ClearField(target)
            getattr(home, target).extend(getattr(listing, source))

    def on_login(self, tx, login):
        """Open the skill of idol photos once the manager level of its mission is reached."""
        mission = self.context.catalog.ids("Mission").get(_IDOL_MISSION)
        if mission is None or not all(self.context.conditions.satisfied(target, tx.snapshot, tx.now_ms)
                                      for target in mission["targetIds"]):
            return
        for photo in tx.snapshot.photos:
            for ability in photo.abilities:
                if ability.missionId == _IDOL_MISSION and not ability.isAvailable:
                    ability.isAvailable = True
                    tx.touch(photo)

    # Scenes.

    def _access(self, snapshot, now_ms):
        if self.context.media_mode:
            if self._media_scenes is None:
                self._media_scenes = prepare_media_scenes(self.context.master_dir)
            return self._media_scenes
        satisfied = self.context.conditions.satisfied
        # The conditions reproduce the captured Home lists of three sessions of two official accounts.
        return PhotoSceneAccess(*(
            {row["id"]: satisfied(row.get("unlockConditionId", ""), snapshot, now_ms)
             for row in self.context.catalog.rows(table, required=True)
             if satisfied(row.get("viewConditionId", ""), snapshot, now_ms)}
            for table in ("PhotoActivity", "PhotoQuestMusic", "PhotoQuestStage", "PhotoExpression")))

    def _panoramas(self, snapshot, now_ms):
        """The 360 LIVE songs that this account sees, and whether it may enter them."""
        if self._panorama_scenes is None:
            self._panorama_scenes = prepare_media_panorama(self.context.master_dir)
        if self.context.media_mode:
            return self._panorama_scenes, True
        satisfied = self.context.conditions.satisfied
        musics = self.context.catalog.ids("Music", required=True)

        def visible(scene):
            if scene.view_condition_id:
                return satisfied(scene.view_condition_id, snapshot, now_ms)
            return int(musics[scene.music_id]["releaseTime"]) <= now_ms

        return ({identity: scene for identity, scene in self._panorama_scenes.items() if visible(scene)},
                satisfied(PANORAMA_CONDITION, snapshot, now_ms))

    def _list(self, tx):
        if tx.path == _LIST:
            self._shootings._list(tx.response, self._access(tx.snapshot, tx.now_ms))
            self._poses(tx)
            if self._unlocked(tx, _LOCKS[_CHECK]) and not self._finished(tx, _TUTORIAL):
                self._visits += 1
            return
        scenes, unlocked = self._panoramas(tx.snapshot, tx.now_ms)
        for scene in sorted(scenes.values(), key=lambda scene: scene.order):
            # The client looks up the text of the unlock condition also for an open song.
            tx.response.musics.add(musicId=scene.music_id, stageId=scene.stage_id, assetId=scene.asset_id,
                                   order=scene.order, isUnlocked=unlocked, unlockConditionId=PANORAMA_CONDITION)

    def _unlocked(self, tx, lock):
        return self.context.conditions.function_open(lock, tx.snapshot, tx.now_ms)

    def _named(self, table, identity):
        return self.context.catalog.ids(table, required=True)[identity]["name"].replace("\n", "")

    def _scene(self, tx) -> Scene:
        """Check a request as before the scene, and name the place of its photos."""
        request, path, snapshot = tx.request, tx.path, tx.snapshot
        if not self.context.media_mode and not self._unlocked(tx, _LOCKS[path]):
            _fail("this kind of shooting is not open yet")
        if path == _TUTORIAL_CREATE:
            setting = self.context.catalog.setting()
            return Scene(self._named("PhotoQuestStage", setting["tutorialPhotoShootingStageId"]), "ライブ",
                         tuple(setting["tutorialPhotoShootingCharacterIds"]))
        cast = tuple(getattr(request, "characterIds", ()))
        if path in (_CHECK, _CREATE):
            activity = self._shootings._scene(request, self._access(snapshot, tx.now_ms))
            self._shootings._styles(request, snapshot, activity)
            if request.actionType != 3:
                return Scene(activity["name"], "お仕事", cast)
            place = (self._named("PhotoQuestStage", request.photoStageId) if request.photoStageId
                     else self._named("PhotoQuestMusic", request.photoMusicId))
            return Scene(place, "ライブ", cast)
        if path in (_POSE_CHECK, _POSE_CREATE):
            self._shootings._expression(request, snapshot, self._access(snapshot, tx.now_ms))
            return Scene(self._named("PhotoExpression", request.photoExpressionId), "ポーズ撮影",
                         cast or (request.characterId,))
        if path in (_PANORAMA_CHECK, _PANORAMA_CREATE):
            scenes, unlocked = self._panoramas(snapshot, tx.now_ms)
            self._panorama._check(request, snapshot, scenes)
            if not unlocked:
                _fail("this 360 LIVE song is not open yet")
            return Scene(self._named("Stage", scenes[request.photoMusicId].stage_id), "360°LIVE", cast)
        if self._outings is None:
            from .excursion import Excursions
            self._outings = Excursions(self.context.schema, self.context.state, self.context.profile,
                                       self.context.master_dir, media_mode=True)
        self._outings._style(snapshot, request.characterId, request.excursionPlaceId, request.costumeId,
                             request.hairId)
        return Scene(self._named("ExcursionPlace", request.excursionPlaceId), "おでかけ", (request.characterId,))

    # The account.

    @staticmethod
    def _finished(tx, kind):
        return any(row.tutorialType == kind and row.step >= 1 for row in tx.snapshot.tutorials)

    @staticmethod
    def check_album(tx, photos):
        """Refuse so many new photos once the album has reached its limit; returns what is in it.

        For whoever adds photos without a picture of the player, as the daily report. The others are checked here.
        """
        limit = album_limit(tx.context, tx.snapshot.user)
        if limit is not None and len(tx.snapshot.photos) >= limit:
            refuse(tx.context, _FULL, "the album has reached its limit", RpcCode.RESOURCE_EXHAUSTED)
        return PhotoCreation._owned(tx, photos)

    @staticmethod
    def _owned(tx, photos):
        """The pictures of the account. So many new photos must still fit into the list of an account ZIP."""
        owned = album(tx.snapshot, tx.load)
        if len(tx.snapshot.photos) + len(owned.kept) + photos > MAX_PHOTOS:
            refuse(tx.context, _FULL, "the album is full", RpcCode.RESOURCE_EXHAUSTED)
        return owned

    def _room(self, tx, pictures, shots, size, images=()):
        """Refuse photos that a ZIP of this account could not hold any more, because no backup could be made then."""
        wanted = self._owned(tx, shots).names.union(*map(names, images))
        if pictures.folder.size(wanted) + size > MAX_PICTURES:
            refuse(tx.context, _TOO_LARGE, "the pictures would no longer fit into an account ZIP",
                   RpcCode.RESOURCE_EXHAUSTED)

    @staticmethod
    def _arrived(tx, pictures, images):
        """Refuse pictures that the account did not reserve or the game has not uploaded."""
        reserved = set(tx.snapshot.user.nextPhotoImageIds)
        if any(image not in reserved for image in images):
            _fail("a shot does not use a reserved picture id")
        if not all(pictures.complete(image) for image in images):
            _fail("a picture has not been uploaded")

    def _used(self, tx, pictures, slot, images):
        """These ids belong to something now, so the next uploads get others."""
        user = tx.snapshot.user
        remaining = [identity for identity in user.nextPhotoImageIds if identity not in images]
        del user.nextPhotoImageIds[:]
        user.nextPhotoImageIds.extend(remaining)
        self._reserve(tx, pictures, slot)

    def _reserve(self, tx, pictures, slot):
        """Fill the ids of the next uploads and send them.

        The game caches a picture by its id, so an id must never come back: not
        in a copy of this account, and not after an older state was restored.
        Then ``slot`` differs, and the whole list is replaced once.
        """
        document, user = tx.load(_DOCUMENT), tx.snapshot.user
        known = document is not None and document["slot"] == slot
        kept = [identity for identity in dict.fromkeys(user.nextPhotoImageIds)
                if known and picture_urls(identity) is not None and not identity.endswith(THUMBNAIL)
                and pictures.folder.saved(identity) is None]
        if kept != list(user.nextPhotoImageIds):
            del user.nextPhotoImageIds[:]
            user.nextPhotoImageIds.extend(kept)
        reserve_photo_image_ids(user)
        tx.touch(user)
        if not known:
            tx.store(_DOCUMENT, {"version": 1, "slot": slot})

    def _poses(self, tx):
        """Local rule: the first list brings the poses of the original start reward and of each place.

        Every list sends them again: the client does not name this request (0x4742d10), so the reply that
        brought them cannot be repeated when it gets lost.
        """
        if not self._unlocked(tx, _LOCKS[_POSE_CHECK]):
            return
        catalog = self.context.catalog
        owned, known = {row.photoPoseId for row in tx.snapshot.photoPoses}, catalog.ids("PhotoPose", required=True)
        stages = {row["stageId"] for row in catalog.rows("PhotoExpression", required=True)}
        first = [row["initialPhotoPoseId"] for row in catalog.rows("PhotoExpressionStagePosition", required=True)
                 if row["stageId"] in stages and row["initialPhotoPoseId"] in known]
        start = [identity for kind, identity, _amount in catalog.rewards().get(_POSE_REWARD, ())
                 if kind == grants.PHOTO_POSE and identity in known]
        poses = dict.fromkeys(start + first)
        if not owned.issuperset(first):
            self.context.grants.grant(tx, [grants.Resource(grants.PHOTO_POSE, identity, 1)
                                           for identity in poses if identity not in owned])
        tx.touch(*(row for row in tx.snapshot.photoPoses if row.photoPoseId in poses))

    def _stock(self, tx):
        """The media account always holds films of one kind, and a photo there uses none up."""
        film = self.context.catalog.setting()["tutorialPhotoShootingItemId"]
        row = next((row for row in tx.snapshot.items if row.itemId == film and not row.expiredTime), None)
        if row is None:
            row = tx.snapshot.items.add(itemId=film)
        if row.amount < _MEDIA_FILMS:
            row.amount = _MEDIA_FILMS
            tx.touch(row)

    # Photos.

    def _create(self, tx, pictures, slot, shots, scene):
        snapshot, media, catalog = tx.snapshot, self.context.media_mode, self.context.catalog
        tutorial = tx.path == _TUTORIAL_CREATE
        shots = shots(tx.request)
        images = [shot.image for shot in shots]
        if not 0 < len(shots) <= RESERVED_IMAGE_COUNT or len(set(images)) != len(images):
            _fail("one to twenty different shots are required", RpcCode.INVALID_ARGUMENT)
        self._arrived(tx, pictures, images)
        self._room(tx, pictures, len(shots), 0, images)
        scene = scene(tx)
        if tutorial:
            shots = [shot._replace(film=catalog.setting()["tutorialPhotoShootingItemId"]) for shot in shots]
        shots = [shot._replace(idol=shot.idol or next(iter(scene.cast), "")) for shot in shots]
        # A guest (guest_performers) is no idol of the account: her photo belongs to nobody, as that of a movie.
        shots = [shot._replace(idol="") if "-guest-" in shot.idol else shot for shot in shots]
        films, idols = catalog.ids("Item", required=True), catalog.ids("Character", required=True)
        if any(shot.idol and shot.idol not in idols for shot in shots):
            _fail("unknown idol", RpcCode.INVALID_ARGUMENT)
        if any(films.get(shot.film, {}).get("type") not in (_FILM, _LEVEL_FILM) for shot in shots):
            _fail("a shot needs a film", RpcCode.INVALID_ARGUMENT)
        drawn = [self._draw(films[shot.film], shot.idol, snapshot, tx.now_ms) for shot in shots]
        if not media:
            cost = [grants.Resource(grants.ITEM, film, count)
                    for film, count in Counter(shot.film for shot in shots).items()]
            # The client offers a film for the tutorial even when the account has none left.
            if not (tutorial and not self._finished(tx, _TUTORIAL) and self.context.grants.missing(tx, cost)):
                self.context.grants.consume(tx, cost)
        for shot, traits in zip(shots, drawn):
            photo = snapshot.photos.add(
                photoId=str(uuid4()), assetId=shot.image, imageType=USER_IMAGE, name=snapshot.user.name,
                placeName=scene.place, eventName=scene.event, rerollable=True, shootingTime=tx.now_ms,
                focusCharacterId=shot.idol, **traits)
            tx.touch(photo)
            (tx.response.photo if tutorial else tx.response.photos.add()).CopyFrom(photo)
        self._used(tx, pictures, slot, images)
        snapshot.totalCount.photoShootCount += len(shots)
        tx.touch(snapshot.totalCount)
        if tutorial:
            self._finish_tutorial(tx)
        else:
            self._trust(tx, Counter(shot.idol for shot in shots))
        tx.emit("photo_shoot", count=len(shots), character_ids=tuple(dict.fromkeys(filter(None, scene.cast))))

    @staticmethod
    def _finish_tutorial(tx):
        row = next((row for row in tx.snapshot.tutorials if row.tutorialType == _TUTORIAL), None)
        if row is None:
            row = tx.snapshot.tutorials.add(tutorialType=_TUTORIAL)
        if row.step < 1:
            row.step = 1
            tx.touch(row)

    @staticmethod
    def _trust(tx, photos):
        """One reliability for each photo of an idol, as in the captured account."""
        for row in tx.snapshot.characters:
            if photos[row.characterId]:
                row.reliability = min(2**31 - 1, row.reliability + photos[row.characterId])
                tx.touch(row)

    def _draw(self, film, idol, snapshot, now_ms):
        """Rarity, quality and abilities of a photo from this film."""
        if film["id"] in STATED_QUALITY:
            rarity, level = 5, STATED_QUALITY[film["id"]]
        else:
            rarity, = self.rng.choices(list(RARITY_WEIGHTS), RARITY_WEIGHTS.values())
            level = self._quality(film, snapshot.user.managerLevel)
        return self.traits(snapshot, now_ms, rarity, level, idol,
                           only_idol=film.get("isPhotoShootingCharacterOnly") is True)

    def traits(self, snapshot, now_ms, rarity, level, idol="", *, only_idol=False) -> dict:
        """The fields of a UserPhoto that are drawn: one ability set of this rarity, with the values of this quality.

        ``only_idol`` draws from the sets of idol photos, which only that idol can wear.
        """
        sets = self.idol_sets(rarity, idol) if only_idol else self.common_sets(rarity)
        if not sets:
            _fail("no photo of this kind has abilities for the idol")
        return {"rarity": rarity, "level": level, "characterIds": [idol] if only_idol else [],
                "abilities": self.abilities(snapshot, now_ms, self.rng.choice(sets), level)}

    def common_sets(self, rarity) -> list[dict]:
        """The ability sets that every photo of this rarity can have."""
        return [row for row in self.context.catalog.rows("PhotoAbilitySet", required=True)
                if row["photoRarity"] == rarity and not row["limited"]]

    def idol_sets(self, rarity, idol) -> list[dict]:
        """The sets of the photos that only this idol can wear."""
        prefix = "pab-set-sk-phot-" + idol.removeprefix("char-") + "-idol-"
        return [row for row in self.context.catalog.rows("PhotoAbilitySet", required=True)
                if row["photoRarity"] == rarity and row["limited"] and idol and row["id"].startswith(prefix)]

    def abilities(self, snapshot, now_ms, chosen, level) -> list[dict]:
        """The abilities of a set at this quality, each with a grade of its own."""
        catalog = self.context.catalog
        masters, result = catalog.ids("PhotoAbility", required=True), []
        for identity in chosen["photoAbilityIds"]:
            master = masters[identity]
            grade = self.rng.choice(master["photoAbilityGrades"])["grade"]
            ability = {"photoAbilityId": identity, "grade": grade, "isAvailable": True,
                       "effectValue": ability_value(master, level, grade)}
            if chosen["limited"] and master["abilityType"] == _PASSIVE_SKILL:
                mission = catalog.ids("Mission", required=True)[_IDOL_MISSION]
                ability["missionId"] = _IDOL_MISSION
                ability["isAvailable"] = all(self.context.conditions.satisfied(target, snapshot, now_ms)
                                             for target in mission["targetIds"])
            result.append(ability)
        return result

    def _quality(self, film, manager_level):
        if film["type"] == _LEVEL_FILM:
            rows = self.context.catalog.rows("ManagerLevel", required=True)
            best = next((row["maxPhotoReportLevel"] for row in rows if row["level"] == manager_level), None)
            if best is None:
                _fail("the manager level has no photo quality")
            return min(best, _LEVEL_FILM_BEST)
        if film["value"] not in QUALITIES:
            _fail("this film level has no quality")
        low, high = QUALITIES[film["value"]]
        steps = range(low, high + 1, 5)
        return self.rng.choices(steps, [2 ** -index for index in range(len(steps))])[0]
