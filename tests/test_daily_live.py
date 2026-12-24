"""Daily lives: free plays, passes, several plays at once, ranks, the new day and bulk play."""
import random

import pytest

from idoly_local import daily_live
from idoly_local.client_errors import ClientError
from idoly_local.live_replays import check_records
from idoly_local.rpc import RpcCode, RpcFailure
from feature_kit import DAY, assert_reply_covers_changes, quiet
from main_live_kit import NOW, QUESTS, call, change, current, dump, game, performer, provider, restart, rewrite

GOLD, FILM, SPECIAL = "daily-gold-1", "daily-film-1", "daily-special-1"
BULK = "/api.Quest/StartBulkDaily"
S_PLUS, S, A, B, C, D = 6, 5, 4, 3, 2, 1


@pytest.fixture
def daily(game):
    """The account after area 1 at manager level 8, with a quiet mission list."""
    def edit(snapshot):
        snapshot.user.managerLevel, snapshot.user.managerExp = 8, 70
        snapshot.areas.add(areaId="area-main-001", clearQuestCount=3, lastClearedTime=NOW - 9 * DAY)
        for quest in QUESTS:
            snapshot.quests.add(questId=quest, lastClearedTime=NOW - 9 * DAY)
    change(game, edit)
    game.engine.score = 3000  # S+2 of 1000.
    game.app = game.kit.application(experimental_main_live=True, live_engine=game.engine)
    return game


def refused(game, code, detail, identity="99", **values):
    before, calls = dump(game), len(game.engine.calls)
    with pytest.raises(RpcFailure) as failure:
        call(game, identity, **values)
    assert failure.value.code == code and detail in failure.value.details, failure.value
    assert dump(game) == before and len(game.engine.calls) == calls
    return failure.value


def account(game):
    """Everything that is saved, without the login sessions that ``kit.send`` opens."""
    return [line for line in dump(game) if '"sessions"' not in line]


def top(game):
    return game.kit.send(game.app, "/api.Quest/Top")


def listed(reply):
    return {row.questId: row for area in reply.dailyAreas for row in area.quests}


def progress(game, name):
    snapshot = current(game)
    rows = [row for row in (*snapshot.areas, *snapshot.quests) if (getattr(row, "areaId", "") or row.questId) == name]
    return [(row.dailyClearCount, row.lastClearedTime) for row in rows]


def gold(rewards):
    return [row.amountI64 for row in rewards]


def bulk(game, identity="50"):
    return game.kit.schema.response_type(BULK).FromString(game.kit.routes.handle(BULK, b"", identity))


def test_several_plays_at_once_are_one_calculation_with_multiplied_rewards_and_counters(daily, monkeypatch):
    seen = []
    monkeypatch.setattr(type(daily.kit.context.features[-1]), "settle", lambda self, tx: seen.extend(
        (event.name, *event.values.values()) for event in tx.events))
    before = current(daily)
    reply, after = call(daily, questId=GOLD, playCount=3), current(daily)
    assert len(daily.engine.calls) == 1 and reply.result.cleared and reply.result.detailLogId == GOLD
    assert (reply.rankType, reply.rankPlus, reply.highestScore) == (S_PLUS, 2, 3000)
    assert (gold(reply.reward.clearRewards), gold(reply.reward.scoreRankRewards), gold(
        reply.reward.scoreRankAdditionalRewards)) == ([300], [150], [42])
    assert after.points[0].amount == before.points[0].amount + 492 and after.user.managerExp == 130
    assert progress(daily, GOLD) == progress(daily, "daily-gold") == [(3, NOW)]
    assert (after.quests[-1].highestScore, after.quests[-1].highestScoreRank, after.areas[-1].clearQuestCount) == (3000, 0, 1)
    assert {(row.masteryPoint, row.masteryLevel) for row in after.characterMusics} == {(3, 2)}
    # Fans of three plays, 6 + 6 + 5 while they grow, no card experience and one reported row for each card.
    assert [(row.exp, row.funAmount, row.isExpTruncated) for row in reply.reward.rewardCards] == [(0, 17, False)] * 5
    assert after.cards == before.cards and seen == [
        *(("gold_gain", amount) for amount in (300, 150, 42)),
        ("live_clear", GOLD, 3, 3000, tuple(f"char-{name}" for name in "abcde"))]
    assert_reply_covers_changes(before, after, reply)
    settled = dump(daily)
    assert call(daily, questId=GOLD, playCount=3) == reply and dump(daily) == settled
    refused(daily, RpcCode.INVALID_ARGUMENT, "already used", "1", questId=GOLD, playCount=2)
    clear = daily.kit.rpc("/api.Quest/ListLatestClear", questId=GOLD).clears[0]
    assert (clear.score, clear.rankType, clear.plus) == (3000, S_PLUS, 2)
    restart(daily)  # Without the calculator, only the stored reply can answer.
    assert call(daily, questId=GOLD, playCount=3) == reply and dump(daily) == settled


