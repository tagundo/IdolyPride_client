"""Three idols meet their fans. The captured results must come out the same, and the game and the server must agree."""
from collections import Counter
import shutil

import pytest

from activity_kit import (CANDY, FEVER, HOME, IDOLS, JELLY, LOGIN, SWEETS, WATCH, JobKit, Original, clear, dressed,
                          official_accounts)
from feature_kit import DAY, HOUR, NOON
from idoly_local import activity_fan_event as fan_event
from idoly_local import activity_tables as tables
from idoly_local.account_manager import AccountManager
from idoly_local.activity_common import Activities, check_activities
from idoly_local.feature_context import FeatureTransaction
from idoly_local.rpc import RpcCode, RpcFailure

SHAKE, PHOTOS, SIGN = "act-fan-01", "act-fan-02", "act-fan-03"
FAILED, INVALID = RpcCode.FAILED_PRECONDITION, RpcCode.INVALID_ARGUMENT
FAN = 25_000
PIECES, POWDER, TICKET = "item-card_enhance", "item-card_skill", "item-gacha_ticket_piece-area-02"
RANKS = {1: "D", 2: "C", 3: "B", 4: "A", 5: "S", 6: "S+"}


@pytest.fixture
def kit(tmp_path):
    return JobKit(tmp_path)


def start(kit, job=SHAKE, items=(), **outfits):
    return kit.ask("StartFanEvent", activityFanEventId=job, itemIds=items, **(outfits or dressed(outfit="live")))


def set_job(kit, job, level, exp=0):
    def change(tx):
        document = tx.context.feature(Activities).open(tx)
        document["levels"][job] = [level, exp]
        tx.store("activities", document)
    (kit.edit if isinstance(kit, Original) else lambda change: kit.mutate(change, path=LOGIN))(change)


def set_seed(kit, seed=11):
    def change(tx):
        document = tx.load("activities")
        document["runs"]["fan_event"]["seed"] = seed
        tx.store("activities", document)
    kit.mutate(change, path=LOGIN)


def lucky(kit, letters, fan):
    """Give the run a seed with which the three idols get this many letters by this fan."""
    count = lambda seed: sum(len(fan_event.FanEvents._letters({"seed": seed}, number, 1, fan)) for number in range(3))
    set_seed(kit, next(seed for seed in range(10_000) if count(seed) >= letters))


def run(kit):
    return kit.context.document("activities")["runs"]["fan_event"]


def paid(reply):
    return Counter({row.resourceId or row.resourceType: row.amount for row in reply.rewards})


