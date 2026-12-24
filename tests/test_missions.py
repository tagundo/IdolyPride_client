"""Missions count real actions, reset by the JST calendar and pay each tier once."""
import os
from pathlib import Path

import pytest

from feature_kit import DAY, HOUR, NOON, UNKNOWN, USER, Kit, assert_reply_covers_changes, masters, quiet, schema
from idoly_local.card_projection import grow_card
from idoly_local.feature_context import EVENTS, Feature, MissionPeriod
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.grants import COMPANY_POINT, GOLD, KINDS, Resource
from idoly_local.missions import Missions, check_missions
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import State

LIST, RECEIVE, EVENT = "/api.Mission/List", "/api.Mission/Receive", "/api.Mission/Event"
LOGIN, BEGINNER = "/api.Home/Login", "event-beginner-mission"
DAILY, WEEKLY, NORMAL = 1, 2, 3
PROGRESS, CLEAR, NOT_RECEIVED, RECEIVED = 1, 2, 3, 4
MIDNIGHT = NOON + 12 * HOUR  # Sunday 00:00 JST; the next midnight starts a week.


def mission(identity, category, kind, tiers, *, targets=(), view="", event="", **values):
    return {"id": identity, "categoryType": category, "missionType": kind, "targetIds": list(targets),
            "viewConditionId": view, "eventMissionId": event, "companyEnjoyCharacterId": "",
            "companyEnjoyCharacterMissionCategoryType": 0, "companyTrustMissionCategoryType": 0,
            "progresses": [{"threshold": str(threshold), "rewardSetId": reward} for threshold, reward in tiers],
            **values}


def _band(low, high):
    return [{"managerLevel": {"levelGte": low, "levelLte": high}, "term": {"nowAfter": "1", "nowBefore": "0"}}]


def tables(*extra):
    """One small set with every rule: three level bands, parents, tiers and the beginner event."""
    rows = [
        mission("ms-d1-cards", DAILY, 12, [(1, "rd_auto;gold;;100")], view="cd-band-1"),
        mission("ms-d1-lives", DAILY, 11, [(1, "rd_auto;gold;;100")], view="cd-band-1"),
        mission("ms-d1-photo", DAILY, 25, [(1, "rd_auto;gold;;100")], view="cd-band-1"),
        mission("ms-d1-clears", DAILY, 3, [(3, "rd_auto;stone;;10")], view="cd-band-1",
                targets=("ms-d1-cards", "ms-d1-lives", "ms-d1-photo")),
        mission("ms-d20-cards", DAILY, 12, [(1, "rd_auto;gold;;200")], view="cd-band-20"),
        mission("ms-d40-cards", DAILY, 12, [(1, "rd_auto;gold;;400")], view="cd-band-40"),
        mission("ms-w1-cards", WEEKLY, 12, [(3, "rd_auto;gold;;300"), (6, "rd_auto;gold;;600")], view="cd-band-1"),
        mission("ms-w1-clears", WEEKLY, 3, [(2, "rd_auto;stone;;20")], view="cd-band-1", targets=("ms-w1-cards",)),
        mission("ms-w1-photo", WEEKLY, 3, [(1, "rd_auto;stone;;20")], view="cd-band-1", targets=("ms-d1-photo",)),
        mission("ms-w20-cards", WEEKLY, 12, [(3, "rd_auto;gold;;900")], view="cd-band-20"),
        mission("ms-n-accessory", NORMAL, 29, [(1, "rd_auto;stone;;5")]),
        mission("ms-n-cardlevel", NORMAL, 13, [(5, "rd_auto;stone;;5"), (10, "rd_auto;stone;;10")]),
        mission("ms-n-gold", NORMAL, 36, [(150, "rd_auto;item;item-card_enhance;7"), (1000, "rd_auto;stone;;1")]),
        mission("ms-n-login", NORMAL, 2,
                [(1, "rd_auto;stone;;50"), (4, "rd_auto;stone;;60"), (9, "rd_auto;stone;;70")]),
        mission("ms-n-main-1", NORMAL, 5, [(2, "rd_auto;gold;;500")], targets=("q-1", "q-2")),
        mission("ms-n-main-2", NORMAL, 5, [(1, "rd_auto;gold;;500")], targets=("q-3",), view="cd-area-1"),
        mission("ms-n-manager", NORMAL, 48, [(2, "rd_auto;stone;;5"), (20, "rd_auto;stone;;5")]),
        mission("ms-n-photo", NORMAL, 54, [(1, "rd_auto;stone;;5"), (3, "rd_auto;stone;;6")]),
        mission("ms-n-profile", NORMAL, 40, [(1, "rd_auto;stone;;50")]),
        mission("ms-n-reliability-a", NORMAL, 49, [(10, "rd_auto;stone;;50")], targets=("char-a",)),
        mission("ms-n-reliability-new", NORMAL, 49, [(10, "rd_auto;stone;;50")], targets=("char-new",), view="cd-new"),
        mission("ms-n-skill", NORMAL, 14, [(2, "rd_auto;stone;;5")]),
        mission("ms-n-stars", NORMAL, 21, [(1, "rd_auto;stone;;5"), (3, "rd_auto;stone;;5")]),
        mission("ms-n-ended", NORMAL, 13, [(1, "rd_auto;stone;;5")], view="cd-ended"),
        mission("ms-n-unknown", NORMAL, 4, [(1, "rd_auto;stone;;5")], targets=("cd-unknown",)),
        mission("ms-boost-1", NORMAL, 4, [(1, "rd-set")], targets=("cd-area-1",), event=BEGINNER),
        mission("ms-boost-2", NORMAL, 4, [(1, "rd-set")], targets=("cd-area-2",), event=BEGINNER),
        mission("ms-other-event", NORMAL, 13, [(1, "rd-set")], event="event-other"),
        mission("ms-company", NORMAL, 13, [(1, "rd-set")], companyEnjoyCharacterId="char-a"),
        *extra]
    conditions = masters()["Condition"] + [
        {"id": "cd-band-1", "settings": _band(1, 19)}, {"id": "cd-band-20", "settings": _band(20, 39)},
        {"id": "cd-band-40", "settings": _band(40, 0)},
        {"id": "cd-new", "settings": [{"obtainCharacter": {"characterId": "char-new"}}]},
        {"id": "cd-ended", "settings": [{"term": {"nowAfter": "0", "nowBefore": str(NOON - 60 * DAY)}}]},
        {"id": "cd-unknown", "settings": [{"comebackUser": {}}]},
        {"id": "cd-area-1", "settings": [{"clearArea": {"areaId": "area-main-001"}}]},
        {"id": "cd-area-2", "settings": [{"clearArea": {"areaId": "area-main-002"}}]},
        {"id": "cd-beginner", "settings": [{"gameStartTerm": {"gameStartDatetimeAfter": str(NOON - 30 * DAY),
                                                              "gameStartDatetimeBefore": "0"}}]}]
    return {"Mission": rows, "Condition": conditions, "LoginBonus": [], "ManagerLevel": [
        {"level": level, "requiredExp": str((level - 1) * 1000), "maxCardLevel": level * 10} for level in range(1, 61)],
        "EventMission": [
            {"id": BEGINNER, "order": 900, "viewConditionId": "cd-beginner", "unlockConditionId": "",
             "missionIds": ["ms-boost-1", "ms-boost-2"]},
            {"id": "event-other", "order": 1, "viewConditionId": "", "unlockConditionId": "",
             "missionIds": ["ms-other-event"]}]}


