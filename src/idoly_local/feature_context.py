"""Shared services for restored features: one transaction, one reply, one catalog.

A feature reads and changes a parsed ``User.Get`` snapshot inside
``FeatureContext.mutate``. The snapshot, feature documents, lesson clock,
settings and retry receipt are committed together or not at all. See
docs/feature-foundation.md for the rules that every feature follows.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import hashlib
from types import MappingProxyType
import time

from google.protobuf.message import DecodeError

from .card_projection import CardProjector
from .conditions import Conditions, jst_day, jst_week
from .grants import Grants
from .restored_masters import MasterCatalog
from .rpc import RpcCode, RpcFailure
from .runtime_facts import RuntimeFacts
from .state import AttemptConflict, FeatureChange, LiveReceipt, Receipt, State, decode_feature, encode_feature

_USER = "/api.User/Get"

# Actions that missions count and that the snapshot alone cannot show later.
# Names ending in _id hold identities, every other field a positive count.
# Login days, manager level, card level reached, main clears, lifetime gold,
# accessory rarity and reliability are read from the snapshot in ``settle``.
EVENTS = MappingProxyType({
    "card_level_up": ("card_id", "levels"),
    "card_rarity_up": ("card_id", "levels"),
    "skill_level_up": ("card_id", "levels"),
    "live_clear": ("quest_id", "count"),
    # Missions show the rows that count these only while a feature names them in ``emits``.
    "accessory_fusion": ("count",),
    "photo_shoot": ("count",),
})


@dataclass(frozen=True)
class Event:
    name: str
    values: MappingProxyType


@dataclass(frozen=True)
class Login:
    """One Home.Login; ``first_today`` marks the first of its JST day."""

    now_ms: int
    previous_ms: int

    @property
    def first_today(self) -> bool:
        return self.previous_ms <= 0 or jst_day(self.previous_ms) < jst_day(self.now_ms)

    @property
    def first_this_week(self) -> bool:
        return self.previous_ms <= 0 or jst_week(self.previous_ms) < jst_week(self.now_ms)


class Feature:
    """Base of every route owner. Override only what the feature needs.

    ``media`` admits the feature to the separate media account as well.
    ``observes`` names RPCs that other handlers answer; see ``observe``.
    ``documents`` maps each feature document this class owns to a function that
    raises ValueError for a document this version cannot read. It runs whenever
    the document is loaded, stored or imported with an account archive.
    ``home_snapshot`` is False when ``fill_home`` does not use the snapshot.
    ``emits`` names the later events of EVENTS that this feature really sends.
    ``tutorials`` names the TutorialType numbers that this feature can play to
    the end; tutorial_gates finishes the others. It is read for every action, so
    it may be a property. ``announces`` names in the same way a function that
    works although its tutorial stays finished, so that its notice still comes.
    """

    media = False
    home_snapshot = True
    observes: frozenset[str] = frozenset()
    emits: frozenset[str] = frozenset()
    tutorials: frozenset[int] = frozenset()
    announces: frozenset[int] = frozenset()
    documents: Mapping[str, Callable[[dict], None]] = MappingProxyType({})

    def __init__(self, context: FeatureContext):
        self.context = context

    def handle(self, path: str, plain: bytes, request_id: str | None) -> bytes | None:
        """Answer an RPC, or return None to pass it to the next handler."""
        return None

    def fill_home(self, home, snapshot) -> None:
        """Add this feature's fields to a Home.Enter reply. Must not write state."""

    def on_login(self, tx: FeatureTransaction, login: Login) -> None:
        """Join the Home.Login transaction, before ``settle`` runs."""

    def settle(self, tx: FeatureTransaction) -> None:
        """Run at the end of every FeatureContext.mutate, in the same transaction."""

    def observe(self, path: str) -> None:
        """Follow an RPC from ``observes`` that has already been answered and saved.

        Nobody receives a reply here, so it may only record what a later call
        would find again, with ``FeatureContext.note``.
        """


