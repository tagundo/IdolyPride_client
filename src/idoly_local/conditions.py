"""Evaluate original Condition rows on one snapshot, and the JST calendar.

A Condition holds alternative settings; every entry inside one setting must
hold. A kind that is not implemented here, an empty setting and an unknown
identity have no known answer. They never satisfy a condition, not even when a
row negates them, and ``unsupported`` reports them.
"""
from __future__ import annotations

from .rpc import RpcCode, RpcFailure

HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
JST_MS = 9 * HOUR_MS
_READ, _FINISHED = 2, 4
_CLEARED = (2, 3, 4)


def jst_day(now_ms: int) -> int:
    """Number of the JST calendar day; it changes at 00:00 JST."""
    return (now_ms + JST_MS) // DAY_MS


def jst_week(now_ms: int) -> int:
    """Number of the JST week; it changes on Monday at 00:00 JST."""
    return (jst_day(now_ms) + 3) // 7


def jst_day_end(now_ms: int, days: int = 0) -> int:
    """23:59:59.999 JST of the day that is ``days`` after today."""
    return (jst_day(now_ms) + days + 1) * DAY_MS - JST_MS - 1


def _fail(reason):
    raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local condition: " + reason)


def _integer(value, *, signed=False):
    if type(value) not in (int, str):
        _fail("a master value is not an integer")
    try:
        result = int(value)
    except ValueError:
        _fail("a master value is not an integer")
    if result < 0 and not signed or isinstance(value, str) and str(result) != value:
        _fail("a master value is not an integer")
    return result


def _find(rows, field, identity):
    return next((row for row in rows if getattr(row, field) == identity), None)


def _between(value, low, high):
    """Original bounds are inclusive and zero means unbounded."""
    return value >= low and (not high or value <= high)