@pytest.fixture(autouse=True)
def no_other_topic(monkeypatch):
    """Which missions are listed depends on what the features name; a test that needs one names it."""
    quiet(monkeypatch)


def new_kit(tmp_path, edit=None, extra=(), **options):
    return Kit(tmp_path, tables=tables(*extra), edit=edit, **options)


@pytest.fixture
def kit(tmp_path):
    return new_kit(tmp_path)


def level(snapshot, value):
    snapshot.user.managerLevel, snapshot.user.managerExp = value, (value - 1) * 1000


def act(kit, *events):
    """One action of another feature, with the events it reports."""
    return kit.mutate(lambda tx: [tx.emit(name, **values) for name, values in events])


def cards(count, card="card-a-3"):
    return "card_level_up", {"card_id": card, "levels": count}


def live(count=1, quest="q-1", score=1, idols=("char-a",)):
    return "live_clear", {"quest_id": quest, "count": count, "score": score, "character_ids": idols}


def state(source, identity):
    row = next(row for row in source if row.missionId == identity)
    return row.currentThreshold, row.progress, row.statusType


def saved(kit, identity):
    return state(kit.snapshot().missions, identity)


def listed(kit):
    return kit.rpc(LIST).userMissions


def receive(kit, *identities, request_id="1"):
    return kit.rpc(RECEIVE, request_id=request_id, missionIds=identities)


@pytest.mark.parametrize("manager,daily,weekly", [
    (1, ["ms-d1-cards", "ms-d1-clears", "ms-d1-lives"], ["ms-w1-cards", "ms-w1-clears"]),
    (19, ["ms-d1-cards", "ms-d1-clears", "ms-d1-lives"], ["ms-w1-cards", "ms-w1-clears"]),
    (20, ["ms-d20-cards"], ["ms-w20-cards"]), (40, ["ms-d40-cards"], [])])
def test_the_list_shows_open_missions_this_server_can_move(tmp_path, manager, daily, weekly):
    kit = new_kit(tmp_path, lambda snapshot: level(snapshot, manager))
    normal = ["ms-n-accessory", "ms-n-cardlevel", "ms-n-gold", "ms-n-login", "ms-n-main-1", "ms-n-manager",
              "ms-n-profile", "ms-n-reliability-a", "ms-n-skill", "ms-n-stars"]
    rows = listed(kit)
    assert [row.missionId for row in rows] == normal + daily + weekly
    assert state(rows, "ms-n-login") == (1, 3, CLEAR) and state(rows, "ms-n-stars") == (1, 0, PROGRESS)
    assert all(row.lastUpdateTime == NOON for row in rows)
    # Missions without progress are only shown; the account keeps none of them.
    assert all(row.progress for row in kit.snapshot().missions)


def test_a_repeated_list_changes_nothing(kit):
    first, before = kit.rpc(LIST), kit.dump()
    assert first.commonResponse.updatedData.missions
    kit.now += HOUR
    second = kit.rpc(LIST)
    assert [state(first.userMissions, row.missionId) for row in first.userMissions] == [
        state(second.userMissions, row.missionId) for row in second.userMissions]
    assert not second.commonResponse.updatedData.missions and kit.dump() == before


def test_an_action_moves_its_missions_through_every_status(kit):
    kit.rpc(LOGIN)
    before = kit.snapshot()
    reply = act(kit, cards(1), cards(1, "card-b-3"), live())
    sent = {row.missionId: (row.currentThreshold, row.progress, row.statusType)
            for row in reply.commonResponse.updatedData.missions}
    assert sent == {"ms-d1-cards": (1, 1, CLEAR), "ms-w1-cards": (3, 2, PROGRESS), "ms-d1-lives": (1, 1, CLEAR),
                    "ms-d1-clears": (3, 2, PROGRESS)}
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    kit.now += HOUR
    reply = act(kit, cards(1))
    sent = {row.missionId: (row.currentThreshold, row.progress, row.statusType, row.lastUpdateTime)
            for row in reply.commonResponse.updatedData.missions}
    # A cleared mission is announced once; the next level-up marks it as waiting.
    assert sent == {"ms-d1-cards": (1, 1, NOT_RECEIVED, kit.now), "ms-w1-cards": (3, 3, CLEAR, kit.now),
                    "ms-w1-clears": (2, 1, PROGRESS, kit.now)}
    act(kit, cards(9))
    assert saved(kit, "ms-w1-cards") == (3, 6, NOT_RECEIVED), "progress stops at the last tier"
    assert saved(kit, "ms-d1-clears") == (3, 2, PROGRESS) and saved(kit, "ms-w1-clears") == (2, 1, PROGRESS)
    assert "ms-d20-cards" not in {row.missionId for row in kit.snapshot().missions}