@pytest.mark.parametrize("score,rank,plus,paid", (
    (999, D, 0, None), (1000, C, 0, []), (1099, C, 0, []), (1100, B, 0, [30]), (1200, A, 0, [40]), (1299, A, 0, [40]),
    (1300, S, 0, [50]), (1999, S, 0, [50]), (2000, S_PLUS, 1, [50, 7]), (20999, S_PLUS, 19, [50, 133]),
    (21000, S_PLUS, 20, [50, 140]), (990000, S_PLUS, 20, [50, 140])))
def test_only_the_reached_rank_pays_and_every_plus_pays_once(daily, score, rank, plus, paid):
    daily.engine.score = score
    before = daily.state.snapshot("player")
    reply = call(daily, questId=GOLD)
    assert (reply.rankType, reply.rankPlus, reply.result.cleared) == (rank, plus, paid is not None)
    assert len(reply.rankPatterns) == 25 and next(
        (row.rankType, row.plus) for row in reply.rankPatterns if score >= row.thresholdScore) == (rank, plus)
    if paid is None:
        # A loss uses no free play and no pass, and pays nothing.
        assert not reply.reward.ListFields() and daily.state.snapshot("player") == before
    else:
        assert gold(reply.reward.scoreRankRewards) + gold(reply.reward.scoreRankAdditionalRewards) == paid


def test_a_film_stage_draws_one_film_for_every_play_and_a_retry_keeps_the_draw(daily, monkeypatch):
    monkeypatch.setattr("idoly_local.grants.random.SystemRandom.choices", random.Random(3).choices, raising=False)
    daily.engine.score = 1000
    reply = call(daily, questId=FILM, playCount=5)
    films = {row.resourceId: row.amountI64 for row in reply.reward.clearRewards}
    assert sum(films.values()) == 5 and set(films) <= {"film-1", "film-2"}
    assert gold(reply.reward.scoreRankRewards) == [25]  # This stage pays for rank C as well.
    assert {row.itemId: row.amount for row in current(daily).items if row.itemId.startswith("film")} == films
    assert call(daily, questId=FILM, playCount=5) == reply


def test_free_plays_end_after_five_and_every_later_play_costs_a_pass(daily):
    call(daily, questId=GOLD, playCount=4)
    refused(daily, RpcCode.FAILED_PRECONDITION, "not enough free daily plays", questId=GOLD, playCount=2)
    call(daily, "2", questId=GOLD)
    refused(daily, RpcCode.FAILED_PRECONDITION, "not enough free daily plays", questId=GOLD)
    refused(daily, RpcCode.FAILED_PRECONDITION, "not enough daily passes", questId=GOLD, useDailyTicket=True)
    change(daily, lambda snapshot: [snapshot.items.add(itemId=name, amount=amount) for name, amount in (
        ("pass-gold", 101), ("pass-film", 9), ("pass-special", 2))])
    refused(daily, RpcCode.FAILED_PRECONDITION, "too many plays", questId=GOLD, playCount=101, useDailyTicket=True)
    daily.engine.score = 0
    assert not call(daily, "3", questId=GOLD, playCount=7, useDailyTicket=True).result.cleared
    passes = lambda: {row.itemId: row.amount for row in current(daily).items if row.itemId.startswith("pass")}
    assert passes()["pass-gold"] == 101
    daily.engine.score, before = 3000, current(daily)
    reply = call(daily, "4", questId=GOLD, playCount=7, useDailyTicket=True)
    assert passes() == {"pass-gold": 94, "pass-film": 9, "pass-special": 2}
    assert gold(reply.reward.clearRewards) == [700] and progress(daily, "daily-gold") == [(12, NOW)]
    assert_reply_covers_changes(before, current(daily), reply)
    # Plays with passes count as clears of the day, and a further pass still works.
    assert listed(top(daily))[GOLD].playableCount == 0
    assert call(daily, "8", questId=GOLD, useDailyTicket=True).result.cleared and passes()["pass-gold"] == 93
    # The special area has its own free plays and its own pass, not another item of the same type.
    call(daily, "5", questId=SPECIAL, playCount=5)
    call(daily, "6", questId=SPECIAL, playCount=2, useDailyTicket=True)
    assert passes()["pass-special"] == 0


