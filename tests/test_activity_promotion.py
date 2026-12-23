"""Three idols promote in steps of ten seconds. One captured promotion must come out the same."""
from collections import Counter

import pytest

from activity_kit import (COINS, HOME, IDOLS, LOGIN, LONG_WATCH, WATCH, JobKit, Original, clear, dressed,
                          official_accounts)
from feature_kit import DAY, HOUR, NOON
from idoly_local import activity_promotion as promotion
from idoly_local import activity_tables as tables
from idoly_local.activity_common import Activities, check_activities
from idoly_local.rpc import RpcCode

FLYERS, PHOTOS, SHOWS = "act-pro-01", "act-pro-02", "act-pro-03"
FAILED, INVALID = RpcCode.FAILED_PRECONDITION, RpcCode.INVALID_ARGUMENT
STEP = 10_000
PIECES, TICKET = "item-card_enhance", "item-gacha_ticket_piece-area-01"


@pytest.fixture
def kit(tmp_path):
    return JobKit(tmp_path)


def start(kit, job=FLYERS, **outfits):
    return kit.ask("StartPromotion", activityPromotionId=job, **(outfits or dressed()))


def set_level(kit, job, level, exp=0):
    def change(tx):
        document = tx.context.feature(Activities).open(tx)
        document["levels"][job] = [level, exp]
        tx.store("activities", document)
    (kit.edit if isinstance(kit, Original) else lambda change: kit.mutate(change, path=LOGIN))(change)


def paid(reply):
    """The rewards of a reply by kind or identity."""
    return Counter({row.resourceId or row.resourceType: row.amount for row in reply.rewards})


def run(kit):
    return kit.context.document("activities")["runs"]["promotion"]


# ---- Home and the table ----------------------------------------------------------------------------------

def test_home_lists_all_three_promotions_as_captured(kit):
    set_level(kit, FLYERS, 6, 436)
    before = kit.dump()
    rows = kit.home().promotionInfo.promotions
    assert kit.dump() == before and [row.id for row in rows] == [FLYERS, PHOTOS, SHOWS]
    first, second, third = rows
    assert (first.name, first.subName, first.unlockConditionId, first.isUnlocked, first.activityPerformanceId, first.level,
            first.exp, first.nextLevelRequiredExp, first.requiredStamina, first.nextLevelUnlockConditionId,
            first.isNextLevelUnlocked, first.stepConsumptionStamina, first.stepRewardGold, first.stepRewardCardEnhanceItem,
            first.multiStepRewardId, first.maxFanAmount, first.subGenre) == (
        "宣伝", "チラシ配り", "cd-clear-area-main-003", True, "flyers", 6, 436, 2_500, 1, "cd-clear-area-main-006", True, 1,
        36, 25, "rd-act-pro-01-06", 8_000, "flyers")
    assert (second.activityPerformanceId, second.subGenre, second.stepRewardGold, second.stepRewardCardEnhanceItem,
            second.maxFanAmount, second.nextLevelRequiredExp) == ("pr_shooting", "pr-shooting", 54, 33, 14_000, 4_296)
    assert (third.name, third.subName, third.activityPerformanceId, third.multiStepRewardId) == (
        "出演", "番組配信", "video_distribution", "rd-act-pro-03-01")


def test_the_table_meets_every_known_row_and_never_falls(kit):
    shared = kit.context.feature(Activities)
    rows = {job.id: [promotion.Promotions._facts(job, level.number) for level in job.levels]
            for job in shared.jobs["promotion"].values()}
    # coins, pieces, manager EXP, EXP, fans, needed EXP
    assert rows[FLYERS][5][:6] == (36, 25, 5, 4, 8_000, 2_500) and rows[FLYERS][6][:6] == (45, 29, 6, 5, 11_000, 12_215)
    for job, (coins, pieces) in ((FLYERS, (470, 531)), (PHOTOS, (471, 534)), (SHOWS, (471, 534))):
        last = rows[job][-1]
        assert (last.coins, last.pieces, last.fans, last.next_exp, last.source) == (coins, pieces, 405_000, 0, tables.REPORTED)
        for low, high in zip(rows[job], rows[job][1:]):
            assert all(old <= new for old, new in zip(low[:5], high[:5])) and low.next_exp > 0
    assert sum(row.next_exp for row in rows[FLYERS][:5]) == 4_374
    # The captures cover three levels of the first job and one of each other. Everything else says that it is ours.
    sources = Counter(row.source for levels in rows.values() for row in levels)
    assert sources == {tables.CAPTURED: 5, tables.REPORTED: 3, tables.LOCAL: 177}


