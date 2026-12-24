"""Fan events: three idols meet one fan after another until their stamina is used up.

While the screen is open the game plays every fan by itself, in five seconds, and
reports the finished ones with their satisfaction. While it is closed a fan takes
25 seconds and this server counts them. The formula of the client (0x4dd3548,
0x4e9ad28) gives both captured results to the point. The server also decides
which fan brings a letter, whom a cheer reaches, and what the result pays.

A run keeps a seed, the saved fans of each idol, the cheers and one FEVER. What a
fan brings follows from them, so that the screen, a restart and a repeated
request always agree. See docs/jobs.md.
"""
from __future__ import annotations

from functools import cached_property
import hashlib
import secrets
from struct import unpack
from typing import NamedTuple

from . import activity_tables as tables
from .activity_common import CLOCK_TOLERANCE_MS, FAN_EVENT, JobFeature, fail
from .character_projection import ordinary
from .client_errors import ClientError, ClientRefusal
from .grants import ITEM, MANAGER_EXP, PHOTO_RECIPE, Resource
from .rpc import RpcCode
from .runtime_facts import Text

# ---- Local rules: no source has them. Change them here, and in docs/jobs.md. ----
# So many of a thousand fans bring a letter. The captures have 26 among 300 and 47 among 498.
LETTER_PERMIL = 90
# A cheer lasts so many fans of one idol, a FEVER so many of all three. Both numbers come from the project named in
# NOTICE; it calls the first one official and gives no source for the second.
CHEER_FANS, FEVER_FANS = 20, 25
# Ranks from the lowest up: (rank, plus), satisfaction in a thousandth of what rank A needs, bonus of both kinds of EXP
# and factor of the items in a thousandth. Every threshold is captured. The EXP bonus is captured for C and B and
# reported for A and S+1, the items for C, B, A and S+1. The masters have one kind of item rows for all S+ ranks.
RANKS = [((1, 0), 0, 1_000, 1_000), ((2, 0), 300, 1_050, 1_000), ((3, 0), 600, 1_100, 1_200),
         ((4, 0), 1_000, 1_150, 1_440), ((5, 0), 1_400, 1_200, 1_650), ((6, 1), 1_800, 1_210, 1_890)] + [
             ((6, plus), 1_800 + 100 * plus, 1_200 + 10 * plus, 1_890) for plus in range(2, 21)]
# Lesson pieces grow slower with the rank than the other items: of the captured 15,291 the first part does not grow and
# the second one does. This fits both captured amounts exactly and the two reported ones.
PIECES_PARTS = 2_691, 12_600
# Light fans who become middle ones, for the satisfaction that rank A needs, and the share of them who follow from the
# middle to the heavy ones, in a thousandth. The captured event without a bonus moved 135 and 51 fans of each idol.
CORE_FANS, CORE_FANS_ON = 181, 380
# One photo recipe in so many of a thousand events, once the help says that they appear, and how often which kind.
RECIPE_PERMIL = 500
RECIPE_KINDS = (("3", 600), ("4", 300), ("5", 90), ("5-rare", 10))
# Fans may be this much faster than the clock of the server allows. The game counts the first ones a little earlier.
HURRY_MS = 30_000
OUT_OF_STEP = Text("ファンイベントの状況が変わりました。ホームに戻ります。", "팬 이벤트의 진행 상황이 달라졌습니다. 홈으로 돌아갑니다.",
                   "The fan event has moved on. Returning to Home.")
# ----------------------------------------------------------------------------------

_START, _LOAD, _FETCH, _SAVE, _FINISH, _RANKING = ("/api.Activity/" + name for name in (
    "StartFanEvent", "LoadFanEvent", "FetchFanEventSteps", "SaveFanEvent", "FinishFanEvent", "GetFanEventRanking"))