class Conditions:
    """Answers are exact for the kinds listed in ``KINDS`` and unknown otherwise."""

    def __init__(self, catalog):
        self.catalog = catalog

    def satisfied(self, condition_id: str, snapshot, now_ms: int, *, manager_level: int | None = None) -> bool:
        """True when the condition is known to hold. An empty identity always holds.

        ``manager_level`` replaces the saved level, for mission bands that keep
        the level of the day's or week's first login.
        """
        level = snapshot.user.managerLevel if manager_level is None else manager_level
        return self._condition(condition_id, snapshot, now_ms, level, ()) is True

    def unsupported(self, condition_id: str) -> tuple[str, ...]:
        """Sorted reasons why some part of a condition can never be satisfied."""
        found, seen, pending = set(), set(), [condition_id]
        while pending:
            identity = pending.pop()
            if not identity or identity in seen:
                continue
            seen.add(identity)
            settings = self._settings(identity)
            if settings is None:
                found.add("missing:" + identity)
                continue
            for setting in settings:
                if not setting:
                    found.add("empty")
                for kind, value in setting.items():
                    if kind not in self.KINDS:
                        found.add(kind)
                    elif kind in ("satisfyCondition", "notSatisfyCondition"):
                        pending.append(value["conditionId"])
                    elif kind in ("satisfyConditions", "notSatisfyConditions"):
                        pending.extend(row["conditionId"] for row in value["conditions"])
        return tuple(sorted(found))

    def _settings(self, identity):
        row = self.catalog.ids("Condition", required=True).get(identity)
        if row is None:
            return None
        settings = row.get("settings")
        if type(settings) is not list or any(type(setting) is not dict for setting in settings):
            _fail("malformed master row")
        return settings

    def _condition(self, identity, snapshot, now_ms, level, parents):
        if not identity:
            return True
        settings = self._settings(identity)
        if settings is None:
            return None
        if identity in parents:
            _fail("a condition refers to itself")
        return _any([self._setting(setting, snapshot, now_ms, level, (*parents, identity)) for setting in settings])

    def _setting(self, setting, snapshot, now_ms, level, parents):
        if not setting:
            return None
        answers = []
        for kind, value in setting.items():
            check = self.KINDS.get(kind)
            if check is None:
                answers.append(None)
                continue
            try:
                answers.append(check(self, value, snapshot, now_ms, level, parents))
            except (KeyError, TypeError, AttributeError):
                _fail("malformed master setting: " + kind)
        return _all(answers)

    def _term(self, value, snapshot, now_ms, level, parents):
        """Four original rows end before 1970. Term.ContainsNow (0x50315d4) compares
        signed times and takes only zero as unbounded, so such a term is simply over.
        """
        return _between(now_ms, _integer(value["nowAfter"], signed=True), _integer(value["nowBefore"], signed=True))

    def _manager_level(self, value, snapshot, now_ms, level, parents):
        return _between(level, _integer(value["levelGte"]), _integer(value["levelLte"]))

    def _game_start(self, value, snapshot, now_ms, level, parents):
        started = snapshot.user.gameStartTime
        return started > 0 and _between(started, _integer(value["gameStartDatetimeAfter"]),
                                        _integer(value["gameStartDatetimeBefore"]))

    def _login_days(self, value, snapshot, now_ms, level, parents):
        return snapshot.totalCount.loginCount >= _integer(value["daysGte"])

    def _clear_area(self, value, snapshot, now_ms, level, parents):
        area = self.catalog.ids("Area", required=True).get(value["areaId"])
        if area is None:
            return None
        saved = _find(snapshot.areas, "areaId", value["areaId"])
        return bool(area["questIds"]) and saved is not None and saved.clearQuestCount >= len(area["questIds"])

    def _clear_quest(self, value, snapshot, now_ms, level, parents):
        saved = _find(snapshot.quests, "questId", value["questId"])
        return saved is not None and saved.lastClearedTime > 0

    def _clear_mission(self, value, snapshot, now_ms, level, parents):
        saved = _find(snapshot.missions, "missionId", value["missionId"])
        threshold = _integer(value["threshold"])
        if saved is None:
            return False
        # A later tier may already be in progress, so a stated tier is judged by
        # progress. Without one, the tier now shown must be cleared.
        return saved.progress >= threshold if threshold else saved.statusType in _CLEARED

    def _item_amount(self, value, snapshot, now_ms, level, parents):
        owned = sum(row.amount for row in snapshot.items if row.itemId == value["itemId"]
                    and (row.expiredTime == 0 or row.expiredTime > now_ms))
        return owned >= _integer(value["amountGte"])

    def _obtain_character(self, value, snapshot, now_ms, level, parents):
        return _find(snapshot.characters, "characterId", value["characterId"]) is not None

    def _obtain_card(self, value, snapshot, now_ms, level, parents):
        return _find(snapshot.cards, "cardId", value["cardId"]) is not None

    def _read_story(self, value, snapshot, now_ms, level, parents):
        saved = _find(snapshot.stories, "storyId", value["storyId"])
        return saved is not None and saved.statusType == _READ

    def _finished_message(self, value, snapshot, now_ms, level, parents):
        saved = _find(snapshot.messages, "messageId", value["messageId"])
        return saved is not None and saved.messageStatusType == _FINISHED

    def _fans(self, value, snapshot, now_ms, level, parents):
        saved = _find(snapshot.characters, "characterId", value["characterId"])
        return saved is not None and (saved.lightFanAmount + saved.middleFanAmount
                                      + saved.heavyFanAmount) >= _integer(value["amountGte"])

    def _reliability(self, value, snapshot, now_ms, level, parents):
        saved = _find(snapshot.characters, "characterId", value["characterId"])
        return saved is not None and saved.reliability >= _integer(value["reliabilityGte"])

    def _activity_level(self, value, snapshot, now_ms, level, parents):
        saved = _find(snapshot.characters, "characterId", value["characterId"])
        return saved is not None and _between(saved.activityLevel, _integer(value["levelGte"]),
                                              _integer(value["levelLte"]))

    def _start_hours(self, value, snapshot, now_ms, level, parents):
        """Hours since the opening tutorial ended (0x503149c); never before that."""
        started = snapshot.user.tutorialClearedTime
        return started > 0 and started <= now_ms <= started + _integer(value["hoursLte"]) * HOUR_MS

    def _tutorial_step(self, value, snapshot, now_ms, level, parents):
        saved = _find(snapshot.tutorials, "tutorialType", value["tutorialType"])
        return saved is not None and _between(saved.step, _integer(value["stepGte"]), _integer(value["stepLte"]))

    def _obtain_costume(self, value, snapshot, now_ms, level, parents):
        return _find(snapshot.costumes, "costumeId", value["costumeId"]) is not None

    def _obtain_emblem(self, value, snapshot, now_ms, level, parents):
        return _find(snapshot.emblems, "emblemId", value["emblemId"]) is not None

    def _card_rarity(self, value, snapshot, now_ms, level, parents):
        saved = _find(snapshot.cards, "cardId", value["cardId"])
        return saved is not None and _between(saved.rarity, _integer(value["rarityGte"]), _integer(value["rarityLte"]))

    def _hierarchy_grade(self, value, snapshot, now_ms, level, parents):
        """The best VENUS grade so far is this one or a higher one (0x502edf4)."""
        grades = self.catalog.ids("HierarchyDetailGrade", required=True)
        best, wanted = (grades.get(identity) for identity in (
            snapshot.hierarchy.bestDetailGradeId, value["hierarchyDetailGradeId"]))
        if best is None or wanted is None:
            return None
        return _integer(best["requiredHierarchyPoint"]) >= _integer(wanted["requiredHierarchyPoint"])

    def _highest_salary(self, value, snapshot, now_ms, level, parents):
        return snapshot.user.highestSalary >= _integer(value["highestSalaryGte"])

    def _photo_count(self, value, snapshot, now_ms, level, parents):
        return snapshot.totalCount.photoShootCount >= _integer(value["countGte"])

    def _satisfy(self, value, snapshot, now_ms, level, parents):
        return self._condition(value["conditionId"], snapshot, now_ms, level, parents)

    def _not_satisfy(self, value, snapshot, now_ms, level, parents):
        return _not(self._satisfy(value, snapshot, now_ms, level, parents))

    def _satisfy_all(self, value, snapshot, now_ms, level, parents):
        return _all([self._satisfy(row, snapshot, now_ms, level, parents) for row in value["conditions"]])

    def _satisfy_none(self, value, snapshot, now_ms, level, parents):
        return _all([self._not_satisfy(row, snapshot, now_ms, level, parents) for row in value["conditions"]])

    KINDS = {
        "term": _term, "managerLevel": _manager_level, "gameStartTerm": _game_start,
        "accumulationLoginDays": _login_days, "clearArea": _clear_area, "clearQuest": _clear_quest,
        "clearMission": _clear_mission, "itemAmount": _item_amount, "obtainCharacter": _obtain_character,
        "obtainCard": _obtain_card, "readStory": _read_story, "finishedMessage": _finished_message,
        "fanAmount": _fans, "reliability": _reliability, "activityLevel": _activity_level,
        "startHours": _start_hours, "tutorialStep": _tutorial_step, "obtainCostume": _obtain_costume,
        "obtainEmblem": _obtain_emblem, "cardRarity": _card_rarity, "hierarchyDetailGradeId": _hierarchy_grade,
        "highestSalary": _highest_salary, "photoShootTotalCount": _photo_count,
        "satisfyCondition": _satisfy, "notSatisfyCondition": _not_satisfy,
        "satisfyConditions": _satisfy_all, "notSatisfyConditions": _satisfy_none,
    }


def _all(answers):
    return False if False in answers else None if None in answers else True


def _any(answers):
    return True if True in answers else None if None in answers else False


def _not(answer):
    return None if answer is None else not answer
