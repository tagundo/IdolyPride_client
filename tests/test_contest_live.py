"""High-score lives: passes only for a clear, several plays at once, ranks, the best run and the ranking of one."""
import random

import pytest

from idoly_local import contest_live
from idoly_local.client_errors import ClientError
from idoly_local.contest_live import ContestLives, check_best
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import State
from feature_kit import DAY, assert_reply_covers_changes, quiet
from main_live_kit import IDOLS, NOW, QUESTS, call, change, current, dump, game, provider, restart, rewrite
from test_photo_account_zip import Device

FIRST, SECOND, THIRD, OVER = "contest-1", "contest-2", "contest-3", "contest-over"
TOP, LIST, RANKING, RESULT = ("/api.Quest/" + name for name in ("Top", "ListContest", "ListContestRanking", "GetRankingLiveResult"))
S_PLUS, S, A, B, C, D = 6, 5, 4, 3, 2, 1


@pytest.fixture
def contest(game):
    """The account after area 1 with 50 passes, and a score of S+2."""
    def edit(snapshot):
        snapshot.areas.add(areaId="area-main-001", clearQuestCount=3, lastClearedTime=NOW - 9 * DAY)
        for quest in QUESTS:
            snapshot.quests.add(questId=quest, lastClearedTime=NOW - 9 * DAY)
        snapshot.items.add(itemId="pass-score", amount=50)
    change(game, edit)
    game.engine.score = 2500
    game.app = game.kit.application(experimental_main_live=True, live_engine=game.engine)
    return game


def send(game, path, **fields):
    return game.kit.send(game.app, path, **fields)


def refused(game, code, detail, identity="999", **values):
    before, calls = dump(game), len(game.engine.calls)
    with pytest.raises(RpcFailure) as failure:
        call(game, identity, **values)
    assert failure.value.code == code and detail in failure.value.details, failure.value
    assert dump(game) == before and len(game.engine.calls) == calls


def passes(game):
    return next(row.amount for row in current(game).items if row.itemId == "pass-score")


def paid(rewards):
    return [(row.resourceId, row.amountI64) for row in rewards]


def song(game, quest=FIRST):
    return next(row for row in current(game).quests if row.questId == quest)


def open_area_4(game):
    change(game, lambda snapshot: snapshot.areas.add(areaId="area-main-004", clearQuestCount=1, lastClearedTime=NOW - DAY))
    change(game, lambda snapshot: snapshot.quests.add(questId="qt-main-1-004-01", lastClearedTime=NOW - DAY))


def test_several_passes_multiply_the_rewards_of_one_calculated_live(contest, monkeypatch):
    monkeypatch.setattr("idoly_local.grants.random.SystemRandom.randrange", lambda self, end: 0, raising=False)
    before = current(contest)
    reply, after = call(contest, questId=FIRST, playCount=3), current(contest)
    assert len(contest.engine.calls) == 1 and reply.result.cleared and passes(contest) == 47
    assert (reply.rankType, reply.rankPlus, reply.highestScore, reply.highestRank) == (S_PLUS, 2, 2500, 0)
    assert paid(reply.reward.clearRewards) == [("", 180), ("item-card_enhance", 9), ("extra", 3)]
    assert paid(reply.reward.scoreRankRewards) == [("", 150)]
    # The master names stones for the first place. There is nobody to compete with, so nobody wins them.
    assert not reply.reward.achievedRankRewards and not reply.reward.scoreRankAdditionalRewards
    assert after.balance == before.balance and after.points[0].amount == before.points[0].amount + 330
    row = song(contest)
    assert (row.dailyClearCount, row.lastClearedTime, row.highestScore, row.highestScoreTime) == (3, NOW, 2500, NOW)
    assert (row.currentRankingSeasonID, row.currentRankingHighestScore, row.currentRankingHighestScoreTime) == ("season-2", 2500, NOW)
    assert (row.highestRank, row.currentRankingHighestRank, row.highestScoreRank) == (0, 0, 0)
    assert [(area.clearQuestCount, area.dailyClearCount) for area in after.areas if area.areaId == "contest"] == [(1, 3)]
    assert {music.masteryPoint for music in after.characterMusics} == {3} and after.cards == before.cards
    assert_reply_covers_changes(before, after, reply)
    settled = dump(contest)
    assert call(contest, questId=FIRST, playCount=3) == reply and dump(contest) == settled
    restart(contest)
    assert call(contest, questId=FIRST, playCount=3) == reply and dump(contest) == settled


