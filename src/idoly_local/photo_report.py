"""The daily photo report on the page of the login bonuses.

It shows photos of what the manager did on the day before. They wait there until
midnight and join the album when they are received. The official server also drew
their pictures. Nobody has those, so the pictures here stay blank, as those of an
imported account do. See docs/outings-and-report.md.
"""
from __future__ import annotations

from functools import cached_property
import random
from uuid import uuid4

from .activity_common import FAN_EVENT, PROMOTION, Activities, job_place
from .conditions import jst_day
from .feature_context import Feature
from .photo_create import RARITY_WEIGHTS, PhotoCreation
from .rpc import RpcCode, RpcFailure

# ---- Local rules. They give the same photos as the captured account has for its three days, see the page. ----
# A live counts once when it was played by itself, also a lost one, and so do a finished refresh and every payment of
# a promotion. The daily lives that the game settles all at once, fan events, lessons and battles do not count.
MOST = 5  # Photos in one report: the first ones of the day.
# The names of the captured photos are メインライブ and those of the jobs. These others are words of the masters.
_LIVES = {1: "メインライブ", 2: "ハイスコアライブ", 3: "デイリーライブ", 4: "VENUSタワー", 5: "EXタワー"}  # AreaType
# One idol of the unit or of the job is in the photo, each as likely. The rarity is drawn as for a film.
# ---------------------------------------------------------------------------------------------------------------

_REPORT, _LIVE, _CLAIM = "/api.Photo/Report", "/api.Quest/Start", "/api.Activity/ReceivePromotionReward"
_DOCUMENT = "photo_report"
_GENERATED = 3  # PhotoImageType: a picture that the official server drew.
_ASSET = "photo-report-"  # Our own ids, so that nothing takes them for a picture of the official server.
_TABLES = ("ManagerLevel", "PhotoAbility", "PhotoAbilitySet", "Setting", "Quest", "Area", "Stage", "Card")


def _fail(reason):
    raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local photo report: " + reason)


def check_report(document) -> None:
    """Accept only what this version writes: time, kind, place and idol of what will be in a report."""
    if set(document) != {"version", "shots"} or type(document["version"]) is not int or document["version"] != 1:
        raise ValueError("unknown photo report")
    shots = document["shots"]
    if type(shots) is not list or len(shots) > 2 * MOST:
        raise ValueError("invalid photo report")
    for shot in shots:
        if (type(shot) is not list or len(shot) != 4 or type(shot[0]) is not int or shot[0] < 0
                or any(type(part) is not str or not part for part in shot[1:])):
            raise ValueError("invalid photo of a report")