def test_the_lists_follow_the_official_ones_before_and_after_the_first_clears(daily):
    fresh = daily.kit.application(experimental_main_live=True, live_engine=daily.engine)
    change(daily, lambda snapshot: setattr(snapshot.areas[0], "clearQuestCount", 2))
    reply = daily.kit.send(fresh, "/api.Quest/Top")
    assert [(area.areaId, area.unlocked, [(row.questId, row.isPlayable) for row in area.quests]) for area in reply.dailyAreas] == [
        ("daily-gold", True, [(GOLD, False)]), ("daily-film", True, [(FILM, True)])]
    change(daily, lambda snapshot: setattr(snapshot.areas[0], "clearQuestCount", 3))
    first = top(daily)
    assert [area.areaId for area in first.dailyAreas] == ["daily-special", "daily-gold", "daily-film"] and first.isDailyPlayable
    assert {(row.isPlayable, row.playableCount) for row in listed(first).values()} == {(True, 5)}
    assert set(listed(first)) == {SPECIAL, "daily-special-2", GOLD, FILM} and not first.bulkDailyInfos
    call(daily, questId=GOLD, playCount=5)
    for quest in (SPECIAL, FILM):
        call(daily, "2" if quest == FILM else "3", questId=quest, playCount=5)
    after = top(daily)
    assert "daily-gold-2" in listed(after) and "daily-gold-3" not in listed(after)
    # Without free plays every stage stays playable, for the passes.
    assert {(row.isPlayable, row.playableCount) for row in listed(after).values()} == {(True, 0)} and not after.isDailyPlayable
    row = listed(after)[GOLD]
    assert (row.cleared, row.highestScore, row.rankType, row.plus) == (True, 3000, S_PLUS, 2)
    menu = daily.kit.send(daily.app, "/api.Quest/ListDaily")
    assert menu.areas == after.dailyAreas and not menu.bulkDailyInfos
    level = lambda value: change(daily, lambda snapshot: setattr(snapshot.user, "managerLevel", value))
    level(7)
    daily.kit.now += DAY
    locked = listed(top(daily))["daily-gold-2"]
    assert not locked.isPlayable and locked.playableCount == 0 and listed(top(daily))[GOLD].playableCount == 5
    daily.kit.now -= DAY
    refused(daily, RpcCode.FAILED_PRECONDITION, "not open yet", questId="daily-gold-2")
    level(8)
    refused(daily, RpcCode.FAILED_PRECONDITION, "not open yet", questId="daily-gold-3")