def test_one_enhancement_counts_every_level_it_gains(kit):
    def grow(tx):
        card = next(card for card in tx.snapshot.cards if card.cardId == "card-a-3")
        grow_card(tx, card, total_exp=600)
    before = kit.snapshot()
    reply = kit.mutate(grow)
    assert saved(kit, "ms-w1-cards") == (3, 6, CLEAR) and saved(kit, "ms-d1-cards") == (1, 1, CLEAR)
    assert saved(kit, "ms-n-cardlevel") == (5, 7, CLEAR)
    assert_reply_covers_changes(before, kit.snapshot(), reply)


@pytest.mark.parametrize("event,identity", [
    (("skill_level_up", {"card_id": "card-a-3", "levels": 2}), "ms-n-skill"),
    (("card_rarity_up", {"card_id": "card-a-3", "levels": 1}), "ms-n-stars")])
def test_other_counted_actions(kit, event, identity):
    act(kit, event)
    assert saved(kit, identity)[2] == CLEAR


def test_the_snapshot_moves_missions_without_events(kit):
    kit.rpc(LIST)

    def change(tx):
        snapshot = tx.snapshot
        level(snapshot, 3)
        snapshot.accessories.add(accessoryId="ac-1", amount=1)
        snapshot.totalCount.pointGoldAmount = 150
        snapshot.characters[0].reliability = 12
        snapshot.quests.add(questId="q-1", lastClearedTime=1)
        snapshot.quests.add(questId="q-3")
    reply = kit.mutate(change)
    moved = {row.missionId: (row.currentThreshold, row.progress, row.statusType)
             for row in reply.commonResponse.updatedData.missions}
    assert moved == {"ms-n-manager": (2, 3, CLEAR), "ms-n-accessory": (1, 1, CLEAR), "ms-n-gold": (150, 150, CLEAR),
                     "ms-n-reliability-a": (10, 10, CLEAR), "ms-n-main-1": (2, 1, PROGRESS)}


def test_clearing_an_area_opens_the_next_mission_and_the_beginner_step(kit):
    assert "ms-n-main-2" not in {row.missionId for row in listed(kit)}

    def clear(tx):
        for quest in ("q-1", "q-2", "q-3"):
            tx.snapshot.quests.add(questId=quest, lastClearedTime=1)
        tx.snapshot.areas.add(areaId="area-main-001", clearQuestCount=2)
    kit.mutate(clear)
    assert saved(kit, "ms-n-main-1") == (2, 2, CLEAR) and saved(kit, "ms-n-main-2") == (1, 1, CLEAR)
    assert saved(kit, "ms-boost-1") == (1, 1, CLEAR)
    assert "ms-boost-1" not in {row.missionId for row in listed(kit)}


def test_the_first_login_of_the_day_and_week_selects_the_level_band(tmp_path):
    kit = new_kit(tmp_path, lambda snapshot: level(snapshot, 19))
    kit.rpc(LOGIN)
    kit.mutate(lambda tx: level(tx.snapshot, 20))
    act(kit, cards(1))
    assert saved(kit, "ms-d1-cards") == (1, 1, CLEAR)
    kit.now = MIDNIGHT  # Sunday: a new day in the old week.
    kit.rpc(LOGIN)
    shown = [row.missionId for row in listed(kit)]
    assert "ms-d20-cards" in shown and "ms-d1-cards" not in shown
    assert "ms-w1-cards" in shown and "ms-w20-cards" not in shown
    kit.now += DAY
    kit.rpc(LOGIN)
    assert "ms-w20-cards" in [row.missionId for row in listed(kit)]


def test_a_reward_of_the_login_transaction_cannot_change_the_band(tmp_path):
    kit = new_kit(tmp_path, lambda snapshot: level(snapshot, 19))
    feature = kit.context.features[0]
    feature.settle = lambda tx: level(tx.snapshot, 20)
    kit.rpc(LOGIN)
    assert kit.snapshot().user.managerLevel == 20 and kit.context.document("missions")["dailyLevel"] == 19


def test_daily_and_weekly_missions_restart_at_midnight(kit):
    kit.now = MIDNIGHT - 1
    act(kit, cards(3))
    assert saved(kit, "ms-d1-cards") == (1, 1, CLEAR) and saved(kit, "ms-w1-cards") == (3, 3, CLEAR)
    kit.now = MIDNIGHT  # No login: the app stayed open over midnight.
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, "ms-d1-cards")
    reply = kit.rpc(LIST)
    assert state(reply.userMissions, "ms-d1-cards") == (1, 0, PROGRESS)
    assert state(reply.commonResponse.updatedData.missions, "ms-d1-cards") == (1, 0, PROGRESS)
    assert saved(kit, "ms-w1-cards") == (3, 3, CLEAR)
    receive(kit, "ms-w1-cards")
    assert saved(kit, "ms-w1-cards") == (6, 3, PROGRESS)
    kit.now = MIDNIGHT + DAY - 1
    act(kit, cards(1))
    assert saved(kit, "ms-w1-cards") == (6, 4, PROGRESS)
    kit.now += 1
    reply = kit.rpc(LOGIN)
    assert state(reply.commonResponse.updatedData.missions, "ms-w1-cards") == (3, 0, PROGRESS)
    act(kit, cards(1))
    assert saved(kit, "ms-w1-cards") == (3, 1, PROGRESS) and saved(kit, "ms-d1-cards") == (1, 1, CLEAR)
    assert saved(kit, "ms-n-login")[1] == 4, "ordinary achievements never restart"


def test_a_clock_moved_backwards_restarts_nothing(kit):
    kit.rpc(LOGIN)
    act(kit, cards(1))
    receive(kit, "ms-d1-cards")
    kit.mutate(lambda tx: level(tx.snapshot, 20))
    before = kit.snapshot()
    kit.now -= 8 * DAY
    kit.rpc(LOGIN)
    assert "ms-d1-cards" in {row.missionId for row in listed(kit)}, "the level band stays as well"
    assert kit.snapshot() == before
    act(kit, cards(1))
    assert saved(kit, "ms-d1-cards") == (1, 1, RECEIVED)
    assert next(row for row in kit.snapshot().missions if row.missionId == "ms-w1-cards").lastUpdateTime == NOON


