"""VENUS rank and its rewards for an account that has no rivals.

The masters give the grades and rewards, official captures the point where a
reward opens and the order of the lists. Claims live in the account itself, in
``hierarchy.receivedRewardIds`` and ``receivedDivisionRewardIds``. The local
policies are named in docs/salary-and-venus-rank.md.
"""
from __future__ import annotations

from typing import NamedTuple

from .feature_context import Feature
from .grants import write_results
from .rpc import RpcCode, RpcFailure

_TOP, _RANKING = "/api.Hierarchy/Top", "/api.Hierarchy/ListRanking"
_TUTORIAL = 12
_DEFAULT_BACKGROUND, _CARD_BACKGROUND, _PHOTO_BACKGROUND = 1, 2, 3


class _Rewards(NamedTuple):
    """One of the two reward lists: its master and the names of its fields."""

    table: str
    request: str  # The identities in a claim; the rows of Top use the singular.
    received: str  # In UserHierarchy.
    notice: str  # In HierarchyNotiInfo.


_OWN = _Rewards("HierarchyReward", "hierarchyRewardIds", "receivedRewardIds", "rewardIds")
_GROUP = _Rewards("HierarchyDivisionReward", "hierarchyDivisionRewardIds", "receivedDivisionRewardIds",
                  "divisionRewardIds")
_CLAIMS = {"/api.Hierarchy/ReceiveRewards": _OWN, "/api.Hierarchy/ReceiveDivisionRewards": _GROUP}