def test_a_new_day_brings_the_free_plays_back_in_the_lists_and_with_the_login(daily):
    call(daily, questId=GOLD, playCount=5)
    home = lambda: daily.kit.send(daily.app, "/api.Home/Enter").isDailyQuestPlayable
    call(daily, "2", questId=FILM, playCount=5)
    assert home() is True  # The special area is left.
    call(daily, "3", questId=SPECIAL, playCount=5)
    assert home() is False and not top(daily).commonResponse.updatedData.areas
    daily.kit.now += DAY
    before = account(daily)
    reply = top(daily)
    # The game still counts five plays of yesterday, so the list tells it better. Nothing is saved by reading.
    assert {(row.areaId, row.dailyClearCount) for row in reply.commonResponse.updatedData.areas} == {
        ("daily-gold", 0), ("daily-film", 0), ("daily-special", 0)}
    assert {row.questId for row in reply.commonResponse.updatedData.quests} == {GOLD, FILM, SPECIAL}
    assert reply.isDailyPlayable and listed(reply)[GOLD].playableCount == 5 and home() is True and account(daily) == before
    # A game that still offers a pass has not seen the new day. Its title screen helps, a used pass would not.
    change(daily, lambda snapshot: snapshot.items.add(itemId="pass-gold", amount=1))
    failure = refused(daily, RpcCode.FAILED_PRECONDITION, "a new day", questId=GOLD, useDailyTicket=True)
    assert (failure.error, failure.action) == (ClientError.DATE_CHANGED, "title")
    saved = current(daily)
    login = daily.kit.send(daily.app, "/api.Home/Login", "7")
    assert {row.areaId for row in login.commonResponse.updatedData.areas} == {"daily-gold", "daily-film", "daily-special"}
    assert_reply_covers_changes(saved, current(daily), login)
    assert progress(daily, "daily-gold") == [(0, NOW)] and not top(daily).commonResponse.updatedData.areas
    # The lists cannot repair a lost reply any more. The game counts free plays by itself, so it needs the same rows.
    daily.kit.reopen()
    daily.app = daily.kit.application(experimental_main_live=True, live_engine=daily.engine)
    assert daily.kit.send(daily.app, "/api.Home/Login", "7") == login
    assert not daily.kit.send(daily.app, "/api.Home/Login", "8").commonResponse.updatedData.areas
    call(daily, "4", questId=GOLD, playCount=5)
    assert progress(daily, "daily-gold") == [(5, NOW + DAY)]


def test_a_clock_that_is_moved_back_gives_no_free_play_back(daily):
    call(daily, questId=GOLD, playCount=5)
    daily.kit.now -= DAY
    refused(daily, RpcCode.FAILED_PRECONDITION, "not enough free daily plays", questId=GOLD)
    assert listed(top(daily))[GOLD].playableCount == 0


def test_a_special_area_disappears_with_its_period(daily):
    call(daily, questId=SPECIAL)
    daily.kit.now = NOW + 2 * DAY + 1
    assert SPECIAL not in listed(top(daily))
    refused(daily, RpcCode.FAILED_PRECONDITION, "not open yet", questId=SPECIAL)


def test_bulk_play_uses_the_free_plays_with_the_units_of_the_last_clears(daily):
    def equip(snapshot):
        snapshot.accessories.add(accessoryId="ac-vocal", amount=2)
        snapshot.photos.add(photoId="ph")
        row = snapshot.deckPositions[0]
        row.part1AccessoryId, row.costumeId, row.hairId = "ac-vocal", "cos-a-day", "hair-a-day"
        snapshot.deckPositions[2].costumeId = "cos-c-day"
        row.photoIds.append("ph")
        snapshot.deckPositions[1].part1AccessoryId = "ac-vocal"
    change(daily, equip)
    call(daily, questId=GOLD, playCount=2)
    daily.engine.score = 1300
    call(daily, "2", questId=SPECIAL)
    # Later changes of the deck do not matter, but equipment that is gone cannot be used.
    def rebuild(snapshot):
        snapshot.deckPositions[4].cardId, snapshot.deckPositions[3].cardId = "card-d-3", "card-e-3"
        snapshot.accessories[-1].amount = 1
        del snapshot.photos[:]
        del snapshot.costumes[[row.costumeId for row in snapshot.costumes].index("cos-c-day")]
    change(daily, rebuild)
    infos = top(daily).bulkDailyInfos
    assert [(row.questId, row.rankType, row.rankPlus) for row in infos] == [(SPECIAL, S, 0), (GOLD, S_PLUS, 2)]
    assert [(row.position, row.cardId) for row in infos[0].deckPositions] == [
        (number, f"card-{name}-3") for number, name in enumerate("abcde", 1)]
    daily.engine.score, before = 5000, current(daily)
    daily.engine.calls.clear()
    reply, after = bulk(daily), current(daily)
    assert [(row.questId, row.playCount, row.rankType, row.rankPlus, gold(row.reward.clearRewards)) for row in reply.results] == [
        (SPECIAL, 4, S_PLUS, 4, [400]), (GOLD, 3, S_PLUS, 4, [300])]
    assert all(len(row.deckPositions) == len(row.reward.rewardCards) == 5 for row in reply.results)
    assert_reply_covers_changes(before, after, reply)
    assert len(daily.engine.calls) == 2 and progress(daily, "daily-gold") == progress(daily, "daily-special") == [(5, NOW)]
    units = [performer(daily.schema, prepared).userDeck for prepared in daily.engine.calls]
    # The second accessory, the photo and one outfit are gone; what is left is used.
    assert units[1].deckName == "Saved unit" and [card.cardId for card in units[1].cards] == [f"card-{name}-3" for name in "abcde"]
    assert [card.displayCostumeId for card in units[1].cards][:3] == ["cos-a-day", "cos-b-live", "cos-c-live"]
    assert units[1].cards[0].vocal == units[1].cards[1].vocal + 64
    assert after.quests[-1].highestScore == 5000 and after.deckPositions == before.deckPositions
    saved = dump(daily)
    assert bulk(daily) == reply and dump(daily) == saved and len(daily.engine.calls) == 2
    daily.kit.refused(RpcCode.FAILED_PRECONDITION, bulk, daily, "51")
    # The next day still shows the rank of the ordinary clear, as the official list does.
    daily.kit.now += DAY
    assert [(row.rankType, row.rankPlus) for row in top(daily).bulkDailyInfos] == [(S, 0), (S_PLUS, 2)]