class Screen:
    """What the open screen of the game does: it plays the fans, asks for the next ones and reports the finished ones.

    It follows EndCommunicate (0x4de56b0), AddPoint (0x4e9ad28), SetStepInfos (0x4dd5694) and the save after thirty
    fans in all (0x4dd4ddc), at the highest speed that the game can reach.
    """

    def __init__(self, kit, progress):
        self.kit, self.speed, self.letter = kit, progress.speedRate, progress.specialFanCheerPoint
        level = {row["level"]: row["baseActivityPoint"] for row in kit.context.catalog.rows("CharacterActivityLevel")}
        idols = {row.characterId: row.activityLevel for row in kit.snapshot().characters}
        self.idols = [row.characterId for row in progress.characters]
        self.base = [level[idols[idol]] * progress.stepActivityPointCoefficientPermil // 1000 for idol in self.idols]
        self.step, self.last = ([getattr(row, name) for row in progress.characters] for name in ("completedStep", "maxStep"))
        self.points = [row.activityPoint for row in progress.characters]
        self.gauge, self.fever = progress.currentCheerPoint, progress.usedSuperModeItem
        self.known, self.fetched = [{}, {}, {}], [step + 1 for step in self.step]
        self.results, self.saves, self.cheers = [[], [], []], 0, 0
        self.fetch()

    def fetch(self):
        self.learn(self.kit.rpc("/api.Activity/FetchFanEventSteps", steps=self.fetched).characterSteps)
        self.fetched = [number + 10 for number in self.fetched]

    def learn(self, rows):
        assert [row.characterId for row in rows] == self.idols
        for number, row in enumerate(rows):
            for step in row.steps:
                assert 1 <= step.step <= self.last[number]
                self.known[number][step.step] = step

    def one(self, number, tapped=0.85, reduction=0):
        """One fan of one idol: the satisfaction and the letter."""
        self.step[number] += 1
        info = self.known[number].get(self.step[number])
        kinds = [row.type for row in info.happenings] if info is not None else []
        fever = info is not None and any(row.type == 1003 and row.value == 4000 for row in info.itemEffects)
        points = int(self.base[number] * tapped * (5 if fever else 1) * (5 if 1 in kinds else 1) + 1e-6)
        self.points[number] += points
        self.gauge += self.letter * (2 in kinds)
        self.results[number].append((self.step[number], reduction, points))

    def cheered(self, number):
        info = self.known[number].get(self.step[number] + 1)
        return info is not None and any(row.type == 1 for row in info.happenings)

    def play(self, rounds, cheer=False, **tap):
        for _round in range(rounds):
            self.kit.now += int(5_000 / self.speed) - tap.get("reduction", 0)
            for number in range(3):
                if self.step[number] < self.last[number]:
                    self.one(number, **tap)
            if any(step + 5 > fetched for step, fetched in zip(self.step, self.fetched)):
                self.fetch()
            if sum(map(len, self.results)) >= 30:
                self.save()
            if cheer and self.gauge >= 100 and any(
                    not self.cheered(number) and self.step[number] < self.last[number] for number in range(3)):
                self.cheer()

    def save(self, **fields):
        self.saves += 1
        rows = [{"characterId": idol, "stepResults": [
            {"step": step, "reductionMilliSeconds": reduction, "activityPoint": points} for step, reduction, points in results]}
            for idol, results in zip(self.idols, self.results)]
        self.results = [[], [], []]
        return self.kit.ask("SaveFanEvent", characterResults=rows, **fields)

    def cheer(self):
        self.gauge -= 100
        self.cheers += 1
        self.learn(self.save(execCheer=True).characterSteps)

    def use_fever(self):
        self.gauge += 100
        self.learn(self.save(useItemId=FEVER).characterSteps)

    def agrees(self):
        """The server knows the same after a save."""
        saved = run(self.kit)
        assert [line[2] for line in saved["lines"]] == self.step and [line[3] for line in saved["lines"]] == self.points
        seen = self.kit.rpc("/api.Activity/LoadFanEvent").progress
        assert seen.currentCheerPoint == self.gauge and not seen.newSpecialFansCount
        assert self.kit.home().fanEventInfo.activeFanEvent.currentCheerPoint == self.gauge


# ---- Home and the table ----------------------------------------------------------------------------------

def test_home_lists_all_three_events_as_captured(kit):
    set_job(kit, SHAKE, 3, 587)
    before = kit.dump()
    rows = kit.home().fanEventInfo.fanEvents
    assert kit.dump() == before and [row.id for row in rows] == [SHAKE, PHOTOS, SIGN]
    first, second, third = rows
    assert (first.name, first.subName, first.type, first.unlockConditionId, first.isUnlocked, first.activityPerformanceId,
            first.level, first.exp, first.nextLevelRequiredExp, first.requiredStamina, first.nextLevelUnlockConditionId,
            first.isNextLevelUnlocked, first.stepConsumptionStamina, first.fixedRewardId) == (
        "握手会", "握手会", 1, "cd-clear-area-main-007", True, "handshake-stage-1", 3, 587, 1_700, 800,
        "cd-clear-area-main-011", False, 8, "rd-act-fan-01-lv3")
    assert (second.type, second.activityPerformanceId, second.nextLevelRequiredExp, second.requiredStamina,
            second.stepConsumptionStamina, second.fixedRewardId) == (3, "photo-session-stage-1", 2_392, 800, 7, "rd-act-fan-02-lv1")
    assert (third.type, third.activityPerformanceId, third.nextLevelRequiredExp, third.requiredStamina,
            third.stepConsumptionStamina, third.isUnlocked) == (2, "sign-stage-1", 8_000, 1_000, 5, False)
    set_job(kit, SHAKE, 1)
    assert (kit.home().fanEventInfo.fanEvents[0].requiredStamina, kit.home().fanEventInfo.fanEvents[0].nextLevelRequiredExp) == (600, 800)


def test_the_table_meets_the_known_levels_and_never_falls(kit):
    shared = kit.context.feature(Activities)
    rows = {job.id: [fan_event.FanEvents._facts(job, level.number) for level in job.levels]
            for job in shared.jobs["fan_event"].values()}
    third, last, sign = rows[SHAKE][2], rows[SHAKE][-1], rows[SIGN][-1]
    assert (third.stamina, third.step, third.coefficient, third.rank_a, third.manager_exp, third.idol_exp, third.pieces,
            third.powder, third.next_exp, third.source) == (800, 8, 1_400, 90_000, 1_555, 23_095, 15_291, 85, 1_700, tables.CAPTURED)
    assert (last.stamina, last.step, last.coefficient, last.rank_a, last.source) == (1_800, 10, 17_600, 4_080_000, tables.REPORTED)
    assert (sign.stamina, sign.step, sign.coefficient, sign.rank_a, sign.source) == (1_800, 5, 22_000, 15_320_000, tables.REPORTED)
    # The reported results: S+1 of level 40 and A of level 35. Pieces and powder within a thousandth.
    assert (last.manager_exp * 1_210 // 1000, last.idol_exp * 1_210 // 1000) == (267_567, 283_140)
    assert (sign.manager_exp * 1_150 // 1000, sign.idol_exp * 1_150 // 1000) == (254_299, 269_100)
    fixed, growing = fan_event.PIECES_PARTS
    for facts, bonus, pieces, powder in ((last, 1_890, 1_843_736, 1_872), (sign, 1_440, 940_364, 1_743)):
        got = facts.pieces * (fixed * 1000 + growing * bonus) // ((fixed + growing) * 1000)
        assert abs(got - pieces) <= pieces // 500 and abs(facts.powder * bonus // 1000 - powder) <= 2
    for levels in rows.values():
        for low, high in zip(levels, levels[1:]):
            assert all(old <= new for old, new in zip(low[:9], high[:9])) and low.core_limit <= high.core_limit
            assert low.next_exp > 0
        assert levels[-1].next_exp == 0
    assert Counter(row.source for levels in rows.values() for row in levels) == {tables.CAPTURED: 1, tables.REPORTED: 2, tables.LOCAL: 110}


def test_all_thresholds_are_the_captured_ones(kit):
    set_job(kit, SHAKE, 3)
    ranks = start(kit).progress.rankPatterns
    assert [(row.rankType, row.plus, row.thresholdPoint) for row in ranks] == [
        (6, 20, 342_000), (6, 19, 333_000), (6, 18, 324_000), (6, 17, 315_000), (6, 16, 306_000), (6, 15, 297_000),
        (6, 14, 288_000), (6, 13, 279_000), (6, 12, 270_000), (6, 11, 261_000), (6, 10, 252_000), (6, 9, 243_000),
        (6, 8, 234_000), (6, 7, 225_000), (6, 6, 216_000), (6, 5, 207_000), (6, 4, 198_000), (6, 3, 189_000), (6, 2, 180_000),
        (6, 1, 162_000), (5, 0, 126_000), (4, 0, 90_000), (3, 0, 54_000), (2, 0, 27_000), (1, 0, 0)]


# ---- The captured events ---------------------------------------------------------------------------------

@pytest.mark.parametrize("before,stamina,fans,job_exp,points,rank,rewards,after,rest", [
    # Both ran while the game was closed. The first one had three idols of job level 1 who had worked nowhere before.
    ((0, 1), 800, 100, 587, 35_700, 2, (1_632, 15_291, 85, 21, 1, 2), (24_249, 8), 0),
    ((24_249, 8), 1_335, 166, 1_487, 67_230, 3, (1_710, 17_811, 102, 25, 1, 2), (49_653, 11), 7),
])
def test_the_captured_events_come_out_the_same(tmp_path, before, stamina, fans, job_exp, points, rank, rewards, after, rest):
    server = Original(tmp_path)
    server.clear(9)
    idols = ("char-chs", "char-rei", "char-kkr")

    def ready(tx):
        for row in tx.snapshot.characters:
            if row.characterId in idols:
                (row.activityExp, row.activityLevel), row.activityStamina = before, stamina
                row.staminaUpdatedTime, row.lightFanAmount = tx.now_ms, 1_000
    server.edit(ready)
    set_job(server, SHAKE, 3, job_exp)
    run_ = server.ask("StartFanEvent", activityFanEventId=SHAKE, **server.outfits(idols, "handshake-stage-1")).progress
    assert [(row.maxStep, row.finishTime, row.activityStamina) for row in run_.characters] == [
        (fans, NOON + fans * FAN, stamina)] * 3
    assert (run_.maleNpcSpineId, run_.femaleNpcSpineId, run_.specialFanCheerPoint, run_.speedRate) == ("female-00", "male-00", 4, 1.0)
    server.now += fans * FAN
    reply = server.ask("FinishFanEvent")
    assert (reply.activityPoint, reply.rankType, reply.plus) == (points, rank, 0)
    assert [row.resourceId or row.resourceType for row in reply.rewards] == [
        14, PIECES, POWDER, TICKET, "item-quest_contest_ticket", "item-gacha_ticket_piece"]
    assert tuple(row.amount for row in reply.rewards) == rewards
    level = reply.activityLevelProgress
    assert (level.maxActivityLevel, level.after.level, level.after.exp) == (3, 3, min(job_exp + 9 * fans, 1_700))
    assert level.after.nextLevelLocked == (rank == 3) and dict(level.nextLevelRequiredExpMap) == {3: 1_700}
    rows = {row.characterId: row for row in server.snapshot().characters}
    assert {(rows[idol].activityExp, rows[idol].activityLevel, rows[idol].activityStamina, rows[idol].inActivity)
            for idol in idols} == {(*after, rest, False)}
    if rank == 3:  # The event of the capture without a bonus for core fans: 135 light and 51 middle fans moved.
        assert {(rows[idol].lightFanAmount, rows[idol].middleFanAmount, rows[idol].heavyFanAmount) for idol in idols} == {(865, 84, 51)}
    best = server.snapshot().activityFanEventProgress
    assert (best.bestScoreRankType, best.bestScoreRankPlus) == (rank, 0)
    assert server.snapshot().totalCount.activityFanEventCount == 1


def test_all_rewards_of_the_original_masters_can_be_paid(tmp_path):
    server = Original(tmp_path)
    server.clear(125)
    feature = server.context.feature(fan_event.FanEvents)
    known, recipes = server.context.catalog.rewards(), Counter()
    for job in feature.shared.jobs["fan_event"].values():
        for level in job.levels:
            assert (f"rd-{job.id}-lv{level.number}-view" in known) == (level.number >= tables.FAN_RECIPES_FROM[job.id])
            assert feature._shown_reward(job, level.number) in known
            for seed in range(12):
                rewards = feature._rewards({"id": job.id, "level": level.number, "sweets": 2_000, "seed": seed},
                                           feature._facts(job, level.number), 1_890)
                assert [row.id for row in rewards[:4]] == [PIECES, POWDER, TICKET, "item-quest_contest_ticket"]
                # The sweets double both, but the rank does not change them.
                assert rewards[3].amount == 2 and (job.id != SHAKE or rewards[4].amount == 4)
                found = [row for row in rewards if row.kind == 27]
                server.edit(lambda tx: server.context.grants.check(tx, rewards))
                recipes.update((level.number >= tables.FAN_RECIPES_FROM[job.id], row.id[13:15]) for row in found)
    assert {key[0] for key in recipes} == {True} and set(key[1] for key in recipes) >= {"3-", "4-", "5-"}
    for kind, count in fan_event._RECIPES.items():
        width = 3 if "rare" in kind else 4
        names = [kind] if "rare" in kind else [f"{kind}-{group}" for group in range(1, 6)]
        for name in names:
            assert server.context.catalog.photo_recipe(f"photo-recipe-{name}-{count:0{width}}") is not None
            assert server.context.catalog.photo_recipe(f"photo-recipe-{name}-{count + 1:0{width}}") is None


# ---- The open screen -------------------------------------------------------------------------------------

def test_the_open_screen_and_the_server_count_the_same(kit):
    start(kit)
    lucky(kit, 26, 60)
    screen = Screen(kit, kit.rpc("/api.Activity/LoadFanEvent").progress)
    screen.play(35)
    assert screen.saves == 3
    screen.save()
    screen.agrees()
    screen.play(200, cheer=True)  # Every idol has 100 fans.
    screen.save()
    screen.agrees()
    assert screen.step == [100] * 3 and screen.cheers >= 1
    reply = kit.ask("FinishFanEvent")
    assert reply.activityPoint == sum(screen.points) > 3 * 100 * 113
    assert kit.now < NOON + 100 * FAN and not kit.idol().inActivity  # Much sooner than with the closed game.


def test_a_restart_goes_on_after_the_last_save(kit):
    screen = Screen(kit, start(kit).progress)
    set_seed(kit)
    screen.play(25)
    saved, kept = list(screen.step), sum(map(len, screen.results))
    assert kept  # These fans were not reported when the game was killed.
    saved = [step - len(results) for step, results in zip(saved, screen.results)]
    kit.now += 10 * FAN
    kit.reopen()
    before = kit.dump()
    progress = kit.rpc("/api.Activity/LoadFanEvent").progress
    assert kit.dump() == before and progress == kit.rpc("/api.Activity/LoadFanEvent").progress
    # Since the last save 10 closed fans and the time of the lost ones have passed.
    assert [row.completedStep for row in progress.characters] == [step + 11 for step in saved]
    log = sum(row.activityPoint - row.lastSavedActivityPoint for row in progress.characters)
    assert log == 33 * 113  # 100 x 1.34 x 0.85
    letters = sum(len(fan_event.FanEvents._letters(run(kit), number, step + 1, step + 11)) for number, step in enumerate(saved))
    assert progress.newSpecialFansCount == letters
    screen = Screen(kit, progress)
    screen.play(12)
    kit.reopen()
    screen.save()
    screen.agrees()


def test_a_closed_game_brings_the_fans_by_itself(kit):
    reply = start(kit).progress
    assert kit.badge() == (True, NOON + 100 * FAN) == (True, reply.characters[0].finishTime)
    active = kit.home().fanEventInfo.activeFanEvent
    assert (list(active.characterIds), active.level, active.finishTime) == (list(IDOLS), 1, NOON + 100 * FAN)
    assert len(kit.home().fanEventInfo.fanEvents) == 3
    kit.now += 40 * FAN + 24_999
    kit.reopen()
    progress = kit.rpc("/api.Activity/LoadFanEvent").progress
    assert [(row.completedStep, row.activityPoint, row.lastSavedActivityPoint) for row in progress.characters] == [(40, 40 * 113, 0)] * 3
    assert progress.currentCheerPoint == 4 * progress.newSpecialFansCount == kit.home().fanEventInfo.activeFanEvent.currentCheerPoint
    kit.refused(FAILED, kit.rpc, "/api.Activity/FinishFanEvent", "9")
    kit.now += 2 * DAY
    kit.login()
    assert kit.idol().inActivity and kit.idol().activityStamina == 800  # Nothing comes back before the claim.
    assert kit.ask("FinishFanEvent").activityPoint == 300 * 113 and kit.idol().staminaUpdatedTime == kit.now


def test_an_empty_save_changes_nothing(kit):
    """The capture has such a save right after the start, and the time of the end stayed."""
    start(kit)
    kit.now += 60_000
    reply = kit.ask("SaveFanEvent", characterResults=[{"characterId": idol} for idol in IDOLS])
    assert not reply.characterSteps and kit.badge() == (True, NOON + 100 * FAN)
    assert [row.completedStep for row in kit.rpc("/api.Activity/LoadFanEvent").progress.characters] == [2] * 3


def test_a_cheer_costs_a_gauge_and_covers_twenty_fans_of_one_idol(kit):
    start(kit)
    lucky(kit, 25, 98)
    kit.now += 10 * FAN
    screen = Screen(kit, kit.rpc("/api.Activity/LoadFanEvent").progress)
    before = screen.gauge - 100
    assert before < 0
    kit.refused(FAILED, kit.rpc, "/api.Activity/SaveFanEvent", "31", execCheer=True)
    kit.now += 88 * FAN
    screen = Screen(kit, kit.rpc("/api.Activity/LoadFanEvent").progress)
    assert screen.gauge >= 100 and screen.step == [98] * 3
    letters = Counter(row.step for number in range(3) for row in screen.known[number].values() if row.happenings)
    screen.cheer()
    chosen = [number for number in range(3) if screen.cheered(number)]
    assert len(chosen) == 1 and {row[0] for row in run(kit)["cheers"]} == set(chosen)
    idol = run(kit)["cheers"][0][2]
    assert idol in ("char-d", "char-e") and run(kit)["cheers"][0][1] == 99
    shown = screen.known[chosen[0]]
    assert [step for step, row in shown.items() if any(entry.type == 1 for entry in row.happenings)] == [99, 100]
    assert Counter(row.step for number in range(3) for row in screen.known[number].values()
                   if any(entry.type == 2 for entry in row.happenings)) == letters  # No announced letter is lost.
    screen.play(2)
    screen.save()
    screen.agrees()
    assert run(kit)["lines"][chosen[0]][3] - 98 * 113 == 2 * int(134 * 0.85 * 5)


def test_a_cheer_paid_with_new_letters_leaves_no_debt_on_the_screen(kit):
    start(kit)
    lucky(kit, 25, 50)
    kit.now += 50 * FAN
    screen = Screen(kit, kit.rpc("/api.Activity/LoadFanEvent").progress)
    assert screen.gauge >= 100
    screen.cheer()  # Before the first fan of the open screen, so nothing else is saved.
    progress = kit.rpc("/api.Activity/LoadFanEvent").progress
    assert progress.currentCheerPoint == screen.gauge and progress.characters[0].lastSavedActivityPoint == 0
    assert progress.newSpecialFansCount * 4 <= progress.currentCheerPoint


def test_a_cheer_goes_to_the_idol_with_the_most_fans_left(tmp_path):
    kit = JobKit(tmp_path, edit=lambda snapshot: (setattr(snapshot.characters[1], "activityExp", 10_000),
                                                  setattr(snapshot.characters[1], "activityLevel", 6),
                                                  setattr(snapshot.characters[1], "activityStamina", 1_180)))
    start(kit, items=[CANDY])
    set_seed(kit)
    kit.now += 50 * FAN
    screen = Screen(kit, kit.rpc("/api.Activity/LoadFanEvent").progress)
    assert screen.last == [100, 147, 100]
    while screen.gauge < 200:
        screen.play(1)
    screen.cheer()
    screen.cheer()
    assert [row[0] for row in run(kit)["cheers"]] == [1, 0]  # The second one skips the idol who is cheered already.
    assert len({row[2] for row in run(kit)["cheers"]} | set(IDOLS)) == 5


def test_a_fever_comes_once_for_all_three_idols(kit):
    screen = Screen(kit, start(kit).progress)
    screen.play(3)
    gauge = screen.gauge
    screen.use_fever()
    assert kit.item(FEVER) == 9 and screen.gauge == gauge + 100
    assert run(kit)["fever"] == [4, 4, 4]
    screen.agrees()
    screen.play(5, tapped=1.0, reduction=3_500)  # Tapped after one and a half seconds.
    screen.save()
    screen.agrees()
    assert screen.points[0] == 3 * 113 + 5 * 134 * 5
    screen.play(30)
    screen.save()
    screen.agrees()
    assert screen.points[0] == 3 * 113 + 5 * 670 + 20 * int(134 * 0.85 * 5) + 10 * 113
    kit.refused(FAILED, kit.rpc, "/api.Activity/SaveFanEvent", "66", useItemId=FEVER)
    assert kit.rpc("/api.Activity/LoadFanEvent").progress.usedSuperModeItem
    kit.refused(INVALID, kit.rpc, "/api.Activity/SaveFanEvent", "67", useItemId=WATCH)


def test_a_fever_also_helps_while_the_game_is_closed(kit):
    screen = Screen(kit, start(kit).progress)
    screen.use_fever()
    kit.now += 100 * FAN
    assert kit.ask("FinishFanEvent").activityPoint == 3 * (25 * int(134 * 0.85 * 5) + 75 * 113)


def test_the_three_items_of_the_start(kit):
    progress = start(kit, items=[JELLY, CANDY, SWEETS]).progress
    assert [kit.item(item) for item in (JELLY, CANDY, SWEETS)] == [9] * 3
    assert (progress.speedRate, progress.specialFanCheerPoint) == (2.0, 8)
    assert progress.characters[0].finishTime == NOON + 50 * FAN
    screen = Screen(kit, progress)
    screen.play(40)
    screen.save()
    screen.agrees()
    kit.now += 60 * FAN // 2
    reply = kit.ask("FinishFanEvent")
    assert reply.activityPoint == 300 * 113 and RANKS[reply.rankType] == "C"
    assert paid(reply) == {14: 1_496, PIECES: 28_406, POWDER: 138, TICKET: 42, "item-quest_contest_ticket": 2,
                           "item-gacha_ticket_piece": 4}  # All items twice, but no experience.


# ---- Results that cannot be --------------------------------------------------------------------------------

def result(steps, points=100, reduction=0, idol="char-a"):
    return [{"characterId": idol, "stepResults": [
        {"step": step, "activityPoint": points, "reductionMilliSeconds": reduction} for step in steps]}]


@pytest.mark.parametrize("fields,code", [
    ({"characterResults": result([1], idol="char-d")}, INVALID), ({"characterResults": result([1]) + result([2])}, INVALID),
    ({"characterResults": result([1, 3])}, INVALID), ({"characterResults": result([2, 1])}, INVALID),
    ({"characterResults": result([1], points=-1)}, INVALID), ({"characterResults": result([1], reduction=-1)}, INVALID),
    ({"characterResults": result([0, 1])}, FAILED), ({"characterResults": result([4, 5])}, FAILED),
    ({"characterResults": result(range(1, 20))}, FAILED), ({"characterResults": result(range(1, 102))}, FAILED),
    ({"useItemId": "none"}, INVALID), ({"useItemId": JELLY}, INVALID), ({"execCheer": True}, FAILED),
])
def test_impossible_results_are_refused(kit, fields, code):
    start(kit)
    kit.now += 50_000  # Ten fans of the open screen, or two of the closed one, and the tolerance of six.
    kit.refused(code, kit.rpc, "/api.Activity/SaveFanEvent", "5", **fields)
    kit.ask("SaveFanEvent", characterResults=result(range(1, 11)))
    kit.refused(FAILED, kit.rpc, "/api.Activity/SaveFanEvent", "6", characterResults=result(range(1, 11)))


def test_results_that_do_not_fit_send_the_game_home(kit):
    start(kit)
    app = kit.application()
    with pytest.raises(RpcFailure):
        kit.send(app, "/api.Activity/SaveFanEvent", characterResults=result([50]))
    assert dict(kit.error_metadata)["x-error-code"] == "3010"


def test_more_satisfaction_than_possible_is_cut(kit):
    start(kit)
    kit.now += 60_000
    kit.ask("SaveFanEvent", characterResults=result(range(1, 6), points=10 ** 6))
    assert run(kit)["lines"][0][2:4] == [5, 5 * 134]


def test_the_numbers_of_a_fetch_are_checked(kit):
    start(kit)
    for steps in ([], [1, 1], [1, 1, 1, 1], [1, 1, -1]):
        kit.refused(INVALID, kit.rpc, "/api.Activity/FetchFanEventSteps", steps=steps)
    reply = kit.rpc("/api.Activity/FetchFanEventSteps", steps=[95, 500, 1])
    assert all(row.step <= 100 for row in reply.characterSteps[0].steps) and not reply.characterSteps[1].steps


@pytest.mark.parametrize("change,code", [
    ({"activityFanEventId": "act-pro-01"}, INVALID), ({"activityFanEventId": PHOTOS}, FAILED),
    ({"itemIds": [JELLY, JELLY]}, INVALID), ({"itemIds": [FEVER]}, INVALID), ({"itemIds": ["none"]}, INVALID),
    (dressed(IDOLS[:2], outfit="live"), INVALID), (dressed(outfit="star"), INVALID),
])
def test_a_start_that_the_screen_does_not_offer_is_refused(kit, change, code):
    kit.refused(code, kit.rpc, "/api.Activity/StartFanEvent", "1", **{
        "activityFanEventId": SHAKE, **dressed(outfit="live"), **change})


def test_every_idol_needs_the_stamina_of_the_level(tmp_path):
    kit = JobKit(tmp_path, edit=lambda snapshot: setattr(snapshot.characters[2], "activityStamina", 599))
    kit.refused(FAILED, start, kit)
    kit.now += 44_000
    assert [row.maxStep for row in start(kit).progress.characters] == [100, 100, 75]
    # As captured, the time moves by whole points and not to the start.
    assert (kit.idol("char-c").activityStamina, kit.idol("char-c").staminaUpdatedTime) == (600, NOON + 30_000)
    kit.refused(FAILED, start, kit)
    kit.refused(FAILED, kit.ask, "StartPromotion", activityPromotionId="act-pro-01", **dressed())
    assert kit.badge() == (True, kit.now + 100 * FAN)  # The slowest idol decides.


# ---- Repeats, clocks and accounts ------------------------------------------------------------------------

def test_a_repeated_request_counts_once(kit):
    start(kit)
    set_seed(kit, 5)
    kit.now += 60_000
    fields = {"characterResults": result(range(1, 6)), "useItemId": FEVER}
    first = kit.ask("SaveFanEvent", request_id="40", **fields)
    before = kit.dump()
    assert kit.rpc("/api.Activity/SaveFanEvent", "40", **fields) == first and kit.dump() == before and kit.item(FEVER) == 9
    kit.refused(INVALID, kit.rpc, "/api.Activity/SaveFanEvent", "40", execCheer=True)
    kit.now += 100 * FAN
    last = kit.ask("FinishFanEvent", request_id="41")
    before = kit.dump()
    assert kit.rpc("/api.Activity/FinishFanEvent", "41") == last and kit.dump() == before
    kit.refused(FAILED, kit.rpc, "/api.Activity/FinishFanEvent", "42")
    kit.refused(FAILED, kit.rpc, "/api.Activity/LoadFanEvent")


def test_a_clock_that_moves_back_stops_the_event(kit):
    start(kit)
    kit.now += 30 * FAN
    screen = Screen(kit, kit.rpc("/api.Activity/LoadFanEvent").progress)
    screen.play(10)
    points = [line[3] for line in run(kit)["lines"]]
    kit.now -= DAY
    kit.login()
    assert [line[3] for line in run(kit)["lines"]] == points
    assert kit.badge() == (True, kit.now + 60 * FAN) == (True, run(kit)["finish"])
    kit.refused(FAILED, kit.rpc, "/api.Activity/FinishFanEvent", "9")
    screen = Screen(kit, kit.rpc("/api.Activity/LoadFanEvent").progress)
    assert screen.step == [40] * 3
    screen.play(60)
    screen.save()
    assert kit.ask("FinishFanEvent").activityPoint == 300 * 113


def test_core_fans_stay_within_the_fans_and_the_limit_of_the_level(tmp_path):
    def fans(snapshot):
        for row, (light, middle, heavy) in zip(snapshot.characters, ((10_000, 0, 0), (0, 0, 0), (30, 900, 100))):
            row.lightFanAmount, row.middleFanAmount, row.heavyFanAmount = light, middle, heavy
    kit = JobKit(tmp_path, edit=fans)
    start(kit)
    kit.now += 100 * FAN
    reply = kit.ask("FinishFanEvent")
    moved = 181 * reply.activityPoint // 84_000
    many, nobody, loyal = ([getattr(kit.idol(idol), name + "FanAmount") for name in ("light", "middle", "heavy")] for idol in IDOLS)
    assert many == [10_000 - moved, moved - moved * 380 // 1000, moved * 380 // 1000] and nobody == [0, 0, 0]
    assert loyal == [30, 900, 100]  # (900 + 2 x 100) of 2 x 1,030 is already above the half that level 1 allows.
    assert kit.idol().audienceCandidateAmount == sum((many[0] * 50 // 1000, many[1] * 200 // 1000, many[2] * 500 // 1000))


def test_the_best_result_is_kept_for_each_event(kit):
    def one(points_wanted):
        kit.mutate(lambda tx: [setattr(row, "activityStamina", points_wanted) for row in tx.snapshot.characters], path=LOGIN)
        start(kit)
        kit.now += DAY
        return kit.ask("FinishFanEvent").activityPoint
    empty = kit.rpc("/api.Activity/GetFanEventRanking", activityFanEventId=SHAKE)
    assert not empty.rankInfos and not empty.selfRank
    good = one(800)
    best = kit.snapshot().activityFanEventProgress
    assert RANKS[best.bestScoreRankType] == "C"
    kit.now -= DAY  # So that nobody has rested in between.
    assert one(720) < good and kit.snapshot().activityFanEventProgress == best
    before = kit.dump()
    reply = kit.rpc("/api.Activity/GetFanEventRanking", activityFanEventId=SHAKE)
    assert kit.dump() == before and (reply.selfRank, reply.selfScore) == (1, good)
    assert [(row.rank, row.score, row.name, list(row.characterIds)) for row in reply.rankInfos] == [(1, good, "Tester", list(IDOLS))]
    assert not kit.rpc("/api.Activity/GetFanEventRanking", activityFanEventId=PHOTOS).rankInfos
    kit.refused(INVALID, kit.rpc, "/api.Activity/GetFanEventRanking", activityFanEventId="act-pro-01")


def test_letters_come_as_often_as_in_the_captures():
    letters = [len(fan_event.FanEvents._letters({"seed": seed}, seed % 3, 1, 100)) for seed in range(400)]
    assert 0.085 < sum(letters) / 40_000 < 0.095
    whole = fan_event.FanEvents._letters({"seed": 3}, 1, 1, 200)
    assert whole == [fan for first in range(1, 201, 7) for fan in fan_event.FanEvents._letters({"seed": 3}, 1, first, min(first + 6, 200))]


def test_a_start_and_an_end_are_reported(kit, monkeypatch):
    seen, real = [], FeatureTransaction.emit
    monkeypatch.setattr(FeatureTransaction, "emit", lambda tx, name, **values: (seen.append((name, values)),
                                                                              real(tx, name, **values)))
    start(kit)
    kit.now += DAY
    kit.ask("FinishFanEvent")
    assert seen == [("fan_event_start", {"character_ids": IDOLS}),
                    ("job_finish", {"job_id": SHAKE, "level": 1, "character_ids": IDOLS})]


def test_a_yell_raises_the_manager_experience(tmp_path):
    def cards(snapshot):
        for row in snapshot.cards[:2]:
            row.activityAbilityId, row.activityAbilityLevel = "yell-1002", 1
    kit = JobKit(tmp_path, edit=cards)
    start(kit)
    kit.now += DAY
    assert paid(kit.ask("FinishFanEvent"))[14] == 1_425 * 1_050 * 1_200 // 1_000_000


def test_a_photo_recipe_can_come_from_the_level_of_the_help_on(tmp_path):
    """The embedded original recipes, with a reward row as the masters have it."""
    names = ("photo-recipe-3-1-0001", "photo-recipe-4-1-0001", "photo-recipe-5-1-0001")
    from activity_kit import job_tables
    rewards = job_tables()["Reward"]
    rows = next(row for row in rewards if row["id"] == "rd-act-fan-01-lv3")["resources"]
    rewards += [{"id": "rd-act-fan-01-lv6", "resources": rows}, {"id": "rd-act-fan-01-lv6-view", "resources": rows + [
        {"resourceType": 27, "resourceId": name, "amount": 1} for name in names]}]
    kit = JobKit(tmp_path, areas=16, tables={"Reward": rewards})
    set_job(kit, SHAKE, 6)
    assert kit.home().fanEventInfo.fanEvents[0].fixedRewardId == "rd-act-fan-01-lv6-view"
    found = Counter()
    for number in range(8):
        kit.mutate(lambda tx: [setattr(row, "activityStamina", 1_000) for row in tx.snapshot.characters], path=LOGIN)
        start(kit, items=[SWEETS])
        set_seed(kit, number)
        kit.now += DAY
        found[sum(row.amount for row in kit.ask("FinishFanEvent").rewards if row.resourceType == 27)] += 1
        kit.now -= DAY
    assert set(found) == {0, 1, 2} and sum(row.amount for row in kit.snapshot().photoRecipes) == found[1] + 2 * found[2]


# ---- The tutorial and other accounts -----------------------------------------------------------------------

def test_the_tutorial_shows_an_event_that_is_not_real(tmp_path):
    kit = JobKit(tmp_path, areas=7)
    before = kit.dump()
    first = kit.rpc("/api.Tutorial/StartFanEvent").progress
    assert kit.dump() == before and kit.rpc("/api.Tutorial/StartFanEvent").progress == first
    assert [(row.characterId, row.costumeId, row.hairId, row.maxStep) for row in first.characters] == [
        (idol, f"cos-{idol[5:]}-live", f"hair-{idol[5:]}-live", 100) for idol in IDOLS]
    assert (first.activityFanEventId, first.activityFanEventLevel, first.speedRate, len(first.rankPatterns)) == (SHAKE, 1, 1.0, 25)
    assert not kit.home().fanEventInfo.HasField("activeFanEvent") and not kit.idol().inActivity
    kit.refused(FAILED, kit.rpc, "/api.Activity/LoadFanEvent")


def test_home_starts_the_tutorial_in_area_seven(tmp_path):
    server = Original(tmp_path)
    server.clear(6)
    steps = lambda: {row.tutorialType: row.step for row in server.snapshot().tutorials}
    server.clear(7)
    assert 3 not in steps() and 4 not in steps()  # Both wait for the player; nothing finishes them.
    progress = server.ask("/api.Tutorial/StartFanEvent").progress
    assert [(row.characterId, row.costumeId) for row in progress.characters] == [
        ("char-ktn", "cos-ktn-casl-00"), ("char-ngs", "cos-ngs-casl-00"), ("char-mei", "cos-mei-casl-00")]
    server.ask("/api.Tutorial/Progress", type=3, step=1)
    assert steps()[3] == 1


def test_an_imported_official_account_can_hold_an_event(tmp_path):
    for number, raw in enumerate(official_accounts()):
        server = Original(tmp_path / str(number), official=raw)
        server.ask(LOGIN)
        row = server.ask(HOME).fanEventInfo.fanEvents[0]
        assert row.level in (3, 4) and row.isUnlocked
        ready = [idol.characterId for idol in server.snapshot().characters if idol.activityStamina >= row.requiredStamina][:3]
        reply = server.ask("StartFanEvent", activityFanEventId=SHAKE, **server.outfits(ready, row.activityPerformanceId))
        screen = Screen(server_as_kit(server), reply.progress)
        screen.play(30, cheer=True)
        server.restart()
        server.now += DAY
        server.ask(LOGIN)
        assert server.ask("FinishFanEvent").rankType >= 2


def test_an_account_archive_takes_all_running_jobs_along(tmp_path):
    phone, tablet = tmp_path / "phone", tmp_path / "tablet"
    phone.mkdir()
    tablet.mkdir()
    server = Original(phone)
    server.clear(9)
    server.edit(lambda tx: [tx.snapshot.points.add(pointType=1, amount=60_000)] + [
        setattr(row, "activityStamina", 4) or setattr(row, "staminaUpdatedTime", server.now)
        for row in tx.snapshot.characters if row.characterId == "char-ktn"])
    server.ask("StartRefresh", activityRefreshId="act-ref-01", activityRefreshLevel=1, **server.outfits(("char-ktn",), "cafe"))
    idols, others = ("char-chs", "char-rei", "char-kkr"), ("char-rui", "char-yu", "char-smr")
    server.ask("StartFanEvent", activityFanEventId=SHAKE, **server.outfits(idols, "handshake-stage-1"))
    server.ask("StartPromotion", activityPromotionId="act-pro-02", **server.outfits(others, "pr_shooting"))
    server.now += HOUR
    manager = AccountManager(phone, schema=server.schema)
    revision = manager.command("accounts_status", {})["status"]["accounts"][0]["revision"]
    path = manager.command("accounts_export", {"mode": "normal", "profile": "player", "expected_revision": revision})["path"]
    shutil.copyfile(path, tablet / "incoming.zip")
    receiver = AccountManager(tablet, schema=server.schema)
    token = receiver.command("accounts_preview", {"path": str(tablet / "incoming.zip")})["token"]
    receiver.command("accounts_import", {"token": token, "mode": "normal", "profile": "player", "replace": False,
                                         "expected_revision": None})
    moved = Original(tablet, now=server.now - 40 * 60_000)  # Its clock is slow, but not behind the start.
    assert moved.snapshot() == server.snapshot()
    moved.ask(LOGIN)
    assert len(moved.context.document("activities")["runs"]) == 3
    assert moved.ask("LoadPromotion").progress.completedStep == 120
    moved.now += 7 * HOUR
    assert moved.ask("FinishFanEvent").activityPoint == 3 * 100 * 113
    assert moved.ask("FinishPromotion").totalSteps == 2_400
    moved.ask("FinishRefresh")
    assert not any(row.inActivity for row in moved.snapshot().characters)


def server_as_kit(server):
    """The screen talks to the whole server instead of the feature alone."""
    server.rpc = lambda path, request_id=None, **fields: server.ask(path, request_id, **fields)
    return server


def test_a_fan_event_record_must_make_sense(kit):
    start(kit)
    document = kit.context.document("activities")
    check_activities(document)
    check_activities({**document, "best": {SHAKE: [5, list(IDOLS)]}})
    good = document["runs"]["fan_event"]
    line = good["lines"][0]
    for key, value in (("lines", good["lines"][:2]), ("lines", [line[:5]] * 3), ("lines", [[800, 100, 101, 0, 1, 1]] * 3),
                       ("cheers", [[3, 1, "char-d"]]), ("cheers", [[0, 0, "char-d"]]), ("cheers", [[0, 1, ""]]), ("fever", [1, 1]),
                       ("fever", None), ("speed", 0), ("letter", 0), ("seed", "1"), ("sweets", 999)):
        with pytest.raises(ValueError):
            check_activities({**document, "runs": {"fan_event": {**good, key: value}}})
    for best in ([], {SHAKE: [1]}, {SHAKE: [-1, []]}, {SHAKE: [1, [""]]}):
        with pytest.raises(ValueError):
            check_activities({**document, "best": best})


def test_a_higher_area_opens_the_next_level(kit):
    set_job(kit, SHAKE, 3, 1_600)
    kit.mutate(lambda tx: clear(tx.snapshot, 11), path=LOGIN)
    start(kit)
    kit.now += HOUR
    level = kit.ask("FinishFanEvent").activityLevelProgress
    assert (level.after.level, level.after.exp, dict(level.nextLevelRequiredExpMap)) == (4, 800, {3: 1_700, 4: 2_000})
