"""Promotion: three idols spend their whole stamina in steps of ten seconds and bring coins, pieces and fans.

One public capture shows 624 steps with their claim and the state 1,608 steps
later. Steps, stamina, minutes, levels and the rows of the levels 1, 6 and 7 come
from it. The end of a promotion and the watches were never captured; how the
screens read those replies is in the client. See docs/jobs.md.
"""
from __future__ import annotations

import hashlib
from math import sqrt
import secrets

from . import activity_tables as tables
from .activity_common import CLOCK_TOLERANCE_MS, PROMOTION, JobFeature, fail
from .card_growth import function_open
from .grants import GOLD, ITEM, MANAGER_EXP, Resource
from .rpc import RpcCode

# ---- Local rules: no source has them. Change them here, and in docs/jobs.md. ----
# Every so many steps an accessory or a film and the ticket pieces of the level arrive. The capture shows three
# such rounds in 624 steps, so a round takes between 157 and 208 steps.
ROUND_STEPS = 180
TICKET_BONUS = 3  # One round in this many brings the ticket pieces twice: four in three rounds, as captured.
INK_ROUNDS, RISER_ROUNDS = 2, 6  # From the level on that has them, every so many rounds bring ink or a Spirit Riser.
# New fans of n steps at a limit M, for an idol with F fans: M x (sqrt((F/M + a)^2 + 2 x b x n) - a) - F. The form is
# ours. It meets both captured results, 857 and then 2,677 fans, and does not depend on how often one claims.
FAN_START, FAN_SPEED = 0.0278, 0.00001397
# An outfit that does not fit the place of a new level is changed for the last of the first ones in the outfit list.
# The three captured changes, all to a casual outfit, are the same.
# ----------------------------------------------------------------------------------

_START, _LOAD, _USE, _CLAIM, _FETCH, _FINISH = ("/api.Activity/" + name for name in (
    "StartPromotion", "LoadPromotion", "UsePromotionItem", "ReceivePromotionReward", "FetchPromotionSteps",
    "FinishPromotion"))
_TUTORIAL = "/api.Tutorial/ReceivePromotionReward"
_WATCHES = (1002, 1008)  # ItemType_ActivityPromotionShorten and its large one.
# ActivityAbilityType: manager EXP, coins, accessories, ticket pieces and ink.
_YELLS = _EXP_UP, _COINS_UP, _ACCESSORY_UP, _TICKET_UP, _INK_UP = 2001, 2002, 2003, 2004, 2005
_PIECES = "item-card_enhance"
_LOCK, _PAID = 2, 120  # FunctionLockType, and the step that both captured accounts keep after the tutorial.


