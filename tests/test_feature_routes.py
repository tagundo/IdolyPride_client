"""Restored features share one transaction, one reply and one ordered dispatch."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import logging
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from feature_kit import DAY, HOUR, NOON, UNKNOWN, USER, Kit, assert_reply_covers_changes, masters, quiet
import test_gifts
import test_lesson_areas
import test_missions
from idoly_local import feature_routes, gameplay, state as state_module
from idoly_local.feature_context import EVENTS, Feature, Login
from idoly_local.gameplay import Gameplay
from idoly_local.grants import GOLD, Resource
from idoly_local.language_settings import LANGUAGES
from idoly_local.lessons import LessonClock, OrdinaryLessons
from idoly_local.message_arrivals import NOTICES
from idoly_local.missions import Missions, check_missions
from idoly_local.rpc import RpcCode
from idoly_local.runtime_facts import RuntimeFacts, Text
from idoly_local.state import State
from idoly_local.tutorial_gates import GATES

PATH = "/api.Card/Enhance"


@pytest.fixture
def kit(tmp_path):
    return Kit(tmp_path)


def use(kit, *features):
    """Replace the restored features of one Kit with small test ones."""
    kit.context.features = tuple(kind(kit.context) for kind in features)


def test_home_stays_untouched_without_a_feature_that_fills_it(kit):
    raw = kit.schema.response_type("/api.Home/Enter")(currentMainAreaId="area").SerializeToString() + UNKNOWN
    use(kit, *(type(feature) for feature in kit.context.features if type(feature).fill_home is Feature.fill_home))
    assert kit.routes.fill_home(raw) is raw


def test_only_features_that_allow_it_run_for_the_media_account(tmp_path):
    kit = Kit(tmp_path, media_mode=True)
    running = [type(feature) for feature in kit.context.features]
    assert running == [kind for kind in feature_routes.FEATURES if kind.media]
    assert {kind.__name__ for kind in running} >= {"CardGrowth", "Diary"} and Missions not in running
    assert kit.routes.handle("/api.Home/Login", b"", None) is None


@pytest.mark.parametrize("last", [0, NOON - DAY, NOON - 12 * HOUR - 1])
@pytest.mark.parametrize("settings", [False, True])
def test_the_first_login_of_a_day_matches_the_older_handler_byte_for_byte(tmp_path, monkeypatch, last, settings):
    def edit(snapshot):
        snapshot.user.lastLoginTime = last
        if last == 0:
            snapshot.user.gameStartTime = 0
    kit = Kit(tmp_path, edit=edit, tables={"LoginBonus": []})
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
            seen.append(login.first_today)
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
    assert seen == [True, True, False]
    assert kit.context.document("bonus") == {"count": 1}


@pytest.mark.parametrize("previous,first", [(0, True), (NOON, False), (NOON - 13 * HOUR, True), (NOON - 6 * DAY, True),
                                            (NOON + DAY, False)])
def test_login_reports_the_first_visit_of_a_day(previous, first):
    assert Login(NOON, previous).first_today is first


def test_a_change_commits_all_parts_and_builds_one_reply(kit):
    def change(tx):
        assert tx.starter_version == 5 and tx.lesson is None and tx.load("sample") is None
        tx.snapshot.user.name = "Changed"
        item = tx.snapshot.items.add(itemId="item-card_skill", amount=1)
        tx.touch(item, tx.snapshot.user)
        item.amount = 9  # The reply carries the final value.
        tx.store("sample", {"list": []})
        tx.lesson = b"clock"
        assert tx.lesson == b"clock" and tx.load("sample") == {"list": []}
    reply = kit.mutate(change)
    common = reply.commonResponse
    assert common.updatedData.items[0].amount == 9 and common.updatedData.user.name == "Changed"
    kit.reopen()
    raw = kit.state.snapshot("player")[0]
    assert kit.snapshot().user.name == "Changed" and UNKNOWN in raw
    assert kit.context.document("sample") == {"list": []} and kit.state.lesson_progress("player")[0] == b"clock"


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


def test_an_account_in_another_order_of_fields_keeps_it_until_something_changes(kit):
    def rename(tx):
        tx.snapshot.user.name = "renamed"
    kit.mutate(rename)
    kit.state.mutate_snapshot("player", kit.schema.fingerprint, lambda raw: UNKNOWN + raw)
    foreign = kit.state.snapshot("player")
    for _ in range(2):
        kit.mutate(lambda tx: None)
        assert kit.state.snapshot("player") == foreign and foreign[0].startswith(UNKNOWN)


def test_a_document_is_checked_by_its_owner_whenever_it_moves(kit):
    def version_one(document):
        if document.get("version") != 1:
            raise ValueError("unknown version")

    class Owner(Feature):
        documents = {"sample": version_one}
    kit.mutate(lambda tx: tx.store("sample", {"version": 2}))
    use(kit, Owner)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.mutate, lambda tx: tx.load("sample"))
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.mutate, lambda tx: tx.store("sample", {}))
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.context.document, "sample")
    kit.mutate(lambda tx: (tx.store("other", {"version": 2}), tx.store("sample", {"version": 1})))
    assert kit.context.document("sample") == {"version": 1} and kit.context.document("other") == {"version": 2}


def test_a_document_is_seen_as_the_running_action_has_stored_it(kit):
    class Owner(Feature):
        documents = {"sample": lambda document: None}
        answers = frozenset({"cd-grade"})

        def answer(self, name, snapshot, now_ms):
            document = self.context.load("sample")
            return None if document is None else document["grade"] > 1

    use(kit, Owner)
    context = kit.context
    context.catalog.rows("Condition").append({"id": "cd-grade", "settings": [{}]})
    seen = []

    def change(tx):
        for grade in (1, 2):
            tx.store("sample", {"grade": grade})
            seen.append(context.conditions.satisfied("cd-grade", tx.snapshot, tx.now_ms))
        with ThreadPoolExecutor(1) as other:  # A reader on another thread does not see an open action.
            seen.append(other.submit(context.load, "sample").result())
    kit.mutate(change)
    assert seen == [False, True, None] and context.load("sample") == {"grade": 2}

    def broken(tx):
        tx.store("sample", {"grade": 9})
        raise ValueError("bug")
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.mutate, broken)
    assert context.load("sample") == {"grade": 2}
    assert context.feature(Owner) is context.features[0] and context.feature(Missions) is None


def test_the_lesson_clock_can_follow_an_area_change_in_the_same_transaction(tmp_path):
    kit = Kit(tmp_path)
    clock_type = OrdinaryLessons(kit.schema, kit.state, "player", kit.master)._progress_type()
    kit.mutate(lambda tx: setattr(tx, "lesson", clock_type(
        lastReceiveTime=NOON - HOUR, currentAreaId="area-main-001").SerializeToString()))
    counted = []

    class Clock(LessonClock):
        def settle(self, tx):
            clock = clock_type.FromString(tx.lesson)
            area = Gameplay._current_area(tx.context, tx.snapshot)
            if clock.currentAreaId != area:
                tx.context.grants.grant(tx, [Resource(GOLD, "", (tx.now_ms - clock.lastReceiveTime) // 10000 * 5)])
                clock.currentAreaId, clock.lastReceiveTime = area, tx.now_ms
                tx.lesson = clock.SerializeToString()

    class Gold(Missions):
        def settle(self, tx):
            counted.append(tx.snapshot.totalCount.pointGoldAmount)
    # The clock must pay before missions look at the lifetime gold.
    use(kit, *({LessonClock: Clock, Missions: Gold}.get(kind, kind) for kind in feature_routes.FEATURES))

    def clear(tx):
        tx.touch(tx.snapshot.areas.add(areaId="area-main-001", clearQuestCount=2, lastClearedTime=tx.now_ms))
    updated = kit.mutate(clear).commonResponse.updatedData
    assert counted == [1800] and updated.points[0].amount == 1800 and updated.totalCount.pointGoldAmount == 1800
    saved = clock_type.FromString(kit.state.lesson_progress("player")[0])
    assert (saved.currentAreaId, saved.lastReceiveTime) == ("area-main-002", NOON)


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
        tx.emit("live_clear", quest_id="q-1", count=1, score=5, character_ids=("char-a",))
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
    def sample(field):
        return "identity" if field.endswith("_id") else ("one", "two") if field.endswith("_ids") else 2
    for name, fields in EVENTS.items():
        values = {field: sample(field) for field in fields}
        kit.mutate(lambda tx, name=name, values=values: tx.emit(name, **values))
        assert seen.pop() == (name, values)
    clear = {"quest_id": "q", "count": 1, "score": 0, "character_ids": ()}
    kit.mutate(lambda tx: tx.emit("live_clear", **clear))  # A score may be zero and a photo may show nobody.
    for name, values in (("unknown", {}), ("live_clear", {"quest_id": "q"}), ("live_clear", {**clear, "quest_id": ""}),
                         ("live_clear", {**clear, "count": 0}), ("live_clear", {**clear, "count": True}),
                         ("live_clear", {**clear, "score": -1}), ("live_clear", {**clear, "character_ids": ["a"]}),
                         ("live_clear", {**clear, "character_ids": ("",)})):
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
            self.context.note("seen", lambda saved: {"path": path})
    app = kit.application()
    assert app.gameplay.catalog is app.features.context.catalog
    assert app.lessons.features is app.story_reads.features is app.home_talks.features is app.features.context
    app.features.context.features = (Probe(app.features.context),)
    kit.send(app, "/api.Profile/UpdateMessage", request_id="9", message="hello")
    assert order == [("/api.Profile/UpdateMessage", "9")]
    assert app.features.context.document("seen") == {"path": "/api.Profile/UpdateMessage"}
    assert kit.send(app, "/api.Home/Enter").hasReceivableGift is True


def test_a_profile_edit_before_the_first_login_changes_only_the_profile(tmp_path):
    """Nobody gets a second reply, so what is due waits for one that the player sees."""
    kit = Kit(tmp_path, edit=test_lesson_areas.wallet, tables={
        **test_missions.tables(), **test_lesson_areas.tables(), "Reward": [*masters()["Reward"], test_gifts.STARTER],
        "LoginBonus": None})  # None leaves the embedded original table.
    app = kit.application()
    kit.send(app, "/api.Home/Enter")  # Starts the lesson clock of the first area.
    def clear(raw):
        snapshot = kit.schema.response_type(USER).FromString(raw)
        snapshot.areas.add(areaId="area-main-001", clearQuestCount=2, lastClearedTime=kit.now)
        return snapshot.SerializeToString()
    kit.state.mutate_snapshot("player", kit.schema.fingerprint, clear)  # As an older version saved it.
    kit.now += HOUR
    before, clock = kit.snapshot(), kit.state.lesson_progress("player")
    expected = type(before).FromString(before.SerializeToString())
    expected.user.name = "Renamed"
    assert kit.send(app, "/api.Profile/UpdateName", name="Renamed").commonResponse.updatedData.user == expected.user
    assert kit.snapshot() == expected and kit.state.lesson_progress("player") == clock
    assert app.features.context.document("missions")["profileSet"]
    assert app.features.context.document("gifts") is app.features.context.document("login_bonus") is None
    reply = kit.send(app, "/api.Home/Login")
    assert {row.notificationType for row in reply.commonResponse.updatedData.notifications} == {2, 3}
    assert "ms-n-profile" in {row.missionId for row in reply.commonResponse.updatedData.missions}
    assert kit.snapshot().points[0].amount > expected.points[0].amount  # The lesson time of the cleared area.
    assert_reply_covers_changes(expected, kit.snapshot(), reply)


def test_a_note_replaces_one_document_and_nothing_else(kit):
    class Owner(Feature):
        documents = {"seen": check_missions}

        def settle(self, tx):
            raise AssertionError("not an action")
    use(kit, Owner)
    good = {"version": 1, "day": 1, "dailyLevel": 1, "week": 1, "weeklyLevel": 1, "profileSet": False}
    snapshot = kit.state.snapshot("player")
    kit.context.note("seen", lambda saved: good if saved is None else pytest.fail("not empty"))
    kit.context.note("seen", lambda saved: {**saved, "day": 2})
    assert kit.context.document("seen") == {**good, "day": 2} and kit.state.snapshot("player") == snapshot
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.context.note, "seen", lambda saved: {**saved, "day": -1})


def test_failed_bookkeeping_never_hides_a_saved_reply(kit, caplog):
    class Broken(Feature):
        observes = frozenset({PATH})

        def observe(self, path):
            self.context.note("seen", lambda saved: {"path": path})

        def on_login(self, tx, login):
            raise AssertionError("not a login")
    use(kit, Broken)
    with kit.state.connect() as db:
        db.execute("UPDATE snapshots SET schema_sha256='other' WHERE profile='player'")
    kit.routes.observe(PATH)
    assert "Feature bookkeeping after " + PATH in caplog.text


def test_a_locked_database_after_the_reply_never_hides_the_reply(kit, caplog, monkeypatch):
    class Probe(Feature):
        observes = frozenset({"/api.Profile/UpdateMessage"})

        def observe(self, path):
            with closing(sqlite3.connect(kit.state.path, isolation_level=None)) as other:
                other.execute("BEGIN IMMEDIATE")
                self.context.note("seen", lambda saved: {})
    app = kit.application()
    app.features.context.features = (Probe(app.features.context),)
    monkeypatch.setattr(state_module, "_BUSY_SECONDS", 0)
    with caplog.at_level(logging.WARNING):
        reply = kit.send(app, "/api.Profile/UpdateMessage", message="hello")
    assert reply.commonResponse.updatedData.profile.message == kit.snapshot().profile.message == "hello"
    assert "database is locked" in caplog.text and app.features.context.document("seen") is None


def test_the_foundation_loads_without_the_mission_module_that_will_be_rewritten():
    source = Path(__file__).resolve().parents[1] / "src"
    code = "import sys; sys.modules['idoly_local.card_level_missions'] = None; import idoly_local.feature_routes"
    result = subprocess.run([sys.executable, "-B", "-c", code], env=os.environ | {"PYTHONPATH": str(source)},
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr


def test_the_ios_runtime_lists_every_feature_module():
    root = Path(__file__).resolve().parents[1]
    listed = set(json.loads((root / "ios-unified/runtime_inputs.json").read_text())["project_modules"])
    names = {"activity_tables", "card_projection", "character_projection", "client_errors", "client_master_patch",
             "conditions", "dream_plan", "feature_context", "feature_routes", "grants", "live_opponents", "live_prepare",
             "main_live_rules", "media_collection", "mission_progress", "periods", "photo_rules", "photo_store",
             "restored_master_data", "restored_masters", "shop_catalog", "showcase_layout"}
    assert {"idoly_local." + name for name in names} <= listed
    assert {kind.__module__ for kind in feature_routes.FEATURES} <= listed


def test_features_see_the_facts_of_the_running_server_and_none_without_one(tmp_path):
    facts = RuntimeFacts(reopened_conditions=frozenset({"cd-banner"}))
    kit = Kit(tmp_path, runtime=facts)
    assert kit.context.runtime is facts and kit.application().features.context.runtime is facts
    facts.photo_pictures = pictures = object()
    assert all(feature.context.runtime.photo_pictures is pictures for feature in kit.context.features)
    # The command line server and the tools pass nothing, and one account never sees the facts of another.
    alone = [kit.application(runtime=None).features.context.runtime for _ in range(2)]
    assert alone[0] == RuntimeFacts() == RuntimeFacts(frozenset(), None) and alone[0] is not alone[1]
    with pytest.raises(AttributeError):
        facts.reopened = frozenset()  # A new fact is declared in runtime_facts.py.


def test_a_feature_sees_the_live_engine_only_while_the_switch_is_on(kit):
    engine = object()
    assert kit.application(live_engine=engine).features.context.live_engine is None
    switched = kit.application(experimental_main_live=True, live_engine=engine)
    assert switched.features.context.live_engine is engine is switched.main_lives.engine


def test_features_name_known_events_and_tutorials_and_share_nothing_that_needs_one_owner():
    known, owners = {gate.tutorial for gate in GATES}, {}
    for kind in feature_routes.FEATURES:
        assert isinstance(kind.emits, property) or kind.emits <= EVENTS.keys(), kind.__name__
        assert isinstance(kind.tutorials, property) or kind.tutorials <= known, kind.__name__
        assert isinstance(kind.announces, property) or kind.announces <= known | set(NOTICES.values()), kind.__name__
        assert kind.pictures.keys() <= kind.documents.keys(), kind.__name__
        shared = [kind.documents, kind.mission_events, *(names for names in (kind.answers, kind.tutorials, kind.announces)
                                                         if not isinstance(names, property))]
        for name in (name for names in shared for name in names):
            assert owners.setdefault(name, kind) is kind, name
    assert sum(kind.office for kind in feature_routes.FEATURES) <= 1


def test_a_quiet_server_hears_only_the_feature_that_a_test_is_about(tmp_path, monkeypatch):
    """So a test about tutorials, notices or missions survives a feature that starts to name some."""
    monkeypatch.setattr(feature_routes.CompanyGrowth, "office", True)
    monkeypatch.setattr(feature_routes.Outings, "tutorials", property(lambda feature: frozenset({50})))
    quiet(monkeypatch, feature_routes.CardSupport)
    features = Kit(tmp_path).context.features
    assert [feature.tutorials for feature in features if feature.tutorials] == [feature_routes.CardSupport.tutorials]
    assert not any(getattr(feature, name) for feature in features if type(feature) is not feature_routes.CardSupport
                   for name in ("announces", "emits", "areas", "answers", "mission_events", "office"))


def test_whatever_moves_missions_settles_before_them():
    order = [kind.__name__ for kind in feature_routes.FEATURES]
    late = {"Missions", "Gifts", "Shops", "CoinMarket", "ExchangeBooths", "Gacha", "VenusRank", "Birthdays", "FishHeaven",
            "Diary", "MessageArrivals"}
    assert set(order[order.index("Missions"):]) == late and order[-1] == "MessageArrivals"
    assert order.index("PracticeBattles") < order.index("LiveReplays")


def test_a_text_of_our_own_comes_in_the_language_of_the_game():
    text = Text("休息", "휴식", "Rest")
    assert [RuntimeFacts(language=language).text(text) for language in LANGUAGES] == list(text)
    assert RuntimeFacts().text(text) == "休息"
