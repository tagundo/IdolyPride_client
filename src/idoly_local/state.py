"""Persist local profiles and opaque local sessions, never Firebase credentials."""

from __future__ import annotations

import hashlib
import base64
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
import zlib
from collections.abc import Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path


# Explicitly owned account tables; sessions are deliberately never portable.
_ACCOUNT_TABLES_V1 = (
    ("profiles", ("name", "server_id", "public_id"), ("name",)),
    ("snapshots", ("profile", "response", "schema_sha256"), ("profile",)),
    ("profile_settings", ("profile", "response", "schema_sha256"), ("profile",)),
    ("starter_profiles", ("profile", "version"), ("profile",)),
    ("profile_lesson_progress", ("profile", "response", "schema_sha256"), ("profile",)),
    ("preference_receipts", ("profile", "path", "request_id", "request_sha256", "schema_sha256", "response"),
     ("profile", "path", "request_id")),
    ("main_live_attempts", ("profile", "request_id", "request_sha256", "path", "schema_sha256", "master_version",
                            "ruleset", "seed", "started_time", "response"), ("profile", "request_id")),
)
_ACCOUNT_TABLES_V2 = _ACCOUNT_TABLES_V1 + (
    ("profile_love_progress", ("profile", "love_id", "response", "schema_sha256", "ruleset_sha256"),
     ("profile", "love_id")),
)
_ACCOUNT_TABLES = _ACCOUNT_TABLES_V2 + (
    ("profile_feature_state", ("profile", "feature", "response", "schema_sha256"), ("profile", "feature")),
)
# Kept only on this device: login sessions, and the open outing of the media
# gallery, which its account row deletes by cascade.
_LOCAL_TABLES = frozenset(("sessions", "media_excursion_state"))
ACCOUNT_SCHEMA = 3
_ACCOUNT_SCHEMAS = {1: _ACCOUNT_TABLES_V1, 2: _ACCOUNT_TABLES_V2, ACCOUNT_SCHEMA: _ACCOUNT_TABLES}
_ACCOUNT_MAX_BYTES = 64 * 1024 * 1024
_ACCOUNT_MAX_ROWS = 20000
_RESPONSE_MAX_BYTES = 32 * 1024 * 1024
_BUSY_SECONDS = 10
_ROW_MAX_BYTES = {"profile_love_progress": 128 * 1024, "profile_feature_state": 1024 * 1024}

# Retry replies kept per profile. An older request is executed as a new one.
PREFERENCE_RECEIPTS_KEPT = 256
LIVE_ATTEMPTS_KEPT = 32
_RETAINED = (("preference_receipts", PREFERENCE_RECEIPTS_KEPT), ("main_live_attempts", LIVE_ATTEMPTS_KEPT))
# Protobuf forbids field number zero, so no reply stored by an older version
# can begin with this marker.
_PACKED = b"\x00idoly-zlib-1\x00"
_FEATURE = re.compile(r"[a-z][a-z0-9_]{0,63}")


def _portable_value(value):
    if type(value) is bytes:
        return {"$bytes": base64.b64encode(value).decode("ascii")}
    raise ValueError("Account values must be SQLite scalar values")


def pack_response(raw: bytes) -> bytes:
    """Compress a large stored reply; ``unpack_response`` restores exact bytes."""
    packed = _PACKED + zlib.compress(raw, 6)
    return packed if len(packed) < len(raw) or raw.startswith(_PACKED) else raw


def unpack_response(value) -> bytes:
    """Read a stored reply, including plain rows written by older versions."""
    raw = bytes(value)
    if not raw.startswith(_PACKED):
        return raw
    inflater = zlib.decompressobj()
    try:
        result = inflater.decompress(raw[len(_PACKED):], _RESPONSE_MAX_BYTES + 1)
    except zlib.error:
        raise ValueError("stored_response_invalid") from None
    if not inflater.eof or inflater.unused_data or len(result) > _RESPONSE_MAX_BYTES:
        raise ValueError("stored_response_invalid")
    return result


def encode_feature(value: dict) -> bytes:
    """Return the canonical bytes of one feature document."""
    if type(value) is not dict:
        raise ValueError("feature_state_invalid")
    try:
        raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False).encode("utf-8")
    except TypeError:
        raise ValueError("feature_state_invalid") from None
    if len(raw) > _ROW_MAX_BYTES["profile_feature_state"]:
        raise ValueError("feature_state_bound")
    # JSON would silently turn integer keys into text and tuples into lists.
    if json.loads(raw) != value:
        raise ValueError("feature_state_invalid")
    return raw


def _feature_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("feature_state_invalid")
    return result


def decode_feature(raw: bytes) -> dict:
    """Parse one strict feature document. Each feature validates its own fields."""
    if type(raw) is not bytes or not 0 < len(raw) <= _ROW_MAX_BYTES["profile_feature_state"]:
        raise ValueError("feature_state_invalid")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_feature_object)
        # JSON can spell values that could never be saved again, such as NaN,
        # 1e999 or half of a surrogate pair.
        encode_feature(value)
    except (ValueError, RecursionError):
        raise ValueError("feature_state_invalid") from None
    return value


class AttemptConflict(ValueError):
    """A request identity was already used for different live input."""


@dataclass(frozen=True)
class Receipt:
    """One client request whose stored reply is replayed instead of repeated."""

    path: str
    request_id: str
    request_sha256: str


@dataclass(frozen=True)
class LiveReceipt(Receipt):
    """A live request; its larger reply is kept with the seed and start time."""

    master_version: str
    ruleset: str