_TUTORIAL = "/api.Tutorial/StartFanEvent"
_FEVER_ITEM, _JELLY, _CANDY, _SWEETS = 1003, 1004, 1005, 1006  # ItemType
_CHEER, _LETTER = 1, 2  # ActivityFanEventHappeningType
_EXP_UP = 1002  # ActivityAbilityType_FanEventManagerExpUp
_LETTER_POINTS = 4  # Of the cheer gauge, as captured.
# As captured, and the only two that exist: the field for the male assistant holds the female one and the reverse.
_ASSISTANTS = {"maleNpcSpineId": "female-00", "femaleNpcSpineId": "male-00"}
_PIECES, _POWDER = "item-card_enhance", "item-card_skill"
_RANKED = 3  # The masters have rank rows for the first three entries of a reward: pieces, powder and ticket pieces.
_RECIPES = {"3": 308, "4": 484, "5": 1_208, "5-rare-2": 33, "5-rare-3": 36, "5-rare-4": 33, "5-rare-5": 33}


class Line(NamedTuple):
    """One idol of a run; the names of the list in the document."""

    stamina: int
    fans: int
    saved: int
    points: int
    seen: int
    base: int


class Now(NamedTuple):
    """Where an idol stands, with the fans that came while the screen was closed."""

    fan: int
    points: int