class VenusRank(Feature):
    """Shows the player's own grade and pays each reached reward once."""

    def __init__(self, context):
        super().__init__(context)
        self._loaded = None

    @property
    def _masters(self):
        """The rows of both reward lists by identity, in display order; {} while a master is missing."""
        if self._loaded is None:
            catalog, self._loaded = self.context.catalog, {}
            if _TOP in self.context.schema.methods and catalog.available(
                    _OWN.table, _GROUP.table, "HierarchyDetailGrade", "HierarchyGrade", "Condition"):
                grades = catalog.ids("HierarchyDetailGrade")
                # As in the captures: the own list climbs, the group list starts with the best grade.
                rows = {kind: {row["id"]: row for row in sorted(
                    catalog.rows(kind.table), key=lambda row: row["order"], reverse=kind is _GROUP)}
                    for kind in (_OWN, _GROUP)}
                if all(row["detailGradeId"] in grades for row in rows[_GROUP].values()):
                    self._loaded = rows
        return self._loaded

    @property
    def tutorials(self):
        return frozenset((_TUTORIAL,)) if self._masters else frozenset()

    def handle(self, path, plain, request_id):
        if path not in (_TOP, _RANKING, *_CLAIMS):
            return None
        if not self._masters:
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local VENUS rank: the original tables are missing")
        if path in _CLAIMS:
            return self.context.mutate(path, plain, lambda tx: self._receive(tx, _CLAIMS[path]),
                                       request_id=request_id, receipt=True)
        self.context.request(path, plain)
        response, snapshot = self.context.schema.response_type(path)(), self.context.read()
        response.commonResponse.SetInParent()
        (self._top if path == _TOP else self._ranking)(snapshot, response)
        return response.SerializeToString()

    def _reached(self, kind, row, snapshot) -> bool:
        """Whether a reward is open. Without any VENUS point nothing is, as for a new official account."""
        if snapshot.hierarchy.bestTotalPoint <= 0:
            return False
        if kind is _OWN:
            return self.context.conditions.satisfied(row["conditionId"], snapshot, self.context.now_ms())
        # The group is the player alone, so its first achiever of every reached grade is the player.
        grades = self.context.catalog.ids("HierarchyDetailGrade")
        best, wanted = grades.get(snapshot.hierarchy.bestDetailGradeId), grades[row["detailGradeId"]]
        return best is not None and int(best["requiredHierarchyPoint"]) >= int(wanted["requiredHierarchyPoint"])

    def _claimable(self, kind, snapshot) -> list[str]:
        received = getattr(snapshot.hierarchy, kind.received)
        return [name for name, row in self._masters[kind].items()
                if name not in received and self._reached(kind, row, snapshot)]

    def _grade(self, snapshot):
        """Current grade and points, as Home and the live menu show them."""
        saved = snapshot.hierarchy
        points = saved.currentFixedPoint + saved.currentVariablePoint
        return self.context.catalog.hierarchy_grade(points, saved.bestDetailGradeId), points

    def _top(self, snapshot, response):
        info = response.userHierarchyInfo  # Its rank stays 0: the screen then says "out of the ranking".
        info.currentDetailGradeId, info.currentPoint = self._grade(snapshot)
        for kind, field, target in ((_OWN, "hierarchyRewardId", response.rewardInfos),
                                    (_GROUP, "hierarchyDivisionRewardId", response.divisionRewardInfos)):
            received = getattr(snapshot.hierarchy, kind.received)
            for name, row in self._masters[kind].items():
                reached = self._reached(kind, row, snapshot)
                entry = target.add(canReceive=reached, haveReceived=name in received)
                setattr(entry, field, name)
                if kind is _GROUP and reached:
                    # The screen lists only grades with a first achiever (0x4586c00).
                    self._player(entry.firstUserInfo, snapshot)

    def _ranking(self, snapshot, response):
        """The player alone. The row is numbered 1, because the client has no colour for a row 0 (0x458a474)."""
        user, deck = snapshot.user, min(snapshot.decks, key=lambda row: row.number, default=None)
        entry = response.rankUserInfos.add(
            userId=snapshot.userPublic.publicUserId, currentRank=1, managerName=user.name,
            managerLevel=user.managerLevel, emblemId=user.emblemId)
        entry.currentDetailGradeId, entry.currentPoint = self._grade(snapshot)
        if deck is None:
            return
        entry.deckName = deck.name
        cards = {row.cardId: row for row in snapshot.cards}
        for place in sorted(snapshot.deckPositions, key=lambda row: row.position):
            card = cards.get(place.cardId) if place.number == deck.number else None
            if card is not None:
                entry.cardInfos.add(position=place.position, cardId=card.cardId, level=card.level,
                                    rarity=card.rarity, evolutionLevel=card.evolutionLevel)

    @staticmethod
    def _player(info, snapshot):
        """The player's own profile card. The public identity lets the client recognise it (0x430d074)."""
        user, profile = snapshot.user, snapshot.profile
        info.userId = snapshot.userPublic.publicUserId
        for name in ("name", "managerExp", "managerLevel", "emblemId", "lastLoginTime"):
            setattr(info, name, getattr(user, name))
        for name in ("backgroundType", "layoutType", "decorationId", "informationType", "colorType"):
            setattr(info, name, getattr(profile, name))
        info.favoriteCharacterIds.extend(profile.favoriteCharacterIds)
        card = next((row for row in snapshot.cards if row.cardId == profile.favoriteCardId), None)
        photo = next((row for row in snapshot.photos if row.photoId == profile.favoritePhotoId), None)
        if card is not None:
            info.favoriteCard.cardId, info.favoriteCard.rarity = card.cardId, card.rarity
            info.favoriteCard.evolutionLevel = card.evolutionLevel
            info.favoriteCard.displayType = profile.favoriteCardDisplayType
        if photo is not None:
            info.favoritePhoto.photoId, info.favoritePhoto.assetId = photo.photoId, photo.assetId
            info.favoritePhoto.imageType = photo.imageType
        # The client reads the picture of the chosen background without a check (0x431ce94).
        if (info.backgroundType == _CARD_BACKGROUND and card is None
                or info.backgroundType == _PHOTO_BACKGROUND and photo is None):
            info.backgroundType = _DEFAULT_BACKGROUND

    def _receive(self, tx, kind):
        wanted, rows = list(getattr(tx.request, kind.request)), self._masters[kind]
        if not wanted or len(set(wanted)) != len(wanted) or not rows.keys() >= set(wanted):
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Local VENUS rank: different known rewards are required")
        if not set(wanted) <= set(self._claimable(kind, tx.snapshot)):
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local VENUS rank: a reward is closed or already received")
        # A reward that no longer fits stays open; the screen reports an empty reply as the limit (0x45926c0).
        accepted, resources = [], []
        for name in wanted:
            more = [*resources, *self.context.grants.resources(rows[name]["rewardId"])]
            try:
                self.context.grants.check(tx, more)
            except RpcFailure:
                continue
            accepted.append(name)
            resources = more
        if accepted:
            write_results(self.context.grants.grant(tx, resources), tx.response.results)
            getattr(tx.snapshot.hierarchy, kind.received).extend(accepted)
            tx.touch(tx.snapshot.hierarchy)

    def notice(self, info, snapshot):
        """Add the open rewards to a HierarchyNotiInfo, which lights the badge of Home and the live menu."""
        for kind in self._masters:
            getattr(info, kind.notice).extend(self._claimable(kind, snapshot))

    def fill_home(self, home, snapshot):
        self.notice(home.hierarchyNotiInfo, snapshot)
