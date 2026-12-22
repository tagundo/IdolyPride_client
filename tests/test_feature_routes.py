"""Restored features share one transaction, one reply and one ordered dispatch."""
import json
from pathlib import Path

import pytest

from feature_kit import DAY, HOUR, NOON, UNKNOWN, USER, Kit
from idoly_local import feature_routes, gameplay
from idoly_local.feature_context import EVENTS, Feature, Login
from idoly_local.rpc import RpcCode
from idoly_local.state import State

PATH = "/api.Card/Enhance"
RESTORED = ("/api.Card/LimitBreak", "/api.Card/SkillEnhance", "/api.Card/LiveAbilityEnhance",
            "/api.Card/ActivityAbilityEnhance", "/api.Card/RankUp", "/api.Item/Sell", "/api.Mission/Receive",
            "/api.Mission/Event", "/api.LoginBonus/List", "/api.LoginBonus/Receive", "/api.Gift/Receive",
            "/api.Gacha/List", "/api.Gacha/Draw", "/api.Gacha/History", "/api.Gacha/Probability",
            "/api.Diary/GetInfos", "/api.Diary/Read")


@pytest.fixture
def kit(tmp_path):
    return Kit(tmp_path)


def use(kit, *features):
    """Replace the restored features of one Kit with small test ones."""
    kit.context.features = tuple(kind(kit.context) for kind in features)


def test_every_unfinished_feature_passes_its_requests_on(kit):
    before = kit.dump()
    for path in RESTORED:
        assert path in kit.schema.methods
        assert kit.routes.handle(path, b"", "1") is None, path
    raw = kit.schema.response_type("/api.Home/Enter")(currentMainAreaId="area").SerializeToString() + UNKNOWN
    assert kit.routes.fill_home(raw) is raw
    kit.routes.observe("/api.Profile/UpdateMessage")
    assert kit.dump() == before


def test_only_features_that_allow_it_run_for_the_media_account(tmp_path):
    kit = Kit(tmp_path, media_mode=True)
    assert [type(feature).__name__ for feature in kit.context.features] == ["Diary"]
    assert kit.routes.handle("/api.Home/Login", b"", None) is None


@pytest.mark.parametrize("last", [0, NOON - DAY, NOON - 12 * HOUR - 1, NOON - 12 * HOUR, NOON - 1, NOON + HOUR])
@pytest.mark.parametrize("settings", [False, True])
def test_home_login_matches_the_older_handler_byte_for_byte(tmp_path, monkeypatch, last, settings):
    def edit(snapshot):
        snapshot.user.lastLoginTime = last
        if last == 0:
            snapshot.user.gameStartTime = 0
    kit = Kit(tmp_path, edit=edit)
    request = kit.schema.request_type("/api.Home/Login")()
    if settings:
        request.settingInfo.soundBgm = 40
        request.settingInfo.MergeFromString(UNKNOWN)
    older = State(tmp_path / "older.db")
    older.replace_account("player", kit.state.account_snapshot("player")[0])
    monkeypatch.setattr(gameplay, "_now_ms", lambda: NOON)
    expected = gameplay.Gameplay(kit.schema, older, "player", kit.master).handle(
        "/api.Home/Login", request.SerializeToString())
    assert kit.routes.handle("/api.Home/Login", request.SerializeToString(), None) == expected
    assert kit.state.account_snapshot("player") == older.account_snapshot("player")


def test_login_hooks_and_settle_share_the_login_transaction(kit):
    seen = []

    class Bonus(feature_routes.LoginBonuses):
        def on_login(self, tx, login):
            seen.append((login.first_today, login.first_this_week))
            tx.store("bonus", {"count": (tx.load("bonus") or {"count": 0})["count"] + login.first_today})

        def settle(self, tx):
            assert tx.load("bonus")["count"] == 1
            tx.touch(tx.snapshot.notifications.add(notificationType=2, valid=True))

    class Broken(Feature):
        def settle(self, tx):
            raise ValueError("bug")
    use(kit, Bonus, Broken)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, "/api.Home/Login")
    use(kit, Bonus)
    reply = kit.rpc("/api.Home/Login")
    assert reply.commonResponse.updatedData.notifications[0].valid
    kit.now += HOUR
    kit.rpc("/api.Home/Login")
    assert seen == [(True, False), (True, False), (False, False)]
    assert kit.context.document("bonus") == {"count": 1}