def test_claims_pay_one_merged_reward_and_move_the_gold_mission_in_the_same_reply(kit):
    kit.rpc(LOGIN)
    act(kit, cards(1), live(2))
    before = kit.snapshot()
    kit.now += HOUR
    reply = receive(kit, "ms-d1-cards", "ms-d1-lives")
    assert [(row.resourceType, row.amountI64, row.beforeAmount, row.afterAmount) for row in reply.results] == [
        (8, 200, 0, 200)]
    sent = reply.commonResponse.updatedData
    assert {row.missionId: (row.progress, row.statusType, row.lastUpdateTime) for row in sent.missions} == {
        "ms-d1-cards": (1, RECEIVED, NOON), "ms-d1-lives": (1, RECEIVED, NOON), "ms-n-gold": (200, CLEAR, kit.now)}
    assert sent.points[0].amount == 200 and sent.totalCount.pointGoldAmount == 200
    assert saved(kit, "ms-d1-clears") == (3, 2, PROGRESS), "a claim is not another clear"
    assert_reply_covers_changes(before, kit.snapshot(), reply)


def test_a_claim_of_a_shown_reward_judges_the_missions_once(kit, monkeypatch):
    judged, settle = [], Missions.settle
    monkeypatch.setattr(Missions, "settle", lambda self, tx: (judged.append(tx.path), settle(self, tx)))
    act(kit, cards(1), live())
    del judged[:]
    receive(kit, "ms-d1-cards", "ms-d1-lives")
    assert judged == [RECEIVE] and kit.snapshot().totalCount.pointGoldAmount == 200
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, "ms-d1-cards", request_id="2")  # Nothing waits any more.
    assert judged == [RECEIVE] * 2


def test_a_claim_judges_first_when_no_row_shows_the_reward_yet(kit):
    """An older handler has changed the account since the last action, so only the claim itself finds the mission done."""
    kit.context.note("missions", lambda saved: {"version": 1, "day": 0, "dailyLevel": 0, "week": 0, "weeklyLevel": 0,
                                                "profileSet": True})
    assert all(row.missionId != "ms-n-profile" for row in kit.snapshot().missions)
    receive(kit, "ms-n-profile")
    assert saved(kit, "ms-n-profile")[2] == RECEIVED


def test_yesterdays_reward_cannot_be_claimed_today(kit):
    act(kit, cards(1))
    kit.now = MIDNIGHT
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, "ms-d1-cards")


def test_one_claim_pays_one_tier_and_shows_the_next(kit):
    kit.rpc(LOGIN)
    assert saved(kit, "ms-n-login") == (1, 4, CLEAR)
    assert receive(kit, "ms-n-login").results[0].amountI64 == 50
    assert saved(kit, "ms-n-login") == (4, 4, CLEAR)
    assert receive(kit, "ms-n-login", request_id="2").results[0].amountI64 == 60
    assert saved(kit, "ms-n-login") == (9, 4, PROGRESS) and kit.snapshot().balance.freeBalance == 110
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, "ms-n-login", request_id="3")


def test_a_tier_cleared_by_a_claim_counts_for_its_parent(kit):
    act(kit, cards(6))
    assert saved(kit, "ms-w1-clears") == (2, 1, PROGRESS)
    before = kit.snapshot()
    reply = receive(kit, "ms-w1-cards")
    assert saved(kit, "ms-w1-cards") == (6, 6, CLEAR) and saved(kit, "ms-w1-clears") == (2, 2, CLEAR)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert receive(kit, "ms-w1-cards", "ms-w1-clears", request_id="2").results[0].amountI64 == 600
    assert saved(kit, "ms-w1-cards") == (6, 6, RECEIVED) and saved(kit, "ms-w1-clears") == (2, 2, RECEIVED)
    act(kit, cards(1))
    assert saved(kit, "ms-w1-cards") == (6, 6, RECEIVED)


def test_a_retry_returns_the_same_reply_and_pays_once(kit):
    act(kit, cards(1))
    path, body = RECEIVE, kit.schema.request_type(RECEIVE)(missionIds=["ms-d1-cards"]).SerializeToString()
    first = kit.routes.handle(path, body, "7")
    after = kit.dump()
    kit.reopen()
    kit.now += DAY
    assert kit.routes.handle(path, body, "7") == first and kit.dump() == after
    kit.refused(RpcCode.INVALID_ARGUMENT, receive, kit, "ms-d1-lives", request_id="7")
    kit.now = NOON
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, "ms-d1-cards", request_id="8")
    kit.refused(RpcCode.INVALID_ARGUMENT, receive, kit, "ms-d1-cards", request_id=None)
    assert kit.snapshot().points[0].amount == 100


@pytest.mark.parametrize("identities", [(), ("ms-d1-cards", "ms-d1-cards"), ("",), ("ms-d1-cards", "ms-nowhere"),
                                        ("ms-other-event",), ("ms-company",)])
def test_malformed_claims_change_nothing(kit, identities):
    act(kit, cards(1))
    kit.refused(RpcCode.INVALID_ARGUMENT, receive, kit, *identities)


@pytest.mark.parametrize("identity", ["ms-d1-lives", "ms-n-stars", "ms-n-photo", "ms-d20-cards", "ms-boost-1"])
def test_a_mission_that_is_not_cleared_pays_nothing(kit, identity):
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, identity)