def test_a_live_below_the_goal_costs_no_pass_and_every_clear_does(contest):
    call(contest, questId=FIRST)
    contest.engine.score, before = 999, (contest.state.snapshot("player"), contest.kit.context.document("contest"))
    lost = call(contest, "2", questId=FIRST, playCount=49)
    assert not lost.result.cleared and (lost.rankType, lost.rankPlus) == (D, 0) and not lost.reward.ListFields()
    assert (contest.state.snapshot("player"), contest.kit.context.document("contest")) == before
    contest.engine.score = 1000
    for number in range(3, 6):
        assert paid(call(contest, str(number), questId=FIRST).reward.clearRewards)[0] == ("", 60)
    assert passes(contest) == 46
    # A pass that is already spent cannot start a live, although a loss would cost nothing.
    refused(contest, RpcCode.FAILED_PRECONDITION, "not enough high-score passes", questId=FIRST, playCount=47)
    call(contest, "6", questId=FIRST, playCount=46)
    assert passes(contest) == 0
    refused(contest, RpcCode.FAILED_PRECONDITION, "not enough high-score passes", questId=FIRST)
    change(contest, lambda snapshot: setattr(snapshot.items[-1], "amount", 500))
    refused(contest, RpcCode.FAILED_PRECONDITION, "too many plays", questId=FIRST, playCount=101)


@pytest.mark.parametrize("score,rank,plus,extra", (
    (1000, C, 0, []), (1099, C, 0, []), (1100, B, 0, [30]), (1200, A, 0, [40]), (1300, S, 0, [50]), (1499, S, 0, [50]),
    (1500, S_PLUS, 1, [50]), (1999, S_PLUS, 1, [50]), (2000, S_PLUS, 2, [50]), (3000, S_PLUS, 3, [50]),
    (5000, S_PLUS, 4, [50]), (9999, S_PLUS, 4, [50]), (10000, S_PLUS, 5, [50]), (990000, S_PLUS, 5, [50])))
def test_the_ranks_have_their_own_steps_and_only_the_reached_one_pays(contest, score, rank, plus, extra):
    contest.engine.score = score
    reply = call(contest, questId=FIRST)
    assert (reply.rankType, reply.rankPlus) == (rank, plus) and len(reply.rankPatterns) == 10
    assert next((row.rankType, row.plus) for row in reply.rankPatterns if score >= row.thresholdScore) == (rank, plus)
    assert [amount for _identity, amount in paid(reply.reward.scoreRankRewards)] == extra
    shown = next(row for row in send(contest, LIST).area.quests if row.questId == FIRST)
    assert (shown.rankType, shown.plus, shown.highestScore, shown.cleared) == (rank, plus, score, True)


def test_scores_near_two_official_results_have_their_official_ranks():
    live = lambda goal: contest_live.ContestLive({"id": "x"}, {}, goal, 0)
    assert live(71000).rank(770000) == (S_PLUS, 5) and live(249000).rank(410000) == (S_PLUS, 1)


def test_the_extra_item_comes_with_one_play_in_ten_and_a_retry_keeps_the_draw(contest, monkeypatch):
    source = random.Random(4)
    monkeypatch.setattr("idoly_local.grants.random.SystemRandom.randrange", lambda self, end: source.randrange(end), raising=False)
    change(contest, lambda snapshot: setattr(snapshot.items[-1], "amount", 10_000))
    replies = [call(contest, str(number), questId=FIRST, playCount=100) for number in range(1, 21)]
    extras = [dict(paid(reply.reward.clearRewards)).get("extra", 0) for reply in replies]
    assert 160 < sum(extras) < 240 and len(set(extras)) > 5
    assert call(contest, "20", questId=FIRST, playCount=100) == replies[-1]


def test_songs_show_and_open_by_their_conditions(contest):
    rows = lambda: [(row.questId, row.isPlayable, row.cleared) for row in send(contest, LIST).area.quests]
    assert rows() == [(SECOND, False, False), (FIRST, True, False)]
    for quest in (SECOND, THIRD, OVER):
        refused(contest, RpcCode.FAILED_PRECONDITION, "not open yet", questId=quest)
    open_area_4(contest)
    call(contest, questId=SECOND)
    # The third song shows after a clear of the second, and a cleared song stays playable.
    assert rows() == [(SECOND, True, True), (FIRST, True, False), (THIRD, True, False)]
    assert call(contest, "2", questId=THIRD).result.cleared and call(contest, "3", questId=SECOND).result.cleared


def test_the_total_is_the_sum_of_the_best_scores(contest):
    open_area_4(contest)
    assert send(contest, TOP).contestTotalScore == 0
    call(contest, questId=FIRST)
    contest.engine.score = 1700
    call(contest, "2", questId=SECOND)
    contest.engine.score = 1600
    assert call(contest, "3", questId=FIRST).highestScore == 2500 and song(contest).highestScore == 2500
    menu = send(contest, TOP)
    assert menu.contestTotalScore == 4200 and menu.contestArea == send(contest, LIST).area and menu.contestArea.unlocked