def test_a_lost_area_keeps_its_free_plays_and_does_not_stop_the_others(daily):
    call(daily, questId=GOLD)
    call(daily, "2", questId=SPECIAL)
    scores = iter((900, 1000))
    simulate = daily.engine.simulate
    def play(prepared):
        daily.engine.score = next(scores)
        return simulate(prepared)
    daily.engine.simulate = play
    lost, won = bulk(daily).results
    assert (lost.questId, lost.playCount, lost.rankType) == (SPECIAL, 0, D)
    assert lost.HasField("reward") and not lost.reward.ListFields() and len(lost.deckPositions) == 5
    assert (won.playCount, won.rankType) == (4, C)
    assert progress(daily, "daily-special") == [(1, NOW)] and progress(daily, "daily-gold") == [(5, NOW)]
    assert [row.questId for row in top(daily).bulkDailyInfos] == [SPECIAL]


def test_bulk_play_repeats_the_highest_cleared_stage_only(daily):
    call(daily, questId=GOLD)
    daily.engine.score = 1000
    call(daily, "4", questId=GOLD)
    assert [(row.questId, row.rankType) for row in top(daily).bulkDailyInfos] == [(GOLD, C)]  # The last clear counts.
    call(daily, "2", questId="daily-gold-2")
    assert [row.questId for row in top(daily).bulkDailyInfos] == ["daily-gold-2"]
    call(daily, "3", questId=GOLD)  # A lower stage does not replace the unit.
    assert [row.questId for row in top(daily).bulkDailyInfos] == ["daily-gold-2"]
    assert [row.questId for row in bulk(daily).results] == ["daily-gold-2"]
    # An imported account may have cleared a stage whose unit nobody recorded here.
    daily.kit.now += DAY
    change(daily, lambda snapshot: (snapshot.quests.add(questId="daily-gold-3", lastClearedTime=NOW),
                                    setattr(snapshot.areas[-1], "clearQuestCount", 3)))
    assert not top(daily).bulkDailyInfos
    daily.kit.refused(RpcCode.FAILED_PRECONDITION, bulk, daily, "51")


def test_a_bulk_play_that_cannot_be_settled_changes_nothing(daily):
    call(daily, questId=GOLD)
    call(daily, "2", questId=SPECIAL)
    change(daily, lambda snapshot: setattr(snapshot.areas[1], "clearQuestCount", 2))  # Contradicts the gold area.
    daily.kit.refused(RpcCode.FAILED_PRECONDITION, bulk, daily)
    with pytest.raises(RpcFailure) as failure:
        bulk(daily, None)
    assert failure.value.code == RpcCode.INVALID_ARGUMENT


