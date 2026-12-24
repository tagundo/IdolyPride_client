"""Settlement of one main live: rewards, growth, mastery, retries and refusals.

``main_live_kit.game`` runs the real rules on small masters and only scripts the
scores; the optional native tests use the actual calculator and masters.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from idoly_local import live_opponents, main_live_rules
from idoly_local.main_live import MainLives
from idoly_local.rpc import RpcCode, RpcFailure
from feature_kit import DAY, UNKNOWN, assert_reply_covers_changes
from main_live_kit import (BATTLE, NOW, QUEST, QUESTS, START, call, change, current, dump, game, grow, performer, provider,
                           restart, rewrite)


def refused(game, code, identity="1", **values):
    """The request fails with ``code`` and leaves every byte of the database alone."""
    before, calls = dump(game), len(game.engine.calls)
    with pytest.raises(RpcFailure) as failure:
        call(game, identity, **values)
    assert failure.value.code == code, failure.value
    assert dump(game) == before and game.state.main_live_attempt("player", identity) is None
    return failure.value.details, len(game.engine.calls) - calls


def test_a_first_clear_pays_the_master_rewards_and_only_changes_what_it_reports(game):
    before = current(game)
    reply, after = call(game), current(game)
    assert reply.questId == QUEST and reply.result.cleared and reply.result.userInfos[0].userResult.score == 5000
    assert reply.rankType == reply.rankPlus == reply.highestRank == 0 and reply.highestScore == 5000
    assert [(row.rankType, row.thresholdScore) for row in reply.rankPatterns] == [(3, 3600), (2, 3000), (1, 0)]
    # By resource type, as in the official replies: the accessory comes last in the master.
    assert [(row.resourceType, row.resourceId, row.amountI64, row.beforeAmount, row.afterAmount, row.isNew)
            for row in reply.reward.clearRewards] == [
        (1, "item-card_enhance", 290, 100, 390, False), (3, "ac-vocal", 1, 0, 1, True),
        (8, "", 500, 7, 507, False), (15, "", 50, 100, 150, False)]
    assert (after.user.managerExp, after.user.managerLevel) == (10, 2)
    assert [(row.cardId, row.exp, row.funAmount, row.isExpTruncated) for row in reply.reward.rewardCards] == [
        (f"card-{name}-3", 40, 6, False) for name in "abcde"]
    assert [(card.level, card.totalExp, card.vocal, card.lastEnhanceTime) for card in after.cards] == [(2, 40, 132, 456)] * 5
    assert after.user.cardSupportLevel == 2  # The fifth best base level, raised by the card growth.
    assert after.totalCount.pointGoldAmount == 508 and after.balance.paidBalance == 17
    assert (after.quests[0].lastClearedTime, after.quests[0].highestScoreTime, after.quests[0].dailyClearCount) == (NOW, NOW, 1)
    assert (after.areas[0].clearQuestCount, after.areas[0].dailyClearCount, after.areas[0].lastClearedTime) == (1, 1, NOW)
    # Every clear names the idols on stage, not only the clear that finishes an area.
    assert list(after.user.questMainAreaLastClearCharacterIds) == ["char-" + name for name in "abcde"]
    assert_reply_covers_changes(before, after, reply)
    assert [(row.lightFanAmount, row.audienceCandidateAmount) for row in after.characters] == [
        (number, 10) for number in range(107, 112)]
    assert after.tutorials == before.tutorials and not reply.HasField("hierarchyChangeInfo")
    assert reply.result.detailLogId == QUEST and reply.result.isDisplayDetailAvailable
    assert UNKNOWN in game.state.snapshot("player")[0] and all(UNKNOWN in card.SerializeToString() for card in after.cards)
    assert game.state.settings("player") == (b"opaque-settings", game.schema.fingerprint)
    assert game.state.snapshot("other")[0] == game.kit.state.snapshot("other")[0]


def box(game):
    return [(row["kind"], row["resource"], row["amount"], row["posted"], row["limit"])
            for row in (game.kit.context.document("gifts") or {"list": ()})["list"]]


def test_mastery_rises_for_each_idol_on_every_clear_and_sends_each_level_once(game):
    first = call(game)
    # Idol e has no reward row for this song. As officially, the stones wait in the gift box for 14 days.
    assert [(row.resourceType, row.amount) for row in first.reward.musicMasteryRewards] == [(15, 10)] * 4
    assert box(game) == [(15, "", 10, NOW, NOW + 14 * DAY)] * 4
    assert first.commonResponse.updatedData.balance.freeBalance == current(game).balance.freeBalance == 150
    assert [(row.notificationType, row.valid) for row in first.commonResponse.updatedData.notifications] == [(3, True)]
    game.kit.now += 1
    for number in range(2, 5):
        reply = call(game, str(number))
        assert not reply.reward.clearRewards and not any(row.exp for row in reply.reward.rewardCards)
    assert [(row.resourceType, row.amount) for row in reply.reward.musicMasteryRewards] == [(15, 10)] * 4
    assert box(game)[4:] == [(15, "", 10, NOW + 1, NOW + 1 + 14 * DAY)] * 4
    after = current(game)
    assert after.balance.freeBalance == 150 and not reply.commonResponse.updatedData.HasField("balance")
    assert [(row.characterId, row.musicId, row.masteryPoint, row.masteryLevel) for row in after.characterMusics] == [
        ("char-" + name, "music-1", 4, 3) for name in "abcde"]
    call(game, "5")
    assert len(box(game)) == 8 and current(game).characterMusics[0].masteryPoint == 5
    names = [row["id"] for row in game.kit.context.document("gifts")["list"]]
    assert game.kit.rpc("/api.Gift/Receive", request_id="9", giftIds=names).results[0].amountI64 == 80


@pytest.mark.parametrize("limit,paid", ((1000, 40), (175, 25), (150, 0)))
def test_the_media_account_has_no_gift_box_and_gets_the_stones_that_fit(game, limit, paid):
    game.rows["Setting"][0]["freeStoneLimit"] = str(limit)
    game.kit.media_mode = True
    rewrite(game, "Setting")
    reply = call(game)
    assert [(row.resourceType, row.amount) for row in reply.reward.musicMasteryRewards] == [(15, paid)] * bool(paid)
    assert current(game).balance.freeBalance == 150 + paid and not box(game)
    assert {row.masteryLevel for row in current(game).characterMusics} == {2}


@pytest.mark.parametrize("setting,value,index,paid", (
    ("itemLimit", 300, 0, 200), ("accessoryLimit", 0, 1, 0), ("goldLimit", 500, 2, 493), ("freeStoneLimit", 149, 3, 49),
    ("freeStoneLimit", 99, 3, 0)))
def test_a_full_balance_cuts_the_first_clear_reward_and_never_the_clear(game, setting, value, index, paid):
    game.rows["Setting"][0][setting] = str(value)
    rewrite(game, "Setting")
    before = current(game)
    reply, after = call(game), current(game)
    full = [(1, "item-card_enhance", 290, 100), (3, "ac-vocal", 1, 0), (8, "", 500, 7), (15, "", 50, 100)]
    kind, identity, _amount, saved = full[index]
    full[index] = (kind, identity, paid, saved)
    assert [(row.resourceType, row.resourceId, row.amountI64, row.beforeAmount) for row in reply.reward.clearRewards] == full
    assert [row.isTruncate for row in reply.reward.clearRewards] == [number == index for number in range(4)]
    assert all(row.afterAmount == row.beforeAmount + row.amountI64 for row in reply.reward.clearRewards)
    assert after.areas[0].clearQuestCount == 1 and after.user.managerExp == 10
    assert (after.items[0].amount, sum(row.amount for row in after.accessories), after.points[0].amount,
            after.balance.freeBalance) == tuple(row[2] + row[3] for row in full)
    assert_reply_covers_changes(before, after, reply)


def test_fans_come_with_every_clear_until_the_venue_is_full_and_never_with_a_loss(game):
    def edit(snapshot):
        rows = snapshot.characters
        for row, (light, middle, heavy) in zip(rows, ((0, 0, 0), (100, 50, 30), (300, 0, 0), (0, 0, 372), (400, 0, 0))):
            row.lightFanAmount, row.middleFanAmount, row.heavyFanAmount = light, middle, heavy
            row.audienceCandidateAmount = 40 if row is rows[0] else 0
    game.rows["Quest"][0]["maxCapacity"] = 1000
    rewrite(game, "Quest")
    change(game, edit)
    game.engine.score = 0
    before = current(game)
    call(game)
    assert current(game) == before
    game.engine.score, game.engine.audience = 5000, 100
    reply, after = call(game, "2"), current(game)
    # 500 people in a venue for 1000: 500 * (164 / 900 - 0.037) for the idol without fans.
    assert [row.funAmount for row in reply.reward.rewardCards] == [72, 61, 55, 52, 50]
    fans = lambda snapshot: [(row.lightFanAmount, row.middleFanAmount, row.heavyFanAmount, row.audienceCandidateAmount)
                             for row in snapshot.characters]
    # 5, 20 and 50 percent of the fans come to a live, at least 10 of them, and a stored number never falls.
    assert fans(after) == [(69, 3, 0, 40), (158, 53, 30, 32), (353, 2, 0, 17), (50, 2, 372, 188), (448, 2, 0, 22)]
    assert_reply_covers_changes(before, after, reply)
    assert call(game, "3").reward.rewardCards[0].funAmount == 67  # A repeated clear brings fans as well.
    change(game, lambda snapshot: [setattr(row, "lightFanAmount", 5100) for row in snapshot.characters])
    full = call(game, "4")
    assert [row.funAmount for row in full.reward.rewardCards] == [0] * 5
    assert not full.commonResponse.updatedData.characters


@pytest.mark.parametrize("audience,gains", (
    (426, ((1075, 19), (1085, 19), (1758, 11), (1809, 10))), (333, ((85, 43), (791, 19), (1094, 15), (1104, 14))),
    (491, ((1109, 21), (1118, 21), (1769, 12), (1819, 11)))))
def test_new_fans_are_those_of_three_official_clears_in_a_venue_for_700(audience, gains):
    off = [main_live_rules._new_fans(fans, 700, audience) - gain for fans, gain in gains]
    assert off == [0, 0, -1 if audience == 426 else 0, 0]


def test_two_cards_of_one_idol_raise_its_mastery_once_and_show_a_spare_idol(game):
    def edit(snapshot):
        game.kit.context.cards.apply(snapshot.cards.add(cardId="card-a-5", rarityTotalExp=110, obtainedTime=1), 0)
        game.kit.context.cards.apply(snapshot.cards.add(cardId="card-new-5", rarityTotalExp=110, obtainedTime=1), 0)
        snapshot.characters.add(characterId="char-new")
        snapshot.deckPositions[1].cardId = "card-a-5"
    change(game, edit)
    reply = call(game)
    shown = [card.displayCharacterId for card in reply.result.userInfos[0].userDeck.cards]
    assert shown == ["char-a", "char-b", "char-c", "char-d", "char-e"]  # Idol b is free and first in order.
    assert [row["character_id"] for row in game.engine.calls[0]["cards"]][:2] == ["char-a", "char-a"]
    after = current(game)
    assert [(row.characterId, row.masteryPoint) for row in after.characterMusics] == [
        ("char-" + name, 1) for name in "acde"]
    # Its fans grow once too, and both of its cards report them.
    assert [row.funAmount for row in reply.reward.rewardCards] == [6] * 5
    assert [row.lightFanAmount for row in after.characters] == [107, 102, 109, 110, 111, 0]
    assert list(after.user.questMainAreaLastClearCharacterIds) == shown


def test_a_clear_brings_its_song_once_and_a_loss_none(game):
    game.engine.score = 1
    call(game)
    assert not current(game).musics
    game.engine.score = 5000
    reply = call(game, "2")
    assert [row.musicId for row in reply.commonResponse.updatedData.musics] == ["music-1"]
    assert not call(game, "3").commonResponse.updatedData.musics and len(current(game).musics) == 1


def test_a_song_alone_can_be_raised_as_by_a_training_stage(game):
    """The same steps as in a clear, and nothing else of it: no quest, area, fans, counter or event."""
    before, events = current(game), []

    def change_(tx):
        main_live_rules.raise_song(tx, "music-1", ["char-a", "char-b"], tx.response.reward)
        events.extend(tx.events)
    raw = game.kit.context.mutate(START, b"", change_)
    reply, after = game.schema.response_type(START).FromString(raw), current(game)
    assert_reply_covers_changes(before, after, reply)
    assert [row.musicId for row in after.musics] == ["music-1"] and not events
    assert [(row.characterId, row.masteryPoint) for row in after.characterMusics] == [("char-a", 1), ("char-b", 1)]
    assert [(row.resourceType, row.amount) for row in reply.reward.musicMasteryRewards] == [(15, 10)] * 2
    assert (after.quests, after.areas, after.characters, after.user) == (
        before.quests, before.areas, before.characters, before.user)


def test_any_live_can_be_a_battle(game):
    """A quest that no master holds, against a unit of its own name; a battle has no clear score."""
    quest = {**game.kit.context.catalog.ids("Quest")[QUEST], "id": "practice-1", "areaId": "", "clearScore": "0"}
    rival = live_opponents.Rival(10, 5, live_opponents.rival(BATTLE).fans, live_opponents.rival(BATTLE).cards,
                                 name="練習ユニット")
    battle = main_live_rules.Live(quest, {"id": "", "type": 0, "questIds": []}, 0, 0, rival=rival)
    assert main_live_rules.Live(quest, {}, 3000, 0).rival is None and battle.rival is rival

    def play(tx):
        _unit, result = main_live_rules.perform(game.kit.context, tx.snapshot, game.engine, battle, 1, 1)
        tx.response.result.CopyFrom(result)
    result = game.schema.response_type(START).FromString(game.kit.context.mutate(START, b"", play)).result
    assert result.cleared and result.detailLogId == "practice-1"
    assert [(user.name, user.isNpc) for user in result.userInfos] == [(current(game).user.name, False), ("練習ユニット", True)]


def test_only_a_main_area_remembers_the_idols_of_its_last_clear(game):
    context = game.kit.context
    live = main_live_rules.resolve(context, QUEST)
    tower = replace(live, area={**live.area, "type": 4})

    def settle(live):
        def clear(tx):
            unit, result = main_live_rules.perform(context, tx.snapshot, game.engine, live, 1, 1)
            main_live_rules.settle_clear(tx, live, unit, result)
        context.mutate("/api.Quest/Start", b"", clear)
        return list(current(game).user.questMainAreaLastClearCharacterIds)
    assert settle(tower) == [] and current(game).user.managerExp
    change(game, lambda snapshot: (snapshot.ClearField("quests"), snapshot.ClearField("areas")))
    assert settle(live) == [f"char-{name}" for name in "abcde"]


def test_an_exact_retry_is_the_stored_reply_and_a_new_identity_replays_without_rewards(game):
    first = call(game).SerializeToString()
    after = dump(game)
    game.engine.score = 6000
    assert call(game).SerializeToString() == first and dump(game) == after and len(game.engine.calls) == 1
    replay, snapshot = call(game, "2"), current(game)
    assert len(game.engine.calls) == 2 and replay.highestScore == 6000
    assert not replay.reward.clearRewards
    assert [(row.exp, row.funAmount, row.isExpTruncated) for row in replay.reward.rewardCards] == [(0, 6, False)] * 5
    assert snapshot.user.managerExp == 10 and all(card.totalExp == 40 for card in snapshot.cards)
    assert snapshot.items[0].amount == 390 and snapshot.accessories[0].amount == 1
    assert (snapshot.areas[0].clearQuestCount, snapshot.areas[0].dailyClearCount) == (1, 2)
    game.engine.score, game.kit.now = 5999, NOW + 1
    lower = call(game, "3")
    assert lower.highestScore == 6000 and current(game).quests[0].highestScoreTime == NOW
    restart(game)
    assert call(game).SerializeToString() == first


def test_a_stored_reply_survives_a_renamed_ruleset_and_a_quest_that_is_no_longer_supported(game, monkeypatch):
    first = call(game).SerializeToString()
    game.rows["Quest"][0]["clearScore"] = "0"
    rewrite(game, "Quest")
    monkeypatch.setattr("idoly_local.main_live.RULESET", "live-next")
    before = dump(game)
    assert call(game).SerializeToString() == first and dump(game) == before
    assert refused(game, RpcCode.UNIMPLEMENTED, "2") == (
        "Experimental main live: this quest uses a rule that is not restored", 0)


def test_parallel_clears_pay_once_and_a_repeated_identity_calculates_once(game):
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda number: call(game, str(number)), (1, 1, 2, 3)))
    assert len(game.engine.calls) == 3
    assert sum(bool(reply.reward.clearRewards) for reply in (results[0], results[2], results[3])) == 1
    snapshot = current(game)
    assert snapshot.user.managerExp == 10 and snapshot.areas[0].clearQuestCount == 1
    assert {row.masteryPoint for row in snapshot.characterMusics} == {3}


def test_a_failed_live_is_a_real_failure_that_changes_nothing_but_its_receipt(game):
    game.engine.score = 0
    before = game.state.snapshot("player")
    reply = call(game)
    assert not reply.result.cleared and reply.HasField("reward") and not reply.reward.ListFields()
    assert reply.commonResponse.HasField("updatedData") and not reply.commonResponse.updatedData.ListFields()
    assert game.state.snapshot("player") == before and len(game.engine.calls) == 1
    game.engine.score = 5000
    assert not call(game).result.cleared and len(game.engine.calls) == 1
    assert call(game, "2").result.cleared and current(game).user.managerExp == 10


def test_a_failure_keeps_even_the_order_of_unknown_fields(game):
    game.state.mutate_snapshot("player", game.schema.fingerprint, lambda raw: UNKNOWN + raw)
    before = game.state.snapshot("player")
    game.engine.score = 0
    call(game)
    assert game.state.snapshot("player") == before


def test_daily_counts_restart_on_the_next_jst_day(game):
    call(game)
    game.kit.now += DAY
    call(game, "2")
    snapshot = current(game)
    assert snapshot.areas[0].dailyClearCount == snapshot.quests[0].dailyClearCount == 1
    assert snapshot.areas[0].clearQuestCount == 1 and snapshot.user.managerExp == 10


def test_card_experience_keeps_its_remainder_and_stops_at_the_cap_of_the_new_manager_level(game):
    change(game, lambda snapshot: [setattr(card, "totalExp", 15) for card in snapshot.cards])
    assert [row.exp for row in call(game).reward.rewardCards] == [40] * 5
    assert {(card.level, card.totalExp) for card in current(game).cards} == {(2, 55)}
    # The clear reaches manager level 2, so its cap counts and not the one of level 1.
    game.rows["ManagerLevel"][1]["maxCardLevel"] = 3
    rewrite(game, "ManagerLevel")
    grow(game, 2)
    change(game, lambda snapshot: (setattr(snapshot.user, "managerExp", 0), setattr(snapshot.user, "managerLevel", 1),
                                   snapshot.quests.pop(), snapshot.areas.pop(),
                                   [setattr(card, "totalExp", 70) for card in snapshot.cards]))
    reply = call(game, "2")
    assert [(row.exp, row.isExpTruncated) for row in reply.reward.rewardCards] == [(30, True)] * 5
    assert {(card.level, card.totalExp) for card in current(game).cards} == {(3, 100)}


def test_a_historical_starter_without_rarity_experience_can_play_and_grow(game):
    change(game, lambda snapshot: [setattr(card, "rarityTotalExp", 0) for card in snapshot.cards])
    assert call(game).reward.rewardCards[0].exp == 40
    assert {(card.level, card.rarity, card.rarityTotalExp) for card in current(game).cards} == {(2, 3, 35)}


def test_missions_hear_about_the_clear_and_the_cards_that_it_levels(game, monkeypatch):
    seen = []
    monkeypatch.setattr(type(game.kit.context.features[-1]), "settle", lambda self, tx: seen.extend(
        (event.name, *event.values.values()) for event in tx.events))
    call(game)
    assert seen == [("gold_gain", 500), *(("card_level_up", f"card-{name}-3", 1) for name in "abcde"),
                    ("live_clear", QUEST, 1, 5000, tuple(f"char-{name}" for name in "abcde"))]


@pytest.mark.parametrize("values,code", [
    ({"questId": ""}, RpcCode.INVALID_ARGUMENT), ({"deckNumber": 0}, RpcCode.INVALID_ARGUMENT),
    ({"playCount": 0}, RpcCode.INVALID_ARGUMENT), ({"deckNumber": 9}, RpcCode.INVALID_ARGUMENT),
    ({"questId": "other"}, RpcCode.UNIMPLEMENTED), ({"questId": "unknown-1"}, RpcCode.UNIMPLEMENTED),
    ({"questId": "qt-main-1-007-01"}, RpcCode.FAILED_PRECONDITION), ({"playCount": 2}, RpcCode.UNIMPLEMENTED),
    ({"isAuto": True}, RpcCode.UNIMPLEMENTED), ({"useDailyTicket": True}, RpcCode.UNIMPLEMENTED),
    ({"userBuddyDeckPositions": [{"cardId": "borrowed"}]}, RpcCode.UNIMPLEMENTED),
    ({"buddyDeckName": "Borrowed"}, RpcCode.UNIMPLEMENTED)])
@pytest.mark.parametrize("is_skip", (False, True))
def test_unsupported_requests_never_calculate_or_write(game, values, code, is_skip):
    assert refused(game, code, isSkip=is_skip, **values)[1] == 0


@pytest.mark.parametrize("damage,calculated", [
    ("manager-level", 1), ("two-item-rows", 1), ("two-mastery-rows", 1), ("reward", 0), ("area-count", 0),
    ("card-experience", 0), ("clock", 0), ("score-clock", 0), ("two-quest-rows", 0)])
def test_a_live_that_cannot_be_settled_leaves_no_trace(game, damage, calculated):
    edits = {
        "manager-level": lambda s: setattr(s.user, "managerLevel", 3),
        "two-item-rows": lambda s: s.items.add(itemId="item-card_enhance", amount=1),
        "two-mastery-rows": lambda s: [s.characterMusics.add(characterId="char-a", musicId="music-1") for _ in "ab"],
        "area-count": lambda s: s.areas.add(areaId="area-main-001", clearQuestCount=1),
        "card-experience": lambda s: setattr(s.cards[0], "totalExp", 40),
        "clock": lambda s: s.areas.add(areaId="area-main-001", lastClearedTime=NOW + 1),
        "score-clock": lambda s: s.quests.add(questId=QUEST, highestScoreTime=NOW + 1),
        "two-quest-rows": lambda s: [s.quests.add(questId=QUEST) for _ in "ab"]}
    if damage == "reward":
        del game.rows["Reward"][0]
        rewrite(game, "Reward")
    else:
        change(game, edits[damage])
    assert refused(game, RpcCode.FAILED_PRECONDITION)[1] == calculated


@pytest.mark.parametrize("mutation", [
    lambda result: setattr(result, "cleared", False),
    lambda result: setattr(result.userInfos[0], "userId", "foreign"),
    lambda result: setattr(result.userInfos[0].userDeck.cards[0], "cardId", "card-new-5"),
    lambda result: setattr(result.userInfos[0].userResult.cardResults[0], "totalScore", 999),
    lambda result: result.userInfos[0].userResult.cardResults.pop(),
    lambda result: result.ClearField("charts"),
    lambda result: result.ClearField("preChart"),
    lambda result: result.userInfos.add(),
    lambda result: setattr(result.userInfos[0], "isNpc", True),
])
def test_an_inconsistent_engine_result_is_not_settled(game, mutation):
    game.engine.mutation = mutation
    assert refused(game, RpcCode.INTERNAL)[1] == 1


def test_the_disabled_default_and_a_missing_engine_do_not_fake_a_live(game):
    kit = game.kit
    disabled = MainLives(kit.schema, kit.state, "player", kit.master, features=kit.context)
    assert disabled.handle(START, b"bad", None) is None
    assert game.provider.handle("/api.Tutorial/StartQuest", b"", "1") is None
    game.provider = provider(game)
    refused(game, RpcCode.FAILED_PRECONDITION)


def test_a_reused_identity_and_malformed_requests_are_refused_without_a_write(game):
    call(game)
    before = dump(game)
    for values in ({"buddyDeckName": ""}, {"questId": QUESTS[1]}):
        with pytest.raises(RpcFailure) as failure:
            call(game, **values)
        assert failure.value.code == RpcCode.INVALID_ARGUMENT and dump(game) == before
    good = game.schema.request_type(START)(questId=QUEST, deckNumber=1, playCount=1).SerializeToString()
    for identity, raw in (("01", good), (None, good), ("2", b"\x0a\x04x")):
        with pytest.raises(RpcFailure) as failure:
            game.provider.handle(START, raw, identity)
        assert failure.value.code == RpcCode.INVALID_ARGUMENT and dump(game) == before


def test_the_engine_gets_the_saved_unit_and_a_new_seed_for_each_play(game):
    call(game)
    call(game, "2")
    first, second = (performer(game.schema, prepared) for prepared in game.engine.calls)
    assert (first.userId, first.name, first.userDeck.deckName) == ("public-id", "Local manager", "Saved unit")
    assert [card.level for card in first.userDeck.cards] == [1] * 5 and second.userDeck.cards[0].level == 2
    assert game.engine.calls[0]["seed"] != game.engine.calls[1]["seed"]
    assert game.state.main_live_attempt("player", "1")["seed"] == str(game.engine.calls[0]["seed"])