def test_the_best_run_can_be_watched_until_32_newer_lives_replace_it(contest):
    ranking = lambda: send(contest, RANKING, questId=FIRST)
    assert not ranking().ranks and ranking().selfScore == 0
    player = current(contest).userPublic.publicUserId
    best = call(contest, questId=FIRST)
    contest.engine.score = 2000
    call(contest, "2", questId=FIRST)
    reply = ranking()
    row, = reply.ranks
    assert (reply.selfScore, reply.selfHighestRank) == (2500, 0)
    assert (row.rank, row.score, row.userName, row.deckName, row.userId, row.isNPC, row.isLiveResultDetailAvailable) == (
        1, 2500, "Local manager", "Saved unit", player, False, True)
    assert [(card.position, card.cardId) for card in row.cards] == [(index, f"card-{name}-3") for index, name in enumerate(IDOLS, 1)]
    for detail in (False, True):
        seen = send(contest, RESULT, questId=FIRST, userId=player, isDetail=detail)
        assert seen.result == best.result and seen.rankPatterns == best.rankPatterns
    # The latest clear is another run, and the ranking does not name it.
    latest = contest.kit.rpc("/api.Quest/ListLatestClear", questId=FIRST).clears[0]
    assert (latest.score, latest.rankType, latest.plus) == (2000, S_PLUS, 2)
    contest.engine.score = 100
    for number in range(3, 34):
        call(contest, str(number), questId=FIRST)
    row, = ranking().ranks
    assert row.score == 2500 and not row.isLiveResultDetailAvailable
    failure = contest.kit.refused(RpcCode.NOT_FOUND, contest.kit.rpc, RESULT, questId=FIRST, userId=player)
    assert failure.error == ClientError.LIVE_RESULT_NOT_FOUND
    # A later best run is there again.
    contest.engine.score = 3100
    call(contest, "40", questId=FIRST)
    assert [(row.score, row.isLiveResultDetailAvailable) for row in ranking().ranks] == [(3100, True)]
    failure = contest.kit.refused(RpcCode.NOT_FOUND, contest.kit.rpc, RESULT, questId=FIRST, userId="somebody")
    assert failure.error == ClientError.LIVE_RESULT_NOT_FOUND
    for path in (RANKING, RESULT):
        for quest in ("", "nobody", QUESTS[0]):
            contest.kit.refused(RpcCode.INVALID_ARGUMENT, contest.kit.rpc, path, questId=quest)


def test_an_imported_placement_and_an_older_best_score_stay(contest):
    def imported(snapshot):
        snapshot.areas.add(areaId="contest", clearQuestCount=1, lastClearedTime=NOW - DAY)
        snapshot.quests.add(questId=FIRST, lastClearedTime=NOW - DAY, highestScore=9000, highestScoreTime=NOW - DAY,
                            highestRank=2100, currentRankingHighestScore=9000, currentRankingHighestScoreTime=NOW - DAY,
                            currentRankingHighestRank=2100, currentRankingSeasonID="season-2")
    change(contest, imported)
    shown = next(row for row in send(contest, LIST).area.quests if row.questId == FIRST)
    assert (shown.highestScore, shown.highestRank, shown.rankType, shown.plus) == (9000, 2100, S_PLUS, 4)
    reply, row = call(contest, questId=FIRST), song(contest)
    assert (reply.highestScore, reply.highestRank, row.highestScore, row.currentRankingHighestScore) == (9000, 2100, 9000, 9000)
    assert (row.highestRank, row.currentRankingHighestRank, row.currentRankingHighestScoreTime) == (2100, 2100, NOW - DAY)
    # Nobody knows the unit of the official score, so the ranking has a score but no row.
    ranking = send(contest, RANKING, questId=FIRST)
    assert (ranking.selfScore, ranking.selfHighestRank) == (shown.highestScore, shown.highestRank)
    assert not ranking.ranks and contest.kit.context.document("contest") is None


def test_a_new_ranking_season_starts_again_and_the_best_score_of_all_time_stays(contest):
    call(contest, questId=FIRST)
    change(contest, lambda snapshot: setattr(next(row for row in snapshot.quests if row.questId == FIRST), "currentRankingHighestRank", 7))
    contest.kit.now += 31 * DAY
    contest.engine.score = 1500
    call(contest, "2", questId=FIRST)
    row = song(contest)
    assert (row.currentRankingSeasonID, row.currentRankingHighestScore, row.currentRankingHighestRank) == ("season-3", 1500, 0)
    assert (row.highestScore, row.highestScoreTime, row.currentRankingHighestScoreTime) == (2500, NOW, NOW + 31 * DAY)


def test_a_clock_that_is_moved_back_pays_nothing(contest):
    call(contest, questId=FIRST)
    contest.kit.now -= DAY
    refused(contest, RpcCode.FAILED_PRECONDITION, "ahead of the local clock", questId=FIRST)


