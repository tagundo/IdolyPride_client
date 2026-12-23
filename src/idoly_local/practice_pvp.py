"""VENUS battle against practice units (item 3.5).

The official mode matched the units of other managers. Here three units of the
game's own NPC cards wait instead. The client knows such opponents: it writes
"NPC" where a rank would stand (0x57c6b50), and their names say that they are
practice units. Nobody else plays, so the player is ranked alone and gets no
reward for a place.

The season rhythm, the three daily battles, the passes and the medals come from
captures, the help text and one public reward list. Everything else is a LOCAL
RULE and stands in one block below. docs/venus-support.md explains them, and the
private capture that pvp.py serves while the live switch is off.
"""
from __future__ import annotations

from collections import Counter
from functools import cached_property
import hashlib
import math
import secrets
from typing import NamedTuple

from . import live_opponents, live_prepare, main_live_rules
from .client_errors import ClientError, ClientRefusal
from .conditions import DAY_MS
from .feature_context import Feature
from .grants import ITEM, PVP_MEDAL, Resource, write_results
from .live_engine import RULESET
from .periods import Period, check_counters, use, used
from .rpc import RpcCode, RpcFailure
from .runtime_facts import Text

# ---- Local rules, to change as one likes. --------------------------------------------------------
# A season follows the last one at once. Officially the tenth day was closed, but tutorial 7 starts
# on every day (0x45f321c) and would trap the player there.
SEASON_DAYS = 10
MEDALS = 50  # For every battle, won or lost. Officially the place decided: this is the last tier.
# The three opponents of a draw: their names, and how far their level is from that of the ladder, in thousandths of it.
# Over whole seasons this wins about nine, five and two of ten battles.
OPPONENTS = (
    (Text("練習ユニット（弱）", "연습 유닛 (약)", "Practice Unit (Easy)"), -120),
    (Text("練習ユニット（中）", "연습 유닛 (중)", "Practice Unit (Even)"), 0),
    (Text("練習ユニット（強）", "연습 유닛 (강)", "Practice Unit (Hard)"), 70),
)
# The ladder. It starts at a part of the average card level in the best saved unit. After a battle the level that would have
# brought equal scores is estimated, and the ladder goes half of the way there, but never up after a loss. The level stays
# for the next season.
START_PERMIL, LOWEST_LEVEL = 700, 5
LEVELS_PER_E = 10  # So many levels change the ratio of both scores by the factor e.
LONGEST_STEP = 20
# Stage values of the one public battle, for every song.
CAPACITY, MENTAL_THRESHOLD, PRESSURE = 17_500, 50, "quest_pressure-2"
RATING_OF_LEVEL = 30  # The VENUS rate that a practice unit shows for each of its levels.
# The weakest unit imagined below the captured ones: level, card level, (light, middle, heavy) fans, stars of all cards.
BEGINNERS = (1, 1, (100, 15, 10), 15)
# --------------------------------------------------------------------------------------------------

# A public worksheet, as pvp_rating.go of solis-server 0810dda states it: below a rate, the points of a lost battle, and
# the share of a won one that the rate of the opponent multiplies.
_LOSSES = ((2000, 25), (3000, 15), (4000, 12), (5000, -5), (6000, -15))
_LAST_LOSS = -25
_WIN, _SHARES = 50, ((1000, 45), (2000, 40), (3000, 35), (4000, 25), (5000, 20), (6000, 15))
_HIGH_WINS = ((7000, 52),)
# From captures: season 180 began on 2026-09-14 at 00:00 JST and season 184 on 2026-10-24.
_FIRST_SEASON, _FIRST_START, _SEASON_MS = 180, 1_789_311_600_000, SEASON_DAYS * DAY_MS
# From the help text: three battles a day, then three more for a pass each.
_FREE, _PASSES = 3, 3
_PASS = Resource(ITEM, "item-pvp_ticket", 1)
_LOCK, _TUTORIAL = 7, 7  # FunctionLock and TutorialType
_DOCUMENT = "pvp"
_TOP, _OPPONENTS, _RANKING, _ASSETS, _START = ("/api.Pvp/" + name for name in (
    "Top", "ListOpponent", "ListRanking", "ListAsset", "Start"))