# ---- The captured promotion ------------------------------------------------------------------------------

def captured(tmp_path):
    """The three idols of the capture on the original masters: 1,256, 800 and 800 stamina at level 6 and 436 EXP."""
    server = Original(tmp_path)
    server.clear(9)
    idols = ("char-ski", "char-skr", "char-szk")

    def ready(tx):
        for row in tx.snapshot.characters:
            if row.characterId in idols:
                row.activityExp, row.activityLevel, row.activityStamina = (17_000, 7, 1_256) if row.characterId == idols[0] else (
                    0, 1, 800)
                row.staminaUpdatedTime = tx.now_ms
    server.edit(ready)
    set_level(server, FLYERS, 6, 436)
    server.ask("StartPromotion", activityPromotionId=FLYERS, characterIds=idols,
               costumeIds=[f"cos-{idol[5:]}-schl-00" for idol in idols], hairIds=[f"hair-{idol[5:]}-schl-00" for idol in idols])
    return server, idols


def test_the_captured_promotion_comes_out_the_same(tmp_path):
    server, idols = captured(tmp_path)
    minutes = server.snapshot().totalCount.activityPromotionMinutes
    server.now += 624 * STEP + STEP // 2  # The steps of the captured claim.
    before = server.ask("LoadPromotion").progress
    assert (before.completedStep, before.rewardGoldAmount, before.rewardCardEnhanceItemAmount) == (624, 22_464, 15_600)
    assert before.finishTime - before.startTime == 2_856 * STEP
    assert before.nextActivityLevelUpTime - before.startTime == 516 * STEP
    assert (before.stepRewardGold, before.stepRewardManagerExp, before.stepRewardActivityExp,
            before.stepRewardCharacterActivityExp, before.stepRewardCardEnhanceItem) == (36, 5, 4, 4, 25)
    assert [row.resourceId == TICKET for row in before.rewards] == [False, True] * 3
    reply = server.ask("ReceivePromotionReward")
    assert [(row.resourceType, row.resourceId, row.amount) for row in reply.rewards[:3]] == [
        (14, "", 3_120), (8, "", 22_464), (1, PIECES, 15_600)]  # The campaign of the capture doubled the pieces.
    level = reply.activityLevelProgress
    assert (level.maxActivityLevel, level.before.level, level.before.exp, level.after.level, level.after.exp) == (8, 6, 436, 7, 432)
    assert dict(level.nextLevelRequiredExpMap) == {6: 2_500, 7: 12_215} and not level.after.nextLevelLocked
    after = reply.progress
    assert (reply.completedStep, after.completedStep, after.activityPromotionLevel, after.activityPromotionSubName,
            after.activityPerformanceId, after.rewardGoldAmount) == (624, 624, 7, "イベントブース", "event-booth", 0)
    assert (after.startTime, after.finishTime) == (before.startTime, before.finishTime) and not after.rewards
    assert after.nextActivityLevelUpTime - after.startTime == 2_981 * STEP
    assert [(row.costumeId, row.hairId) for row in after.characters] == [
        (f"cos-{idol[5:]}-casl-01", f"hair-{idol[5:]}-casl-01") for idol in idols]
    rows = {row.characterId: row for row in server.snapshot().characters}
    assert [(rows[idol].activityStamina, rows[idol].activityLevel, rows[idol].lightFanAmount, rows[idol].audienceCandidateAmount,
             rows[idol].inActivity, rows[idol].staminaUpdatedTime) for idol in idols] == [
        (982, 8, 857, 42, True, server.now), (625, 3, 857, 42, True, server.now), (625, 3, 857, 42, True, server.now)]
    assert rows["char-ski"].activityExp == 19_496
    assert server.snapshot().totalCount.activityPromotionMinutes - minutes == 104
    # The next captured state is 2,232 steps later, at the whole end: 2,677 fans, the last captured number.
    server.now += 2_232 * STEP
    server.ask("FinishPromotion")
    rows = {row.characterId: row for row in server.snapshot().characters}
    assert {(rows[idol].activityStamina, rows[idol].lightFanAmount, rows[idol].inActivity) for idol in idols} == {(0, 2_677, False)}