def check_document(features, name: str, document: dict) -> None:
    """Raise ValueError when the feature that owns a document cannot read it."""
    for feature in features:
        if name in feature.documents:
            feature.documents[name](document)


class FeatureTransaction:
    """The open transaction handed to ``change``, ``on_login`` and ``settle``."""

    def __init__(self, context, path, request, response, view):
        self.context, self.path, self.request, self.response = context, path, request, response
        self.snapshot = context.parse(view.snapshot)
        self.now_ms = context.now_ms()
        self.starter_version = view.starter_version
        self.settings: bytes | None = None
        self.seed: int | None = None
        self.events: list[Event] = []
        self._view = view
        self._lesson = None
        self._documents = {}
        self._touched = {}
        self._deleted = []

    def touch(self, *rows) -> None:
        """Return these snapshot rows in updatedData, with their final values."""
        for row in rows:
            self._touched[id(row)] = row

    def delete(self, collection: str, row) -> None:
        """Remove a row from a snapshot collection and return it in deletedData."""
        rows = getattr(self.snapshot, collection)
        index = next((index for index, entry in enumerate(rows) if entry is row), None)
        if index is None:
            raise ValueError("The row does not belong to this snapshot collection")
        copy = type(row)()
        copy.CopyFrom(row)
        self._deleted.append(copy)
        self._touched.pop(id(row), None)
        del rows[index]

    def load(self, feature: str) -> dict | None:
        """Read a feature document that its owner in ``documents`` accepts."""
        raw = self._documents.get(feature)
        if raw is None:
            raw = self._view.feature(feature)
        if raw is None:
            return None
        document = decode_feature(raw)
        check_document(self.context.features, feature, document)
        return document

    def store(self, feature: str, document: dict) -> None:
        """Replace a feature document when the transaction commits."""
        raw = encode_feature(document)
        check_document(self.context.features, feature, document)
        self._documents[feature] = raw

    @property
    def lesson(self) -> bytes | None:
        """Serialized ActivityLessonProgress of the ordinary lesson clock."""
        return self._lesson if self._lesson is not None else self._view.lesson()

    @lesson.setter
    def lesson(self, value: bytes) -> None:
        self._lesson = value

    def emit(self, name: str, **values) -> None:
        """Tell missions about an action from EVENTS."""
        if name not in EVENTS or set(values) != set(EVENTS[name]):
            raise TypeError("Unknown feature event or fields: " + name)
        for key, value in values.items():
            valid = type(value) is str and value if key.endswith("_id") else type(value) is int and value > 0
            if not valid:
                raise TypeError("Invalid feature event value: " + key)
        self.events.append(Event(name, MappingProxyType(dict(values))))

    def _commit(self, before) -> FeatureChange:
        if "commonResponse" in self.response.DESCRIPTOR.fields_by_name:
            common = self.response.commonResponse
            common.SetInParent()
            if self._touched or self._deleted:
                common.updatedData.SetInParent()
                _append(common.updatedData, self._touched.values())
            if self._deleted:
                common.deletedData.SetInParent()
                _append(common.deletedData, self._deleted)
        after = self.snapshot.SerializeToString()
        return FeatureChange(
            self.response.SerializeToString(), snapshot=after if after != before else None, lesson=self._lesson,
            settings=self.settings, features=self._documents, seed=self.seed,
            started_time=self.now_ms if self.seed is not None else None)


def _append(target, rows):
    fields = {field.message_type.full_name: field for field in target.DESCRIPTOR.fields}
    for row in rows:
        field = fields.get(row.DESCRIPTOR.full_name)
        if field is None:
            raise ValueError("The reply cannot carry this row: " + row.DESCRIPTOR.full_name)
        entry = getattr(target, field.name)
        (entry.add() if field.is_repeated else entry).CopyFrom(row)


