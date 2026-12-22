"""Original Home conversations for the gallery and for the ordinary account.

The client already owns the original HomeTalk master pack and builds its own
conversation choices from it and User.Get.homeTalks. Home.Enter has no talk-list
field in 6.1.1. This handler records a real selected talk instead of inventing
an empty conversation response. The ordinary account follows the original
conditions and gains HomeTalk.reliability on a first read, as captured. The
gallery stays reward-free. After a draw the client offers one new talk of each
idol, and then only read ones, until ``User.lastHomeTalkDrawTime`` moves on. So
``draw_talks`` renews it at a login as often as the original Setting allows.
"""
from __future__ import annotations

import time

from google.protobuf.message import DecodeError

from .appearance import _owned
from .conditions import DAY_MS
from .feature_context import FeatureContext
from .rpc import RpcCode, RpcFailure


_USER = "/api.User/Get"
_READ = "/api.Home/ReadTalk"
_MAX_MS = 2**63 - 1
_MAX_RELIABILITY = 2**31 - 1


def _fail(detail, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, detail)


def _identity(value):
    return isinstance(value, str) and bool(value) and not any(ord(c) < 32 for c in value)


def _timestamp(value):
    if type(value) not in (int, str):
        _fail("The original HomeTalk release date is malformed")
    try:
        result = int(value)
    except (ValueError, OverflowError):
        _fail("The original HomeTalk release date is malformed")
    if not 0 <= result <= _MAX_MS or isinstance(value, str) and str(result) != value:
        _fail("The original HomeTalk release date is malformed")
    return result


def draw_talks(tx):
    """Renew the talk draw of an ordinary account when it is due.

    The client computes the next draw as the last one plus a day divided by
    Setting.homeTalkDrawTimesPerDay. An older payload without it draws nothing.
    """
    settings, user = tx.context.catalog.rows("Setting"), tx.snapshot.user
    times = settings[0].get("homeTalkDrawTimesPerDay", 0) if len(settings) == 1 else 0
    if times > 0 and tx.now_ms >= user.lastHomeTalkDrawTime + DAY_MS // times:
        user.lastHomeTalkDrawTime = tx.now_ms
        tx.touch(user)