def test_a_reward_that_does_not_fit_stays_unclaimed_while_the_others_are_paid(tmp_path):
    def edit(snapshot):
        snapshot.points.add(pointType=1, amount=999_850)
    kit = new_kit(tmp_path, edit, extra=[
        mission("ms-n-unpayable", NORMAL, 13, [(1, "rd_auto;photo_all_in_one;phot-1;1")]),
        mission("ms-n-unresolved", NORMAL, 13, [(1, "rd-nowhere")])])
    act(kit, cards(1), live())
    kit.refused(RpcCode.UNIMPLEMENTED, receive, kit, "ms-n-unpayable")
    before = kit.snapshot()
    reply = receive(kit, "ms-n-unpayable", "ms-d1-cards", "ms-d1-lives", "ms-n-unresolved", "ms-n-login")
    # The gold limit admits one daily reward, not both.
    assert [(row.resourceType, row.amountI64) for row in reply.results] == [(8, 100), (15, 50)]
    assert saved(kit, "ms-d1-cards")[2] == RECEIVED and saved(kit, "ms-d1-lives")[2] == CLEAR
    assert saved(kit, "ms-n-unpayable")[2] == saved(kit, "ms-n-unresolved")[2] == CLEAR
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, "ms-d1-lives", request_id="2")


def _imported(snapshot):
    rows = snapshot.missions
    rows.add(missionId="ms-from-another-version", currentThreshold=7, progress=9, statusType=3)
    rows.add(missionId="ms-other-event", currentThreshold=1, progress=1, statusType=2)
    rows.add(missionId="ms-company", currentThreshold=1, progress=1, statusType=2)
    rows.add(missionId="ms-n-photo", currentThreshold=1, progress=2, statusType=3, lastUpdateTime=5)
    rows.add(missionId="ms-n-cardlevel", currentThreshold=10, progress=42, statusType=3, lastUpdateTime=6)
    rows.add(missionId="ms-n-stars", currentThreshold=99, progress=7, statusType=1, lastUpdateTime=6)
    rows.add(missionId="ms-n-ended", currentThreshold=1, progress=1, statusType=3, lastUpdateTime=7)
    rows.add(missionId="ms-d20-cards", currentThreshold=1, progress=1, statusType=3, lastUpdateTime=NOON - HOUR)
    for row in rows:
        row.MergeFromString(UNKNOWN)


def test_imported_rows_are_kept_and_only_missing_ones_are_added(tmp_path):
    kit = new_kit(tmp_path, _imported, starter_version=0)
    before = [row.SerializeToString() for row in kit.snapshot().missions]
    kit.rpc(LOGIN)
    act(kit, ("card_rarity_up", {"card_id": "card-a-3", "levels": 1}))
    rows = listed(kit)
    after = [row.SerializeToString() for row in kit.snapshot().missions]
    assert after[:len(before)] == before and len(after) > len(before)
    shown = {row.missionId: (row.progress, row.statusType) for row in rows}
    # Its own reward of another level band, and a stored photo mission, can still be claimed.
    assert shown["ms-d20-cards"] == (1, NOT_RECEIVED) and shown["ms-n-photo"] == (2, NOT_RECEIVED)
    assert not shown.keys() & {"ms-from-another-version", "ms-other-event", "ms-n-stars", "ms-n-ended", "ms-company"}
    reply = receive(kit, "ms-d20-cards", "ms-n-photo", "ms-n-cardlevel")
    assert [(row.resourceType, row.amountI64) for row in reply.results] == [(8, 200), (15, 15)]
    assert saved(kit, "ms-n-photo") == (3, 2, PROGRESS) and saved(kit, "ms-n-cardlevel") == (10, 42, RECEIVED)
    assert all(UNKNOWN in row.SerializeToString() for row in kit.snapshot().missions[:len(before)])
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, "ms-n-ended", request_id="2")
    kit.now += DAY
    kit.rpc(LOGIN)
    assert saved(kit, "ms-d20-cards") == (1, 0, PROGRESS)
    assert "ms-d20-cards" not in {row.missionId for row in listed(kit)}


def test_a_received_tier_that_was_not_the_last_continues(tmp_path):
    kit = new_kit(tmp_path, lambda snapshot: snapshot.missions.add(
        missionId="ms-n-stars", currentThreshold=1, progress=1, statusType=RECEIVED))
    act(kit, ("card_rarity_up", {"card_id": "card-a-3", "levels": 1}))
    assert saved(kit, "ms-n-stars") == (3, 2, PROGRESS)
    act(kit, ("card_rarity_up", {"card_id": "card-a-3", "levels": 1}))
    assert saved(kit, "ms-n-stars") == (3, 3, CLEAR)


def test_the_beginner_event_lists_every_step_and_opens_from_home(kit):
    home = kit.schema.response_type("/api.Home/Enter")()
    before = kit.dump()
    filled = home.FromString(kit.routes.fill_home(home.SerializeToString()))
    again = home.FromString(kit.routes.fill_home(filled.SerializeToString()))
    for reply in (filled, again):
        assert [(row.id, row.unlocked, row.order) for row in reply.eventInfo.eventMissionInfos] == [
            (BEGINNER, True, 900)]
    assert kit.dump() == before
    kit.mutate(lambda tx: tx.snapshot.areas.add(areaId="area-main-001", clearQuestCount=2))
    info = kit.rpc(EVENT, eventMissionId=BEGINNER).info
    assert (info.id, info.unlocked) == (BEGINNER, True)
    assert [state(info.userMissions, name) for name in ("ms-boost-1", "ms-boost-2")] == [
        (1, 1, CLEAR), (1, 0, PROGRESS)]
    reply = receive(kit, "ms-boost-1")
    assert [(row.resourceId, row.amountI64) for row in reply.results] == [("item-card_enhance", 50), ("", 10)]
    assert state(kit.rpc(EVENT, eventMissionId=BEGINNER).info.userMissions, "ms-boost-1") == (1, 1, RECEIVED)
    kit.refused(RpcCode.UNIMPLEMENTED, kit.rpc, EVENT, eventMissionId="event-other")


def test_the_beginner_event_stays_closed_for_accounts_from_before_it(tmp_path):
    def edit(snapshot):
        snapshot.user.gameStartTime = NOON - 40 * DAY
        snapshot.areas.add(areaId="area-main-001", clearQuestCount=2)
    kit = new_kit(tmp_path, edit)
    home = kit.schema.response_type("/api.Home/Enter")()
    assert not home.FromString(kit.routes.fill_home(home.SerializeToString())).eventInfo.eventMissionInfos
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EVENT, eventMissionId=BEGINNER)
    listed(kit)
    assert "ms-boost-1" not in {row.missionId for row in kit.snapshot().missions}
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, "ms-boost-1")


