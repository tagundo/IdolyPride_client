"""Items for the gift box of an ordinary account, and parts of an account that start again."""
import json

import pytest

from feature_kit import Kit, schema
from idoly_local.account_helper import MOST, PARTS, Helper, restarted
from idoly_local.restored_masters import MasterCatalog
from idoly_local.state import State, decode_feature, encode_feature

USER = "/api.User/Get"
ITEMS = [{"id": "item-card_enhance", "type": 1, "value": 1, "salePrice": 1, "description": "", "name": "レッスン", "order": 2},
         {"id": "item-week", "type": 8, "value": 1, "salePrice": 0, "description": "有効期限：入手後7日\n無料", "name": "チケット", "order": 1},
         {"id": "item-dated", "type": 8, "value": 1, "salePrice": 0, "description": "有効期限：4/2(日) 23:59\n期間限定", "name": "期間限定", "order": 3},
         {"id": "-", "type": 8, "value": 1, "salePrice": 0, "description": "", "name": "見本", "order": 4},
         {"id": "item-blank", "type": 8, "value": 1, "salePrice": 0, "description": "", "name": "", "order": 5}]
STONE, GOLD, ITEM, MANAGER_EXP = 15, 8, 1, 14


def own(snapshot):
    snapshot.items.add(itemId="item-card_enhance", amount=7)
    snapshot.points.add(pointType=1, amount=50)
    snapshot.balance.freeBalance, snapshot.balance.paidBalance = 20, 3


@pytest.fixture
def kit(tmp_path):
    return Kit(tmp_path, tables={"Item": ITEMS}, edit=own)


@pytest.fixture
def helper(kit):
    return Helper(kit.schema, kit.state, "player", kit.master)


def entry(kind, amount, identity=""):
    return {"kind": kind, "id": identity, "amount": amount}


def box(kit):
    return [(row["kind"], row["resource"], row["amount"], row["limit"]) for row in kit.context.document("gifts")["list"]]


def test_the_list_has_what_the_gift_box_can_bring(helper):
    def broken(_table):
        raise OSError("no table in this language")
    rows = helper.items(lambda table: {"item-week": "티켓"} if table == "Item" else {})
    assert [(row["kind"], row["id"], row["name"], row["owned"]) for row in rows] == [
        (STONE, "", "", 23), (GOLD, "", "", 50), (MANAGER_EXP, "", "", 0),
        (ITEM, "item-week", "티켓", 0), (ITEM, "item-card_enhance", "レッスン", 7)]
    assert [row.get("days") for row in rows] == [None, None, None, 7, None]
    assert [row["name"] for row in helper.items(broken)][3:] == ["チケット", "レッスン"]


def test_items_wait_in_the_gift_box_and_are_claimed_there(kit, helper):
    helper.give([entry(STONE, 300), entry(GOLD, 900), entry(ITEM, 5, "item-card_enhance")])
    assert box(kit) == [(STONE, "", 300, 0), (GOLD, "", 900, 0), (ITEM, "item-card_enhance", 5, 0)]
    before = kit.snapshot()
    assert before.balance.freeBalance == 20 and [row.valid for row in before.notifications if row.notificationType == 3] == [True]
    helper.give([entry(STONE, 1)])  # A second parcel stands beside the first.
    listed = kit.rpc("/api.Gift/List")
    reply = kit.rpc("/api.Gift/Receive", request_id="1", giftIds=[row.giftId for row in listed.gifts])
    after = kit.snapshot()
    assert len(reply.receivedGiftIds) == 4 and after.balance.freeBalance == 321
    assert next(row.amount for row in after.items if row.itemId == "item-card_enhance") == 12


@pytest.mark.parametrize("entries", [
    [], "item", [entry(STONE, 0)], [entry(STONE, MOST + 1)], [entry(STONE, True)], [entry(STONE, 1, "x")], [entry(ITEM, 1)],
    [entry(2, 1, "card-a-3")], [{"kind": STONE, "id": ""}], [entry(STONE, 1)] * 21])
def test_other_requests_are_refused(kit, helper, entries):
    before = kit.dump()
    with pytest.raises(ValueError, match="^account_items_invalid$"):
        helper.give(entries)
    assert kit.dump() == before


@pytest.mark.parametrize("entries", [[entry(ITEM, 1, "item-none")], [entry(ITEM, 1, "item-dated")], [entry(STONE, 100_000)], [entry(STONE, 1), entry(GOLD, 1_000_000)]])
def test_what_the_account_cannot_take_is_not_sent(kit, helper, entries):
    """Nothing would ever leave the box again that is over a limit of the game."""
    before = kit.dump()
    with pytest.raises(ValueError, match="^account_items_refused$"):
        helper.give(entries)
    assert kit.dump() == before


# ---- Parts from the start ----

AREAS = [{"id": "area-main-001", "type": 1}, {"id": "area-main-002", "type": 1}, {"id": "area-daily", "type": 3}, {"id": "area-tower", "type": 4},
         {"id": "area-ex", "type": 5}, {"id": "area-tutorial", "type": 101}]
QUESTS = [{"id": "q-" + area["id"], "areaId": area["id"]} for area in AREAS]


