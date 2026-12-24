"""What refresh, promotion and fan event share: stamina, busy idols, levels, yells and the badge.

``Activities`` owns the one document of the three jobs. A run is kept there and
nowhere else: ``User.Get`` only says that an idol is busy, so an imported account
arrives with busy idols whose job nobody knows. The first login frees them.
docs/jobs.md says what is captured, what is read from the client and what is local.
"""
from __future__ import annotations

from functools import cached_property
import re
from types import MappingProxyType
from typing import NamedTuple

from . import activity_tables as tables
from .character_projection import audience_candidates, job_level, ordinary
from .client_errors import ClientError, ClientRefusal
from .feature_context import Feature
from .grants import ITEM, Resource
from .live_assets import _wearable
from .rpc import RpcCode, RpcFailure
from .runtime_facts import Text

REFRESH, PROMOTION, FAN_EVENT = "refresh", "promotion", "fan_event"

# ---- Local rules: no source has them. Change them here, and in docs/jobs.md. ----
# An imported account does not say how far its jobs were. It starts at the highest level that its areas open;
# a new account starts at level 1. The only captured account stood at 7 of 8, 1 of 2 and 3 of 3.
IMPORTED_AT_HIGHEST = True
CLOCK_TOLERANCE_MS = 2_000  # The game may end a job this much earlier than the clock of the server.
ENDED = Text("このお仕事はすでに終了しています。ホームに戻ります。", "이미 끝난 일입니다. 홈으로 돌아갑니다.",
             "This job has already ended. Returning to Home.")
# ----------------------------------------------------------------------------------

_DOCUMENT = "activities"
_TABLES = ("ActivityRefresh", "ActivityPromotion", "ActivityFanEvent", "ActivityPerformance", "ActivityAbility",
           "Character", "CharacterActivityLevel", "Condition", "Costume", "Hair", "Item", "Tutorial")
_MASTERS = {REFRESH: "ActivityRefresh", PROMOTION: "ActivityPromotion", FAN_EVENT: "ActivityFanEvent"}
_AREA = re.compile(r"cd-clear-area-main-(\d{3})")
_BADGE = 1  # NotificationType_Activity.
_MAX_MS = 1 << 53
_MAX_EXP = (1 << 31) - 1


class Level(NamedTuple):
    number: int
    name: str
    unlock: str
    view: str
    area: int  # Number of the main area that opens it.
    stage: str  # ActivityPerformance identity.


class Job(NamedTuple):
    id: str
    name: str
    kind: int  # ActivityFanEventType, or 0.
    unlock: str
    levels: tuple[Level, ...]

    def next_exp(self, level: int) -> int:
        return tables.next_exp(self.id, level, self.levels[level - 1].area, len(self.levels))


class Stamina(NamedTuple):
    points: int
    updated: int  # When the last whole point came back.
    most: int


def _number(value, low=0, high=_MAX_MS) -> bool:
    return type(value) is int and low <= value <= high


def _names(value) -> bool:
    return type(value) is list and all(type(name) is str and name for name in value)


def _idols(value) -> bool:
    return (type(value) is list and 1 <= len(value) <= 3
            and all(type(row) is list and len(row) == 3 and _names(row) for row in value)
            and len({row[0] for row in value}) == len(value))


def _numbers(length, low, high):
    return lambda value: type(value) is list and len(value) == length and all(_number(row, low, high) for row in value)


_SHARED = {"id": lambda value: type(value) is str and bool(value), "level": lambda value: _number(value, 1, 999),
           "idols": _idols, "start": _number, "finish": _number, "seen": _number}