def test_every_pool_of_the_original_masters_can_be_drawn(tmp_path):
    server = Original(tmp_path)
    server.clear(125)
    feature = server.context.feature(promotion.Promotions)
    for job in feature.shared.jobs["promotion"].values():
        for level in job.levels:
            found = [entry for _step, rewards in feature._rounds({
                "id": job.id, "level": level.number, "seed": 5, "yells": [0] * 5}, 0, 12 * 180) for entry in rewards]
            server.edit(lambda tx: server.context.grants.check(tx, found))
            kinds = Counter("riser" if "limit_break" in row.id else "ink" if "ink" in row.id else
                            "ticket" if row.id == TICKET else "other" for row in found)
            first, last = (12, 45) if job.id == FLYERS else (6, 40)
            assert kinds == Counter({"other": 12, "ticket": 12, "ink": 6 * (level.number >= first),
                                     "riser": 2 * (level.number >= last)}), (job.id, level.number)


# ---- Steps, claims and the end ---------------------------------------------------------------------------

def test_a_promotion_lasts_as_long_as_the_stamina_of_all_three(kit):
    reply = start(kit).progress
    assert (reply.startTime, reply.finishTime) == (NOON, NOON + 2_400 * STEP) and reply.completedStep == 0
    assert kit.badge() == (True, reply.finishTime) and kit.idol().inActivity and kit.idol().activityStamina == 800
    active = kit.home().promotionInfo.activePromotion
    assert (list(active.characterIds), active.level, active.finishTime) == (list(IDOLS), 1, reply.finishTime)
    assert len(kit.home().promotionInfo.promotions) == 3
    kit.now += 100 * STEP + 9_999
    kit.reopen()
    before = kit.dump()
    assert kit.rpc("/api.Activity/LoadPromotion").progress.completedStep == 100 and kit.dump() == before


def test_a_claim_pays_at_the_old_level_and_continues_at_the_new_one(kit):
    start(kit)
    assert kit.rpc("/api.Activity/LoadPromotion").progress.nextActivityLevelUpTime == NOON + 11 * STEP
    kit.now += 60 * STEP
    first = kit.ask("ReceivePromotionReward")
    assert paid(first) == {8: 60, PIECES: 240} and kit.coins() == COINS + 60  # Level 1 has no manager EXP.
    assert (first.progress.activityPromotionLevel, first.activityLevelProgress.after.exp) == (2, 49)
    kit.now += 60 * STEP
    second = kit.ask("ReceivePromotionReward")
    assert paid(second) == {14: 60, 8: 240, PIECES: 480} and second.progress.startTime == NOON
    assert [kit.idol(idol).activityExp for idol in IDOLS] == [60 + 120] * 3
    assert [kit.idol(idol).activityStamina for idol in IDOLS] == [760] * 3
    again = kit.ask("ReceivePromotionReward")
    assert not again.rewards and again.completedStep == 120 and again.progress.activityPromotionId == FLYERS


def test_an_early_end_keeps_the_rest_of_the_stamina(kit):
    start(kit)
    kit.now += 361 * STEP + 5_000
    kit.ask("ReceivePromotionReward")
    kit.now += 5_000 + STEP
    reply = kit.ask("FinishPromotion")
    assert reply.totalSteps == 363 and [row.characterId for row in reply.characters] == list(IDOLS)
    assert paid(reply)[8] == 8 and reply.HasField("activityLevelProgress")  # Two steps of level 2.
    assert [kit.idol(idol).activityStamina for idol in IDOLS] == [679] * 3
    assert not kit.idol().inActivity and kit.idol().staminaUpdatedTime == kit.now
    assert kit.snapshot().totalCount.activityPromotionMinutes == 60 and kit.badge() == (False, 0)
    kit.now += 10 * 30_000
    start(kit)
    assert run(kit)["stamina"] == [689] * 3


def test_a_finished_promotion_waits_and_pays_every_step(kit):
    start(kit)
    kit.now += 2_400 * STEP + 5 * DAY
    kit.login()
    assert kit.idol().inActivity and kit.idol().activityStamina == 800
    reply = kit.ask("FinishPromotion")
    assert (reply.totalSteps, paid(reply)[8]) == (2_400, 2_400)
    assert [kit.idol(idol).activityStamina for idol in IDOLS] == [0] * 3 and kit.idol().staminaUpdatedTime == kit.now
    assert kit.snapshot().totalCount.activityPromotionMinutes == 400
    level = reply.activityLevelProgress  # 2,400 EXP open the levels up to 4 with 1,089 EXP left.
    assert (level.after.level, level.after.exp, dict(level.nextLevelRequiredExpMap)) == (4, 1_089, {1: 11, 2: 400, 3: 900, 4: 1_350})