@pytest.mark.parametrize("previous,day,week", [(0, True, True), (NOON, False, False), (NOON - 13 * HOUR, True, False),
                                               (NOON - 6 * DAY, True, True), (NOON + DAY, False, False)])
def test_login_reports_the_first_visit_of_a_day_and_a_week(previous, day, week):
    login = Login(NOON, previous)
    assert (login.first_today, login.first_this_week) == (day, week)


def test_a_change_commits_all_parts_and_builds_one_reply(kit):
    def change(tx):
        assert tx.starter_version == 5 and tx.lesson is None and tx.load("gifts") is None
        tx.snapshot.user.name = "Changed"
        item = tx.snapshot.items.add(itemId="item-card_skill", amount=1)
        tx.touch(item, tx.snapshot.user)
        item.amount = 9  # The reply carries the final value.
        tx.store("gifts", {"list": []})
        tx.lesson = b"clock"
        assert tx.lesson == b"clock" and tx.load("gifts") == {"list": []}
    reply = kit.mutate(change)
    common = reply.commonResponse
    assert common.updatedData.items[0].amount == 9 and common.updatedData.user.name == "Changed"
    kit.reopen()
    raw = kit.state.snapshot("player")[0]
    assert kit.snapshot().user.name == "Changed" and UNKNOWN in raw
    assert kit.context.document("gifts") == {"list": []} and kit.state.lesson_progress("player")[0] == b"clock"


def test_deleted_rows_reach_the_client_and_leave_the_snapshot(tmp_path):
    def edit(snapshot):
        for number in (1, 2):
            snapshot.decks.add(number=number)
    kit = Kit(tmp_path, edit=edit)

    def change(tx):
        row = tx.snapshot.decks[0]
        tx.touch(row)
        tx.delete("decks", row)
        with pytest.raises(ValueError):
            tx.delete("decks", row)
    common = kit.mutate(change, path="/api.Deck/Delete").commonResponse
    assert [row.number for row in common.deletedData.decks] == [1] and not common.updatedData.decks
    assert [row.number for row in kit.snapshot().decks] == [2]
    # The protocol cannot tell the client that a costume is gone.
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.mutate, lambda tx: tx.delete("costumes", tx.snapshot.costumes[0]))


def test_an_unchanged_snapshot_keeps_its_exact_bytes_and_database(kit):
    before = kit.dump()
    reply = kit.mutate(lambda tx: tx.touch(tx.snapshot.user))
    assert reply.commonResponse.updatedData.user.name == "Tester" and kit.dump() == before
    assert not kit.mutate(lambda tx: None).commonResponse.HasField("updatedData") and kit.dump() == before


def test_a_receipt_replays_the_reply_and_refuses_a_reused_identity(kit):
    calls = []

    def sell(tx):
        calls.append(tx.request.amount)
        tx.snapshot.balance.freeBalance += tx.request.amount
        tx.touch(tx.snapshot.balance)

    def send(request_id, amount=1):
        body = kit.schema.request_type("/api.Item/Sell")(itemId="i", amount=amount).SerializeToString()
        return kit.context.mutate("/api.Item/Sell", body, sell, request_id=request_id, receipt=True)
    first = send("11")
    kit.mutate(lambda tx: tx.touch(tx.snapshot.user))
    kit.reopen()
    assert send("11") == first and calls == [1]
    kit.refused(RpcCode.INVALID_ARGUMENT, send, "11", amount=2)
    for bad in (None, "", "0", "01", "x"):
        kit.refused(RpcCode.INVALID_ARGUMENT, send, bad)
    send("12")
    assert kit.snapshot().balance.freeBalance == 2