@dataclass(frozen=True)
class FeatureChange:
    """Everything one action commits together. ``None`` leaves a part unchanged."""

    response: bytes
    snapshot: bytes | None = None
    lesson: bytes | None = None
    settings: bytes | None = None
    features: Mapping[str, bytes] = field(default_factory=dict)
    seed: int | None = None
    started_time: int | None = None


class FeatureView:
    """Stored rows of one profile, readable only while its transaction is open."""

    def __init__(self, db, profile, schema_sha256, snapshot, starter_version):
        self._db, self._profile, self._schema_sha256 = db, profile, schema_sha256
        self.snapshot, self.starter_version = snapshot, starter_version

    def _read(self, sql, *keys):
        row = self._db.execute(sql, (self._profile, *keys)).fetchone()
        if row is None:
            return None
        if row["schema_sha256"] != self._schema_sha256:
            raise ValueError("Local feature state uses a different schema")
        return bytes(row["response"])

    def lesson(self) -> bytes | None:
        return self._read("SELECT response,schema_sha256 FROM profile_lesson_progress WHERE profile=?")

    def feature(self, name: str) -> bytes | None:
        return self._read("SELECT response,schema_sha256 FROM profile_feature_state "
                          "WHERE profile=? AND feature=?", name)


class State:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._keep_older_copy()
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS profiles (
                    name TEXT PRIMARY KEY,
                    server_id TEXT NOT NULL,
                    public_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    profile TEXT NOT NULL REFERENCES profiles(name),
                    expires_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS snapshots (
                    profile TEXT PRIMARY KEY REFERENCES profiles(name),
                    response BLOB NOT NULL,
                    schema_sha256 TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS profile_settings (
                    profile TEXT PRIMARY KEY REFERENCES profiles(name),
                    response BLOB NOT NULL,
                    schema_sha256 TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS starter_profiles (
                    profile TEXT PRIMARY KEY REFERENCES profiles(name),
                    version INTEGER NOT NULL CHECK(version >= 0)
                );
                CREATE TABLE IF NOT EXISTS profile_lesson_progress (
                    profile TEXT PRIMARY KEY REFERENCES profiles(name),
                    response BLOB NOT NULL,
                    schema_sha256 TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS preference_receipts (
                    profile TEXT NOT NULL REFERENCES profiles(name),
                    path TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL,
                    schema_sha256 TEXT NOT NULL,
                    response BLOB NOT NULL,
                    PRIMARY KEY(profile, path, request_id)
                );
                CREATE TABLE IF NOT EXISTS main_live_attempts (
                    profile TEXT NOT NULL REFERENCES profiles(name),
                    request_id TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL,
                    path TEXT NOT NULL,
                    schema_sha256 TEXT NOT NULL,
                    master_version TEXT NOT NULL,
                    ruleset TEXT NOT NULL,
                    seed TEXT NOT NULL,
                    started_time INTEGER NOT NULL,
                    response BLOB NOT NULL,
                    PRIMARY KEY(profile, request_id)
                );
                CREATE TABLE IF NOT EXISTS profile_love_progress (
                    profile TEXT NOT NULL REFERENCES profiles(name),
                    love_id TEXT NOT NULL,
                    response BLOB NOT NULL,
                    schema_sha256 TEXT NOT NULL,
                    ruleset_sha256 TEXT NOT NULL,
                    PRIMARY KEY(profile, love_id)
                );
                CREATE TABLE IF NOT EXISTS profile_feature_state (
                    profile TEXT NOT NULL REFERENCES profiles(name),
                    feature TEXT NOT NULL,
                    response BLOB NOT NULL,
                    schema_sha256 TEXT NOT NULL,
                    PRIMARY KEY(profile, feature)
                );
            """)
            # Older versions never removed retry replies, which could push an
            # account past its export limit before the next action trims it.
            # They also imported lives out of play order, so trust the clock.
            for table, kept in _RETAINED:
                newest = "started_time DESC,rowid DESC" if table == "main_live_attempts" else "rowid DESC"
                for row in db.execute("SELECT profile FROM " + table + " GROUP BY profile HAVING COUNT(*)>?",
                                      (kept,)).fetchall():
                    self._retain(db, row["profile"], table, kept, newest)
        path.chmod(0o600)

    def _keep_older_copy(self):
        """Copy a database once as an older app left it, before this version changes it.

        That change cannot be undone, and an older app may be unable to export
        its accounts at all. Nothing in the app reads the copy. Without room
        for it the database stays as it is and does not open.
        """
        folder = self.path.parent / "account-management"
        target = folder / f"before-schema-{ACCOUNT_SCHEMA}-{self.path.name}"
        if not self.path.is_file() or target.exists():
            return

        def older(db):
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return ("profiles" in tables and not {row[0] for row in _ACCOUNT_TABLES} <= tables
                    and db.execute("SELECT 1 FROM profiles").fetchone() is not None)

        with closing(sqlite3.connect(self.path, timeout=_BUSY_SECONDS)) as source:
            if not older(source):
                return
            folder.mkdir(mode=0o700, exist_ok=True)
            temporary = folder / f".{uuid.uuid4().hex}.tmp"
            try:
                with closing(sqlite3.connect(temporary)) as copy:
                    source.backup(copy)
                    complete = older(copy)  # Another thread may have updated the database meanwhile.
                if complete:
                    temporary.chmod(0o600)
                    with temporary.open("rb+") as saved:
                        os.fsync(saved.fileno())
                    os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _retain(db, profile, table, kept, newest="rowid DESC"):
        # After an action, insertion order decides: a wall clock moved back must
        # not discard the reply that was just stored.
        db.execute("DELETE FROM " + table + " WHERE profile=? AND rowid NOT IN (SELECT rowid FROM " + table
                   + " WHERE profile=? ORDER BY " + newest + " LIMIT ?)", (profile, profile, kept))

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=_BUSY_SECONDS)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def login(self, profile: str) -> tuple[str, dict]:
        now = int(time.time())
        token = "local-" + secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
            row = self._ensure_profile(db, profile)
            db.execute("INSERT INTO sessions VALUES (?,?,?)", (token_hash, profile, now + 86400 * 30))
        return token, row

    @staticmethod
    def _ensure_profile(db, profile: str) -> dict:
        db.execute("INSERT OR IGNORE INTO profiles VALUES (?,?,?)", (
            profile, str(uuid.uuid4()), "".join(secrets.choice("0123456789") for _ in range(12)),
        ))
        return dict(db.execute("SELECT * FROM profiles WHERE name=?", (profile,)).fetchone())

    def ensure_profile(self, profile: str) -> dict:
        """Return an existing local identity or create one without a session."""
        with self.connect() as db:
            return self._ensure_profile(db, profile)

    def profile(self, profile: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM profiles WHERE name=?", (profile,)).fetchone()
            return dict(row) if row is not None else None

    def save_snapshot(self, profile: str, payload: bytes, schema_sha256: str,
                      server_id: str | None = None, public_id: str | None = None, *,
                      starter_version: int | None = None) -> None:
        """Replace a local snapshot and supplied identities in one transaction.

        Existing sessions are invalidated so clients log in with the imported
        identity and reload state. The profile's local lesson clock is reset;
        an imported account never inherits the previous snapshot's earnings.
        Other profiles and sessions are unaffected.
        The default records an explicit import marker (version zero), preventing
        an imported snapshot from being mistaken for an older local starter.
        Only a known starter creator should supply a positive starter version.
        """
        if not isinstance(payload, bytes):
            raise ValueError("Snapshot payload must be protobuf bytes")
        if not isinstance(schema_sha256, str) or not schema_sha256:
            raise ValueError("Snapshot schema fingerprint is required")
        if any(value is not None and not isinstance(value, str) for value in (server_id, public_id)):
            raise ValueError("Profile identities must be strings")
        if starter_version is not None and (type(starter_version) is not int or starter_version < 0):
            raise ValueError("Starter version must be a nonnegative integer")
        origin_version = 0 if starter_version is None else starter_version
        with self.connect() as db:
            self._ensure_profile(db, profile)
            db.execute("UPDATE profiles SET server_id=COALESCE(?,server_id), public_id=COALESCE(?,public_id) WHERE name=?",
                       (server_id, public_id, profile))
            db.execute("INSERT INTO snapshots(profile,response,schema_sha256) VALUES (?,?,?) "
                       "ON CONFLICT(profile) DO UPDATE SET response=excluded.response,schema_sha256=excluded.schema_sha256",
                       (profile, payload, schema_sha256))
            db.execute("INSERT INTO starter_profiles(profile,version) VALUES (?,?) "
                       "ON CONFLICT(profile) DO UPDATE SET version=excluded.version", (profile, origin_version))
            db.execute("DELETE FROM sessions WHERE profile=?", (profile,))
            # A replacement/import starts a new local earning timeline. Never
            # carry time accumulated by the previous snapshot/account into it.
            db.execute("DELETE FROM profile_lesson_progress WHERE profile=?", (profile,))
            # Request identities belong to this snapshot/account, not its name.
            db.execute("DELETE FROM main_live_attempts WHERE profile=?", (profile,))
            db.execute("DELETE FROM preference_receipts WHERE profile=?", (profile,))
            db.execute("DELETE FROM profile_love_progress WHERE profile=?", (profile,))
            db.execute("DELETE FROM profile_feature_state WHERE profile=?", (profile,))

    def snapshot(self, profile: str) -> tuple[bytes, str] | None:
        with self.connect() as db:
            row = db.execute("SELECT response,schema_sha256 FROM snapshots WHERE profile=?", (profile,)).fetchone()
            return (bytes(row["response"]), row["schema_sha256"]) if row is not None else None

    def settings(self, profile: str) -> tuple[bytes, str] | None:
        with self.connect() as db:
            row = db.execute("SELECT response,schema_sha256 FROM profile_settings WHERE profile=?", (profile,)).fetchone()
            return (bytes(row["response"]), row["schema_sha256"]) if row is not None else None

    def lesson_progress(self, profile: str) -> tuple[bytes, str] | None:
        """Return the opaque local ActivityLessonProgress, if initialized."""
        with self.connect() as db:
            row = db.execute("SELECT response,schema_sha256 FROM profile_lesson_progress WHERE profile=?",
                             (profile,)).fetchone()
            return (bytes(row["response"]), row["schema_sha256"]) if row is not None else None

    @staticmethod
    def live_request_id(value: str) -> str:
        """Validate the canonical positive uint64 x-app-request-id spelling."""
        if (not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", value)
                or int(value) > (1 << 64) - 1):
            raise ValueError("A canonical positive uint64 live request identity is required")
        return value

    def main_live_attempt(self, profile: str, request_id: str) -> dict | None:
        """Return an opaque local attempt receipt, without re-running a live."""
        self.live_request_id(request_id)
        with self.connect() as db:
            row = db.execute("SELECT * FROM main_live_attempts WHERE profile=? AND request_id=?",
                             (profile, request_id)).fetchone()
            return {**dict(row), "response": unpack_response(row["response"])} if row is not None else None

    def feature_state(self, profile: str, feature: str, schema_sha256: str) -> dict | None:
        """Read one feature document outside a transaction, for display only."""
        with self.connect() as db:
            row = db.execute("SELECT response,schema_sha256 FROM profile_feature_state WHERE profile=? AND feature=?",
                             (profile, feature)).fetchone()
        if row is None:
            return None
        if row["schema_sha256"] != schema_sha256:
            raise ValueError("Local feature state uses a different schema")
        return decode_feature(bytes(row["response"]))

    @staticmethod
    def _stored_reply(db, profile, schema_sha256, receipt) -> bytes | None:
        live = isinstance(receipt, LiveReceipt)
        if live:
            row = db.execute("SELECT * FROM main_live_attempts WHERE profile=? AND request_id=?",
                             (profile, receipt.request_id)).fetchone()
        else:
            row = db.execute("SELECT * FROM preference_receipts WHERE profile=? AND path=? AND request_id=?",
                             (profile, receipt.path, receipt.request_id)).fetchone()
        if row is None:
            return None
        if row["request_sha256"] != receipt.request_sha256 or row["path"] != receipt.path:
            raise AttemptConflict("Request identity was reused for different input")
        if row["schema_sha256"] != schema_sha256 or live and row["master_version"] != receipt.master_version:
            raise ValueError("The stored reply uses a different schema or master")
        # The ruleset only labels how a new live is computed. A settled live
        # keeps its reply after the ruleset changes.
        return unpack_response(row["response"]) if live else bytes(row["response"])

    def _store_reply(self, db, profile, schema_sha256, receipt, change):
        if isinstance(receipt, LiveReceipt):
            db.execute("INSERT INTO main_live_attempts VALUES (?,?,?,?,?,?,?,?,?,?)", (
                profile, receipt.request_id, receipt.request_sha256, receipt.path, schema_sha256,
                receipt.master_version, receipt.ruleset, str(change.seed), change.started_time,
                pack_response(change.response)))
            self._retain(db, profile, "main_live_attempts", LIVE_ATTEMPTS_KEPT)
        else:
            db.execute("INSERT INTO preference_receipts VALUES (?,?,?,?,?,?)", (
                profile, receipt.path, receipt.request_id, receipt.request_sha256, schema_sha256, change.response))
            self._retain(db, profile, "preference_receipts", PREFERENCE_RECEIPTS_KEPT)

    @staticmethod
    def _check_change(change, receipt):
        if (not isinstance(change, FeatureChange) or type(change.response) is not bytes
                or any(value is not None and type(value) is not bytes
                       for value in (change.snapshot, change.lesson, change.settings))
                or any(value is not None and len(value) > _RESPONSE_MAX_BYTES
                       for value in (change.response, change.snapshot, change.lesson, change.settings))):
            raise ValueError("A feature action must return its response and changed protobuf bytes")
        for name, raw in change.features.items():
            if type(name) is not str or _FEATURE.fullmatch(name) is None:
                raise ValueError("feature_name_invalid")
            decode_feature(raw)
        live = isinstance(receipt, LiveReceipt)
        if (live and (type(change.seed) is not int or not 0 <= change.seed <= (1 << 64) - 1
                      or type(change.started_time) is not int or not 0 < change.started_time <= (1 << 63) - 1)
                or not live and (change.seed is not None or change.started_time is not None)):
            raise ValueError("A live action must return its seed and start time")

    def mutate_feature(self, profile: str, schema_sha256: str, callback, *, receipt: Receipt | None = None) -> bytes:
        """Commit one action over every account table it touches, or nothing.

        ``callback(view)`` reads the stored rows and returns a FeatureChange.
        State commits the snapshot, lesson clock, settings, feature documents
        and the retry receipt in one transaction, and returns the response.
        With a receipt, an exact retry returns the stored response without
        running the callback, and a reused identity with a different body
        raises AttemptConflict. Unchanged rows are not rewritten.
        """
        if type(schema_sha256) is not str or not schema_sha256 or not callable(callback):
            raise ValueError("Feature schema fingerprint and callback are required")
        if receipt is not None:
            self.live_request_id(receipt.request_id)
            if (type(receipt.request_sha256) is not str
                    or re.fullmatch(r"[0-9a-f]{64}", receipt.request_sha256) is None
                    or type(receipt.path) is not str
                    or re.fullmatch(r"/api\.[A-Za-z][A-Za-z0-9]*/[A-Za-z][A-Za-z0-9]*", receipt.path) is None
                    or isinstance(receipt, LiveReceipt) and any(
                        type(value) is not str or not value for value in (receipt.master_version, receipt.ruleset))):
                raise ValueError("A complete request receipt is required")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT s.response,s.schema_sha256,o.version FROM snapshots AS s "
                             "LEFT JOIN starter_profiles AS o ON o.profile=s.profile WHERE s.profile=?",
                             (profile,)).fetchone()
            if row is None or row["schema_sha256"] != schema_sha256:
                raise ValueError("Local profile has no snapshot for this schema")
            if receipt is not None:
                stored = self._stored_reply(db, profile, schema_sha256, receipt)
                if stored is not None:
                    return stored
            original = bytes(row["response"])
            view = FeatureView(db, profile, schema_sha256, original,
                               int(row["version"]) if row["version"] is not None else None)
            change = callback(view)
            self._check_change(change, receipt)
            if change.snapshot is not None and change.snapshot != original:
                db.execute("UPDATE snapshots SET response=? WHERE profile=?", (change.snapshot, profile))
            for table, value in (("profile_lesson_progress", change.lesson), ("profile_settings", change.settings)):
                if value is not None:
                    db.execute("INSERT INTO " + table + " VALUES (?,?,?) ON CONFLICT(profile) DO UPDATE SET "
                               "response=excluded.response,schema_sha256=excluded.schema_sha256 "
                               "WHERE " + table + ".response IS NOT excluded.response "
                               "OR " + table + ".schema_sha256 IS NOT excluded.schema_sha256",
                               (profile, value, schema_sha256))
            for name, value in change.features.items():
                if view.feature(name) != value:
                    db.execute("INSERT INTO profile_feature_state VALUES (?,?,?,?) ON CONFLICT(profile,feature) "
                               "DO UPDATE SET response=excluded.response", (profile, name, value, schema_sha256))
            if receipt is not None:
                self._store_reply(db, profile, schema_sha256, receipt, change)
        return change.response

    def mutate_main_live_snapshot(self, profile: str, schema_sha256: str, request_id: str,
                                  request_sha256: str, path: str, master_version: str,
                                  ruleset: str, callback) -> bytes:
        """Settle a live and its complete retry response in one write transaction.

        The callback runs only on a cache miss and returns
        ``(snapshot_bytes, response_bytes, uint64_seed, unix_milliseconds)``.
        It owns all protobuf, engine and reward validation. A cache hit returns
        the original response even if later actions changed the snapshot or the
        ruleset name. Only the newest receipts are kept, and an explicit
        snapshot import clears them.
        """
        self.live_request_id(request_id)
        if (not isinstance(request_sha256, str)
                or re.fullmatch(r"[0-9a-f]{64}", request_sha256) is None):
            raise ValueError("Live request SHA256 is required")
        if any(not isinstance(value, str) or not value
               for value in (schema_sha256, path, master_version, ruleset)) or not callable(callback):
            raise ValueError("Live attempt context and callback are required")

        def settle(view):
            result = callback(view.snapshot)
            if not isinstance(result, tuple) or len(result) != 4:
                raise ValueError("Live mutation must return snapshot, response, seed and time")
            snapshot, response, seed, started_time = result
            if type(snapshot) is not bytes:
                raise ValueError("Invalid live mutation receipt")
            return FeatureChange(response, snapshot=snapshot, seed=seed, started_time=started_time)

        return self.mutate_feature(profile, schema_sha256, settle, receipt=LiveReceipt(
            path, request_id, request_sha256, master_version, ruleset))

    def mutate_preference_snapshot(self, profile: str, schema_sha256: str, request_id: str,
                                   request_sha256: str, path: str, callback) -> bytes:
        """Commit a toggle and its retry response in the same transaction.

        The callback returns (snapshot_bytes, response_bytes). An exact retry
        returns the original response without running the toggle, including
        after another preference changed or the server restarted. Snapshot
        replacement clears only this profile's receipts.
        """
        self.live_request_id(request_id)
        if (not isinstance(request_sha256, str)
                or re.fullmatch(r"[0-9a-f]{64}", request_sha256) is None
                or not isinstance(schema_sha256, str) or not schema_sha256
                or not isinstance(path, str)
                or re.fullmatch(r"/api\.[A-Za-z][A-Za-z0-9]*/[A-Za-z][A-Za-z0-9]*", path) is None
                or not callable(callback)):
            raise ValueError("Preference request context and callback are required")

        def settle(view):
            result = callback(view.snapshot)
            if (not isinstance(result, tuple) or len(result) != 2
                    or not all(isinstance(value, bytes) for value in result)):
                raise ValueError("Preference mutation must return snapshot and response bytes")
            return FeatureChange(result[1], snapshot=result[0])

        return self.mutate_feature(profile, schema_sha256, settle, receipt=Receipt(path, request_id, request_sha256))

    def mutate_lesson_snapshot(self, profile: str, schema_sha256: str, callback) -> tuple[bytes, bytes]:
        """Update a snapshot and its local lesson clock in one transaction.

        ``callback(snapshot_bytes, lesson_bytes_or_none)`` returns both new
        protobuf byte strings. The activity service owns timestamp, cap and
        reward calculations; State never interprets those messages. A missing
        clock is explicit so the service can anchor at first supported access
        without estimating historical earnings. Callback failures roll back
        both rows. Sessions, identities, settings and starter markers remain
        intact, and unchanged snapshot bytes are not rewritten.
        """
        if not isinstance(schema_sha256, str) or not schema_sha256:
            raise ValueError("Lesson schema fingerprint is required")
        if not callable(callback):
            raise ValueError("Lesson mutation callback must be callable")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT s.response,s.schema_sha256,l.response AS lesson_response,"
                "l.schema_sha256 AS lesson_schema FROM snapshots AS s "
                "LEFT JOIN profile_lesson_progress AS l ON l.profile=s.profile WHERE s.profile=?",
                (profile,),
            ).fetchone()
            if row is None:
                raise ValueError("Local profile has no snapshot")
            if row["schema_sha256"] != schema_sha256:
                raise ValueError("Local profile snapshot uses a different schema")
            if row["lesson_response"] is not None and row["lesson_schema"] != schema_sha256:
                raise ValueError("Local lesson progress uses a different schema")
            original = bytes(row["response"])
            lesson = bytes(row["lesson_response"]) if row["lesson_response"] is not None else None
            result = callback(original, lesson)
            if not isinstance(result, tuple) or len(result) != 2:
                raise ValueError("Lesson mutation must return snapshot and progress bytes")
            payload, progress = result
            if not isinstance(payload, bytes) or not isinstance(progress, bytes):
                raise ValueError("Lesson mutation must return snapshot and progress bytes")
            if payload != original:
                db.execute("UPDATE snapshots SET response=? WHERE profile=?", (payload, profile))
            if lesson is None or progress != lesson:
                db.execute("INSERT INTO profile_lesson_progress VALUES (?,?,?) "
                           "ON CONFLICT(profile) DO UPDATE SET response=excluded.response,"
                           "schema_sha256=excluded.schema_sha256", (profile, progress, schema_sha256))
        return payload, progress

    @staticmethod
    def _love_id(love_id):
        if type(love_id) is not str or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", love_id) is None:
            raise ValueError("love_identifier_invalid")

    def has_love_progress(self, profile: str) -> bool:
        with self.connect() as db:
            return db.execute("SELECT 1 FROM profile_love_progress WHERE profile=? LIMIT 1", (profile,)).fetchone() is not None

    def love_progress(self, profile: str, love_id: str) -> tuple[bytes, str, str] | None:
        """Read one explicit event state without inventing an initial route."""
        self._love_id(love_id)
        with self.connect() as db:
            db.execute("BEGIN")
            size = db.execute("SELECT length(response) FROM profile_love_progress WHERE profile=? AND love_id=?",
                              (profile, love_id)).fetchone()
            if size is None: return None
            if not 0 < size[0] <= 128*1024: raise ValueError("love_progress_bound")
            row = db.execute("SELECT response,schema_sha256,ruleset_sha256 FROM profile_love_progress "
                             "WHERE profile=? AND love_id=?", (profile, love_id)).fetchone()
        return bytes(row["response"]), row["schema_sha256"], row["ruleset_sha256"]

    def mutate_love_snapshot(self, profile: str, schema_sha256: str, love_id: str,
                             ruleset_sha256: str, callback) -> tuple[bytes, bytes]:
        """Commit User.Get and one event's bounded JSON state together.

        The Love service validates its private state format and owns choices,
        timers and rewards. State binds both records to the same protocol and
        ruleset, preserves opaque bytes, and rolls back both on callback error.
        """
        self._love_id(love_id)
        if (any(type(value) is not str or re.fullmatch(r"[0-9a-f]{64}", value) is None
                for value in (schema_sha256, ruleset_sha256)) or not callable(callback)):
            raise ValueError("love_context_invalid")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT response,schema_sha256 FROM snapshots WHERE profile=?", (profile,)).fetchone()
            if row is None or row["schema_sha256"] != schema_sha256:
                raise ValueError("love_snapshot_schema_differs")
            size = db.execute("SELECT length(response) FROM profile_love_progress WHERE profile=? AND love_id=?",
                              (profile, love_id)).fetchone()
            if size is not None and not 0 < size[0] <= 128*1024: raise ValueError("love_progress_bound")
            old = db.execute("SELECT response,schema_sha256,ruleset_sha256 FROM profile_love_progress "
                             "WHERE profile=? AND love_id=?", (profile, love_id)).fetchone()
            if old is not None and (old["schema_sha256"] != schema_sha256 or old["ruleset_sha256"] != ruleset_sha256):
                raise ValueError("love_progress_context_differs")
            original = bytes(row["response"])
            progress = bytes(old["response"]) if old is not None else None
            result = callback(original, progress)
            if (type(result) is not tuple or len(result) != 2 or any(type(value) is not bytes for value in result)
                    or len(result[0]) > 32*1024*1024 or not 0 < len(result[1]) <= 128*1024):
                raise ValueError("love_mutation_invalid")
            payload, updated = result
            if payload != original: db.execute("UPDATE snapshots SET response=? WHERE profile=?", (payload, profile))
            if progress is None or updated != progress:
                db.execute("INSERT INTO profile_love_progress VALUES (?,?,?,?,?) ON CONFLICT(profile,love_id) "
                           "DO UPDATE SET response=excluded.response,schema_sha256=excluded.schema_sha256,"
                           "ruleset_sha256=excluded.ruleset_sha256", (profile, love_id, updated, schema_sha256, ruleset_sha256))
        return payload, updated

    def starter_version(self, profile: str) -> int | None:
        """Return zero for an explicit import, positive for a known starter.

        A missing row returns ``None`` for a database created before provenance
        was recorded. It does not establish that the snapshot was a starter;
        migration callers must separately recognize an exact legacy shape.
        """
        with self.connect() as db:
            row = db.execute("SELECT version FROM starter_profiles WHERE profile=?", (profile,)).fetchone()
            return int(row["version"]) if row is not None else None

    def mutate_starter_snapshot(self, profile: str, schema_sha256: str, callback) -> bytes | None:
        """Atomically migrate a starter snapshot and its provenance together.

        ``callback(payload, version)`` sees the original bytes and the marker
        returned by ``starter_version``. It returns ``None`` to preserve both,
        or ``(new_bytes, positive_version)``. It owns deciding which known
        starter/legacy shapes are eligible; explicit imports have version zero.
        Sessions, identities and settings are preserved. Only a changed
        snapshot or marker returns bytes; failures roll back the transaction.
        """
        if not isinstance(schema_sha256, str) or not schema_sha256:
            raise ValueError("Snapshot schema fingerprint is required")
        if not callable(callback):
            raise ValueError("Starter migration callback must be callable")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT s.response,s.schema_sha256,o.version FROM snapshots AS s "
                "LEFT JOIN starter_profiles AS o ON o.profile=s.profile WHERE s.profile=?", (profile,)
            ).fetchone()
            if row is None:
                raise ValueError("Local profile has no snapshot")
            if row["schema_sha256"] != schema_sha256:
                raise ValueError("Local profile snapshot uses a different schema")
            original = bytes(row["response"])
            version = int(row["version"]) if row["version"] is not None else None
            result = callback(original, version)
            if result is None:
                return None
            if not isinstance(result, tuple) or len(result) != 2:
                raise ValueError("Starter migration must return bytes and a positive version")
            payload, new_version = result
            if (not isinstance(payload, bytes) or type(new_version) is not int or new_version <= 0
                    or (version is not None and new_version < version)):
                raise ValueError("Starter migration must return bytes and a nondecreasing positive version")
            if payload == original and new_version == version:
                return None
            db.execute("UPDATE snapshots SET response=? WHERE profile=?", (payload, profile))
            db.execute("INSERT INTO starter_profiles(profile,version) VALUES (?,?) "
                       "ON CONFLICT(profile) DO UPDATE SET version=excluded.version", (profile, new_version))
        return payload

    def mutate_snapshot(self, profile: str, schema_sha256: str, callback, *, setting_info: bytes | None = None) -> bytes:
        """Apply a game action atomically, preserving the active local session.

        Import deliberately invalidates sessions; ordinary game updates do not.
        Callback or settings failures roll back the entire action.
        """
        if setting_info is not None and not isinstance(setting_info, bytes):
            raise ValueError("Settings must be protobuf bytes")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT response,schema_sha256 FROM snapshots WHERE profile=?", (profile,)).fetchone()
            if row is None:
                raise ValueError("Local profile has no snapshot")
            if row["schema_sha256"] != schema_sha256:
                raise ValueError("Local profile snapshot uses a different schema")
            original = bytes(row["response"])
            payload = callback(original)
            if not isinstance(payload, bytes):
                raise ValueError("Snapshot mutation must return protobuf bytes")
            if payload != original:
                db.execute("UPDATE snapshots SET response=? WHERE profile=?", (payload, profile))
            if setting_info is not None:
                db.execute("INSERT INTO profile_settings VALUES (?,?,?) ON CONFLICT(profile) DO UPDATE SET "
                           "response=excluded.response,schema_sha256=excluded.schema_sha256 "
                           "WHERE profile_settings.response IS NOT excluded.response "
                           "OR profile_settings.schema_sha256 IS NOT excluded.schema_sha256",
                           (profile, setting_info, schema_sha256))
        return payload

    def authenticated(self, token: str, profile: str) -> bool:
        if not token:
            return False
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with self.connect() as db:
            return db.execute("SELECT 1 FROM sessions WHERE token_hash=? AND profile=? AND expires_at>?", (
                token_hash, profile, int(time.time()),
            )).fetchone() is not None


    @staticmethod
    def account_bytes(bundle: dict) -> bytes:
        """Canonical transport bytes preserve opaque protobuf BLOBs exactly."""
        State.validate_account(bundle)
        return json.dumps(bundle, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                          allow_nan=False, default=_portable_value).encode("utf-8")

    @staticmethod
    def account_revision(bundle: dict) -> str:
        return hashlib.sha256(State.account_bytes(bundle)).hexdigest()

    @staticmethod
    def validate_account(bundle: dict) -> None:
        """Validate the fixed local schema, never accepting table/column SQL."""
        if (type(bundle) is not dict or set(bundle) != {"schema", "profile", "tables"}
                or type(bundle["schema"]) is not int or bundle["schema"] not in _ACCOUNT_SCHEMAS
                or type(bundle["profile"]) is not str or not bundle["profile"]
                or len(bundle["profile"].encode("utf-8")) > 256
                or type(bundle["tables"]) is not dict
                or set(bundle["tables"]) != {row[0] for row in _ACCOUNT_SCHEMAS[bundle["schema"]]}):
            raise ValueError("account_bundle_schema_invalid")
        total, count = 0, 0
        for table, columns, primary in _ACCOUNT_SCHEMAS[bundle["schema"]]:
            rows = bundle["tables"][table]
            if type(rows) is not list or len(rows) > _ACCOUNT_MAX_ROWS:
                raise ValueError("account_rows_bound")
            if table == "profiles" and len(rows) != 1 or len(primary) == 1 and len(rows) > 1:
                raise ValueError("account_singleton_row_invalid")
            seen, order = set(), []
            for row in rows:
                count += 1
                if type(row) is not dict or set(row) != set(columns):
                    raise ValueError("account_columns_invalid")
                if row["name" if table == "profiles" else "profile"] != bundle["profile"]:
                    raise ValueError("account_profile_binding_invalid")
                for key, value in row.items():
                    if key == "response":
                        if (type(value) is not bytes or len(value) > _ROW_MAX_BYTES.get(table, _RESPONSE_MAX_BYTES)
                                or table in _ROW_MAX_BYTES and not value):
                            raise ValueError("account_blob_invalid")
                        if table == "profile_feature_state":
                            try:
                                decode_feature(value)
                            except ValueError:
                                raise ValueError("account_feature_state_invalid") from None
                        total += len(value)
                    elif key in ("version", "started_time"):
                        if type(value) is not int or not 0 <= value < (1 << 63):
                            raise ValueError("account_integer_invalid")
                    else:
                        if type(value) is not str or len(value.encode("utf-8")) > 4096:
                            raise ValueError("account_text_invalid")
                        total += len(value.encode("utf-8"))
                        if key in ("schema_sha256", "request_sha256", "ruleset_sha256") and re.fullmatch(r"[0-9a-f]{64}", value) is None:
                            raise ValueError("account_fingerprint_invalid")
                        if key == "love_id": State._love_id(value)
                        if key == "feature" and _FEATURE.fullmatch(value) is None:
                            raise ValueError("account_feature_name_invalid")
                        if key in ("server_id", "public_id") and (not value or len(value.encode("utf-8")) > 256):
                            raise ValueError("account_identity_invalid")
                identity = tuple(row[key] for key in primary)
                if identity in seen:
                    raise ValueError("account_duplicate_row")
                seen.add(identity); order.append(identity)
            if order != sorted(order):
                raise ValueError("account_row_order_invalid")
        if count > _ACCOUNT_MAX_ROWS or total > _ACCOUNT_MAX_BYTES:
            raise ValueError("account_extent_bound")

    @staticmethod
    def upgrade_account(bundle: dict) -> dict:
        """Accept a verified older archive; tables it lacks start empty."""
        State.validate_account(bundle)
        if bundle["schema"] == ACCOUNT_SCHEMA: return bundle
        return {"schema": ACCOUNT_SCHEMA, "profile": bundle["profile"],
                "tables": {table: bundle["tables"].get(table, []) for table, _columns, _primary in _ACCOUNT_TABLES}}

    @staticmethod
    def retained_rows(table: str, rows: list) -> list:
        """Drop retry replies beyond the kept count, preserving archive order.

        Live attempts record their start time. An archive has no order for the
        other receipts, so an oversized old archive keeps an arbitrary part.
        """
        kept = dict(_RETAINED).get(table)
        if kept is None or len(rows) <= kept:
            return rows
        order = range(len(rows))
        if table == "main_live_attempts":
            order = sorted(order, key=lambda index: rows[index]["started_time"])
        return [rows[index] for index in sorted(order[-kept:])]

    @staticmethod
    def _account_rows(db, profile: str) -> dict | None:
        owned = {row[0] for row in _ACCOUNT_TABLES}
        present = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        # A table that this version does not know may hold account data.
        if not owned <= present <= owned | _LOCAL_TABLES:
            raise ValueError("account_database_schema_differs")
        for table, columns, _primary in _ACCOUNT_TABLES:
            if tuple(row[1] for row in db.execute("PRAGMA table_info(" + table + ")")) != columns:
                raise ValueError("account_database_schema_differs")
        if db.execute("SELECT 1 FROM profiles WHERE name=?", (profile,)).fetchone() is None:
            return None
        tables, total_rows, total_bytes = {}, 0, 0
        for table, columns, primary in _ACCOUNT_TABLES:
            key = "name" if table == "profiles" else "profile"
            count = db.execute("SELECT COUNT(*) FROM " + table + " WHERE " + key + "=?", (profile,)).fetchone()[0]
            total_rows += count
            if total_rows > _ACCOUNT_MAX_ROWS:
                raise ValueError("account_rows_bound")
            if "response" in columns:
                size, maximum = db.execute("SELECT COALESCE(SUM(length(response)),0),COALESCE(MAX(length(response)),0) FROM "
                                           + table + " WHERE profile=?", (profile,)).fetchone()
                total_bytes += size
                if maximum > _ROW_MAX_BYTES.get(table, _RESPONSE_MAX_BYTES) or total_bytes > _ACCOUNT_MAX_BYTES:
                    raise ValueError("account_extent_bound")
            sql = "SELECT " + ",".join(columns) + " FROM " + table + " WHERE " + key + "=? ORDER BY " + ",".join(primary)
            tables[table] = [dict(row) for row in db.execute(sql, (profile,))]
        result = {"schema": ACCOUNT_SCHEMA, "profile": profile, "tables": tables}
        State.validate_account(result)
        return result

    def account_snapshot(self, profile: str) -> tuple[dict, str] | None:
        """Capture every owned account table in one consistent SQLite snapshot."""
        with self.connect() as db:
            db.execute("BEGIN")
            bundle = self._account_rows(db, profile)
            return (bundle, self.account_revision(bundle)) if bundle is not None else None

    def account_profiles(self, *, offset=0, limit=24) -> tuple[int, list[str]]:
        if type(offset) is not int or not 0 <= offset <= 100000 or type(limit) is not int or not 1 <= limit <= 24:
            raise ValueError("account_page_invalid")
        with self.connect() as db:
            db.execute("BEGIN")
            count = db.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]
            names = [row[0] for row in db.execute("SELECT name FROM profiles ORDER BY name LIMIT ? OFFSET ?", (limit, offset))]
        return count, names

    def replace_account(self, profile: str, bundle: dict, *, expected_revision=None, before_replace=None, after_commit=None) -> str:
        """Atomically install all account rows and invalidate only its sessions.

        A current revision is mandatory for replacement. The backup callback
        runs under the same write lock and must finish before any row changes.
        Errors roll back every target table; unrelated accounts are untouched.
        """
        bundle = self.upgrade_account(bundle)
        if type(profile) is not str or not profile or len(profile.encode("utf-8")) > 256:
            raise ValueError("account_target_invalid")
        with self.connect() as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            old = self._account_rows(db, profile)
            if old is None:
                if expected_revision is not None:
                    raise ValueError("account_target_missing")
            elif (type(expected_revision) is not str or self.account_revision(old) != expected_revision):
                raise ValueError("account_revision_conflict")
            if old is not None and before_replace is not None:
                before_replace(old, self.account_revision(old))
            db.execute("DELETE FROM sessions WHERE profile=?", (profile,))
            for table, _columns, _primary in reversed(_ACCOUNT_TABLES):
                key = "name" if table == "profiles" else "profile"
                db.execute("DELETE FROM " + table + " WHERE " + key + "=?", (profile,))
            for table, columns, _primary in _ACCOUNT_TABLES:
                key = "name" if table == "profiles" else "profile"
                sql = "INSERT INTO " + table + "(" + ",".join(columns) + ") VALUES (" + ",".join("?" for _ in columns) + ")"
                rows = self.retained_rows(table, bundle["tables"][table])
                if table == "main_live_attempts":
                    # Retention follows insertion order, so restore play order.
                    rows = sorted(rows, key=lambda row: row["started_time"])
                for row in rows:
                    db.execute(sql, tuple(profile if column == key else row[column] for column in columns))
            current = self._account_rows(db, profile)
            revision = self.account_revision(current)
            if after_commit is not None:
                # Opt-in callers need to distinguish a successful SQL commit
                # from a later connection-release error. Legacy callers retain
                # the normal context-manager commit behavior.
                db.commit()
                after_commit(revision)
            return revision