_LOG = "/api.Quest/OutputLiveResultDetailLog"
_SEASON_ID, _QUEST_ID = "pvp-season-local-", "pvp-quest-local-"  # Never one of the official identities.
# The live window keeps its first Pvp.Top (0x57626d8), so only a new start from Home shows other opponents or seasons.
_OVER = Text("シーズンが切り替わりました。\nVENUSバトルを開き直してください。",
             "시즌이 바뀌었습니다.\nVENUS 배틀을 다시 열어 주세요.",
             "A new season has begun.\nPlease open the VENUS battle again.")
_CHANGED = Text("対戦相手が変わりました。\nVENUSバトルを開き直してください。",
                "대전 상대가 바뀌었습니다.\nVENUS 배틀을 다시 열어 주세요.",
                "The opponents have changed.\nPlease open the VENUS battle again.")
_LANES = tuple(f"position{lane}AttributeType" for lane in range(1, 6))
_UNIT = ("cardId", "level", "rarity", "evolutionLevel")
_NOTHING = "rd-act-fan-01-lv1-01-A"  # An original reward without contents, because the client needs one (0x57c9100).
_MOST_STARS, _I32 = 10, (1 << 31) - 1


def _refuse(detail, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local VENUS battle: " + detail)


class Season(NamedTuple):
    number: int

    @classmethod
    def at(cls, now_ms: int) -> Season:
        return cls(_FIRST_SEASON + (now_ms - _FIRST_START) // _SEASON_MS)

    @property
    def id(self) -> str:
        return _SEASON_ID + str(self.number)

    @property
    def start_ms(self) -> int:
        return _FIRST_START + (self.number - _FIRST_SEASON) * _SEASON_MS

    def write(self, info) -> None:
        """Fill a ``PvpSeasonInfo``. The client counts the last millisecond as well (0x4671b98)."""
        following = self.start_ms + _SEASON_MS
        info.id, info.name, info.startTime = self.id, str(self.number), self.start_ms
        info.endTime = info.aggregateEndTime = following - 1
        info.nextStartTime, info.challengeCount = following, _FREE


class Card(NamedTuple):
    """A card that practice units may play, and the stars that it may have there."""

    id: str
    idol: str
    least: int
    most: int
    attribute: int


class Offer(NamedTuple):
    """One opponent of the current draw."""

    id: str
    rival: live_opponents.Rival
    rating: int


def rating_change(own: int, opponent: int, won: bool) -> int:
    """The points of one battle, by both rates before it."""
    if not won:
        return next((points for limit, points in _LOSSES if own < limit), _LAST_LOSS)
    share = next((share for limit, share in _SHARES if own < limit), None)
    if share is None:
        return next((points for limit, points in _HIGH_WINS if own < limit), _WIN)
    # An opponent above two and a half times the own rate counts as that.
    return _WIN + (share * 5 // 2 if 2 * opponent >= 5 * own else share * opponent // own)


def next_level(level: int, faced: int, own: int, rival: int) -> int:
    """The level of the ladder after a battle against a unit of level ``faced``, by both scores."""
    shown = faced + LEVELS_PER_E * math.log(max(own, 1) / max(rival, 1))
    highest = LONGEST_STEP if own > rival else 0
    return level + round(max(-LONGEST_STEP, min(highest, (shown - level) / 2)))


def check_pvp(document) -> None:
    """Raise ValueError for a document that this module did not write."""
    if (set(document) != {"version", "season", "point", "battles", "draw", "level", "counters", "unit"}
            or document["version"] != 1):
        raise ValueError("unknown VENUS battle state")
    for name, low in (("season", -_I32), ("point", 0), ("battles", 0), ("draw", 0), ("level", 1)):
        if type(document[name]) is not int or not low <= document[name] <= _I32:
            raise ValueError("invalid VENUS battle " + name)
    check_counters(document["counters"])
    unit = document["unit"]
    if unit is None:
        return
    if (type(unit) is not dict or set(unit) != {"deck", "cards"} or type(unit["deck"]) is not str
            or type(unit["cards"]) is not list or len(unit["cards"]) != 5
            or any(type(card) is not list or [type(value) for value in card] != [str, int, int, int]
                   or any(not 0 <= value <= _I32 for value in card[1:]) for card in unit["cards"])):
        raise ValueError("invalid VENUS battle unit")


class PracticeBattles(Feature):
    """All of /api.Pvp/* and the season of the menus while the live switch is on.

    Without the switch pvp.py serves a private capture.
    """

    documents = {_DOCUMENT: check_pvp}
    answers = frozenset(("pvpOpen",))

    @cached_property
    def _condition(self) -> str:
        """The condition that opens the battle, or nothing where the masters cannot run one."""
        catalog = self.context.catalog
        if _TOP not in self.context.schema.methods or not catalog.available(
                "Area", "Quest", "Card", "Character", "Costume", "Condition", "FunctionLock", "Item"):
            return ""
        lock = next((row["unlockConditionId"] for row in catalog.rows("FunctionLock") if row["type"] == _LOCK), "")
        return lock if lock in catalog.ids("Condition") and self._battles else ""

    @cached_property
    def _battles(self) -> tuple[tuple[dict, live_opponents.Rival], ...]:
        """The battles of the main areas with their captured units, in the order of the areas."""
        quests = self.context.catalog.ids("Quest")
        found = ((quests.get(identity), live_opponents.rival(identity))
                 for area in self.context.catalog.main_areas() for identity in area["questIds"])
        return tuple((quest, unit) for quest, unit in found if quest is not None and unit is not None)

    @cached_property
    def _anchors(self) -> tuple[tuple, ...]:
        """What is known of real NPC units, by level."""
        return (BEGINNERS, *sorted((unit.manager_level, unit.card_level, unit.fans, sum(stars for _card, stars in unit.cards))
                                   for _quest, unit in self._battles))

    @cached_property
    def _cards(self) -> tuple[Card, ...]:
        """Every card of the captured NPC units, and for the lower levels all three- and four-star cards."""
        played = {card for _quest, unit in self._battles for card, _stars in unit.cards}
        return tuple(Card(card, row["characterId"], row["initialRarity"], _MOST_STARS if card in played else 4,
                          live_prepare._attribute(row))
                     for card, row in sorted(self.context.catalog.ids("Card", required=True).items())
                     if card in played or row["initialRarity"] in (3, 4))

    @property
    def _on(self) -> bool:
        return self.context.live_engine is not None and bool(self._condition)

    @property
    def tutorials(self):
        return frozenset((_TUTORIAL,)) if self._on else frozenset()

    @property
    def emits(self):
        return frozenset(("pvp_play", "pvp_win")) if self._on else frozenset()

    def answer(self, name, snapshot, now_ms):
        """A season is always open. Without the live switch nobody can battle, which hides the missions for both answers."""
        return True if self._on else None

    # --- The season and its opponents -----------------------------------------------------------

    def _state(self, document, snapshot, now_ms) -> dict:
        """The saved state as it counts now. A clock that is moved back keeps the later season."""
        season = Season.at(now_ms).number
        if document is None:
            return {"version": 1, "season": season, "point": 0, "battles": 0, "draw": 0, "level": self._first_level(snapshot),
                    "counters": {}, "unit": None}
        if season <= document["season"]:
            return document
        return {**document, "season": season, "point": 0, "battles": 0, "unit": None}

    def _first_level(self, snapshot) -> int:
        levels, units = {card.cardId: card.level for card in snapshot.cards}, Counter()
        for row in snapshot.deckPositions:
            units[row.number] += levels.get(row.cardId, 0)
        return self._within(max(units.values(), default=0) * START_PERMIL // 5000)

    def _within(self, level) -> int:
        """A level that has a practice unit."""
        return max(LOWEST_LEVEL, min(int(level), self._anchors[-1][0]))

    def _quest(self, season: Season) -> dict:
        """The stage of a season: song, lanes, weights and live bonus of one main battle after the other."""
        quest, _unit = self._battles[season.number % len(self._battles)]
        return {**quest, "id": _QUEST_ID + str(season.number), "clearScore": "0", "maxCapacity": CAPACITY,
                "mentalThreshold": MENTAL_THRESHOLD, "questPressureId": PRESSURE}

    def _unit(self, level: int, name: str, quest: dict, seed: str) -> live_opponents.Rival:
        """A practice unit of a level between the captured ones, whose cards suit the lanes as theirs do."""
        above = next(row for row in self._anchors if row[0] >= level)
        below = next(row for row in reversed(self._anchors) if row[0] <= level)

        def between(low, high):
            return low + (high - low) * (level - below[0]) // max(1, above[0] - below[0])

        stars, extra = divmod(between(below[3], above[3]), 5)
        shuffled = sorted(self._cards, key=lambda card: hashlib.sha256(f"{seed}/{card.id}".encode()).digest())
        chosen, idols = [], set()
        for lane, attribute in enumerate(quest[name] for name in _LANES):
            rarity = stars + (lane < extra)
            fitting = [card for card in shuffled if card.idol not in idols and card.least <= rarity <= card.most]
            card = next((card for card in fitting if card.attribute == attribute), fitting[0])
            idols.add(card.idol)
            chosen.append((card.id, rarity))
        return live_opponents.Rival(level, between(below[1], above[1]), tuple(map(between, below[2], above[2])),
                                    tuple(chosen), name=name)

    def _offers(self, state, season: Season) -> list[Offer]:
        """The same three opponents until the next battle, also after a restart."""
        level, quest, offers = self._within(state["level"]), self._quest(season), []
        for index, (name, permil) in enumerate(OPPONENTS, 1):
            distance = -(-level * abs(permil) // 1000)  # Rounded up, so that weak units differ as well.
            reached, identity = self._within(level + math.copysign(distance, permil)), f"{state['draw']}-{index}"
            unit = self._unit(reached, self.context.runtime.text(name), quest, f"{season.number}-{identity}")
            offers.append(Offer("practice-unit-" + identity, unit, reached * RATING_OF_LEVEL))
        return offers

    @staticmethod
    def _left(state, now_ms, kind="free") -> int:
        limit = _FREE if kind == "free" else _PASSES
        return max(0, limit - used(state["counters"], kind, Period.DAY, now_ms))

    @staticmethod
    def _rank(state) -> int:
        """Alone in the ranking from the first battle of a season on; 0 shows as out of the ranking."""
        return int(state["battles"] > 0)

    # --- Home, menu and screens -----------------------------------------------------------------

    def _fill_info(self, info, snapshot) -> dict:
        now_ms = self.context.now_ms()
        state = self._state(self.context.document(_DOCUMENT), snapshot, now_ms)
        info.remainingChallengeCount = self._left(state, now_ms)
        Season.at(now_ms).write(info.latestPvpSeason)
        return state

    def _unlocked(self, snapshot, now_ms) -> bool:
        return self.context.conditions.satisfied(self._condition, snapshot, now_ms)

    def fill_home(self, home, snapshot):
        """The season and the battles left, which light the badge of the live button.

        As in 30 official replies, Home says nothing before area 11 is cleared, while the live menu always does.
        """
        if self._on and "pvpInfo" in home.DESCRIPTOR.fields_by_name and self._unlocked(snapshot, self.context.now_ms()):
            home.pvpInfo.Clear()
            self._fill_info(home.pvpInfo, snapshot)

    def fill_live_menu(self, top, snapshot):
        if self._on:
            top.pvpInfo.Clear()
            top.pvpInfo.rank = self._rank(self._fill_info(top.pvpInfo, snapshot))

    def handle(self, path, plain, request_id):
        if path == _LOG:
            return self._log(path, plain)
        if path not in (_TOP, _OPPONENTS, _RANKING, _ASSETS, _START) or self.context.live_engine is None:
            return None
        if not self._condition:
            _refuse("the original tables are missing")
        if path == _TOP:
            return self.context.mutate(path, plain, self._top)
        if path == _START:
            return self.context.mutate(path, plain, self._start, request_id=request_id, ruleset=RULESET)
        request, snapshot, now_ms = self.context.request(path, plain), self.context.read(), self.context.now_ms()
        self._check_open(snapshot, now_ms)
        season = self._requested(request, now_ms)
        response = self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        state = self._state(self.context.document(_DOCUMENT), snapshot, now_ms)
        if path == _RANKING:
            self._ranking(response, snapshot, state)
        elif path == _OPPONENTS:
            self._write_offers(response, state, season)
        else:
            self._assets(request, response, snapshot, self._offer(request, state, season), season)
        return response.SerializeToString()

    def _log(self, path, plain):
        """The game reports that the player opened the analysis of a battle. There is nobody to report to."""
        if not self.context.request(path, plain).liveResultDetailLogId.startswith(_QUEST_ID):
            return None
        response = self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        return response.SerializeToString()

    def _check_open(self, snapshot, now_ms) -> None:
        if not self._unlocked(snapshot, now_ms):
            _refuse("it opens after area 11")

    def _send_home(self, detail, error, text):
        raise ClientRefusal(RpcCode.FAILED_PRECONDITION, "Local VENUS battle: " + detail, error, action="home",
                            message=self.context.runtime.text(text))

    def _requested(self, request, now_ms) -> Season:
        season = Season.at(now_ms)
        if request.pvpSeasonId != season.id:
            self._send_home("this season is over", ClientError.PVP_SEASON_NOT_OPENED, _OVER)
        return season

    def _offer(self, request, state, season) -> Offer:
        offer = next((row for row in self._offers(state, season) if row.id == request.opponentId), None)
        if offer is None:
            self._send_home("the opponents have changed", ClientError.OPPONENT_NOT_FOUND, _CHANGED)
        return offer

    def _top(self, tx):
        """Open the season if it is new. The screen needs its season and stage in every case (0x57ccd88)."""
        self._check_open(tx.snapshot, tx.now_ms)
        saved, season = tx.load(_DOCUMENT), Season.at(tx.now_ms)
        state = self._state(saved, tx.snapshot, tx.now_ms)
        if state is not saved:
            tx.store(_DOCUMENT, state)
        result, quest = tx.response.topResult, self._quest(season)
        season.write(result.pvpSeason)
        for field in result.pvpQuest.DESCRIPTOR.fields:
            if quest.get(field.name):
                setattr(result.pvpQuest, field.name, quest[field.name])
        result.userPvpSeason.point = state["point"]
        result.userPvpSeason.challengeCount = self._left(state, tx.now_ms)
        result.pvpTicketAvailableAmount = self._left(state, tx.now_ms, "pass")
        result.rank = self._rank(state)
        # What a battle pays, for the only place there is. The other list, for the end of a season, stays blank.
        result.pvpRewards.add(rankFrom=1, challengeRewardId=f"rd_auto;pvp_medal;;{MEDALS}", rankingRewardId=_NOTHING)
        self._write_offers(tx.response, state, season)

    def _write_offers(self, response, state, season) -> None:
        """No rank: that alone makes the client call an opponent an NPC (0x57c7308)."""
        for offer in self._offers(state, season):
            info = response.opponentInfos.add(opponentId=offer.id, point=offer.rating)
            offer.rival.write(info)

    def _ranking(self, response, snapshot, state) -> None:
        response.selfPoint, response.selfRank = state["point"], self._rank(state)
        if state["unit"] is None:
            return
        row = response.rankingInfos.add(
            userId=snapshot.userPublic.publicUserId, name=snapshot.user.name, managerLevel=snapshot.user.managerLevel,
            emblemId=snapshot.user.emblemId, point=state["point"], rank=1, deckName=state["unit"]["deck"])
        for position, card in enumerate(state["unit"]["cards"], 1):
            row.cardInfos.add(position=position, **dict(zip(_UNIT, card)))

    def _assets(self, request, response, snapshot, offer, season) -> None:
        response.characterAssets.extend(live_prepare.unit_assets(
            self.context.schema, snapshot, request.deckNumber, self.context.catalog).characterAssets)
        quest = self._live(offer, season).quest
        for card in live_opponents.opponent(self.context, quest, offer.rival).user.userDeck.cards:
            response.opponentCharacterAssets.add(characterId=card.displayCharacterId, costumeId=card.displayCostumeId,
                                                 hairId=card.displayHairId)

    # --- The battle -----------------------------------------------------------------------------

    def _live(self, offer, season) -> main_live_rules.Live:
        """The battle as a live without an area. The level of the unit is the difficulty that gives its strength."""
        quest = {**self._quest(season), "difficultyLevel": offer.rival.manager_level}
        return main_live_rules.Live(quest, {}, 0, 0, rival=offer.rival)

    def _start(self, tx):
        request, response, snapshot, context = tx.request, tx.response, tx.snapshot, self.context
        self._check_open(snapshot, tx.now_ms)
        season = self._requested(request, tx.now_ms)
        state = self._state(tx.load(_DOCUMENT), snapshot, tx.now_ms)
        offer = self._offer(request, state, season)
        if all(deck.number != request.deckNumber for deck in snapshot.decks):
            _refuse("the selected saved deck does not exist", RpcCode.INVALID_ARGUMENT)
        kind = "free"
        if not self._left(state, tx.now_ms):  # After midnight the screen may still offer a pass: a free battle comes first.
            kind = "pass"
            if not request.usePvpTicket or not self._left(state, tx.now_ms, kind):
                _refuse("no battle is left today")
            context.grants.consume(tx, [_PASS])
        live, tx.seed = self._live(offer, season), secrets.randbits(64)
        # isSkip only selects the client's playback mode; the battle is calculated in the same way.
        unit, result = main_live_rules.perform(context, snapshot, context.live_engine, live, request.deckNumber, tx.seed)
        own, rival = (user.userResult.score for user in result.userInfos)
        change = max(-state["point"], rating_change(state["point"], offer.rating, result.cleared))
        deck = result.userInfos[0].userDeck
        state = {**state, "point": state["point"] + change, "battles": state["battles"] + 1, "draw": state["draw"] + 1,
                 "level": self._within(next_level(self._within(state["level"]), offer.rival.manager_level, own, rival)),
                 "counters": dict(state["counters"]),
                 "unit": {"deck": deck.deckName, "cards": [[getattr(card, name) for name in _UNIT] for card in deck.cards]}}
        use(state["counters"], kind, Period.DAY, tx.now_ms)
        tx.store(_DOCUMENT, state)
        response.result.CopyFrom(result)
        response.point, response.addPoint, response.rank = state["point"], change, self._rank(state)
        write_results(context.grants.grant(tx, [Resource(PVP_MEDAL, "", MEDALS)], truncate=True), response.challengeRewards)
        owners = [context.cards.master(card.cardId)["characterId"] for card in unit.cards]
        if result.cleared:
            main_live_rules.raise_song(tx, live.quest["musicId"], owners, response)
            tx.emit("pvp_win", count=1)
        tx.emit("pvp_play", count=1, score=own, character_ids=tuple(dict.fromkeys(owners)))