def test_a_profile_edit_reaches_the_client_with_the_next_reply(kit):
    app = kit.application()
    listed(kit)
    with pytest.raises(RpcFailure):
        kit.send(app, "/api.Profile/UpdateMessage", message="x" * 61)
    assert not app.features.context.document("missions")["profileSet"]
    kit.send(app, "/api.Profile/UpdateMessage", message="hello")
    assert "ms-n-profile" not in {row.missionId for row in kit.snapshot().missions}
    noted = kit.dump()
    kit.routes.observe("/api.Profile/UpdateMessage")
    assert kit.dump() == noted
    reply = kit.send(app, LIST)
    assert state(reply.commonResponse.updatedData.missions, "ms-n-profile") == (1, 1, CLEAR)
    assert state(reply.userMissions, "ms-n-profile") == (1, 1, CLEAR)
    assert kit.send(app, RECEIVE, request_id="9", missionIds=["ms-n-profile"]).results[0].amountI64 == 50
    kit.send(app, "/api.Profile/UpdateMessage", message="again")
    assert not kit.send(app, LIST).commonResponse.updatedData.missions


def test_the_other_account_is_never_touched(kit):
    before = kit.state.snapshot("other")
    kit.rpc(LOGIN)
    act(kit, cards(1))
    receive(kit, "ms-d1-cards")
    assert kit.state.snapshot("other") == before and kit.state.feature_state(
        "other", "missions", kit.schema.fingerprint) is None


@pytest.mark.parametrize("missing", ["Mission", "Condition", "EventMission"])
def test_missions_stay_off_without_their_masters(tmp_path, missing):
    kit = Kit(tmp_path, tables={**tables(), missing: None})
    before = kit.dump()
    for path in (LIST, RECEIVE, EVENT):
        assert kit.routes.handle(path, b"", "1") is None
    kit.routes.observe("/api.Profile/UpdateMessage")
    assert kit.dump() == before
    act(kit, cards(1))
    assert kit.dump() == before


def test_later_events_show_and_move_their_missions_only_when_a_feature_sends_them(tmp_path):
    extra = [mission("ms-d1-shoot", DAILY, 33, [(2, "rd_auto;gold;;100")], view="cd-band-1"),
             mission("ms-n-shoot", NORMAL, 34, [(3, "rd_auto;stone;;5"), (5, "rd_auto;stone;;5")]),
             mission("ms-n-quality", NORMAL, 24, [(30, "rd_auto;stone;;5"), (50, "rd_auto;stone;;5")]),
             mission("ms-d1-fusion", DAILY, 28, [(1, "rd_auto;gold;;100")], view="cd-band-1")]

    def shown(kit):
        return {row.missionId for row in kit.rpc(LIST).userMissions} & {row["id"] for row in extra}
    kit = new_kit(tmp_path, extra=extra)
    kit.context.features = tuple(kind(kit.context) for kind in (Missions,))
    assert not shown(kit)

    class Camera(Feature):
        emits = frozenset({"photo_shoot"})
    kit.context.features = tuple(kind(kit.context) for kind in (Missions, Camera))
    assert shown(kit) == {"ms-d1-shoot", "ms-n-shoot", "ms-n-quality"}

    def shoot(tx):
        tx.snapshot.totalCount.photoShootCount += 3
        tx.touch(tx.snapshot.totalCount, tx.snapshot.photos.add(photoId="p", level=40))
        tx.emit("photo_shoot", count=3, character_ids=("char-a",))
    before = kit.snapshot()
    assert_reply_covers_changes(before, kit.snapshot(), kit.mutate(shoot))
    assert saved(kit, "ms-d1-shoot") == (2, 2, CLEAR) and saved(kit, "ms-n-shoot") == (3, 3, CLEAR)
    assert saved(kit, "ms-n-quality") == (30, 40, CLEAR)


CATEGORIES = "companyEnjoyCharacterMissionCategoryType", "companyTrustMissionCategoryType"


def bond(identity, idol, category, kind, tiers, **values):
    """A mission of the office that belongs to one idol."""
    return mission(identity, NORMAL, kind, tiers, companyEnjoyCharacterId=idol, targets=(idol,),
                   **{CATEGORIES[0]: category}, **values)


def office_kit(tmp_path, *others, edit=None, extra=()):
    stone = "rd_auto;stone;;5"
    rows = [mission("ms-o-lives", NORMAL, 7, [(2, stone)], **{CATEGORIES[1]: 1}),
            mission("ms-o-gold", NORMAL, 35, [(100, stone), (150, stone)], view="cd-area-1", **{CATEGORIES[1]: 4}),
            mission("ms-o-main", NORMAL, 82, [(1, stone), (3, stone)], **{CATEGORIES[1]: 1}),
            mission("ms-o-film", NORMAL, 62, [(5, stone)], targets=("film",), **{CATEGORIES[1]: 3}),
            bond("ms-o-a-live", "char-a", 3, 66, [(3, stone)]), bond("ms-o-new-live", "char-new", 3, 66, [(1, stone)]),
            bond("ms-o-a-photo", "char-a", 1, 68, [(1, stone)]), bond("ms-o-a-present", "char-a", 1, 2301, [(1, stone)]),
            bond("ms-o-a-levels", "char-a", 2, 77, [(5, stone)]), bond("ms-o-b-stars", "char-b", 2, 78, [(3, stone)]),
            bond("ms-o-a-contest", "char-a", 3, 80, [(50, stone)]), *extra]

    class Office(Feature):
        office, areas, emits = True, frozenset({2, 3}), frozenset({"photo_shoot", "item_used", "company_present"})
    kit = new_kit(tmp_path, edit=edit, extra=rows)
    kit.context.features = tuple(kind(kit.context) for kind in (Missions, Office, *others))
    return kit


def office(kit, idol="", category=1, path="/api.Company/Top"):
    """What a screen of the office shows of one category, after it has settled."""
    found = kit.schema.response_type(LIST)().userMissions

    def change(tx):
        missions = tx.context.feature(Missions)
        missions.settle(tx)
        missions.fill_office(tx, idol, category, found)
    kit.mutate(change, path=path)
    return {row.missionId: (row.currentThreshold, row.progress, row.statusType) for row in found}