@pytest.fixture
def accounts(tmp_path):
    (tmp_path / "master").mkdir()
    for name, rows in {"Area": AREAS, "Quest": QUESTS, "Setting": [{"tutorialMessageId": "msg-opening"}]}.items():
        (tmp_path / "master" / (name + ".json")).write_text(json.dumps(rows))
    message, state = schema().response_type(USER), State(tmp_path / "state.db")
    fresh, played = message(), message()
    for snapshot in (fresh, played):
        snapshot.user.name = "Tester"
        snapshot.areas.add(areaId="area-main-001")
        snapshot.missions.add(missionId="ms-first", progress=0)
    for area in AREAS:
        played.quests.add(questId="q-" + area["id"], highestScore=9)
        if area["id"] not in ("area-main-001", "area-tutorial"):
            played.areas.add(areaId=area["id"], clearQuestCount=1)
    played.areas[0].clearQuestCount = 5
    played.missions[0].progress = 3
    played.stories.add(storyId="st-read", statusType=2, isPhotoShot=True)
    played.stories.add(storyId="st-new", statusType=1)
    played.messages.add(messageId="msg-opening", messageStatusType=4)
    played.messages.add(messageId="msg-later", messageStatusType=3)
    played.messageSchedules.add(messageId="msg-later", scheduledTime=5)
    played.telephones.add(telephoneId="tel-1")
    played.loves.add(loveId="love-1", hiddenFavorability=4)
    played.items.add(itemId="item-card_enhance", amount=7)
    for name, snapshot in (("fresh", fresh), ("played", played)):
        state.save_snapshot(name, snapshot.SerializeToString(), schema().fingerprint, starter_version=5)
    with state.connect() as db:
        for feature in ("gifts", "messages", "live_records", "contest", "tower", "missions", "shops", "exchange", "market", "photos"):
            db.execute("INSERT INTO profile_feature_state (profile, feature, response, schema_sha256) VALUES (?, ?, ?, ?)",
                       ("played", feature, encode_feature({"version": 1, "of": feature}), schema().fingerprint))
        db.commit()
    bundles = [state.account_snapshot(name)[0] for name in ("played", "fresh")]
    return lambda *parts: restarted(bundles[0], list(parts), bundles[1], schema(), MasterCatalog(tmp_path / "master")), bundles[0]


def seen(bundle):
    snapshot = schema().response_type(USER).FromString(bundle["tables"]["snapshots"][0]["response"])
    return snapshot, {row["feature"] for row in bundle["tables"]["profile_feature_state"]}


def test_each_part_starts_again_by_itself(accounts):
    restart, bundle = accounts
    before, documents = seen(bundle)
    fields = lambda snapshot: {field.name: value for field, value in snapshot.ListFields()}
    changes = {}
    for part in PARTS:
        after, left = seen(restart(part))
        old, new = fields(before), fields(after)
        changes[part] = {name for name in old if name not in new or str(old[name]) != str(new[name])} | (documents - left)
        assert new.keys() <= old.keys() and left <= documents
    assert changes == {"stories": {"stories"}, "messages": {"messages", "messageSchedules", "telephones"}, "love": {"loves"},
                       "lives": {"areas", "quests", "live_records", "contest"}, "tower": {"areas", "quests", "tower"},
                       "missions": {"missions"}, "shops": {"shops", "exchange", "market"}}
    assert seen(bundle) == (before, documents)  # The account that it came from is not touched.


def test_what_a_part_keeps(accounts):
    restart, _bundle = accounts
    stories, _ = seen(restart("stories"))
    assert [(row.storyId, row.statusType, row.isPhotoShot) for row in stories.stories] == [("st-read", 1, True), ("st-new", 1, False)]
    messages, _ = seen(restart("messages"))
    assert [(row.messageId, row.messageStatusType) for row in messages.messages] == [("msg-opening", 4)]
    lives, _ = seen(restart("lives"))
    assert [row.questId for row in lives.quests] == ["q-area-tower", "q-area-ex", "q-area-tutorial"]
    assert sorted((row.areaId, row.clearQuestCount) for row in lives.areas) == [("area-ex", 1), ("area-main-001", 0), ("area-tower", 1)]
    tower, _ = seen(restart("tower"))
    assert [row.questId for row in tower.quests] == ["q-area-main-001", "q-area-main-002", "q-area-daily", "q-area-tutorial"]
    everything, documents = seen(restart(*PARTS))
    assert documents == {"gifts", "photos"} and [row.amount for row in everything.items] == [7]
    assert [row.progress for row in everything.missions] == [0]


def test_saved_love_progress_goes_with_its_part(accounts):
    restart, bundle = accounts
    bundle["tables"]["profile_love_progress"] = [{"profile": "played", "love_id": "love-1", "response": b"{}"}]
    assert restart("love")["tables"]["profile_love_progress"] == []
    assert len(restart("tower")["tables"]["profile_love_progress"]) == 1


@pytest.mark.parametrize("parts", [[], ["cards"], ["tower", "tower"]])
def test_unknown_parts_are_refused(accounts, parts):
    with pytest.raises(ValueError, match="^account_parts_invalid$"):
        accounts[0](*parts)


def test_the_documents_are_those_of_the_features():
    from idoly_local.feature_routes import FEATURES
    known = {name for feature in FEATURES for name in feature.documents}
    assert {name for part in PARTS.values() for name in part.documents} <= known | {"live_records"}
    assert decode_feature(encode_feature({"version": 1})) == {"version": 1}
