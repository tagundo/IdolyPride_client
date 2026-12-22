"""One feature action commits every table it touches together, or nothing."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import sqlite3
import zlib

import pytest

from idoly_local import state as state_module
from idoly_local.state import (AttemptConflict, FeatureChange, LiveReceipt, Receipt, State, _ACCOUNT_TABLES,
                               _ACCOUNT_TABLES_V1, _ACCOUNT_TABLES_V2, decode_feature, encode_feature,
                               pack_response, unpack_response)

FP = "a" * 64
PATH = "/api.Gacha/Draw"
LIVE = "/api.Quest/Start"


@pytest.fixture
def state(tmp_path):
    value = State(tmp_path / "state.db")
    value.save_snapshot("player", b"original\xf8\x7f\x01", FP, starter_version=5)
    value.save_snapshot("other", b"other", FP)
    return value


def dump(state):
    with state.connect() as db:
        return tuple(db.iterdump())


def receipt(identity="1", body=b"request", path=PATH):
    return Receipt(path, identity, hashlib.sha256(body).hexdigest())


def live(identity="1", ruleset="live-v5"):
    return LiveReceipt(LIVE, identity, "b" * 64, "master", ruleset)


def everything(view):
    return FeatureChange(b"reply", snapshot=view.snapshot + b"+", lesson=b"clock", settings=b"settings",
                         features={"gifts": encode_feature({"version": 1}), "gacha": encode_feature({"n": [1]})})


def test_one_action_commits_every_part_and_reads_them_back(state):
    token, _ = state.login("player")
    before_other = state.account_snapshot("other")

    def read(view):
        assert view.starter_version == 5 and view.lesson() is None and view.feature("gifts") is None
        return everything(view)

    assert state.mutate_feature("player", FP, read) == b"reply"
    reopened = State(state.path)
    assert reopened.snapshot("player") == (b"original\xf8\x7f\x01+", FP)
    assert reopened.lesson_progress("player") == (b"clock", FP) and reopened.settings("player") == (b"settings", FP)
    assert reopened.feature_state("player", "gacha", FP) == {"n": [1]}
    assert reopened.feature_state("player", "missions", FP) is None
    assert reopened.authenticated(token, "player") and reopened.account_snapshot("other") == before_other

    def again(view):
        assert view.lesson() == b"clock" and decode_feature(view.feature("gifts")) == {"version": 1}
        return FeatureChange(b"second")

    before = dump(reopened)
    assert reopened.mutate_feature("player", FP, again) == b"second"
    assert dump(reopened) == before


@pytest.mark.parametrize("table", ["snapshots", "profile_lesson_progress", "profile_settings",
                                   "profile_feature_state", "preference_receipts"])
def test_a_failure_at_any_step_leaves_nothing_half_written(state, table):
    state.mutate_feature("player", FP, lambda view: FeatureChange(b"", lesson=b"1", settings=b"1",
                         features={"gifts": encode_feature({"version": 0})}))
    with state.connect() as db:
        for action in ("INSERT", "UPDATE"):
            db.execute(f"CREATE TRIGGER stop_{action} BEFORE {action} ON {table} "
                       "BEGIN SELECT RAISE(ABORT,'interrupted'); END")
    before = dump(state)
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        state.mutate_feature("player", FP, everything, receipt=receipt())
    assert dump(state) == before


def test_a_process_that_dies_before_commit_leaves_nothing_half_written(state):
    before = dump(state)
    with closing(sqlite3.connect(state.path)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE snapshots SET response=? WHERE profile='player'", (b"partial",))
        db.execute("INSERT INTO profile_feature_state VALUES ('player','gifts',?,?)", (b"{}", FP))
    assert dump(State(state.path)) == before


def test_callback_errors_and_invalid_changes_roll_back(state):
    before = dump(state)
    for value in (None, (b"a", b"b"), FeatureChange("text"), FeatureChange(b"", snapshot="text"),
                  FeatureChange(b"", features={"Bad Name": b"{}"}), FeatureChange(b"", features={"gifts": b"[]"}),
                  FeatureChange(b"", features={"gifts": b"{" + b" " * (1024 * 1024) + b"}"}),
                  FeatureChange(b"", seed=1, started_time=1)):
        with pytest.raises(ValueError):
            state.mutate_feature("player", FP, lambda view, value=value: value)
    with pytest.raises(ZeroDivisionError):
        state.mutate_feature("player", FP, lambda view: 1 // 0)
    with pytest.raises(ValueError, match="no snapshot for this schema"):
        state.mutate_feature("player", "c" * 64, everything)
    with pytest.raises(ValueError, match="no snapshot for this schema"):
        state.mutate_feature("missing", FP, everything)
    assert dump(state) == before


def test_a_retry_replays_its_reply_and_a_changed_body_is_refused(state):
    calls = []

    def draw(view):
        calls.append(1)
        return FeatureChange(b"drawn-" + str(len(calls)).encode(), snapshot=view.snapshot + b"-ticket",
                             features={"gacha": encode_feature({"draws": len(calls)})})

    first = state.mutate_feature("player", FP, draw, receipt=receipt())
    state.mutate_feature("player", FP, lambda view: FeatureChange(b"later", snapshot=b"later"))
    before = dump(state)
    assert State(state.path).mutate_feature("player", FP, draw, receipt=receipt()) == first == b"drawn-1"
    with pytest.raises(AttemptConflict):
        state.mutate_feature("player", FP, draw, receipt=receipt(body=b"another request"))
    assert dump(state) == before and len(calls) == 1
    assert state.mutate_feature("player", FP, draw, receipt=receipt(path="/api.Gift/Receive")) == b"drawn-2"
    with ThreadPoolExecutor(max_workers=6) as executor:
        results = set(executor.map(lambda _: state.mutate_feature("player", FP, draw, receipt=receipt("7")), range(12)))
    assert results == {b"drawn-3"} and len(calls) == 3


@pytest.mark.parametrize("bad", [Receipt(PATH, "01", "b" * 64), Receipt(PATH, "1", "b" * 63),
                                 Receipt("Gacha/Draw", "1", "b" * 64), LiveReceipt(LIVE, "1", "b" * 64, "", "v")])
def test_incomplete_receipts_never_run_the_action(state, bad):
    with pytest.raises(ValueError):
        state.mutate_feature("player", FP, lambda view: pytest.fail("ran"), receipt=bad)


def test_snapshot_import_clears_only_its_own_feature_rows(state):
    for profile in ("player", "other"):
        state.mutate_feature(profile, FP, everything)
    kept = state.account_snapshot("other")
    state.save_snapshot("player", b"imported", FP)
    assert state.feature_state("player", "gifts", FP) is None
    assert state.account_snapshot("player")[0]["tables"]["profile_feature_state"] == []
    assert state.account_snapshot("other") == kept


def test_a_database_from_an_older_version_opens_with_every_row_unchanged(state):
    state.mutate_preference_snapshot("player", FP, "5", "c" * 64, "/api.Photo/SwitchLock",
                                     lambda raw: (raw + b"!", b"toggled"))
    token, _ = state.login("player")
    before = state.account_snapshot("player")
    with state.connect() as db:
        db.execute("DROP TABLE profile_feature_state")
    reopened = State(state.path)
    assert reopened.account_snapshot("player") == before and reopened.authenticated(token, "player")


def older(state):
    """Make the database look like one that an older app left; returns its content."""
    with state.connect() as db:
        db.execute("DROP TABLE profile_feature_state")
    return dump(state)


def copy_of(state):
    path = state.path.parent / "account-management" / ("before-schema-3-" + state.path.name)
    with closing(sqlite3.connect(path)) as db:
        return path, tuple(db.iterdump())


def test_an_older_database_is_copied_once_as_the_older_app_left_it(state):
    assert not (state.path.parent / "account-management").exists()  # Nothing to protect in a new database.
    before = older(state)
    State(state.path)
    path, content = copy_of(state)
    assert content == before and dump(state) != before
    assert path.stat().st_mode & 0o777 == 0o600 and list(path.parent.iterdir()) == [path]
    raw = path.read_bytes()
    state.mutate_feature("player", FP, everything)
    State(state.path)
    older(state)  # An older app that still opens the database must not replace the first copy.
    State(state.path)
    assert path.read_bytes() == raw and list(path.parent.iterdir()) == [path]


def test_a_failed_copy_leaves_the_older_database_untouched(state, monkeypatch):
    before = older(state)
    monkeypatch.setattr(state_module.os, "replace", lambda *_: (_ for _ in ()).throw(OSError(28, "No space left")))
    with pytest.raises(OSError):
        State(state.path)
    assert dump(state) == before and list((state.path.parent / "account-management").iterdir()) == []
    monkeypatch.undo()
    State(state.path)
    assert copy_of(state)[1] == before


def test_threads_that_open_an_older_database_together_copy_it_before_any_change(state):
    before = older(state)
    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(lambda _: State(state.path), range(16)))
    path, content = copy_of(state)
    assert content == before and list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("version,tables", [(1, _ACCOUNT_TABLES_V1), (2, _ACCOUNT_TABLES_V2)])
def test_older_bundles_upgrade_without_inventing_rows(state, version, tables):
    state.mutate_feature("player", FP, everything)
    current, revision = state.account_snapshot("player")
    assert current["schema"] == 3 and len(current["tables"]) == len(_ACCOUNT_TABLES) == 9
    names = [table for table, _columns, _keys in tables]
    old = {"schema": version, "profile": "player", "tables": {name: current["tables"][name] for name in names}}
    upgraded = State.upgrade_account(old)
    assert upgraded["schema"] == 3 and all(upgraded["tables"][name] == old["tables"][name] for name in names)
    assert all(rows == [] for name, rows in upgraded["tables"].items() if name not in names)
    with pytest.raises(ValueError, match="bundle_schema_invalid"):
        State.upgrade_account({**current, "schema": version})
    state.replace_account("copy", current)
    copied = state.account_snapshot("copy")[0]
    assert copied["tables"]["profile_feature_state"] == [
        {**row, "profile": "copy"} for row in current["tables"]["profile_feature_state"]]
    assert state.account_snapshot("player")[1] == revision


def test_large_live_replies_are_compressed_and_old_plain_rows_still_replay(state):
    reply = b"\x0a\x04live" * 20000

    def play(view):
        return FeatureChange(reply, seed=(1 << 64) - 1, started_time=1794234000000)

    assert state.mutate_feature("player", FP, play, receipt=live()) == reply
    with state.connect() as db:
        stored = db.execute("SELECT response FROM main_live_attempts").fetchone()[0]
        assert len(stored) < 2000 and stored[:1] == b"\0"
        db.execute("INSERT INTO main_live_attempts VALUES ('player','2',?,?,?,'master','live-v4','9',5,?)",
                   ("b" * 64, LIVE, FP, reply))
    restarted = State(state.path)
    never = lambda view: pytest.fail("settled live was computed again")
    assert restarted.mutate_feature("player", FP, never, receipt=live()) == reply
    assert restarted.mutate_feature("player", FP, never, receipt=live("2", "live-v9")) == reply
    assert restarted.main_live_attempt("player", "1")["response"] == reply


@pytest.mark.parametrize("raw", [b"", b"small", b"\x0a\x00", b"\x78\x9c not zlib", b"x" * 9999,
                                 state_module._PACKED, state_module._PACKED + b"collision"])
def test_stored_replies_restore_exact_bytes(raw):
    assert unpack_response(pack_response(raw)) == raw


def test_damaged_or_oversized_compressed_replies_are_refused(monkeypatch):
    packed = pack_response(b"x" * 9999)
    for damaged in (packed[:-3], packed + b"tail", state_module._PACKED + b"garbage"):
        with pytest.raises(ValueError, match="stored_response_invalid"):
            unpack_response(damaged)
    monkeypatch.setattr(state_module, "_RESPONSE_MAX_BYTES", 9998)
    with pytest.raises(ValueError, match="stored_response_invalid"):
        unpack_response(packed)
    with pytest.raises(ValueError, match="stored_response_invalid"):
        unpack_response(state_module._PACKED + zlib.compress(b"x" * 10**6))


def test_only_the_newest_replies_are_kept_per_profile(state):
    # Request identities are not ordered, so insertion order must decide.
    identities = [str(1000 - number) for number in range(300)]
    for profile in ("player", "other"):
        for number, identity in enumerate(identities[:300 if profile == "player" else 3]):
            state.mutate_feature(profile, FP, lambda view, number=number: FeatureChange(str(number).encode()),
                                 receipt=receipt(identity))
    never = lambda view: pytest.fail("a kept reply was recomputed")
    for number in range(300 - state_module.PREFERENCE_RECEIPTS_KEPT, 300):
        assert state.mutate_feature("player", FP, never, receipt=receipt(identities[number])) == str(number).encode()
    with state.connect() as db:
        counts = dict(db.execute("SELECT profile,COUNT(*) FROM preference_receipts GROUP BY profile").fetchall())
    assert counts == {"player": 256, "other": 3}

    # A clock moved backwards must not discard the live that was just played.
    for number in range(40):
        state.mutate_feature("player", FP, lambda view, number=number: FeatureChange(
            b"live", seed=0, started_time=10**6 - number), receipt=live(str(number + 1)))
    kept = {row["request_id"] for row in state.account_snapshot("player")[0]["tables"]["main_live_attempts"]}
    assert kept == {str(number + 1) for number in range(8, 40)}


def test_an_old_oversized_history_is_trimmed_on_open_and_on_import(state):
    with state.connect() as db:
        # An older version imported these rows by identity, newest live first.
        for number in reversed(range(100)):
            db.execute("INSERT INTO main_live_attempts VALUES (?,?,?,?,?,'master','live-v5','1',?,?)",
                       ("player", str(500 - number), "b" * 64, LIVE, FP, number + 1, b"plain"))
    before = state.snapshot("player"), state.account_snapshot("other")
    old, _revision = state.account_snapshot("player")
    assert len(old["tables"]["main_live_attempts"]) == 100
    revision = state.replace_account("copy", old)
    copied, saved_revision = state.account_snapshot("copy")
    reopened = State(state.path)
    trimmed = reopened.account_snapshot("player")[0]
    expected = {str(500 - number) for number in range(68, 100)}
    for bundle in (copied, trimmed):
        assert {row["request_id"] for row in bundle["tables"]["main_live_attempts"]} == expected
    assert revision == saved_revision == reopened.account_snapshot("copy")[1]
    assert (reopened.snapshot("player"), reopened.account_snapshot("other")) == before

    # The newest imported live must be the last one to be dropped later.
    for number in range(31):
        state.mutate_feature("copy", FP, lambda view: FeatureChange(b"new", seed=0, started_time=1),
                             receipt=live(str(number + 1)))
    kept = {row["request_id"] for row in state.account_snapshot("copy")[0]["tables"]["main_live_attempts"]}
    assert "401" in kept and "402" not in kept


@pytest.mark.parametrize("value", [None, [], {"a": float("nan")}, {"a": b"bytes"}, {"a": "x" * (1024 * 1024)},
                                   {1: "integer key"}, {"a": (1, 2)}, {"a": "\ud800"}])
def test_feature_documents_are_strict_bounded_json_objects(value):
    with pytest.raises(ValueError):
        encode_feature(value)


def test_feature_documents_are_canonical_unicode():
    assert decode_feature(b'{"a": "\\ud83d\\ude00", "b": 1e3}') == {"a": "\U0001f600", "b": 1000.0}
    raw = encode_feature({"b": "소라", "a": [1, None, True]})
    assert raw == '{"a":[1,null,true],"b":"소라"}'.encode() and json.loads(raw) == decode_feature(raw)
    for bad in (b"", b"{", b"[]", b'{"a":1,"a":2}', b'{"a":Infinity}', b'{"a":NaN}', b'{"a":1e999}', b'{"a":[-1e999]}',
                b'{"a":"\\ud800"}', b'{"\\udfff":1}', b"[" * 200000, b"\xff", bytearray(b"{}")):
        with pytest.raises(ValueError, match="feature_state_invalid"):
            decode_feature(bad)
