"""Outings with an idol of the ordinary account.

An outing starts on the page of an idol in the office, or with a button of Home
that opens this page. The game asks for the places of the idol, checks the outfit
for photos (0x5345ab4), starts the outing with its story (0x5344678), and ends it
with the reactions that the player has seen and the outfit (0x5336b68). Photos are
made by photo_create.py. excursion.py keeps the media account. See docs/outings-and-report.md.
"""
from __future__ import annotations

from collections import defaultdict
from functools import cached_property

from .client_errors import ClientError, ClientRefusal
from .feature_context import Feature
from .live_assets import _wearable
from .photo_create import PhotoCreation, Scene, Shot
from .rpc import RpcCode, RpcFailure
from .runtime_facts import Text

# ---- Local rules: no source has them. Change them here, and in docs/outings-and-report.md. ----
# An outing pays nothing. The replies have a place for rewards, but no master, text or capture names one, and the game
# only leaves out its reward page then (0x5336e64).
# Home shows its button whenever outings are open. When the official server showed it is unknown.
_EVENT = "おでかけ"  # The kind of place that a photo names, by the word of the help and the missions.
ENDED = Text("このおでかけはすでに終了しています。ホームに戻ります。", "이미 끝난 외출입니다. 홈으로 돌아갑니다.",
             "This outing has already ended. Returning to Home.")
# -----------------------------------------------------------------------------------------------

_LIST, _START, _WATCH, _FINISH = ("/api.Excursion/" + name for name in (
    "List", "Start", "SetWatchedGazeReaction", "Finish"))
_CHECK, _CREATE = "/api.Photo/CheckExcursionShooting", "/api.Photo/CreateExcursionShootings"
_ROUTES = frozenset((_LIST, _START, _WATCH, _FINISH, _CHECK, _CREATE))
_LOCK, _TUTORIAL = 53, 50
_DOCUMENT = "outings"
_TABLES = ("ExcursionPlace", "ExcursionPlaceSetting", "ExcursionGazeReaction", "Character", "Costume", "Hair",
           "Condition", "FunctionLock")


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local outing: " + reason)


def check_outings(document) -> None:
    """Accept only what this version writes: the idol and the place of the running outing, or nothing."""
    if set(document) != {"version", "visit"} or type(document["version"]) is not int or document["version"] != 1:
        raise ValueError("unknown outing document")
    visit = document["visit"]
    if type(visit) is not list or len(visit) not in (0, 2) or any(type(part) is not str or not part for part in visit):
        raise ValueError("invalid outing")