def test_the_end_may_come_two_seconds_early(kit):
    start(kit)
    kit.now += 2_400 * STEP - 1_999
    assert kit.ask("FinishPromotion").totalSteps == 2_400


def test_the_stamina_of_unequal_idols_falls_in_proportion():
    assert promotion._shares([1_256, 800, 800], 624) == [274, 175, 175]
    for stamina in ([1, 1, 1], [1_256, 800, 800], [7, 0, 5_000], [3, 3, 1]):
        for steps in range(0, sum(stamina) + 1, max(sum(stamina) // 50, 1)):
            shares = promotion._shares(stamina, steps)
            assert sum(shares) == steps and all(0 <= share <= row for share, row in zip(shares, stamina))
    assert promotion._shares([7, 0, 5_000], 5_007) == [7, 0, 5_000]


# ---- Rounds, yells and fans ------------------------------------------------------------------------------

def test_the_screen_the_claim_and_a_restart_agree_about_the_drops(kit):
    start(kit)
    kit.now += 100 * STEP
    seen = Counter()
    for step in range(100, 560, 10):
        for row in kit.rpc("/api.Activity/FetchPromotionSteps", step=step).steps:
            assert step <= row.step < step + 10 and (row.step + 1) % 180 == 0
            seen.update({reward.resourceId: reward.amount for reward in row.rewards})
    kit.now += 440 * STEP
    kit.reopen()
    shown = Counter()
    for reward in kit.rpc("/api.Activity/LoadPromotion").progress.rewards:
        shown[reward.resourceId] += reward.amount
    claimed = paid(kit.ask("ReceivePromotionReward"))
    assert seen == shown == Counter({key: value for key, value in claimed.items() if key not in (8, 14, PIECES)})
    assert 3 <= shown[TICKET] <= 6 and sum(shown.values()) == shown[TICKET] + 3


def test_a_round_is_paid_once_however_often_one_claims(tmp_path):
    totals = []
    for number, parts in enumerate(((720,), (179, 1, 180, 360), (90,) * 8)):
        kit = JobKit(tmp_path / str(number))
        start(kit)

        def seed(tx):
            document = tx.load("activities")
            document["runs"]["promotion"]["seed"] = 42
            tx.store("activities", document)
        kit.mutate(seed, path=LOGIN)
        got = Counter()
        for part in parts:
            kit.now += part * STEP
            got.update({key: amount for key, amount in paid(kit.ask("ReceivePromotionReward")).items() if isinstance(key, str)
                        and key != PIECES})
        totals.append(got[TICKET])
        assert sum(got.values()) - got[TICKET] == 4
    assert len(set(totals)) == 1  # The tickets are the same on all levels here.


def test_ink_and_risers_come_with_their_levels():
    draws = [promotion._draws(7, 3) for _again in range(2)]
    assert [draws[0](1_000) for _ in range(5)] == [draws[1](1_000) for _ in range(5)]
    assert Counter(promotion._more(0, promotion._draws(1, number)) for number in range(50)) == {1: 50}
    assert Counter(promotion._more(2_000, promotion._draws(1, number)) for number in range(50)) == {3: 50}
    half = Counter(promotion._more(500, promotion._draws(1, number)) for number in range(2_000))
    assert set(half) == {1, 2} and 900 < half[2] < 1_100


def test_yells_raise_coins_manager_experience_and_accessories(tmp_path):
    def cards(snapshot):
        for row, kind in zip(snapshot.cards, (2001, 2002, 2002, 2003)):
            row.activityAbilityId, row.activityAbilityLevel = f"yell-{kind}", 1
    kit = JobKit(tmp_path, edit=cards)
    set_level(kit, FLYERS, 6)
    start(kit)
    assert run(kit)["yells"] == [100, 200, 100, 0, 0]
    kit.now += 100 * STEP
    shown = kit.rpc("/api.Activity/LoadPromotion").progress
    assert (shown.stepRewardGold, shown.stepRewardManagerExp, shown.stepRewardCardEnhanceItem) == (43, 5, 25)
    assert shown.rewardGoldAmount == 4_320
    assert paid(kit.ask("ReceivePromotionReward")) == {14: 550, 8: 4_320, PIECES: 2_500}


def test_fans_grow_to_the_limit_of_the_level_and_no_further(tmp_path):
    def famous(snapshot):
        snapshot.characters[1].lightFanAmount, snapshot.characters[1].heavyFanAmount = 995, 5
        snapshot.characters[2].middleFanAmount = 5_000
    kit = JobKit(tmp_path, edit=famous)
    start(kit)
    kit.now += 600 * STEP
    kit.ask("ReceivePromotionReward")
    new, known, famous = (kit.idol(idol) for idol in IDOLS)
    assert 100 < new.lightFanAmount < 110 and not new.middleFanAmount
    assert new.audienceCandidateAmount == 10  # The original least audience.
    assert (known.lightFanAmount, known.heavyFanAmount, known.audienceCandidateAmount) == (995, 5, 51)
    assert (famous.lightFanAmount, famous.middleFanAmount) == (0, 5_000)

    class Row:
        middleFanAmount = heavyFanAmount = 0

        def __init__(self, fans):
            self.lightFanAmount = fans
    assert promotion._new_fans(Row(0), 8_000, 624) == 857 and promotion._new_fans(Row(857), 11_000, 2_232) == 1_820
    assert promotion._new_fans(Row(0), 8_000, 10 ** 9) == 8_000 and promotion._new_fans(Row(5), 8_000, 0) == 0
    fans = 0
    for _claim in range(40):
        fans += promotion._new_fans(Row(fans), 8_000, 100)
    assert abs(fans - promotion._new_fans(Row(0), 8_000, 4_000)) < 20  # Claiming often changes next to nothing.


# ---- Watches ---------------------------------------------------------------------------------------------

def test_watches_bring_the_steps_of_their_time(kit):
    start(kit)
    kit.now += 60 * STEP
    reply = kit.ask("UsePromotionItem", itemId=WATCH, amount=2).progress
    assert reply.completedStep == 60 + 1_440 and reply.startTime == NOON - 4 * HOUR and kit.item(WATCH) == 8
    assert reply.finishTime - reply.startTime == 2_400 * STEP and kit.badge() == (True, reply.finishTime)
    done = kit.ask("UsePromotionItem", itemId=LONG_WATCH, amount=3).progress  # 900 steps are left, 3,600 fit in one.
    assert (done.completedStep, done.finishTime) == (2_400, kit.now) and kit.item(LONG_WATCH) == 9
    assert kit.ask("UsePromotionItem", itemId=WATCH, amount=1).progress == done and kit.item(WATCH) == 8
    assert paid(kit.ask("FinishPromotion"))[8] == 2_400


@pytest.mark.parametrize("fields", [{"itemId": WATCH}, {"itemId": WATCH, "amount": -1}, {"amount": 1},
                                    {"itemId": "item-act_refresh_shorten", "amount": 1}, {"itemId": "none", "amount": 1}])
def test_other_items_do_not_shorten_a_promotion(kit, fields):
    start(kit)
    kit.refused(INVALID, kit.rpc, "/api.Activity/UsePromotionItem", "1", **fields)


# ---- Refusals, repeats and clocks ------------------------------------------------------------------------

@pytest.mark.parametrize("change,code", [
    ({"activityPromotionId": "act-ref-01"}, INVALID), ({"activityPromotionId": ""}, INVALID),
    (dressed(IDOLS[:2]), INVALID), (dressed((*IDOLS, "char-d")), INVALID), (dressed(("char-a", "char-b", "char-new")), INVALID),
    (dressed(outfit="star"), INVALID),  # Nobody hands out flyers in a swimsuit.
])
def test_a_start_that_the_screen_does_not_offer_is_refused(kit, change, code):
    kit.refused(code, kit.rpc, "/api.Activity/StartPromotion", "1", **{"activityPromotionId": FLYERS, **dressed(), **change})


def test_a_start_needs_stamina_free_idols_and_an_open_job(tmp_path):
    kit = JobKit(tmp_path / "tired", edit=lambda snapshot: setattr(snapshot.characters[1], "activityStamina", 0))
    kit.refused(FAILED, start, kit)
    kit.now += 30_000
    assert start(kit).progress.finishTime == kit.now + 1_601 * STEP  # One point has come back to her; the others are full.
    kit.refused(FAILED, start, kit, job=PHOTOS, **dressed(("char-d", "char-e", "char-a")))
    closed = JobKit(tmp_path / "closed", areas=6)
    closed.refused(FAILED, start, closed, job=PHOTOS)
    for path in ("LoadPromotion", "FetchPromotionSteps", "ReceivePromotionReward", "FinishPromotion"):
        closed.refused(FAILED, closed.rpc, "/api.Activity/" + path, "5")


def test_an_idol_with_another_job_cannot_come(kit):
    kit.mutate(lambda tx: setattr(tx.snapshot.characters[0], "activityStamina", 4), path=LOGIN)
    kit.ask("StartRefresh", activityRefreshId="act-ref-01", activityRefreshLevel=1, **dressed(IDOLS[:1]))
    kit.refused(FAILED, start, kit)
    start(kit, **dressed(("char-b", "char-c", "char-d")))  # Two jobs of different kinds run side by side.
    ends = kit.context.document("activities")["runs"]
    assert kit.badge() == (True, min(row["finish"] for row in ends.values())) == (True, ends["refresh"]["finish"])
    kit.now += 2 * HOUR
    kit.ask("FinishRefresh")
    assert kit.badge() == (True, ends["promotion"]["finish"]) and not kit.idol().inActivity and kit.idol("char-b").inActivity


def test_a_repeated_request_pays_once(kit):
    start(kit)
    kit.now += 200 * STEP
    first = kit.ask("ReceivePromotionReward", request_id="50")
    kit.now += 200 * STEP
    kit.reopen()
    before = kit.dump()
    assert kit.rpc("/api.Activity/ReceivePromotionReward", "50") == first and kit.dump() == before
    last = kit.ask("FinishPromotion", request_id="51")
    before = kit.dump()
    assert kit.rpc("/api.Activity/FinishPromotion", "51") == last and kit.dump() == before
    kit.refused(FAILED, kit.rpc, "/api.Activity/FinishPromotion", "52")
    kit.refused(INVALID, kit.rpc, "/api.Activity/FinishPromotion", None)


def test_a_clock_that_moves_back_never_pays_a_step_again(kit):
    start(kit)
    kit.now += 300 * STEP
    kit.ask("ReceivePromotionReward")
    coins, fans, exp = kit.coins(), kit.idol().lightFanAmount, kit.idol().activityExp
    kit.now -= 200 * STEP
    shown = kit.rpc("/api.Activity/LoadPromotion").progress
    assert shown.completedStep == 300 and not shown.rewardGoldAmount and not shown.rewards
    assert not kit.ask("ReceivePromotionReward").rewards
    kit.now -= DAY
    kit.login()
    assert not kit.ask("ReceivePromotionReward").rewards
    assert (kit.coins(), kit.idol().lightFanAmount, kit.idol().activityExp) == (coins, fans, exp)
    kit.now += 50 * STEP
    reply = kit.ask("ReceivePromotionReward")
    assert reply.completedStep == 350 and paid(reply)[8] == 50 * 4  # The job goes on where it was.
    assert kit.context.document("activities")["runs"]["promotion"]["finish"] - kit.now == 2_050 * STEP


def test_a_full_inventory_does_not_keep_the_idols_at_work(tmp_path):
    def full(snapshot):
        snapshot.points[0].amount = 10 ** 12 - 5
        next(row for row in snapshot.items if row.itemId == TICKET).amount = 1_000_000
    kit = JobKit(tmp_path, edit=full)
    start(kit)
    kit.now += 400 * STEP
    reply = kit.ask("FinishPromotion")
    assert kit.coins() == 10 ** 12 and paid(reply)[8] == 5 and TICKET not in paid(reply)
    assert not kit.idol().inActivity


# ---- The tutorial ----------------------------------------------------------------------------------------

def test_the_tutorial_pays_the_original_amounts_once_and_closes_itself(tmp_path):
    kit = JobKit(tmp_path, areas=3)
    reply = kit.ask("/api.Tutorial/ReceivePromotionReward", request_id="7")
    assert paid(reply) == {8: 720, PIECES: 2_880} and kit.coins() == COINS + 720
    level = reply.activityLevelProgress
    assert (level.before.level, level.before.exp, level.after.level, level.after.exp) == (1, 0, 1, 10)
    assert [(kit.idol(idol).lightFanAmount, kit.idol(idol).activityExp, kit.idol(idol).audienceCandidateAmount)
            for idol in IDOLS] == [(10, 10, 10)] * 3 and not kit.idol("char-d").lightFanAmount
    assert [(row.tutorialType, row.step) for row in kit.snapshot().tutorials if row.tutorialType == 4] == [(4, 120)]
    assert kit.context.document("activities")["levels"][FLYERS] == [1, 10] and not kit.context.document("activities")["runs"]
    before = kit.dump()
    assert kit.rpc("/api.Tutorial/ReceivePromotionReward", "7") == reply and kit.dump() == before
    kit.refused(FAILED, kit.rpc, "/api.Tutorial/ReceivePromotionReward", "8")
    start(kit)
    assert kit.rpc("/api.Activity/LoadPromotion").progress.nextActivityLevelUpTime == NOON + STEP


def test_the_tutorial_waits_for_its_area(tmp_path):
    kit = JobKit(tmp_path, areas=2)
    kit.refused(FAILED, kit.rpc, "/api.Tutorial/ReceivePromotionReward", "7")


def test_home_starts_the_tutorial_again_until_its_reward_is_received(tmp_path):
    server = Original(tmp_path)
    server.clear(3)
    server.ask(LOGIN)
    steps = lambda: {row.tutorialType: row.step for row in server.snapshot().tutorials}
    assert 4 not in steps()
    server.restart()
    server.ask(LOGIN)
    assert 4 not in steps() and server.ask(HOME).promotionInfo.promotions[0].isUnlocked
    server.ask("/api.Tutorial/ReceivePromotionReward")
    server.ask("/api.Tutorial/Progress", type=4, step=1)  # The last page still reports itself.
    assert steps()[4] == 120


# ---- Accounts --------------------------------------------------------------------------------------------

def test_an_imported_official_account_can_promote(tmp_path):
    for number, raw in enumerate(official_accounts()):
        server = Original(tmp_path / str(number), official=raw)
        server.ask(LOGIN)
        rows = {row.id: row for row in server.ask(HOME).promotionInfo.promotions}
        areas = sum(row.clearQuestCount >= 20 for row in server.snapshot().areas)
        assert rows[FLYERS].level == (8 if areas < 10 else 9) and rows[PHOTOS].level == 2  # The highest open levels.
        ready = [row.characterId for row in server.snapshot().characters if row.activityStamina > 100][:3]
        stage = rows[FLYERS].activityPerformanceId
        server.ask("StartPromotion", activityPromotionId=FLYERS, **server.outfits(ready, stage))
        server.now += 500 * STEP
        server.ask("ReceivePromotionReward")
        server.restart()
        server.now += 2 * DAY
        server.ask(LOGIN)
        assert server.ask("FinishPromotion").totalSteps > 500


def test_a_promotion_record_must_make_sense(kit):
    start(kit)
    document = kit.context.document("activities")
    check_activities(document)
    good = document["runs"]["promotion"]
    for key, value in (("claimed", 2_401), ("steps", 2_399), ("stamina", [800, 800]), ("yells", [0] * 4), ("seed", -1),
                       ("claimed", -1), ("steps", 0), ("stamina", [800, 800, -1])):
        with pytest.raises(ValueError):
            check_activities({**document, "runs": {"promotion": {**good, key: value}}})


def test_a_higher_area_opens_a_kept_level_at_the_next_claim(tmp_path):
    kit = JobKit(tmp_path, areas=5)
    set_level(kit, FLYERS, 6, 2_400)
    start(kit)
    kit.now += 100 * STEP
    level = kit.ask("ReceivePromotionReward")
    assert (level.activityLevelProgress.after.exp, level.activityLevelProgress.after.nextLevelLocked) == (2_500, True)
    assert not level.progress.nextActivityLevelUpTime
    kit.mutate(lambda tx: clear(tx.snapshot, 6), path=LOGIN)
    assert kit.rpc("/api.Activity/LoadPromotion").progress.nextActivityLevelUpTime == NOON + 100 * STEP
    reply = kit.ask("ReceivePromotionReward")
    assert reply.progress.activityPromotionLevel == 7 and not reply.rewards
    # A casual outfit fits the event booth, so nobody changes.
    assert [row.costumeId for row in reply.progress.characters] == [f"cos-{idol[5:]}-day" for idol in IDOLS]