class Promotions(JobFeature):
    """For the six promotion requests of /api.Activity and /api.Tutorial/ReceivePromotionReward. Names tutorial 4."""

    run, tutorial = PROMOTION, 4
    sends = frozenset(("job_finish",))

    def changes(self):
        return {_START: self._start, _USE: self._shorten, _CLAIM: self._claim, _FINISH: self._finish,
                _TUTORIAL: self._tutorial}

    def answers_only(self):
        return {_LOAD: self._load, _FETCH: self._fetch}

    # ---- Home -------------------------------------------------------------------------------------------

    def show(self, home, snapshot, document, now):
        shared, info = self.shared, home.promotionInfo
        for job in shared.jobs[PROMOTION].values():
            level, exp = document["levels"].get(job.id, (1, 0))
            entry, facts = job.levels[level - 1], self._facts(job, level)
            following = job.levels[level].unlock if level < len(job.levels) else ""
            info.promotions.add(
                id=job.id, name=shared.text(job.name), subName=shared.text(entry.name), unlockConditionId=job.unlock,
                isUnlocked=shared.satisfied(job.unlock, snapshot, now), activityPerformanceId=entry.stage, level=level,
                exp=exp, nextLevelRequiredExp=facts.next_exp, requiredStamina=1, stepConsumptionStamina=1,
                nextLevelUnlockConditionId=following,
                isNextLevelUnlocked=bool(following) and shared.satisfied(following, snapshot, now),
                stepRewardGold=facts.coins, stepRewardCardEnhanceItem=facts.pieces, multiStepRewardId=_pool(job, level),
                maxFanAmount=facts.fans, subGenre=tables.genre(entry.stage))
        run = document["runs"].get(PROMOTION)
        if run is not None:
            job = shared.jobs[PROMOTION][run["id"]]
            info.activePromotion.characterIds.extend(row[0] for row in run["idols"])
            info.activePromotion.name = shared.text(job.name)
            info.activePromotion.subName = shared.text(job.levels[run["level"] - 1].name)
            info.activePromotion.level, info.activePromotion.finishTime = run["level"], run["finish"]

    @staticmethod
    def _facts(job, level) -> tables.Promotion:
        return tables.promotion(job.id, level, job.levels[level - 1].area, len(job.levels))

    def _step_ms(self) -> int:
        return int(self.context.catalog.setting()["secondsPerActivityPromotionStep"]) * 1000

    # ---- Start and screen -------------------------------------------------------------------------------

    def _start(self, tx):
        shared, request = self.shared, tx.request
        document = shared.open(tx)
        job = shared.job(tx, PROMOTION, request.activityPromotionId)
        if PROMOTION in document["runs"]:
            fail("a promotion runs already")
        level = document["levels"][job.id][0]
        idols = shared.choose(tx, request, job.levels[level - 1], (3,), 1)
        stamina = [shared.stamina(row, tx.now_ms).points for row in idols]
        run = {"id": job.id, "level": level, "start": tx.now_ms, "seen": tx.now_ms,
               "finish": tx.now_ms + sum(stamina) * self._step_ms(),
               "idols": [list(row) for row in zip(request.characterIds, request.costumeIds, request.hairIds)],
               "stamina": stamina, "steps": sum(stamina), "claimed": 0, "seed": secrets.randbits(48),
               "yells": [shared.yell(tx.snapshot, kind) for kind in _YELLS]}
        shared.begin(tx, document, PROMOTION, run)
        self._progress(tx.response.progress, document, run, tx.snapshot, tx.now_ms)

    def _load(self, request, response):
        snapshot = self.context.read()
        document = self.shared.read(snapshot)
        self._progress(response.progress, document, self.shared.running(document, PROMOTION), snapshot,
                       self.context.now_ms())

    def _passed(self, run, now) -> int:
        """How many steps are done, as the screen counts them (0x4f8630c); never fewer than were paid."""
        if now + CLOCK_TOLERANCE_MS >= run["finish"]:
            return run["steps"]
        return min(max((now - run["start"]) // self._step_ms(), run["claimed"]), run["steps"])

    def _progress(self, progress, document, run, snapshot, now):
        shared = self.shared
        job = shared.jobs[PROMOTION][run["id"]]
        level, facts, passed = job.levels[run["level"] - 1], self._facts(job, run["level"]), self._passed(run, now)
        progress.activityPromotionId, progress.activityPromotionLevel = job.id, level.number
        progress.activityPromotionName, progress.activityPromotionSubName = shared.text(job.name), shared.text(level.name)
        shared.write_idols(progress.characters, run)
        progress.startTime, progress.finishTime, progress.stepConsumptionStamina = run["start"], run["finish"], 1
        # The screen adds one step after another to the amounts that waited at this step (0x4f8663c).
        progress.completedStep = passed
        exp_up, coins_up = (1000 + permil for permil in run["yells"][:2])
        progress.stepRewardGold = facts.coins * coins_up // 1000
        progress.stepRewardManagerExp = facts.manager_exp * exp_up // 1000
        progress.stepRewardCardEnhanceItem = facts.pieces
        progress.stepRewardActivityExp = progress.stepRewardCharacterActivityExp = facts.exp
        progress.multiStepRewardId = _pool(job, level.number)
        waiting = passed - run["claimed"]
        progress.rewardGoldAmount = facts.coins * waiting * coins_up // 1000
        progress.rewardCardEnhanceItemAmount = facts.pieces * waiting
        for _step, rewards in self._rounds(run, run["claimed"], passed):
            _write(rewards, progress.rewards)
        exp = document["levels"][job.id][1]
        if facts.next_exp and level.number < shared.reached(job, snapshot, now):
            progress.nextActivityLevelUpTime = run["start"] + self._step_ms() * (
                run["claimed"] - (exp - facts.next_exp) // facts.exp)
        progress.activityPerformanceId, progress.subGenre = level.stage, tables.genre(level.stage)

    def _fetch(self, request, response):
        """What the next ten steps bring. The screen only shows it; the claim pays the same rounds."""
        run = self.shared.running(self.shared.read(self.context.read()), PROMOTION)
        if request.step < 0:
            fail("unknown step", RpcCode.INVALID_ARGUMENT)
        window = int(self.context.catalog.setting()["activityPromotionFetchStepsSize"])
        for step, rewards in self._rounds(run, request.step, min(request.step + window, run["steps"])):
            _write(rewards, response.steps.add(step=step).rewards)

    def _shorten(self, tx):
        document, run = self.shared.shorten(tx, PROMOTION, _WATCHES)
        self._progress(tx.response.progress, document, run, tx.snapshot, tx.now_ms)

    # ---- Rewards ----------------------------------------------------------------------------------------

    def _claim(self, tx):
        shared = self.shared
        document = shared.open(tx)
        run = shared.running(document, PROMOTION)
        self._pay(tx, document, run)
        job = shared.jobs[PROMOTION][run["id"]]
        level = document["levels"][job.id][0]
        if level != run["level"]:
            # The new level counts from here on, and its place may need other clothes.
            run["level"] = level
            stage = shared.stage(job.levels[level - 1])
            run["idols"] = [self._fitting(stage, *row) for row in run["idols"]]
        shared.store(tx, document)
        tx.response.completedStep = run["claimed"]
        self._progress(tx.response.progress, document, run, tx.snapshot, tx.now_ms)

    def _finish(self, tx):
        """The same request ends a promotion early and after its last step (0x4f88590, 0x4f864b8)."""
        shared = self.shared
        document = shared.open(tx)
        run = shared.running(document, PROMOTION)
        self._pay(tx, document, run)
        for row in shared.workers(tx, run):
            row.inActivity = False
        del document["runs"][PROMOTION]
        shared.store(tx, document)
        tx.response.totalSteps = run["claimed"]
        shared.write_idols(tx.response.characters, run)
        tx.emit("job_finish", job_id=run["id"], level=run["level"], character_ids=tuple(row[0] for row in run["idols"]))

    def _pay(self, tx, document, run):
        """Everything since the last claim, at the level of the run, also when the next level was reached long ago."""
        shared, passed = self.shared, self._passed(run, tx.now_ms)
        job, first = shared.jobs[PROMOTION][run["id"]], run["claimed"]
        facts, steps = self._facts(job, run["level"]), passed - first
        exp_up, coins_up = (1000 + permil for permil in run["yells"][:2])
        rewards = [Resource(MANAGER_EXP, "", facts.manager_exp * steps * exp_up // 1000),
                   Resource(GOLD, "", facts.coins * steps * coins_up // 1000),
                   Resource(ITEM, _PIECES, facts.pieces * steps)]
        for _step, found in self._rounds(run, first, passed):
            rewards += found
        shared.pay(tx, rewards, tx.response.rewards)
        for row, stamina, share in zip(shared.workers(tx, run), run["stamina"], _shares(run["stamina"], passed)):
            row.activityStamina, row.staminaUpdatedTime = stamina - share, tx.now_ms
            shared.grow(row, facts.exp * steps)
            shared.change_fans(row, light=_new_fans(row, facts.fans, steps))
            tx.touch(row)
        step_ms = self._step_ms()
        minutes = passed * step_ms // 60_000 - first * step_ms // 60_000
        if minutes:
            tx.snapshot.totalCount.activityPromotionMinutes += minutes
            tx.touch(tx.snapshot.totalCount)
        run["claimed"], run["seen"] = passed, tx.now_ms
        shared.gain(tx, document, job, facts.exp * steps, tx.response.activityLevelProgress)

    def _rounds(self, run, first, last):
        """Every round among the steps from ``first`` on and before ``last``: its step and what it brings.

        The seed of the run decides it, so the screen, the claim and a repeated request agree. The screen counts
        steps from zero: the round that ends the 180th step has the number 179 (0x4f8663c).
        """
        job = self.shared.jobs[PROMOTION][run["id"]]
        pool = _pool(job, run["level"])
        for number in range(first // ROUND_STEPS + 1, last // ROUND_STEPS + 1):
            draw, known = _draws(run["seed"], number), self.context.catalog.rewards()
            found = [self._candidate(pool + "-1", draw)] * _more(run["yells"][2], draw)
            times = _more(run["yells"][3], draw) * (2 if draw(TICKET_BONUS) == 0 else 1)
            tickets, _none = self.context.grants.split(pool + "-2")
            found += [Resource(row.kind, row.id, row.amount * times) for row in tickets]
            if number % INK_ROUNDS == 0 and known.get(pool + "-3"):
                found += [self._candidate(pool + "-3", draw)] * _more(run["yells"][4], draw)
            if number % RISER_ROUNDS == 0 and known.get(pool + "-4"):
                found.append(self._candidate(pool + "-4", draw))
            yield number * ROUND_STEPS - 1, found

    def _candidate(self, reward, draw) -> Resource:
        """One piece of one entry of a list without amounts, all equally likely."""
        _fixed, candidates = self.context.grants.split(reward)
        return candidates[draw(len(candidates))]

    def _fitting(self, stage, idol, outfit, hair) -> list[str]:
        costumes = self.context.catalog.ids("Costume", required=True)
        if costumes[outfit]["costumeTypeId"] in stage["costumeTypeIds"]:
            return [idol, outfit, hair]
        fitting = [row for row in costumes.values()
                   if row["characterId"] == idol and row["costumeTypeId"] == stage["forceCostumeTypeId"]]
        if not fitting:
            return [idol, outfit, hair]
        chosen = min(sorted(fitting, key=lambda row: row["id"], reverse=True), key=lambda row: row.get("order", 0))
        return [idol, chosen["id"], chosen["defaultHairId"]]

    # ---- Tutorial ---------------------------------------------------------------------------------------

    def _tutorial(self, tx):
        """The fixed reward of the tutorial, once. Its screen is made by the game alone (0x4f85124).

        The saved step closes the tutorial, as in both captured accounts, and is the receipt.
        """
        shared, setting = self.shared, self.context.catalog.setting()
        if not function_open(tx, _LOCK):
            fail("promotions are not open yet")
        document = shared.open(tx)
        job = next(iter(shared.jobs[PROMOTION].values()))
        names = ("Gold", "CardEnhanceItem", "FanAmount", "CharacterActivityExp", "ActivityExp")
        coins, pieces, fans, idol_exp, exp = (int(setting["tutorialActivityPromotionReward" + name]) for name in names)
        row = next((row for row in tx.snapshot.tutorials if row.tutorialType == self.tutorial), None)
        if row is None:
            row = tx.snapshot.tutorials.add(tutorialType=self.tutorial)
        elif row.step >= _PAID:
            fail("the reward of this tutorial was received")
        row.step = _PAID
        tx.touch(row)
        shared.pay(tx, [Resource(GOLD, "", coins), Resource(ITEM, _PIECES, pieces)], tx.response.rewards)
        for idol in tx.snapshot.characters:
            if idol.characterId in setting["tutorialActivityPromotionCharacterIds"]:
                shared.grow(idol, idol_exp)
                shared.change_fans(idol, light=fans)
                tx.touch(idol)
        shared.gain(tx, document, job, exp, tx.response.activityLevelProgress)
        shared.store(tx, document)


def _pool(job, level) -> str:
    return f"rd-{job.id}-{level:02}"


def _write(rewards, target):
    for row in rewards:
        target.add(resourceType=row.kind, resourceId=row.id, amount=row.amount)


def _draws(seed, number):
    """``draw(n)`` gives numbers below n that follow from the run alone, on every device and Python version."""
    counter = iter(range(1 << 16))

    def draw(limit):
        raw = hashlib.sha256(f"{seed}:{number}:{next(counter)}".encode()).digest()
        return int.from_bytes(raw[:8], "big") % limit
    return draw


def _more(permil, draw) -> int:
    """How many pieces a yell of so many thousandths makes of one."""
    return 1 + permil // 1000 + (draw(1000) < permil % 1000)


def _shares(stamina, steps) -> list[int]:
    """The stamina that each idol has spent: in proportion to what she started with, and together one for a step."""
    total = sum(stamina)
    shares = [row * steps // total for row in stamina]
    missing = sorted(range(len(stamina)), key=lambda place: -(stamina[place] * steps % total))[:steps - sum(shares)]
    return [share + (place in missing) for place, share in enumerate(shares)]


def _new_fans(row, limit, steps) -> int:
    fans = row.lightFanAmount + row.middleFanAmount + row.heavyFanAmount
    if fans >= limit:
        return 0
    known = limit * (sqrt((fans / limit + FAN_START) ** 2 + 2 * FAN_SPEED * steps) - FAN_START)
    return max(min(round(known), limit) - fans, 0)