def test_a_live_keeps_its_larger_receipt_with_seed_and_time(kit):
    def play(tx):
        tx.seed = 77
        tx.response.questId = "q-1"
        tx.emit("live_clear", quest_id="q-1", count=1)
    live = dict(path="/api.Quest/Start", request_id="5")
    reply = kit.mutate(play, ruleset="live-v5", **live)
    saved = kit.state.main_live_attempt("player", "5")
    assert (saved["seed"], saved["started_time"], saved["ruleset"]) == ("77", NOON, "live-v5")
    assert saved["response"] == reply.SerializeToString()
    assert kit.mutate(lambda tx: pytest.fail("replayed"), ruleset="live-v6", **live) == reply
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.mutate, lambda tx: None, path="/api.Quest/Start",
                request_id="6", ruleset="live-v5")


def test_events_reach_settle_and_reject_an_unknown_shape(kit):
    seen = []

    class Sink(Feature):
        def settle(self, tx):
            seen.extend((event.name, dict(event.values)) for event in tx.events)
    use(kit, Sink)
    samples = {"_id": "identity", "": 2}
    for name, fields in EVENTS.items():
        values = {field: samples["_id" if field.endswith("_id") else ""] for field in fields}
        kit.mutate(lambda tx, name=name, values=values: tx.emit(name, **values))
        assert seen.pop() == (name, values)
    for name, values in (("unknown", {}), ("live_clear", {"quest_id": "q"}),
                         ("live_clear", {"quest_id": "", "count": 1}), ("live_clear", {"quest_id": "q", "count": 0}),
                         ("live_clear", {"quest_id": "q", "count": True})):
        with pytest.raises(TypeError):
            kit.mutate(lambda tx, name=name, values=values: tx.emit(name, **values))


def test_malformed_requests_and_snapshots_are_refused(kit):
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.context.mutate, PATH, b"\xff", lambda tx: None)
    with kit.state.connect() as db:
        db.execute("UPDATE snapshots SET response=x'ff' WHERE profile='player'")
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.context.mutate, PATH, b"", lambda tx: None)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.context.read)
    with kit.state.connect() as db:
        db.execute("UPDATE snapshots SET schema_sha256='other' WHERE profile='player'")
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.context.read)


def test_the_application_asks_features_first_and_fills_home_last(kit):
    order = []

    class Probe(Feature):
        observes = frozenset({"/api.Profile/UpdateMessage"})

        def handle(self, path, plain, request_id):
            order.append((path, request_id))

        def fill_home(self, home, snapshot):
            home.hasReceivableGift = snapshot.user.name == "Tester"

        def observe(self, path):
            self.context.mutate(path, b"", lambda tx: tx.store("seen", {"path": path}))
    app = kit.application()
    assert app.gameplay.catalog is app.features.context.catalog
    assert app.lessons.features is app.story_reads.features is app.home_talks.features is app.features.context
    app.features.context.features = (Probe(app.features.context),)
    kit.send(app, "/api.Profile/UpdateMessage", request_id="9", message="hello")
    assert order == [("/api.Profile/UpdateMessage", "9")]
    assert app.features.context.document("seen") == {"path": "/api.Profile/UpdateMessage"}
    assert kit.send(app, "/api.Home/Enter").hasReceivableGift is True


def test_failed_bookkeeping_never_hides_a_saved_reply(kit, caplog):
    class Broken(Feature):
        observes = frozenset({PATH})

        def observe(self, path):
            self.context.mutate(path, b"", lambda tx: tx.load(3))

        def on_login(self, tx, login):
            raise AssertionError("not a login")
    use(kit, Broken)
    with kit.state.connect() as db:
        db.execute("UPDATE snapshots SET schema_sha256='other' WHERE profile='player'")
    kit.routes.observe(PATH)
    assert "Feature bookkeeping after " + PATH in caplog.text


def test_the_ios_runtime_lists_every_foundation_module():
    root = Path(__file__).resolve().parents[1]
    listed = set(json.loads((root / "ios-unified/runtime_inputs.json").read_text())["project_modules"])
    names = {"card_growth", "card_projection", "conditions", "diary", "feature_context", "feature_routes", "gacha",
             "gifts", "grants", "live_prepare", "login_bonus", "main_live_rules", "media_collection", "missions",
             "restored_master_data", "restored_masters"}
    assert {"idoly_local." + name for name in names} <= listed and len(listed) <= 128