# run: {field: check}, besides the shared ones.
_FIELDS = {
    REFRESH: {"recovery": lambda value: _number(value, 1, _MAX_EXP)},
    PROMOTION: {"stamina": _numbers(3, 0, _MAX_EXP), "steps": lambda value: _number(value, 1, _MAX_EXP),
                "claimed": lambda value: _number(value, 0, _MAX_EXP), "seed": _number, "yells": _numbers(5, 0, 100_000)},
    # lines, one for each idol: [stamina, all fans, saved fans, their satisfaction, time of the last save, points of one
    # fan]; cheers: [line, first fan, cheering idol]; fever: the first fan of each line, or nothing.
    FAN_EVENT: {"seed": _number, "speed": lambda value: _number(value, 1_000, 10_000),
                "letter": lambda value: _number(value, 1, 100),
                "sweets": lambda value: _number(value, 1_000, 10_000),
                "yell": lambda value: _number(value, 0, 100_000),
                "lines": lambda value: type(value) is list and len(value) == 3 and all(
                    _numbers(6, 0, _MAX_MS)(row) and row[2] <= row[1] <= row[0] for row in value),
                "cheers": lambda value: type(value) is list and len(value) <= 1_000 and all(
                    type(row) is list and len(row) == 3 and _number(row[0], 0, 2) and _number(row[1], 1, _MAX_EXP)
                    and type(row[2]) is str and row[2] for row in value),
                "fever": lambda value: value == [] or _numbers(3, 1, _MAX_EXP)(value)},
}


def check_activities(document):
    """Refuse a record that this version did not write."""
    if set(document) - {"best"} != {"version", "levels", "runs"} or document["version"] != 1:
        raise ValueError("unknown job record")
    levels, runs, best = document["levels"], document["runs"], document.get("best", {})
    if type(best) is not dict or any(type(row) is not list or len(row) != 2 or not _number(row[0]) or not _names(row[1])
                                     for row in best.values()):
        raise ValueError("invalid best results")
    known = {job: last for jobs in tables.LEVELS.values() for job, last in jobs.items()}
    if type(levels) is not dict or any(
            job not in known or type(row) is not list or len(row) != 2 or not _number(row[0], 1, known[job])
            or not _number(row[1], 0, _MAX_EXP) for job, row in levels.items()):
        raise ValueError("invalid job levels")
    if type(runs) is not dict or not set(runs) <= _FIELDS.keys():
        raise ValueError("unknown job")
    for name, run in runs.items():
        fields = {**_SHARED, **_FIELDS[name]}
        if (type(run) is not dict or set(run) != fields.keys()
                or any(not check(run[key]) for key, check in fields.items())):
            raise ValueError("invalid job")
        if run["level"] > tables.LEVELS[name].get(run["id"], 0):
            raise ValueError("unknown job level")
        if run["finish"] < run["start"]:
            raise ValueError("invalid job time")
        if name == PROMOTION and not run["claimed"] <= run["steps"] == sum(run["stamina"]):
            raise ValueError("invalid promotion steps")


def fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local job: " + reason)