class PhotoReports(Feature):
    """/api.Photo/Report and ``photoReport`` of the account.

    The document keeps what happened today, and yesterday until the first login of today turns it into photos.
    """

    documents = {_DOCUMENT: check_report}

    def __init__(self, context):
        super().__init__(context)
        self.rng = random.SystemRandom()

    @cached_property
    def ready(self) -> bool:
        return self.context.catalog.available(*_TABLES) and _REPORT in self.context.schema.methods

    # ---- The day ----------------------------------------------------------------------------------------

    def settle(self, tx):
        """Note a photo for what the running action has done."""
        if not self.ready:
            return
        for kind, place, idols in self._occasions(tx):
            if not idols:
                continue
            today, shots = jst_day(tx.now_ms), self._recent(tx)
            if sum(jst_day(shot[0]) == today for shot in shots) < MOST:
                self._store(tx, [*shots, [tx.now_ms, kind, place, self.rng.choice(idols)]])

    def _occasions(self, tx):
        """The kind and the place of every new photo, and who can be in it."""
        if tx.path == _LIVE:
            yield from self._live(tx.response)
        elif tx.path == _CLAIM and tx.response.rewards:
            # The promotion goes on, perhaps at a higher level. Its photo comes from the level before, as captured.
            progress = tx.response.progress
            place = job_place(self.context, progress.activityPromotionId, tx.response.activityLevelProgress.before.level)
            if place is not None:
                yield *place, [row.characterId for row in progress.characters]
        for event in tx.events:
            if event.name == "job_finish":
                yield from self._job(tx, **event.values)

    def _live(self, response):
        """Read from the reply, because no event tells of a lost live."""
        catalog = self.context.catalog
        quest = catalog.ids("Quest").get(response.questId)
        player = next((row for row in response.result.userInfos if row.index == 1), None)
        if quest is None or player is None:
            return
        area = catalog.ids("Area").get(quest.get("areaId"), {})
        place = catalog.ids("Stage").get(quest.get("stageId"), {}).get("name", "").replace("\n", "")
        cards = catalog.ids("Card")
        if area.get("type") in _LIVES and place:
            yield (_LIVES[area["type"]], place,
                   [cards[row.cardId]["characterId"] for row in player.userDeck.cards if row.cardId in cards])

    def _job(self, tx, job_id, level, character_ids):
        place = job_place(self.context, job_id, level)
        if place is None:
            return
        jobs = self.context.feature(Activities).jobs
        # A promotion that ends without a step since its last payment has nothing to show.
        if job_id not in jobs[FAN_EVENT] and (job_id not in jobs[PROMOTION] or tx.response.rewards):
            yield *place, character_ids

    @staticmethod
    def _recent(tx) -> list:
        """What is noted for today and yesterday. Anything else is lost, also after the clock was changed."""
        document, today = tx.load(_DOCUMENT), jst_day(tx.now_ms)
        return [shot for shot in document["shots"] if jst_day(shot[0]) in (today - 1, today)] if document else []

    @staticmethod
    def _store(tx, shots):
        tx.store(_DOCUMENT, {"version": 1, "shots": shots})

    # ---- The report -------------------------------------------------------------------------------------

    def on_login(self, tx, login):
        """Replace the report at the first login of a day. Photos that nobody has received are gone, as the help says."""
        if not self.ready or not login.first_today:
            return
        if tx.load(_DOCUMENT) is None:
            self._store(tx, [])  # The first day on this server: a report that an imported account brings stays for it.
            return
        today, days = jst_day(tx.now_ms), {}
        for shot in self._recent(tx):
            days.setdefault(jst_day(shot[0]), []).append(shot)
        self._store(tx, days.get(today, []))
        yesterday, report = days.get(today - 1, []), tx.snapshot.photoReport
        if not (yesterday or report.photos or report.received):
            return
        del report.photos[:]
        report.received = False
        for shot in yesterday:
            self._add(tx, report, *shot)
        tx.touch(report)

    def _add(self, tx, report, time, kind, place, idol):
        user, rarities = tx.snapshot.user, list(RARITY_WEIGHTS)
        level = max(row["maxPhotoReportLevel"] for row in self.context.catalog.rows("ManagerLevel", required=True)
                    if row["level"] <= max(user.managerLevel, 1))
        rarity, = self.rng.choices(rarities, [RARITY_WEIGHTS[rarity] for rarity in rarities])
        traits = self.context.feature(PhotoCreation).traits(tx.snapshot, tx.now_ms, rarity, level, idol)
        photo = report.photos.add(
            photoId=str(uuid4()), assetId=_ASSET + uuid4().hex, imageType=_GENERATED, name=user.name, placeName=place,
            eventName=kind, rerollable=True, shootingTime=time, focusCharacterId=idol, **traits)
        for ability in photo.abilities:
            ability.isAvailable = False  # Until the photo is received, as captured.

    def handle(self, path, plain, request_id):
        if path != _REPORT:
            return None
        if not self.ready:
            _fail("the original tables are missing")
        return self.context.mutate(path, plain, self._receive, request_id=request_id, receipt=True)

    def _receive(self, tx):
        report = tx.snapshot.photoReport
        if report.received or not report.photos:
            _fail("there is no photo to receive")
        # A full album refuses them with its text. They still wait until midnight.
        PhotoCreation.check_album(tx, len(report.photos))
        for photo in report.photos:
            for ability in photo.abilities:
                # The skill of a photo that belongs to an idol has a mission of its own; photo_create.py opens it.
                ability.isAvailable = ability.isAvailable or not ability.missionId
            row = tx.snapshot.photos.add()
            row.CopyFrom(photo)
            tx.touch(row)
        report.received = True
        tx.touch(report)