class FanEvents(JobFeature):
    """For the six fan event requests of /api.Activity and /api.Tutorial/StartFanEvent. Names tutorial 3."""

    run, tutorial = FAN_EVENT, 3
    sends = frozenset(("fan_event_start", "job_finish"))

    def changes(self):
        return {_START: self._start, _SAVE: self._save, _FINISH: self._finish}

    def answers_only(self):
        return {_LOAD: self._load, _FETCH: self._fetch, _RANKING: self._ranking, _TUTORIAL: self._tutorial}

    # ---- Home -------------------------------------------------------------------------------------------

    def show(self, home, snapshot, document, now):
        shared, info = self.shared, home.fanEventInfo
        for job in shared.jobs[FAN_EVENT].values():
            level, exp = document["levels"].get(job.id, (1, 0))
            entry, facts = job.levels[level - 1], self._facts(job, level)
            following = job.levels[level].unlock if level < len(job.levels) else ""
            info.fanEvents.add(
                id=job.id, name=shared.text(job.name), subName=shared.text(entry.name), type=job.kind,
                unlockConditionId=job.unlock, isUnlocked=shared.satisfied(job.unlock, snapshot, now),
                activityPerformanceId=entry.stage, level=level, exp=exp, nextLevelRequiredExp=facts.next_exp,
                requiredStamina=facts.stamina, nextLevelUnlockConditionId=following,
                isNextLevelUnlocked=bool(following) and shared.satisfied(following, snapshot, now),
                stepConsumptionStamina=facts.step, fixedRewardId=self._shown_reward(job, level))
        run = document["runs"].get(FAN_EVENT)
        if run is not None:
            job, active = shared.jobs[FAN_EVENT][run["id"]], info.activeFanEvent
            active.characterIds.extend(row[0] for row in run["idols"])
            active.name = shared.text(job.name)
            active.subName = shared.text(job.levels[run["level"] - 1].name)
            active.level, active.finishTime = run["level"], run["finish"]
            active.currentCheerPoint = self._gauge(run, [self._fan(run, number, now) for number in range(3)])

    @staticmethod
    def _facts(job, level) -> tables.FanEvent:
        return tables.fan_event(job.id, level, job.levels[level - 1].area, len(job.levels))

    def _shown_reward(self, job, level) -> str:
        """The reward with example recipes from the level on that has them, as the official server sends it."""
        recipes = level >= tables.FAN_RECIPES_FROM[job.id] and self.context.catalog.available("PhotoRecipe")
        return f"rd-{job.id}-lv{level}" + ("-view" if recipes else "")

    # ---- The state of a run -----------------------------------------------------------------------------

    def _fan_ms(self, run) -> int:
        """How long one fan takes while the screen is closed."""
        seconds = int(self.context.catalog.setting()["secondsPerActivityFanEventBackgroundStep"])
        return seconds * 1_000_000 // run["speed"]

    def _fan(self, run, number, now) -> int:
        """How many fans an idol has met by now."""
        line = Line(*run["lines"][number])
        return min(line.fans, line.saved + max(now - line.seen, 0) // self._fan_ms(run))

    def _now(self, run, number, now) -> Now:
        line, fan = Line(*run["lines"][number]), self._fan(run, number, now)
        return Now(fan, line.points + self._alone(run, number, line.saved + 1, fan))

    def _alone(self, run, number, first, last) -> int:
        """The satisfaction of fans who came while the screen was closed: 85 percent each, as in both captures."""
        usual = run["lines"][number][5] * int(
            self.context.catalog.setting()["activityFanEventIntermediatePointCoefficientPermil"])
        begins = [(begin, CHEER_FANS) for line, begin, _idol in run["cheers"] if line == number]
        begins += [(run["fever"][number], FEVER_FANS)] if run["fever"] else []
        special = {fan for begin, count in begins for fan in range(max(begin, first), min(begin + count, last + 1))}
        return (usual // 1000 * (last - first + 1 - len(special))
                + sum(usual * self._times(run, number, fan) // 1000 for fan in special))

    def _times(self, run, number, fan) -> int:
        """FEVER and a cheer each make one fan worth five; both together 25."""
        setting, times = self.context.catalog.setting(), 1
        if self._fever(run, number, fan):
            times *= 1 + self._fever_value // 1000
        if self._cheerer(run, number, fan):
            times *= 1 + int(setting["activityFanEventCheerEffectValuePermil"]) // 1000
        return times

    @cached_property
    def _fever_value(self) -> int:
        return next((int(row["value"]) for row in self.context.catalog.rows("Item") if row["type"] == _FEVER_ITEM), 0)

    @staticmethod
    def _fever(run, number, fan) -> bool:
        return bool(run["fever"]) and 0 <= fan - run["fever"][number] < FEVER_FANS

    @staticmethod
    def _cheerer(run, number, fan) -> str:
        return next((idol for line, first, idol in run["cheers"]
                     if line == number and 0 <= fan - first < CHEER_FANS), "")

    @staticmethod
    def _letters(run, number, first, last) -> list[int]:
        """The fans from ``first`` to ``last`` who bring a letter. They follow from the seed, on every device."""
        found = []
        for block in range(first // 16, last // 16 + 1):
            raw = hashlib.sha256(f"{run['seed']}:{number}:{block}".encode()).digest()
            for place, value in enumerate(unpack(">16H", raw)):
                if value * 1000 >> 16 < LETTER_PERMIL and first <= block * 16 + place <= last:
                    found.append(block * 16 + place)
        return found

    def _gauge(self, run, fans) -> int:
        """The cheer gauge: letters and one whole gauge from the FEVER, less what the cheers cost."""
        full = int(self.context.catalog.setting()["activityFanEventRequiredCheerPoint"])
        letters = sum(len(self._letters(run, number, 1, fan)) for number, fan in enumerate(fans) if fan)
        return letters * run["letter"] + full * (bool(run["fever"]) - len(run["cheers"]))

    def _time_left(self, run) -> int:
        """When the last fan has gone, if the screen stays closed."""
        return max(line[4] + (line[1] - line[2]) * self._fan_ms(run) for line in run["lines"])

    # ---- Start and screen -------------------------------------------------------------------------------

    def _start(self, tx):
        shared, request, catalog = self.shared, tx.request, self.context.catalog
        document = shared.open(tx)
        job = shared.job(tx, FAN_EVENT, request.activityFanEventId)
        if FAN_EVENT in document["runs"]:
            fail("a fan event runs already")
        level = document["levels"][job.id][0]
        facts = self._facts(job, level)
        idols = shared.choose(tx, request, job.levels[level - 1], (3,), facts.stamina)
        items = self._items(request.itemIds)
        if items:
            self.context.grants.consume(tx, [Resource(ITEM, row["id"], 1) for row in items.values()])
        value = {kind: int(row["value"]) for kind, row in items.items()}
        points = {row["level"]: row["baseActivityPoint"]
                  for row in catalog.rows("CharacterActivityLevel", required=True)}
        run = {"id": job.id, "level": level, "start": tx.now_ms, "seen": tx.now_ms, "seed": secrets.randbits(48),
               "idols": [list(row) for row in zip(request.characterIds, request.costumeIds, request.hairIds)],
               "speed": 1000 + value.get(_JELLY, 0), "letter": _LETTER_POINTS * (1000 + value.get(_CANDY, 0)) // 1000,
               "sweets": 1000 + value.get(_SWEETS, 0) // 10, "yell": shared.yell(tx.snapshot, _EXP_UP),
               "lines": [], "cheers": [], "fever": []}
        for row in idols:
            stamina = shared.stamina(row, tx.now_ms).points
            run["lines"].append([stamina, stamina // facts.step, 0, 0, tx.now_ms,
                                 points[row.activityLevel] * facts.coefficient // 1000])
        run["finish"] = self._time_left(run)
        shared.begin(tx, document, FAN_EVENT, run)
        tx.emit("fan_event_start", character_ids=tuple(request.characterIds))
        self._progress(tx.response.progress, run, tx.now_ms)

    def _items(self, identities) -> dict[int, dict]:
        """One item of each of the three kinds, as the item sheet offers them."""
        masters, found = self.context.catalog.ids("Item", required=True), {}
        for identity in identities:
            row = masters.get(identity)
            if row is None or row["type"] not in (_JELLY, _CANDY, _SWEETS) or row["type"] in found:
                fail("these items cannot be used together", RpcCode.INVALID_ARGUMENT)
            found[row["type"]] = row
        return found

    def _load(self, request, response):
        shared = self.shared
        run = shared.running(shared.read(self.context.read()), FAN_EVENT)
        self._progress(response.progress, run, self.context.now_ms())

    def _progress(self, progress, run, now):
        shared = self.shared
        job = shared.jobs[FAN_EVENT][run["id"]]
        level, facts = job.levels[run["level"] - 1], self._facts(job, run["level"])
        self._header(progress, job, level, facts)
        places = [self._now(run, number, now) for number in range(3)]
        for (idol, outfit, hair), row, place in zip(run["idols"], run["lines"], places):
            line = Line(*row)
            progress.characters.add(
                characterId=idol, costumeId=outfit, hairId=hair, activityStamina=line.stamina, maxStep=line.fans,
                completedStep=place.fan, activityPoint=place.points, lastSavedActivityPoint=line.points,
                finishTime=line.seen + (line.fans - line.saved) * self._fan_ms(run))
        progress.startTime, progress.speedRate = run["start"], run["speed"] / 1000
        progress.usedSuperModeItem, progress.specialFanCheerPoint = bool(run["fever"]), run["letter"]
        progress.currentCheerPoint = self._gauge(run, [place.fan for place in places])
        # The screen plays what happened while it was closed as a log, from the saved satisfaction on. It takes these
        # letters off the gauge first (0x4cc0a60), and a cheer may have used some of them already.
        letters = sum(len(self._letters(run, number, run["lines"][number][2] + 1, place.fan))
                      for number, place in enumerate(places) if place.fan > run["lines"][number][2])
        progress.newSpecialFansCount = min(letters, progress.currentCheerPoint // run["letter"])

    def _header(self, progress, job, level, facts):
        shared = self.shared
        progress.activityFanEventId, progress.activityFanEventType = job.id, job.kind
        progress.activityFanEventName, progress.activityFanEventSubName = shared.text(job.name), shared.text(level.name)
        progress.activityFanEventLevel, progress.activityPerformanceId = level.number, level.stage
        progress.stepConsumptionStamina, progress.stepActivityPointCoefficientPermil = facts.step, facts.coefficient
        for name, value in _ASSISTANTS.items():
            setattr(progress, name, value)
        _write_ranks(facts, progress.rankPatterns)

    def _fetch(self, request, response):
        """What the next fans of each idol bring. The request names only a number for each line, in the saved order."""
        run = self.shared.running(self.shared.read(self.context.read()), FAN_EVENT)
        if len(request.steps) != 3 or min(request.steps) < 0:
            fail("one number for each idol is needed", RpcCode.INVALID_ARGUMENT)
        size = int(self.context.catalog.setting()["activityFanEventFetchStepsSize"])
        # One more than the window of the screen, whose two callers begin it at different numbers.
        self._steps(response.characterSteps, run, [(first, first + size) for first in request.steps])

    def _steps(self, target, run, windows):
        for number, (first, last) in enumerate(windows):
            row = target.add(characterId=run["idols"][number][0])
            first, last = max(first, 1), min(last, run["lines"][number][1])
            letters = set(self._letters(run, number, first, last)) if first <= last else ()
            for fan in range(first, last + 1):
                cheerer, fever = self._cheerer(run, number, fan), self._fever(run, number, fan)
                if cheerer or fever or fan in letters:  # A fan without anything is not listed, as captured.
                    step = row.steps.add(step=fan)
                    if cheerer:
                        step.happenings.add(type=_CHEER, characterId=cheerer)
                    if fan in letters:
                        step.happenings.add(type=_LETTER)
                    if fever:
                        step.itemEffects.add(type=_FEVER_ITEM, value=self._fever_value)

    # ---- Results of the open screen ---------------------------------------------------------------------

    def _save(self, tx):
        shared, request = self.shared, tx.request
        document = shared.open(tx)
        run = shared.running(document, FAN_EVENT)
        numbers = {row[0]: number for number, row in enumerate(run["idols"])}
        results = {numbers.get(row.characterId): row.stepResults for row in request.characterResults}
        if None in results or len(results) != len(request.characterResults):
            fail("unknown idol in the results", RpcCode.INVALID_ARGUMENT)
        for number, steps in results.items():
            if steps:
                self._save_line(run, number, steps, tx.now_ms)
        if request.execCheer or request.useItemId:
            fans = [run["lines"][number][2] if results.get(number) else self._fan(run, number, tx.now_ms)
                    for number in range(3)]
            if request.execCheer:
                self._cheer(tx, run, fans)
            if request.useItemId:
                self._start_fever(tx, run, fans)
            size = int(self.context.catalog.setting()["activityFanEventFetchStepsSize"])
            self._steps(tx.response.characterSteps, run, [(fan, fan + size + 1) for fan in fans])
        run["finish"], run["seen"] = max(self._time_left(run), run["start"]), tx.now_ms
        shared.store(tx, document)

    def _save_line(self, run, number, steps, now):
        """Add the fans that the open screen has played, after those who came while it was closed."""
        line = Line(*run["lines"][number])
        first, last = steps[0].step, steps[-1].step
        if any(row.step != first + place or row.activityPoint < 0 or row.reductionMilliSeconds < 0
               for place, row in enumerate(steps)):
            fail("malformed results", RpcCode.INVALID_ARGUMENT)
        fan_ms = int(self.context.catalog.setting()["secondsPerActivityFanEventStep"]) * 1_000_000 // run["speed"]
        needed = (first - 1 - line.saved) * self._fan_ms(run)
        needed += sum(max(fan_ms - row.reductionMilliSeconds, 0) for row in steps)
        if first <= line.saved or last > line.fans or needed > now - line.seen + HURRY_MS:
            self._out_of_step()
        points = line.points + self._alone(run, number, line.saved + 1, first - 1)
        points += sum(min(row.activityPoint, line.base * self._times(run, number, row.step)) for row in steps)
        run["lines"][number] = list(line._replace(saved=last, points=points, seen=now))

    def _cheer(self, tx, run, fans):
        """Another idol comes to the line with the most fans left that has no cheer yet, for one whole gauge."""
        full = int(self.context.catalog.setting()["activityFanEventRequiredCheerPoint"])
        free = [number for number in range(3) if fans[number] < run["lines"][number][1]
                and not self._cheerer(run, number, fans[number] + 1)]
        if self._gauge(run, fans) < full or not free:
            self._out_of_step()
        chosen = max(free, key=lambda number: (run["lines"][number][1] - fans[number], -number))
        working = {row[0] for row in run["idols"]}
        others = sorted(row.characterId for row in ordinary(self.context.catalog, tx.snapshot.characters)
                        if row.characterId not in working)
        if not others:
            fail("nobody can come to cheer")
        run["cheers"].append([chosen, fans[chosen] + 1, others[(run["seed"] + len(run["cheers"])) % len(others)]])

    def _start_fever(self, tx, run, fans):
        item = self.context.catalog.ids("Item", required=True).get(tx.request.useItemId)
        if item is None or item["type"] != _FEVER_ITEM:
            fail("this item starts no FEVER", RpcCode.INVALID_ARGUMENT)
        if run["fever"]:
            self._out_of_step()  # Once for each event: the screen hides the button afterwards (0x4dd9f20).
        self.context.grants.consume(tx, [Resource(ITEM, item["id"], 1)])
        run["fever"] = [fan + 1 for fan in fans]

    def _out_of_step(self):
        """The screen forgets its results with the request. Only loading the event again brings both together."""
        raise ClientRefusal(RpcCode.FAILED_PRECONDITION, "Local job: the results do not follow the saved ones",
                            ClientError.CONDITION_INVALID, message=self.context.runtime.text(OUT_OF_STEP))

    # ---- The end ----------------------------------------------------------------------------------------

    def _finish(self, tx):
        shared = self.shared
        document = shared.open(tx)
        run = shared.running(document, FAN_EVENT)
        later = tx.now_ms + CLOCK_TOLERANCE_MS
        places = [self._now(run, number, later) for number in range(3)]
        if any(place.fan < line[1] for place, line in zip(places, run["lines"])):
            fail("a fan event cannot end early")
        job = shared.jobs[FAN_EVENT][run["id"]]
        facts, points = self._facts(job, run["level"]), sum(place.points for place in places)
        (rank, plus), _least, exp_bonus, item_bonus = max(row for row in RANKS if points >= facts.rank_a * row[1] // 1000)
        response, snapshot = tx.response, tx.snapshot
        response.activityPoint, response.rankType, response.plus = points, rank, plus
        _write_ranks(facts, response.rankPatterns)
        rewards = [Resource(MANAGER_EXP, "", facts.manager_exp * exp_bonus * (1000 + run["yell"]) // 1_000_000)]
        rewards += self._rewards(run, facts, item_bonus)
        shared.pay(tx, rewards, response.rewards)
        for row, line in zip(shared.workers(tx, run), run["lines"]):
            row.activityStamina, row.staminaUpdatedTime = max(line[0] - line[1] * facts.step, 0), tx.now_ms
            row.inActivity = False
            shared.grow(row, facts.idol_exp * exp_bonus // 1000)
            middle, heavy = _core_fans(row, points, facts)
            shared.change_fans(row, light=-middle, middle=middle - heavy, heavy=heavy)
            tx.touch(row)
        shared.gain(tx, document, job, facts.exp * sum(line[1] for line in run["lines"]), response.activityLevelProgress)
        shared.write_idols(response.characters, run)
        best = document.setdefault("best", {})
        if points > best.get(job.id, [0])[0]:
            best[job.id] = [points, [row[0] for row in run["idols"]]]
        record = snapshot.activityFanEventProgress
        if (rank, plus) > (record.bestScoreRankType, record.bestScoreRankPlus):
            record.bestScoreRankType, record.bestScoreRankPlus = rank, plus
            tx.touch(record)
        snapshot.totalCount.activityFanEventCount += 1
        tx.touch(snapshot.totalCount)
        del document["runs"][FAN_EVENT]
        shared.store(tx, document)
        tx.emit("job_finish", job_id=job.id, level=run["level"], character_ids=tuple(row[0] for row in run["idols"]))

    def _rewards(self, run, facts, bonus) -> list[Resource]:
        """The original reward of the level. Amounts of zero stand for pieces and powder, as captured."""
        reward, sweets, result = f"rd-{run['id']}-lv{run['level']}", run["sweets"], []
        for place, (kind, identity, amount) in enumerate(self.context.catalog.rewards().get(reward, ())):
            scaled = int(amount or 0)
            if identity == _PIECES:
                fixed, growing = PIECES_PARTS
                scaled = facts.pieces * (fixed * 1000 + growing * bonus) // ((fixed + growing) * 1000)
            elif identity == _POWDER:
                scaled = facts.powder * bonus // 1000
            elif place < _RANKED:
                scaled = scaled * bonus // 1000
            result.append(Resource(kind, identity, scaled * sweets // 1000))
        for time in range(sweets // 1000):
            result += self._recipe(run, reward + "-view", time)
        return result

    def _recipe(self, run, reward, time) -> list[Resource]:
        """Sometimes one photo recipe of the kinds that the masters show for this level."""
        shown = {}
        for kind, identity, _amount in self.context.catalog.rewards().get(reward, ()):
            if kind == PHOTO_RECIPE:
                group = identity.removeprefix("photo-recipe-").rpartition("-")[0]  # 3-1, or 5-rare-2
                shown["5-rare" if "rare" in group else group[0]] = group
        raw = hashlib.sha256(f"{run['seed']}:recipe:{time}".encode()).digest()
        chance, kind, number = (int.from_bytes(raw[place:place + 8], "big") for place in (0, 8, 16))
        kinds = [(shown[name], weight) for name, weight in RECIPE_KINDS if name in shown]
        if not kinds or chance % 1000 >= RECIPE_PERMIL:
            return []
        kind %= sum(weight for _group, weight in kinds)
        for group, weight in kinds:
            kind -= weight
            if kind < 0:
                break
        count = _RECIPES[group] if "rare" in group else _RECIPES[group[0]]
        identity = f"photo-recipe-{group}-{number % count + 1:0{3 if 'rare' in group else 4}}"
        return [Resource(PHOTO_RECIPE, identity, 1)] if self.context.catalog.photo_recipe(identity) is not None else []

    # ---- Ranking and tutorial ---------------------------------------------------------------------------

    def _ranking(self, request, response):
        """The player alone, after the first result. The game asks only with a manager rank division (0x4eacf28)."""
        snapshot, shared = self.context.read(), self.shared
        if request.activityFanEventId not in shared.jobs[FAN_EVENT]:
            fail("unknown fan event", RpcCode.INVALID_ARGUMENT)
        points, idols = shared.read(snapshot).get("best", {}).get(request.activityFanEventId, (0, ()))
        if points:
            response.selfRank, response.selfScore = 1, points
            user = snapshot.user
            response.rankInfos.add(rank=1, score=points, userId=snapshot.userPublic.publicUserId, name=user.name,
                                   managerLevel=user.managerLevel, characterIds=idols, emblemId=user.emblemId)

    def _tutorial(self, request, response):
        """The three idols of the original tutorial. The game plays it alone and never reports a result, so this run
        is not real: nothing is saved, nobody is busy, and the tutorial can start again after a restart (0x4ea97c4).
        """
        shared, setting, catalog = self.shared, self.context.catalog.setting(), self.context.catalog
        job, now = next(iter(shared.jobs[FAN_EVENT].values())), self.context.now_ms()
        level, facts = job.levels[0], self._facts(job, 1)
        self._header(response.progress, job, level, facts)
        first = min(catalog.rows("CharacterActivityLevel", required=True), key=lambda row: row["level"])
        fans = first["maxStamina"] // facts.step
        costumes = catalog.ids("Costume", required=True)
        for idol, outfit in zip(setting["tutorialActivityFanEventCharacterIds"],
                                setting["tutorialActivityFanEventCostumeIds"]):
            response.progress.characters.add(
                characterId=idol, costumeId=outfit, hairId=costumes[outfit]["defaultHairId"], maxStep=fans,
                activityStamina=first["maxStamina"], finishTime=now + fans * self._fan_ms({"speed": 1000}))
        response.progress.startTime, response.progress.speedRate = now, 1.0
        response.progress.specialFanCheerPoint = _LETTER_POINTS


def _write_ranks(facts, target):
    """All thresholds from the highest rank down, as captured."""
    for (rank, plus), least, _exp, _items in reversed(RANKS):
        target.add(rankType=rank, plus=plus, thresholdPoint=facts.rank_a * least // 1000)


def _core_fans(row, points, facts) -> tuple[int, int]:
    """How many fans become middle ones and how many of the middle ones heavy ones. Nobody new comes.

    The same numbers for all three idols, as captured, limited by the fans whom she has and by the core fan rate of
    the level. That rate counts a middle fan half (0x47a31ec), so each step of a fan raises it by the same amount.
    """
    fans = row.lightFanAmount + row.middleFanAmount + row.heavyFanAmount
    room = max(2 * fans * facts.core_limit // 1000 - row.middleFanAmount - 2 * row.heavyFanAmount, 0)
    wanted = CORE_FANS * points // facts.rank_a
    middle = min(wanted, row.lightFanAmount, room)
    return middle, min(wanted * CORE_FANS_ON // 1000, row.middleFanAmount + middle, room - middle)