class FeatureContext:
    """One account's schema, state, masters, rules and restored features.

    ``live_engine`` is None while the experimental live switch is off.
    """

    def __init__(self, schema, state, profile, master_dir, *, media_mode=False, live_engine=None, clock=None,
                 runtime: RuntimeFacts | None = None):
        self.schema, self.state, self.profile = schema, state, profile
        self.master_dir, self.media_mode, self.live_engine = master_dir, media_mode, live_engine
        self.runtime = runtime if runtime is not None else RuntimeFacts()
        self.now_ms = clock if clock is not None else lambda: time.time_ns() // 1_000_000
        self.catalog = MasterCatalog(master_dir)
        self.conditions = Conditions(self.catalog)
        self.cards = CardProjector(self.catalog)
        self.grants = Grants(schema, self.catalog, self.cards)
        self.features: tuple[Feature, ...] = ()

    def parse(self, raw: bytes):
        """Parse a User.Get snapshot, refusing one without user state."""
        try:
            snapshot = self.schema.response_type(_USER).FromString(raw)
        except DecodeError:
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local profile snapshot is malformed") from None
        if not snapshot.HasField("user"):
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local profile has no user state")
        return snapshot

    def request(self, path: str, plain: bytes):
        """Parse a request body for this path."""
        try:
            return self.schema.request_type(path).FromString(plain)
        except DecodeError:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Malformed local request") from None

    def read(self):
        """Return the current snapshot for a reply that changes nothing."""
        saved = self.state.snapshot(self.profile)
        if saved is None or saved[1] != self.schema.fingerprint:
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local profile has no snapshot for this schema")
        return self.parse(saved[0])

    def document(self, feature: str) -> dict | None:
        """Read a feature document for a reply that changes nothing."""
        try:
            document = self.state.feature_state(self.profile, feature, self.schema.fingerprint)
            if document is not None:
                check_document(self.features, feature, document)
        except ValueError:
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local feature state is not readable") from None
        return document

    def note(self, feature: str, change) -> None:
        """Replace one feature document by ``change(document or None)``, for ``observe``.

        No other feature settles: the client would never get the rows that it
        changed, and later replies would take them for already sent.
        """
        def run(view):
            raw = view.feature(feature)
            document = change(decode_feature(raw) if raw is not None else None)
            check_document(self.features, feature, document)
            return FeatureChange(b"", features={feature: encode_feature(document)})

        try:
            self.state.mutate_feature(self.profile, self.schema.fingerprint, run)
        except ValueError as error:
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local feature state cannot be updated") from error

    def mutate(self, path: str, plain: bytes, change, *, request_id: str | None = None, receipt: bool = False,
               ruleset: str | None = None) -> bytes:
        """Run ``change(tx)`` and return the serialized reply.

        ``change`` edits ``tx.snapshot`` and ``tx.response``, and calls
        ``tx.touch`` for every row the client must see. Raising RpcFailure
        leaves the account unchanged. Pass ``receipt=True`` when the request
        does not state its target, so that a resent request is answered with
        the stored reply. ``ruleset`` marks a live, which always has a receipt
        and must set ``tx.seed``.
        """
        request = self.request(path, plain)
        identity = self._receipt(path, plain, request_id, ruleset) if receipt or ruleset is not None else None

        def run(view):
            tx = FeatureTransaction(self, path, request, self.schema.response_type(path)(), view)
            before = tx.snapshot.SerializeToString()
            change(tx)
            for feature in self.features:
                feature.settle(tx)
            return tx._commit(before)

        try:
            return self.state.mutate_feature(self.profile, self.schema.fingerprint, run, receipt=identity)
        except AttemptConflict:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT,
                             "The request identity was already used for different input") from None
        except ValueError as error:
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local profile cannot be updated") from error

    def _receipt(self, path, plain, request_id, ruleset):
        try:
            State.live_request_id(request_id)
        except ValueError:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "One x-app-request-id is required for this action") from None
        digest = hashlib.sha256(plain).hexdigest()
        if ruleset is None:
            return Receipt(path, request_id, digest)
        version = self.catalog.version()
        if version is None:
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "A pinned master version is required")
        return LiveReceipt(path, request_id, digest, version, ruleset)