@pytest.mark.parametrize("values", ({"isAuto": True}, {"useDailyTicket": True}, {"userBuddyDeckPositions": [{"position": 1}]}))
def test_other_ways_to_play_are_refused(contest, values):
    refused(contest, RpcCode.UNIMPLEMENTED, "only one ordinary play", questId=FIRST, **values)


def test_high_score_lives_need_the_switch_and_stay_out_of_the_media_account(contest):
    off = contest.kit.application()
    menu = contest.kit.send(off, TOP)
    assert not menu.contestArea.unlocked and not any(row.isPlayable for row in menu.contestArea.quests)
    features = [app.features.context.feature(ContestLives) for app in (off, contest.app)]
    assert [(set(row.tutorials), set(row.areas)) for row in features] == [(set(), set()), ({6}, {2})]
    assert features[0].handle(RANKING, b"", None) is None and contest_live.resolve(off.features.context, FIRST) is None
    contest.kit.media_mode = True
    contest.provider = provider(contest, contest.engine)
    refused(contest, RpcCode.UNIMPLEMENTED, "this kind of quest", questId=FIRST)


def test_the_tutorial_waits_for_the_player(contest, monkeypatch):
    quiet(monkeypatch, ContestLives)
    open_area_4(contest)
    call(contest, questId=FIRST)
    assert not any(row.tutorialType == 6 for row in current(contest).tutorials)
    for step in (1, 2):
        send(contest, "/api.Tutorial/Progress", type=6, step=step)
    assert next(row.step for row in current(contest).tutorials if row.tutorialType == 6) == 2


@pytest.mark.parametrize("field,value", (("clearScore", "0"), ("rankCRewardId", "reward-1"), ("rewardCardExp", 5),
                                         ("rankAdditionalRewardId", "reward-1"), ("liveSkipType", 4)))
def test_a_song_with_an_unknown_rule_is_hidden_and_refused(contest, field, value):
    next(row for row in contest.rows["Quest"] if row["id"] == FIRST)[field] = value
    rewrite(contest, "Quest")
    contest.app = contest.kit.application(experimental_main_live=True, live_engine=contest.engine)
    assert [row.questId for row in send(contest, LIST).area.quests] == [SECOND]
    refused(contest, RpcCode.UNIMPLEMENTED, "a rule that is not restored", questId=FIRST)


def test_a_full_balance_cuts_the_reward_and_the_pass_is_still_spent_once(contest):
    contest.rows["Setting"][0]["goldLimit"] = "50"
    rewrite(contest, "Setting")
    reply = call(contest, questId=FIRST)
    assert paid(reply.reward.clearRewards)[-1] == ("", 43) and reply.reward.clearRewards[-1].isTruncate or paid(
        reply.reward.clearRewards)[0] == ("", 43)
    assert passes(contest) == 49 and song(contest).highestScore == 2500


def test_unreadable_runs_are_refused_with_the_document(contest):
    call(contest, questId=FIRST)
    good = contest.kit.context.document("contest")
    check_best(good)
    run = good["best"][FIRST]
    for broken in ({}, {"version": 2, "best": {}}, {"version": 1, "best": []}, {"version": 1, "best": {FIRST: None}},
                   {"version": 1, "best": {FIRST: {**run, "score": "1"}}}, {"version": 1, "best": {FIRST: {**run, "request": "x y"}}},
                   {"version": 1, "best": {FIRST: {**run, "cards": [1]}}}):
        with pytest.raises(ValueError):
            check_best(broken)


def test_an_account_zip_takes_the_best_run_and_its_replay_to_another_device(contest, tmp_path):
    identity = contest.state.profile("player")
    contest.state.mutate_snapshot("player", contest.schema.fingerprint, lambda raw: raw, setting_info=b"")  # No opaque ones here.
    change(contest, lambda snapshot: (setattr(snapshot.userPublic, "serverUserId", identity["server_id"]),
                                      setattr(snapshot.userPublic, "publicUserId", identity["public_id"])))
    reply, player = call(contest, questId=FIRST), identity["public_id"]
    ranking = send(contest, RANKING, questId=FIRST)
    archive = Device(contest.state.path.parent).export()
    tablet = Device(tmp_path / "tablet")
    tablet.bring(archive, "player")
    contest.provider = provider(contest, contest.engine, State(tablet.root / "state.db"))
    contest.app = contest.kit.application(experimental_main_live=True, live_engine=contest.engine)
    assert send(contest, RANKING, questId=FIRST) == ranking and ranking.ranks[0].isLiveResultDetailAvailable
    assert send(contest, RESULT, questId=FIRST, userId=player).result == reply.result
    assert call(contest, questId=FIRST) == reply and passes(contest) == 49