class HomeTalks:
    """Original talk selection and atomic, idempotent receipts.

    Gallery mode intentionally permits master-defined conversations without
    reproducing official condition or release-date acquisition rules. It still
    requires the real character and any associated card to be owned. Reading
    there never grants reliability, missions, currency, cards, or resources.
    The ordinary account needs the release date and the condition as well, and
    gains the original reliability once.
    """

    def __init__(self, schema, state, profile, master_dir=None, *, media_mode=False, now_ms=None, features=None):
        if type(media_mode) is not bool:
            raise ValueError("HomeTalk gallery mode must be explicit")
        if now_ms is not None and not callable(now_ms):
            raise ValueError("The HomeTalk clock must be callable")
        self.schema, self.state, self.profile = schema, state, profile
        self.media_mode = media_mode
        self.features = features if features is not None else FeatureContext(
            schema, state, profile, master_dir, media_mode=media_mode, clock=now_ms)
        self.catalog = self.features.catalog
        self._clock = now_ms if now_ms is not None else lambda: time.time_ns() // 1_000_000
        self._talks = None

    def _definitions(self):
        if self._talks is not None:
            return self._talks
        if not self.catalog.version():
            _fail("The original HomeTalk master version is unavailable")
        talks = {}
        characters = self.catalog.ids("Character", required=True)
        for row in self.catalog.rows("HomeTalk", required=True):
            identity, owner = row.get("homeTalkId"), row.get("characterId")
            if (not _identity(identity) or identity in talks or not _identity(owner)
                    or owner not in characters):
                _fail("The original HomeTalk identities are malformed")
            card, condition = row.get("cardId", ""), row.get("conditionId", "")
            if any(not isinstance(value, str) or value and not _identity(value) for value in (card, condition)):
                _fail("The original HomeTalk condition or card reference is malformed")
            _timestamp(row.get("releaseDate", 0))
            lines = row.get("characterTalks", [])
            if (not isinstance(lines, list) or not lines or any(not isinstance(line, dict)
                    or any(not isinstance(line.get(field, ""), str) for field in
                           ("text", "voiceAssetId", "motionAssetId", "additionMotionAssetId"))
                    for line in lines)):
                _fail("The original HomeTalk conversation definition is malformed")
            talks[identity] = row
        if not talks:
            _fail("The original HomeTalk catalog is empty")
        # Publish only the completely validated immutable catalog. A bad row
        # cannot leave an incomplete index usable by a later request.
        self._talks = talks
        return self._talks

    def _definition(self, identity):
        if not _identity(identity):
            _fail("A nonempty homeTalkId is required", RpcCode.INVALID_ARGUMENT)
        master = self._definitions().get(identity)
        if master is None:
            _fail("The requested original HomeTalk does not exist", RpcCode.NOT_FOUND)
        if master["characterId"] not in self.catalog.ids("Character", required=True):
            _fail("The original HomeTalk character reference is unavailable")
        return master

    @staticmethod
    def _owned_talk(snapshot, master):
        """The idol of a talk and its receipt, which is None before the first read."""
        character = _owned(snapshot.characters, "characterId").get(master["characterId"])
        if character is None:
            _fail("The HomeTalk character is not owned", RpcCode.PERMISSION_DENIED)
        receipt = _owned(snapshot.homeTalks, "homeTalkId").get(master["homeTalkId"])
        card = master.get("cardId", "")
        if receipt is None and card and card not in _owned(snapshot.cards, "cardId"):
            _fail("The HomeTalk card is not owned")
        return character, receipt

    def _read(self, tx):
        master = self._definition(tx.request.homeTalkId)
        character, receipt = self._owned_talk(tx.snapshot, master)
        if receipt is None:
            if (_timestamp(master.get("releaseDate", 0)) > tx.now_ms or not tx.context.conditions.satisfied(
                    master.get("conditionId", ""), tx.snapshot, tx.now_ms)):
                _fail("The HomeTalk is not available yet", RpcCode.PERMISSION_DENIED)
            gain = master.get("reliability", 0)
            if type(gain) is not int or gain < 0 or character.reliability + gain > _MAX_RELIABILITY:
                _fail("The original HomeTalk reliability is not usable")
            receipt = tx.snapshot.homeTalks.add(homeTalkId=master["homeTalkId"])
            character.lastHomeTalkFirstReadTime = max(character.lastHomeTalkFirstReadTime, tx.now_ms)
            character.reliability += gain
            tx.response.isReliabilityUp = gain > 0
        tx.touch(receipt, character)
        tx.response.commonResponse.deletedData.SetInParent()

    def handle(self, path, plain, request_id=None):
        if path != _READ or path not in self.schema.methods or self.catalog.directory is None:
            return None
        if not self.media_mode:
            # A repeated read finds its receipt, so it needs no request identity.
            return self.features.mutate(path, plain, self._read)
        try:
            request = self.schema.request_type(path).FromString(plain)
        except DecodeError:
            _fail("Malformed HomeTalk request", RpcCode.INVALID_ARGUMENT)
        master = self._definition(request.homeTalkId)
        result = self.schema.response_type(path)()
        # A gallery read is deliberately reward-free on both first call and
        # retries. Current complete rows acknowledge a lost earlier response.
        result.isReliabilityUp = False

        def read(raw):
            try:
                snapshot = self.schema.response_type(_USER).FromString(raw)
            except DecodeError:
                _fail("The local HomeTalk snapshot is malformed")
            if not snapshot.HasField("user"):
                _fail("The local HomeTalk profile has no user state")
            character, receipt = self._owned_talk(snapshot, master)
            first_read = receipt is None
            if first_read:
                now = self._clock()
                if type(now) is not int or not 0 < now <= _MAX_MS:
                    _fail("The local HomeTalk timestamp is unavailable")
                receipt = snapshot.homeTalks.add(homeTalkId=request.homeTalkId)
                character.lastHomeTalkFirstReadTime = max(character.lastHomeTalkFirstReadTime, now)
            updated = result.commonResponse.updatedData
            updated.homeTalks.add().CopyFrom(receipt)
            updated.characters.add().CopyFrom(character)
            return snapshot.SerializeToString() if first_read else raw

        try:
            self.state.mutate_snapshot(self.profile, self.schema.fingerprint, read)
        except ValueError:
            _fail("The local HomeTalk profile cannot be updated with this schema")
        return result.SerializeToString()