def test_office_missions_sleep_until_a_feature_runs_the_office(tmp_path):
    kit = office_kit(tmp_path)
    assert not {row.missionId for row in listed(kit)} & {"ms-o-main", "ms-company", "ms-o-a-levels"}
    assert office(kit) == {"ms-o-lives": (2, 0, PROGRESS), "ms-o-main": (1, 0, PROGRESS)}
    assert office(kit, "char-a", 2) == {"ms-o-a-levels": (5, 1, PROGRESS)}
    assert office(kit, "char-b", 2) == {"ms-o-b-stars": (3, 3, CLEAR)}  # The starting stars.
    assert set(office(kit, "char-a", 1)) == {"ms-o-a-photo", "ms-o-a-present"} and office(kit, category=3) != {}
    without = office_kit(tmp_path / "without")
    without.context.features = (Missions(without.context),)
    act(without, live(3))
    assert office(without) == {} and not [row for row in without.snapshot().missions if row.missionId.startswith("ms-o-")]
    without.refused(RpcCode.INVALID_ARGUMENT, receive, without, "ms-o-b-stars")


def test_office_missions_count_events_at_once_and_read_the_account_on_their_own_screens(tmp_path):
    kit = office_kit(tmp_path, edit=lambda snapshot: snapshot.areas.add(areaId="area-main-001", clearQuestCount=2))
    kit.context.catalog.rows("Area").append({"id": "area-daily", "type": 3, "questIds": ["q-day"]})
    kit.context.catalog.rows("Area").append({"id": "area-contest", "type": 2, "questIds": ["q-high"]})
    kit.context.catalog.rows("Quest").extend([{"id": "q-day", "areaId": "area-daily"}, {"id": "q-high", "areaId": "area-contest"}])

    def play(tx):
        for name, values in (live(2, "q-day", 90, ("char-a", "char-new")), live(1, "q-high", 40), live(1, "q-gone", 99)):
            tx.emit(name, **values)
        tx.emit("photo_shoot", count=2, character_ids=("char-b",))
        tx.emit("item_used", item_id="film", count=4)
        tx.emit("item_used", item_id="other", count=9)
        tx.emit("company_present", character_id="char-a", count=1)
        tx.context.grants.grant(tx, [Resource(GOLD, "", 120)])
        tx.touch(tx.snapshot.quests.add(questId="q-1", lastClearedTime=1))
    kit.mutate(play)
    rows = {row.missionId: (row.progress, row.statusType) for row in kit.snapshot().missions if row.missionId.startswith("ms-o-")}
    # An idol that the account does not have has no missions, and the snapshot waits for the office.
    assert rows == {"ms-o-lives": (2, CLEAR), "ms-o-gold": (120, CLEAR), "ms-o-film": (4, PROGRESS),
                    "ms-o-a-live": (3, CLEAR), "ms-o-a-present": (1, CLEAR), "ms-o-a-contest": (40, PROGRESS)}
    assert office(kit)["ms-o-main"] == (1, 1, CLEAR)
    act(kit, live(1, "q-high", 30), live(1, "q-high", 45))
    assert saved(kit, "ms-o-a-contest") == (50, 45, PROGRESS)  # The best score, not their sum.


def test_office_missions_are_claimed_like_the_others_and_an_event_counts_once(tmp_path):
    kit = office_kit(tmp_path, edit=lambda snapshot: snapshot.areas.add(areaId="area-main-001", clearQuestCount=2))
    kit.mutate(lambda tx: tx.context.grants.grant(tx, [Resource(GOLD, "", 100)]))
    before = kit.snapshot()
    reply = receive(kit, "ms-o-gold", "ms-o-b-stars")
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert [row.amountI64 for row in reply.results] == [10]
    assert saved(kit, "ms-o-gold") == (150, 100, PROGRESS) and saved(kit, "ms-o-b-stars") == (3, 3, RECEIVED)

    def twice(tx):
        tx.context.grants.grant(tx, [Resource(GOLD, "", 10)])
        tx.context.feature(Missions).settle(tx)  # A screen settles by itself, and the transaction does again.
    kit.mutate(twice)
    assert saved(kit, "ms-o-gold") == (150, 110, PROGRESS)