class Outings(Feature):
    """/api.Excursion/* and the two outing requests of /api.Photo."""

    documents = {_DOCUMENT: check_outings}

    @cached_property
    def ready(self) -> bool:
        """The original tables are there. Without them every request is refused and the tutorial stays finished."""
        return self.context.catalog.available(*_TABLES) and _START in self.context.schema.methods

    @property
    def tutorials(self):
        """The page of an idol starts it and then only lets the player press the button of the outings (0x52fec18)."""
        return frozenset((_TUTORIAL,)) if self.ready else frozenset()

    @cached_property
    def _places(self) -> dict[str, dict[str, str]]:
        """The places of every idol in the order of the master, each with the outfit that the game lends there."""
        lent = {(row["characterId"], row["excursionPlaceId"]): row["forceCostumeId"]
                for row in self.context.catalog.rows("ExcursionPlaceSetting", required=True)}
        found = defaultdict(dict)
        for place in self.context.catalog.rows("ExcursionPlace", required=True):
            for idol, name in lent:
                if name == place["id"]:
                    found[idol][name] = lent[idol, name]
        return dict(found)

    @cached_property
    def _reactions(self) -> dict[tuple[str, str, int], dict]:
        return {(row["characterId"], row["excursionPlaceId"], row["number"]): row
                for row in self.context.catalog.rows("ExcursionGazeReaction", required=True)}

    def _open(self, snapshot, now_ms) -> bool:
        return self.context.conditions.function_open(_LOCK, snapshot, now_ms)

    def fill_home(self, home, snapshot):
        """The button of Home opens the page of an idol, so there must be one who can go out (0x561f2c4)."""
        if ("isDisplayExcursionLink" in home.DESCRIPTOR.fields_by_name and self.ready
                and self._open(snapshot, self.context.now_ms())):
            home.isDisplayExcursionLink = any(row.characterId in self._places for row in snapshot.characters)

    # ---- Requests ---------------------------------------------------------------------------------------

    def handle(self, path, plain, request_id):
        if path not in _ROUTES:
            return None
        if not self.ready:
            _fail("the original tables are missing")
        if path in (_CHECK, _CREATE):
            photos = self.context.feature(PhotoCreation)
            if path == _CHECK:
                # Without a game client that can save pictures the outing opens all the same, only without photos.
                reply = photos.open_scene(path, plain, self._scene)
                return self._answer(path, plain) if reply is None else reply
            reply = photos.create_photos(path, plain, request_id, _shots, self._scene)
            if reply is None:
                _fail("the game client cannot save pictures")
            return reply
        if path == _LIST:
            return self._answer(path, plain)
        change = {_START: self._start, _WATCH: self._watch, _FINISH: self._finish}[path]
        return self.context.mutate(path, plain, change, request_id=request_id, receipt=path == _FINISH)

    def _answer(self, path, plain) -> bytes:
        """Answer a request that changes nothing."""
        context, response = self.context, self.context.schema.response_type(path)()
        request, snapshot = context.request(path, plain), context.read()
        if path == _LIST:
            self._allowed(snapshot, context.now_ms(), request.characterId)
            response.excursionPlaceIds.extend(self._places[request.characterId])
        else:
            self._allowed(snapshot, context.now_ms(), request.characterId, request.excursionPlaceId)
            self._dressed(snapshot, request.characterId, request.excursionPlaceId, request.costumeId, request.hairId)
        response.commonResponse.SetInParent()
        return response.SerializeToString()

    def _allowed(self, snapshot, now_ms, idol, place=None):
        """Refuse an outing that the game does not offer to this account."""
        if not self._open(snapshot, now_ms):
            _fail("outings are not open yet")
        if idol not in self._places:
            _fail("this idol has no places to go", RpcCode.INVALID_ARGUMENT)
        if all(row.characterId != idol for row in snapshot.characters):
            _fail("this idol is not owned", RpcCode.PERMISSION_DENIED)
        if place is not None and place not in self._places[idol]:
            _fail("unknown place for this idol", RpcCode.INVALID_ARGUMENT)

    def _dressed(self, snapshot, idol, place, outfit, hair):
        """Check the outfit as the game chooses it (0x5343764).

        It takes the favourite outfit and hairstyle of the idol. Where the place does not allow this kind of outfit,
        it lends another one, owned or not. The favourite hairstyle stays if it fits, else the outfit brings its own.
        """
        costumes, hairs, places = (self.context.catalog.ids(table, required=True)
                                   for table in ("Costume", "Hair", "ExcursionPlace"))
        costume, cut = costumes.get(outfit), hairs.get(hair)
        if costume is None or cut is None or not idol == costume["characterId"] == cut["characterId"]:
            _fail("unknown outfit", RpcCode.INVALID_ARGUMENT)
        if outfit != self._places[idol][place]:
            if costume["costumeTypeId"] in places[place]["notWearableCostumeTypeIds"]:
                _fail("this outfit cannot be worn at this place", RpcCode.INVALID_ARGUMENT)
            if all(row.costumeId != outfit for row in snapshot.costumes):
                _fail("this outfit is not owned", RpcCode.PERMISSION_DENIED)
        favourite = next(row.favoriteCostumeId for row in snapshot.characters if row.characterId == idol)
        # An idol without a favourite hairstyle wears the one of her favourite outfit.
        given = {costume["defaultHairId"], costumes[favourite]["defaultHairId"] if favourite in costumes else ""}
        if hair not in given and all(row.hairId != hair for row in snapshot.hairs):
            _fail("this hairstyle is not owned", RpcCode.PERMISSION_DENIED)
        if not _wearable(cut, outfit):
            _fail("this hairstyle does not fit the outfit", RpcCode.INVALID_ARGUMENT)

    def _scene(self, tx) -> Scene:
        """The scene of the photos, checked before the outing and again when they are saved."""
        idol, place = tx.request.characterId, tx.request.excursionPlaceId
        self._allowed(tx.snapshot, tx.now_ms, idol, place)
        self._dressed(tx.snapshot, idol, place, tx.request.costumeId, tx.request.hairId)
        name = self.context.catalog.ids("ExcursionPlace", required=True)[place]["name"].replace("\n", "")
        return Scene(name, _EVENT, (idol,))

    # ---- The outing -------------------------------------------------------------------------------------

    def _start(self, tx):
        """The request that ends the outing names neither idol nor place. A new outing replaces one that was left."""
        idol, place = tx.request.characterId, tx.request.excursionPlaceId
        self._allowed(tx.snapshot, tx.now_ms, idol, place)
        tx.store(_DOCUMENT, {"version": 1, "visit": [idol, place]})

    def _watch(self, tx):
        """The game has this request, but nothing in it sends it: the end of an outing brings all reactions at once."""
        request = tx.request
        self._allowed(tx.snapshot, tx.now_ms, request.characterId, request.excursionPlaceId)
        if request.number <= 0:
            _fail("unknown reaction", RpcCode.INVALID_ARGUMENT)
        self._remember(tx, request.characterId, request.excursionPlaceId, (request.number,))

    def _finish(self, tx):
        request, document = tx.request, tx.load(_DOCUMENT)
        if document is None or not document["visit"]:
            raise ClientRefusal(RpcCode.FAILED_PRECONDITION, "Local outing: no outing is under way",
                                ClientError.CONDITION_INVALID, message=self.context.runtime.text(ENDED))
        idol, place = document["visit"]
        self._allowed(tx.snapshot, tx.now_ms, idol, place)
        self._dressed(tx.snapshot, idol, place, request.costumeId, request.hairId)
        self._remember(tx, idol, place, dict.fromkeys(request.gazeReactionNumbers), request.costumeId)
        tx.store(_DOCUMENT, {"version": 1, "visit": []})

    def _remember(self, tx, idol, place, numbers, outfit=None):
        """Keep which reactions the player has seen; the game marks the others as new.

        Number 0 is the idle pose of a place and nothing to see. Every row is sent, also a known one.
        """
        seen = {(row.characterId, row.excursionPlaceId, row.gazeReactionNumber): row
                for row in tx.snapshot.excursionGazeReactions}
        for number in numbers:
            reaction = self._reactions.get((idol, place, number))
            if reaction is None:
                _fail("unknown reaction", RpcCode.INVALID_ARGUMENT)
            needed = reaction["unlockCostumeIds"]
            if outfit is not None and (needed and outfit not in needed or outfit in reaction["unlockNotCostumeIds"]):
                _fail("this reaction needs another outfit", RpcCode.INVALID_ARGUMENT)
            if number == 0:
                continue
            row = seen.get((idol, place, number))
            if row is None:
                row = tx.snapshot.excursionGazeReactions.add(characterId=idol, excursionPlaceId=place,
                                                             gazeReactionNumber=number)
            tx.touch(row)


def _shots(request) -> list[Shot]:
    return [Shot(row.photoImageId, row.itemId, request.characterId) for row in request.createExcursionShootingParams]