def test_daily_lives_need_the_switch_and_stay_out_of_the_media_account(daily):
    off, before = daily.kit.application(), account(daily)
    reply = daily.kit.send(off, "/api.Quest/Top")
    assert not reply.isDailyPlayable and not any(row.isPlayable for row in listed(reply).values())
    named = [app.features.context.feature(daily_live.DailyLives) for app in (off, daily.app)]
    # The tutorial and the conversation about daily lives come only while they can be played.
    assert [set(feature.tutorials) for feature in named] == [set(), {8}] and not named[1].announces
    assert daily.kit.send(off, "/api.Home/Enter").isDailyQuestPlayable is False
    restart(daily)
    assert daily.kit.routes.handle(BULK, b"", "1") is None
    daily.kit.media_mode = True
    daily.provider = provider(daily, daily.engine)
    refused(daily, RpcCode.UNIMPLEMENTED, "this kind of quest", questId=GOLD)
    refused(daily, RpcCode.UNIMPLEMENTED, "only one ordinary play", questId=GOLD, playCount=2)
    assert account(daily) == before


@pytest.mark.parametrize("field,value", (("clearScore", "0"), ("QuestCharacterAdvantageId", "advantage"), ("moodType", 1),
                                         ("rankDRewardId", "reward-1"), ("rewardCardExp", 5), ("liveSkipType", 4)))
def test_a_stage_with_an_unrestored_rule_is_hidden_and_refused(daily, field, value):
    next(row for row in daily.rows["Quest"] if row["id"] == GOLD)[field] = value
    rewrite(daily, "Quest")
    daily.app = daily.kit.application(experimental_main_live=True, live_engine=daily.engine)
    assert GOLD not in listed(top(daily)) and FILM in listed(top(daily))
    refused(daily, RpcCode.UNIMPLEMENTED, "a rule that is not restored", questId=GOLD)


def test_a_full_balance_cuts_the_reward_and_never_the_clear(daily):
    daily.rows["Setting"][0]["goldLimit"] = "250"
    rewrite(daily, "Setting")
    reply = call(daily, questId=GOLD, playCount=5)
    assert gold(reply.reward.clearRewards) == [243] and reply.reward.clearRewards[0].isTruncate
    assert gold(reply.reward.scoreRankRewards) == [0] and progress(daily, GOLD) == [(5, NOW)]


def test_unreadable_units_are_refused_with_the_document(daily):
    call(daily, questId=GOLD)
    good = daily.kit.context.document("live_records")
    unit = good["units"]["daily-gold"]
    check_records(good)
    for broken in (None, {**unit, "quest": 1}, {**unit, "rank": -1}, {**unit, "positions": unit["positions"][:4]},
                   {**unit, "positions": [{**unit["positions"][0], "photoIds": [1]}] * 5},
                   {**unit, "positions": [{**unit["positions"][0], "hairId": None}] * 5}):
        with pytest.raises(ValueError):
            check_records({**good, "units": {"daily-gold": broken}})
    with pytest.raises(ValueError):
        check_records({"version": 1, "replays": {}})


def test_the_ranks_of_a_stage_start_at_the_official_multiples():
    live = daily_live.DailyLive({"id": "x"}, {}, 88800, 0)
    # The three normal stages of one official account: 16.19, 5.59 and 4.29 times the clear score.
    assert [live.rank(score) for score in (1438082, 496727, 380952)] == [(S_PLUS, 15), (S_PLUS, 4), (S_PLUS, 3)]


def test_the_tutorial_waits_for_the_player_and_stays_finished_where_it_was(daily, monkeypatch):
    quiet(monkeypatch, daily_live.DailyLives)
    steps = lambda: [row.step for row in current(daily).tutorials if row.tutorialType == 8]
    call(daily, questId=GOLD)
    area_5 = lambda snapshot: (snapshot.areas.add(areaId="area-main-005", clearQuestCount=1, lastClearedTime=NOW - DAY),
                               snapshot.quests.add(questId="qt-main-1-005-01", lastClearedTime=NOW - DAY))
    change(daily, area_5)
    call(daily, "2", questId=GOLD)
    assert steps() == []
    # An account of an earlier version has it finished already. Without the switch, it is finished as before.
    off = daily.kit.application()
    daily.kit.send(off, "/api.Home/Login", "3")
    assert steps() == [2]
    call(daily, "4", questId=GOLD)
    assert steps() == [2]