def test_a_feature_runs_an_event_whose_missions_begin_again_with_every_period(tmp_path):
    start = [NOON - DAY]

    class Season(Feature):
        mission_events, emits = frozenset({"event-season"}), frozenset({"dream_clear", "dream_generate"})
        answers = frozenset({"cd-grade"})

        def mission_period(self, event, snapshot, now_ms):
            assert event == "event-season"
            return MissionPeriod(start[0], True) if start else None

        def answer(self, name, snapshot, now_ms):
            document = self.context.load("season")
            return document is not None and document["grade"] > 0
    rows = [mission("ms-s-clears", NORMAL, 1603, [(1, "rd_auto;stone;;1"), (5, "rd_auto;stone;;1")], view="cd-ended", event="event-season"),
            mission("ms-s-level", NORMAL, 1606, [(20, "rd_auto;stone;;1")], view="cd-ended", event="event-season"),
            mission("ms-s-grade", NORMAL, 4, [(1, "rd_auto;stone;;1")], view="cd-ended", event="event-season", targets=("cd-grade",)),
            mission("ms-n-level", NORMAL, 1605, [(20, "rd_auto;stone;;1")]),
            mission("ms-n-grade", NORMAL, 4, [(1, "rd_auto;stone;;1")], targets=("cd-grade",))]
    kit = new_kit(tmp_path, extra=rows)
    kit.context.catalog.rows("EventMission").append(
        {"id": "event-season", "order": 1, "viewConditionId": "cd-ended", "unlockConditionId": "cd-ended",
         "missionIds": ["ms-s-clears", "ms-s-level", "ms-s-grade"]})
    kit.context.catalog.rows("Condition").append({"id": "cd-grade", "settings": [{}]})
    kit.context.features = tuple(kind(kit.context) for kind in (Missions, Season))

    def shown():
        info = kit.rpc(EVENT, eventMissionId="event-season").info
        assert (info.id, info.unlocked) == ("event-season", True)
        return {row.missionId: (row.currentThreshold, row.progress, row.statusType) for row in info.userMissions}

    def clear(tx):
        tx.store("season", {"grade": 1})
        tx.emit("dream_clear", count=3, level=30)
        tx.emit("dream_clear", count=1, level=10)
    assert shown() == {"ms-s-clears": (1, 0, PROGRESS), "ms-s-level": (20, 0, PROGRESS), "ms-s-grade": (1, 0, PROGRESS)}
    kit.mutate(clear)  # The grade is stored by the same action.
    assert shown() == {"ms-s-clears": (1, 4, CLEAR), "ms-s-level": (20, 20, CLEAR), "ms-s-grade": (1, 1, CLEAR)}
    assert saved(kit, "ms-n-level") == (20, 20, CLEAR) and saved(kit, "ms-n-grade") == (1, 1, CLEAR)
    assert not [row for row in listed(kit) if row.missionId.startswith("ms-s-")]
    receive(kit, "ms-s-clears")
    start[0] = kit.now = NOON + DAY
    kit.mutate(lambda tx: tx.store("season", {"grade": 0}))
    assert shown() == {"ms-s-clears": (1, 0, PROGRESS), "ms-s-level": (20, 0, PROGRESS), "ms-s-grade": (1, 0, PROGRESS)}
    assert saved(kit, "ms-n-level") == (20, 20, CLEAR)
    start.clear()
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EVENT, eventMissionId="event-season")
    act(kit, ("dream_clear", {"count": 1, "level": 1}))
    assert saved(kit, "ms-s-clears") == (1, 0, PROGRESS)


def test_the_media_account_keeps_its_own_list(tmp_path):
    kit = new_kit(tmp_path, media_mode=True)
    assert kit.routes.handle(LIST, b"", None) is None


@pytest.mark.parametrize("change", [
    {"version": 2}, {"version": True}, {"day": -1}, {"day": "1"}, {"dailyLevel": 1.0}, {"profileSet": 1},
    {"extra": 1}, {"weeklyLevel": None}, {"week": None}])
def test_an_unknown_document_is_refused(kit, change):
    valid = {"version": 1, "day": 1, "dailyLevel": 1, "week": 1, "weeklyLevel": 1, "profileSet": False}
    check_missions(valid)
    with pytest.raises(ValueError):
        check_missions({**valid, **change})
    with pytest.raises(ValueError):
        check_missions({name: value for name, value in valid.items() if name != next(iter(change))} | {"other": 1})


def test_original_masters_pay_every_reward_and_continue_official_accounts(tmp_path):
    """Set both variables to directories that stay outside the repository."""
    masters_dir, captures = os.environ.get("IDOLY_TEST_MASTER_DIR"), os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not masters_dir or not captures:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR and IDOLY_OFFICIAL_USER_GET_DIR to check official accounts")
    files = sorted(Path(captures).glob("*.bin"))
    assert files
    for path in files:
        store, raw = State(tmp_path / (path.stem + ".db")), path.read_bytes()
        store.save_snapshot("player", raw, schema().fingerprint, starter_version=0)
        official = schema().response_type(USER).FromString(raw)
        now = max(official.user.lastLoginTime, official.user.gameStartTime) + 7 * DAY
        routes = FeatureRoutes(schema(), store, "player", Path(masters_dir), clock=lambda: now)

        def rpc(path, request_id=None, **fields):
            body = schema().request_type(path)(**fields).SerializeToString()
            return schema().response_type(path).FromString(routes.handle(path, body, request_id))
        missions = next(feature for feature in routes.context.features if isinstance(feature, Missions))
        for entry in missions._index.listed:
            for reward in entry.rewards.values():
                assert {row.kind for row in routes.context.grants.resources(reward)} <= KINDS, entry.id
        rpc(LOGIN)
        shown = {row.missionId: row for row in rpc(LIST).userMissions}
        kept = {row.missionId: row.SerializeToString() for row in official.missions}
        ordinary = [row for row in official.missions if row.missionId.startswith("ms-normal-")]
        assert all(shown[row.missionId].progress >= row.progress for row in ordinary if "_boost" not in row.missionId)
        after = schema().response_type(USER).FromString(store.snapshot("player")[0])
        assert all(row.SerializeToString() == kept[row.missionId] for row in after.missions
                   if row.missionId.startswith("event-") and row.missionId in kept)
        ready = [row.missionId for row in shown.values() if row.statusType in (CLEAR, NOT_RECEIVED)]
        assert not ready or rpc(RECEIVE, "1", missionIds=ready).results


def test_every_original_office_mission_can_be_paid_and_the_office_wakes_all_that_can_move(tmp_path):
    masters_dir = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not masters_dir:
        pytest.skip("IDOLY_TEST_MASTER_DIR is needed for the original missions")

    class Everything(Feature):
        office, areas, emits = True, frozenset({2, 3, 4, 5}), frozenset(EVENTS)
    routes = FeatureRoutes(schema(), None, "unused", Path(masters_dir))
    context = routes.context
    context.features = (Missions(context), Everything(context))
    index = context.features[0]._index
    rows = [mission for mission in index.missions.values() if mission.office is not None]
    assert len(rows) == 2736 and all(category in range(1, 5) for _idol, category in {row.office for row in rows})
    # Only the unit power, whose formula is lost, and union lives cannot move here.
    assert {row.kind for row in rows if row.id not in index.supported} == {27, 10}
    for row in rows:
        for reward in row.rewards.values():
            (entry,) = context.grants.resources(reward)
            context.grants._check(entry)
            assert entry.kind == COMPANY_POINT and (row.office[0].removeprefix("char-") or "trust") == entry.id.rsplit("-", 1)[1]
    assert not [row.id for row in index.listed if row.kind in (6, 22, 23, 25, 26, 39, 45, 46, 47, 1605) and row.id not in index.supported]