class Activities(Feature):
    """Owns the document of all three jobs, and frees idols whose job this server does not know."""

    documents = MappingProxyType({_DOCUMENT: check_activities})

    @cached_property
    def ready(self) -> bool:
        """The original tables are there and known. Without them no job answers and nothing is changed."""
        catalog = self.context.catalog
        if (not catalog.available(*_TABLES) or "/api.Activity/StartRefresh" not in self.context.schema.methods
                or not catalog.setting().get("characterSecondToRecover")):
            return False
        try:
            places = catalog.ids("ActivityPerformance")
            return {run: {job.id: len(job.levels) for job in jobs.values()} for run, jobs in self.jobs.items()} == (
                tables.LEVELS) and all(
                level.stage in places for jobs in self.jobs.values() for job in jobs.values() for level in job.levels)
        except (KeyError, RpcFailure):
            return False  # A payload of another version.

    @cached_property
    def jobs(self) -> dict[str, dict[str, Job]]:
        """Every job by run and identity, in the order of the lists of Home."""
        found = {}
        for run, table in _MASTERS.items():
            rows = sorted(self.context.catalog.rows(table, required=True), key=lambda row: row["order"])
            found[run] = {row["id"]: self._job(row) for row in rows}
        return found

    @staticmethod
    def _job(row) -> Job:
        levels = []
        for number, entry in enumerate(row["levels"], 1):
            area = _AREA.fullmatch(entry["unlockConditionId"] or row["unlockConditionId"])
            if entry["level"] != number or area is None:
                fail("the levels of " + row["id"] + " have another form")
            levels.append(Level(number, entry["name"], entry["unlockConditionId"], entry.get("viewConditionId", ""),
                                int(area[1]), tables.stage(row["id"], entry["name"], number, len(row["levels"]))))
        return Job(row["id"], row["name"], row.get("type", 0), row["unlockConditionId"], tuple(levels))

    # ---- The document -----------------------------------------------------------------------------------

    def on_login(self, tx, login):
        if self.ready:
            self.open(tx)

    def fill_home(self, home, snapshot):
        """Every job adds its own list. The document is read once for all of them."""
        if self.ready:
            now, document = self.context.now_ms(), self.read(snapshot)
            for feature in self.context.features:
                if isinstance(feature, JobFeature):
                    feature.show(home, snapshot, document, now)

    def open(self, tx) -> dict:
        """The document of the running action, after the busy idols and a changed clock are put right.

        It is stored at once. An action that changes it stores it again.
        """
        saved = tx.load(_DOCUMENT)
        document = saved or self._new(tx.snapshot, tx.starter_version, tx.now_ms)
        moved = self._follow_clock(tx, document)
        owned = {row.characterId for row in tx.snapshot.characters}
        for name in [name for name, run in document["runs"].items()
                     if any(row[0] not in owned for row in run["idols"])]:
            del document["runs"][name]  # It could never end, and its other idols would never come back.
            moved = True
        busy = {row[0] for run in document["runs"].values() for row in run["idols"]}
        for row in tx.snapshot.characters:
            if row.inActivity != (row.characterId in busy):
                row.inActivity = not row.inActivity
                row.staminaUpdatedTime = tx.now_ms
                tx.touch(row)
            elif not row.inActivity and row.staminaUpdatedTime > tx.now_ms:
                # The clock was set back. The game would show less stamina than the idol has.
                row.staminaUpdatedTime = tx.now_ms
                tx.touch(row)
        if saved is None or moved:
            self.store(tx, document)
        else:
            self._badge(tx, document)
        return document

    def store(self, tx, document) -> None:
        tx.store(_DOCUMENT, document)
        self._badge(tx, document)

    def read(self, snapshot) -> dict:
        """The document for a reply that changes nothing."""
        context = self.context
        return context.document(_DOCUMENT) or self._new(
            snapshot, context.state.starter_version(context.profile), context.now_ms())

    def _new(self, snapshot, starter_version, now) -> dict:
        imported = IMPORTED_AT_HIGHEST and not starter_version
        return {"version": 1, "runs": {}, "levels": {
            job.id: [self.reached(job, snapshot, now) if imported else 1, 0]
            for jobs in self.jobs.values() for job in jobs.values()}}

    @staticmethod
    def _follow_clock(tx, document) -> bool:
        """A clock that was set back stops a job; it keeps what was done and what is left.

        ``seen`` is when the server last wrote the run. Nothing that was paid by then is paid again, because the
        paid steps stay in the run.
        """
        moved = False
        for run in document["runs"].values():
            back = run["seen"] - tx.now_ms
            if back > 0:
                # A device without a battery begins in 1970. The login must work there as well.
                run["start"], run["finish"] = max(run["start"] - back, 0), max(run["finish"] - back, 0)
                run["seen"] = tx.now_ms
                for line in run.get("lines", ()):
                    line[4] = max(line[4] - back, 0)
                moved = True
        return moved

    def _badge(self, tx, document):
        """The mark of Home. It appears when the first of the running jobs ends (0x4692c48)."""
        first = min((run["finish"] for run in document["runs"].values()), default=0)
        rows = tx.snapshot.notifications
        row = next((row for row in rows if row.notificationType == _BADGE), None)
        if row is None:
            if not first:
                return
            row = rows.add(notificationType=_BADGE)
        elif (row.valid, row.startTime) == (bool(first), first):
            return
        row.valid, row.startTime = bool(first), first
        tx.touch(row)

    # ---- Jobs and levels --------------------------------------------------------------------------------

    def satisfied(self, condition, snapshot, now) -> bool:
        return self.context.conditions.satisfied(condition, snapshot, now)

    def reached(self, job, snapshot, now) -> int:
        """The highest level that the cleared areas open; at least 1. No level opens before an earlier one."""
        closed = (level.number for level in job.levels[1:] if not self.satisfied(level.unlock, snapshot, now))
        return next(closed, len(job.levels) + 1) - 1

    def job(self, tx, run, identity) -> Job:
        """A job that the account may start now."""
        job = self.jobs[run].get(identity)
        if job is None:
            fail("unknown job", RpcCode.INVALID_ARGUMENT)
        if not self.satisfied(job.unlock, tx.snapshot, tx.now_ms):
            fail("this job is not open yet")
        return job

    def running(self, document, run) -> dict:
        """The run that the request is about. The game goes Home when it has ended meanwhile (0x4771bc4)."""
        found = document["runs"].get(run)
        if found is None:
            raise ClientRefusal(RpcCode.FAILED_PRECONDITION, "Local job: this job does not run",
                                ClientError.CONDITION_INVALID, message=self.context.runtime.text(ENDED))
        return found

    def gain(self, tx, document, job, amount, progress) -> int:
        """Raise the job by ``amount`` EXP, write the ActivityLevelProgress of the reply and return the new level.

        While the next level is closed, the EXP stops at what it needs, as captured.
        """
        level, exp = document["levels"].get(job.id, (1, 0))
        progress.before.level, progress.before.exp = level, exp
        progress.maxActivityLevel = most = self.reached(job, tx.snapshot, tx.now_ms)
        # The game reads one entry for each level from the old one on and fails on a gap (0x4bad3c4).
        needed, exp = job.next_exp(level), exp + amount
        while needed:
            progress.nextLevelRequiredExpMap[level] = needed
            if exp < needed or level >= most:
                break
            level, exp = level + 1, exp - needed
            needed = job.next_exp(level)
        exp = min(exp, needed)
        progress.after.level, progress.after.exp = level, exp
        progress.after.nextLevelLocked = bool(needed) and exp == needed and level >= most
        document["levels"][job.id] = [level, exp]
        return level

    def grow(self, row, amount) -> None:
        """Give an idol job EXP. Her level decides her maximum stamina and what she brings to a fan event."""
        row.activityExp += amount
        row.activityLevel = job_level(self.context.catalog, row.activityExp)["level"]

    def shorten(self, tx, name, kinds) -> tuple[dict, dict]:
        """Bring the end of a job forward with the items of the request. Returns the document and the run.

        No official reply was captured. The screens keep the whole length and take both times from the reply
        (0x50bdb7c, 0x4f86034), so both move back. The end never lies before now.
        """
        request, document = tx.request, self.open(tx)
        run, item = self.running(document, name), self.context.catalog.ids("Item", required=True).get(request.itemId)
        if item is None or item["type"] not in kinds or request.amount < 1:
            fail("this item does not shorten the job", RpcCode.INVALID_ARGUMENT)
        spent, rest = int(item["value"]) * 60_000, max(run["finish"] - tx.now_ms, 0)
        # The sheet offers what is needed when it opens (0x4a893bc). Later fewer can be enough; the others are kept.
        amount = min(request.amount, -(-rest // spent))
        if amount:
            self.context.grants.consume(tx, [Resource(ITEM, request.itemId, amount)])
            saved = min(spent * amount, rest)
            run["start"], run["finish"], run["seen"] = run["start"] - saved, run["finish"] - saved, tx.now_ms
            self.store(tx, document)
        return document, run

    # ---- Idols ------------------------------------------------------------------------------------------

    def stamina(self, row, now) -> Stamina:
        """The stamina of an idol now, as the game shows it (0x47a3494).

        One point comes back in 30 seconds. Only whole points are stored, and the time moves by whole points, so
        that the rest is kept. A busy idol gets nothing back, and neither does one above the maximum.
        """
        most = job_level(self.context.catalog, row.activityExp)["maxStamina"]
        if row.inActivity or row.activityStamina >= most:
            return Stamina(row.activityStamina, row.staminaUpdatedTime, most)
        step = int(self.context.catalog.setting()["characterSecondToRecover"]) * 1000
        gained = max(now - row.staminaUpdatedTime, 0) // step
        if row.activityStamina + gained >= most:
            return Stamina(most, now, most)
        return Stamina(row.activityStamina + gained, row.staminaUpdatedTime + gained * step, most)

    def choose(self, tx, request, level, counts, needed) -> list:
        """The idols of a new job, checked as the selection screens do (0x4ba5df8, 0x4ba9f50). Returns their rows."""
        idols, outfits, hairs = (list(getattr(request, name)) for name in ("characterIds", "costumeIds", "hairIds"))
        if len(idols) not in counts or not len(idols) == len(outfits) == len(hairs) or len(set(idols)) != len(idols):
            fail("this job needs another number of idols", RpcCode.INVALID_ARGUMENT)
        owned = {row.characterId: row for row in ordinary(self.context.catalog, tx.snapshot.characters)}
        rows = []
        for idol, outfit, hair in zip(idols, outfits, hairs):
            row = owned.get(idol)
            if row is None:
                fail("unknown idol", RpcCode.INVALID_ARGUMENT)
            if row.inActivity:
                fail("this idol already has a job")
            if self.stamina(row, tx.now_ms).points < needed:
                fail("this idol is too tired")
            self._dressed(tx.snapshot, self.stage(level), idol, outfit, hair)
            rows.append(row)
        return rows

    def stage(self, level) -> dict:
        """The ActivityPerformance row of a level."""
        found = self.context.catalog.ids("ActivityPerformance", required=True).get(level.stage)
        if found is None:
            fail("the place of this level is missing")
        return found

    def _dressed(self, snapshot, stage, idol, outfit, hair):
        """An owned outfit that fits the place, or the one that the game lends for it with its own hair (0x5041200)."""
        costume = self.context.catalog.ids("Costume", required=True).get(outfit)
        cut = self.context.catalog.ids("Hair", required=True).get(hair)
        if costume is None or cut is None or not idol == costume["characterId"] == cut["characterId"]:
            fail("unknown outfit", RpcCode.INVALID_ARGUMENT)
        lent = costume["costumeTypeId"] == stage["forceCostumeTypeId"]
        if costume["costumeTypeId"] not in stage["costumeTypeIds"] and not lent:
            fail("this outfit does not fit the place", RpcCode.INVALID_ARGUMENT)
        if not lent and all(row.costumeId != outfit for row in snapshot.costumes):
            fail("this outfit is not owned", RpcCode.PERMISSION_DENIED)
        if hair != costume["defaultHairId"] and all(row.hairId != hair for row in snapshot.hairs):
            fail("this hairstyle is not owned", RpcCode.PERMISSION_DENIED)
        if not _wearable(cut, outfit):
            fail("this hairstyle does not fit the outfit", RpcCode.INVALID_ARGUMENT)

    def begin(self, tx, document, name, run) -> None:
        """Save a new run and send its idols to work with the stamina that they have now."""
        for row in self.workers(tx, run):
            stamina = self.stamina(row, tx.now_ms)
            row.activityStamina, row.staminaUpdatedTime, row.inActivity = stamina.points, stamina.updated, True
            tx.touch(row)
        document["runs"][name] = run
        self.store(tx, document)

    @staticmethod
    def workers(tx, run) -> list:
        """The rows of the idols of a run, in its order. Every screen matches them by their place (0x4ba23f0)."""
        rows = {row.characterId: row for row in tx.snapshot.characters}
        missing = [idol for idol, _outfit, _hair in run["idols"] if idol not in rows]
        if missing:
            fail("an idol of this job is gone")
        return [rows[idol] for idol, _outfit, _hair in run["idols"]]

    def yell(self, snapshot, kind) -> int:
        """The sum of one kind of yell over all owned cards, in a thousandth, as the game adds it (0x50ca114).

        The game takes the saved level of the yell, also when an assisted card no longer reaches it (0x479f1bc).
        """
        abilities, total = self.context.catalog.ids("ActivityAbility", required=True), 0
        for card in snapshot.cards:
            for level in abilities[card.activityAbilityId]["levels"] if card.activityAbilityId in abilities else ():
                if level["level"] == card.activityAbilityLevel and level.get("type") == kind:
                    total += int(level["value"])
        return total

    def change_fans(self, row, light=0, middle=0, heavy=0) -> None:
        """Move or add fans. The audience that the idol brings to a live follows from them."""
        row.lightFanAmount, row.middleFanAmount = row.lightFanAmount + light, row.middleFanAmount + middle
        row.heavyFanAmount += heavy
        row.audienceCandidateAmount = audience_candidates(self.context.catalog.setting(), row)

    def text(self, name) -> str:
        """The name of a job or of a level in the language of the game texts; the original one when it is new."""
        text = tables.JOB_NAMES.get(name) or (tables.PLACES[name].name if name in tables.PLACES else None)
        return self.context.runtime.text(text) if text is not None else name

    def pay(self, tx, resources, target) -> None:
        """Grant a reward and list it. A job must always end, so what a full inventory cannot take is lost."""
        resources = [row for row in resources if row.amount]
        for row in self.context.grants.grant(tx, resources, truncate=True) if resources else ():
            if row.amount:
                target.add(resourceType=row.kind, resourceId=row.id, amount=row.amount)

    @staticmethod
    def write_idols(target, run) -> None:
        for idol, outfit, hair in run["idols"]:
            target.add(characterId=idol, costumeId=outfit, hairId=hair)

    def reply(self, path, fill) -> bytes:
        """Answer a request that changes nothing."""
        response = self.context.schema.response_type(path)()
        fill(response)
        response.commonResponse.SetInParent()
        return response.SerializeToString()


class JobFeature(Feature):
    """One kind of job: its requests, its tutorial and its part of Home.Enter."""

    run = ""
    tutorial = 0
    sends: frozenset[str] = frozenset()

    @property
    def shared(self) -> Activities | None:
        """The common part while the original tables are there, else None: then this feature does nothing."""
        shared = self.context.feature(Activities)
        return shared if shared is not None and shared.ready else None

    @property
    def tutorials(self):
        return frozenset((self.tutorial,)) if self.shared is not None else frozenset()

    @property
    def emits(self):
        return self.sends if self.shared is not None else frozenset()

    def handle(self, path, plain, request_id):
        change, answer = self.changes().get(path), self.answers_only().get(path)
        if change is None and answer is None:
            return None
        if self.shared is None:
            fail("the original tables are missing")
        if change is not None:
            return self.context.mutate(path, plain, change, request_id=request_id, receipt=True)
        request = self.context.request(path, plain)
        return self.shared.reply(path, lambda response: answer(request, response))

    def show(self, home, snapshot, document, now) -> None:
        """Fill the list of this job and the running one in a Home.Enter reply."""

    def changes(self) -> dict:
        """The requests that carry an identity and change the account."""
        return {}

    def answers_only(self) -> dict:
        """The requests without an identity. The game repeats them, so they save nothing."""
        return {}


def job_place(context, job_id: str, level: int) -> tuple[str, str] | None:
    """The names of a job and of its place, as a photo of the daily report shows them; None for an unknown one.

    Agreed with photo_report.py, which hears of finished jobs through the event ``job_finish``. The captured
    report names the photo stage of the level, 駅前広場 for チラシ配り. A level without a photo stage keeps its
    own name. Like all names of photos they are the Japanese ones of the masters.
    """
    shared = context.feature(Activities)
    if shared is None or not shared.ready:
        return None
    job = next((jobs[job_id] for jobs in shared.jobs.values() if job_id in jobs), None)
    if job is None or not 1 <= level <= len(job.levels):
        return None
    name = job.levels[level - 1].name
    catalog = context.catalog
    if catalog.available("PhotoActivity", "Stage"):
        scenes = [row for row in catalog.rows("PhotoActivity") if row["name"] == name]
        stage = catalog.ids("Stage").get(scenes[0]["stageId"]) if scenes else None
        if stage is not None and stage.get("name"):
            return job.name, stage["name"]
    return job.name, name
