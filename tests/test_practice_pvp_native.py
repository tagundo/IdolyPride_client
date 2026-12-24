"""The VENUS battle with the original masters, and whole seasons with the real calculator.

IDOLY_TEST_MASTER_DIR or IDOLY_LIVE_MASTER_DIR names a current ``master-json``, IDOLY_LIVE_LIBRARY a locally built
live engine, and IDOLY_OFFICIAL_USER_GET_DIR a folder with official User.Get replies.
"""
import os
from pathlib import Path
import random

import pytest

from idoly_local import live_opponents, live_prepare, practice_pvp
from idoly_local.application import Application
from idoly_local.catalog import FixtureStore
from idoly_local.gameplay import seed_starter_profile
from idoly_local.grants import PVP_MEDAL, Resource
from idoly_local.live_engine import NativeLiveEngine
from idoly_local.live_input import _LATEST_MASTER_VERSION
from idoly_local.main_live_rules import Live, perform
from idoly_local.practice_pvp import PracticeBattles, Season
from idoly_local.rpc import RpcFailure
from idoly_local.state import State
from feature_kit import DAY, HOUR, Kit, schema as real_schema

TOP, OPPONENTS, RANKING, ASSETS, START = ("/api.Pvp/" + name for name in (
    "Top", "ListOpponent", "ListRanking", "ListAsset", "Start"))
NOW = Season(200).start_ms + 12 * HOUR
AREAS = 11
EASY, EVEN, HARD = range(3)


class Client(Kit):
    """``send`` of the kit for an application over the original masters."""

    def __init__(self, tmp_path, raw=None, *, media_mode=False):
        root = os.environ.get("IDOLY_LIVE_MASTER_DIR") or os.environ.get("IDOLY_TEST_MASTER_DIR")
        if not root or (Path(root) / "!version.txt").read_text().strip() != _LATEST_MASTER_VERSION:
            pytest.skip("The current master-json is not configured")
        library = os.environ.get("IDOLY_LIVE_LIBRARY")
        self.schema, self.state, self.now, self.requests = real_schema(), State(tmp_path / "state.db"), NOW, 0
        if raw is None:
            seed_starter_profile(self.state, self.schema, "player", Path(root))
        else:
            self.state.save_snapshot("player", raw, self.schema.fingerprint)
        self.app = Application(self.schema, self.state, FixtureStore(tmp_path / "fixtures", self.schema), "player",
                               master_dir=Path(root), experimental_main_live=True, media_mode=media_mode,
                               live_engine=NativeLiveEngine(Path(library)) if library else object())
        self.context = self.app.features.context
        self.context.now_ms = lambda: self.now

    @property
    def battles(self):
        return self.context.feature(PracticeBattles)

    def ask(self, path, **fields):
        self.requests += 1
        return self.send(self.app, path, str(self.requests), **fields)

    def clear_areas(self, count=AREAS):
        def change(tx):
            areas = {row.areaId: row for row in tx.snapshot.areas}
            quests = {row.questId: row for row in tx.snapshot.quests}
            for area in self.context.catalog.main_areas()[:count]:
                row = areas.get(area["id"]) or tx.snapshot.areas.add(areaId=area["id"])
                row.clearQuestCount, row.lastClearedTime = len(area["questIds"]), NOW - 9 * DAY
                for quest in area["questIds"]:
                    (quests.get(quest) or tx.snapshot.quests.add(questId=quest)).lastClearedTime = NOW - 9 * DAY
        self.context.mutate("/api.Home/Login", b"", change)

    def grow(self, level, stars, fans):
        """The starter unit at one card level, as a player of that level has it."""
        def change(tx):
            cards, snapshot = self.context.cards, tx.snapshot
            row = next(row for row in self.context.catalog.rows("ManagerLevel") if row["level"] == level)
            snapshot.user.managerLevel, snapshot.user.managerExp = level, int(row["requiredExp"])
            for card in snapshot.cards:
                cards.normalize_starter(card)
                card.totalExp, card.rarityTotalExp = cards.levels[level], cards.rarities[stars]
                cards.apply(card, 0)
            for idol in snapshot.characters:
                idol.lightFanAmount, idol.middleFanAmount, idol.heavyFanAmount = fans, fans // 6, fans // 11
        self.context.mutate("/api.Home/Login", b"", change)

    def fight(self, choice, deck=1):
        top = self.ask(TOP)
        opponent = top.opponentInfos[choice]
        reply = self.ask(START, pvpSeasonId=top.topResult.pvpSeason.id, opponentId=opponent.opponentId, deckNumber=deck)
        return opponent.managerLevel, reply

    def season(self, choice, days=10, deck=1):
        """Wins and faced levels of three battles on each day."""
        wins, levels = 0, []
        for _day in range(days):
            for _battle in range(3):
                level, reply = self.fight(choice, deck)
                wins += reply.result.cleared
                levels.append(level)
            self.now += DAY
        return wins, levels


@pytest.fixture
def client(tmp_path):
    result = Client(tmp_path)
    result.clear_areas()
    return result


needs_engine = pytest.mark.skipif(not os.environ.get("IDOLY_LIVE_LIBRARY"), reason="IDOLY_LIVE_LIBRARY names no live engine")


def test_every_season_has_a_stage_that_the_client_can_load(client):
    battles, catalog = client.battles, client.context.catalog
    assert len(battles._battles) == 24 and [row[0] for row in battles._anchors] == sorted(row[0] for row in battles._anchors)
    songs = set()
    for number in range(200, 224):
        quest = battles._quest(Season(number))
        for table, field in (("Stage", "stageId"), ("Music", "musicId"), ("QuestPressure", "questPressureId")):
            assert quest[field] in catalog.ids(table)
        charts = {row["id"] for row in catalog.rows("MusicChartPattern")}
        assert quest["musicChartPatternId"] in charts and Live(quest, {}, 0, 0).reference_chart_id in charts
        assert any(row["id"] == quest["QuestAudienceAdvantageId"] for row in catalog.rows("QuestAudienceAdvantage"))
        assert not quest["liveBonusGroupId"] or live_prepare._quest_skills(catalog, quest)
        assert not quest["moodType"] and not quest["QuestCharacterAdvantageId"] and quest["liveSkipType"] == 2
        songs.add(quest["musicId"])
    assert len(songs) == 22


def test_the_rewards_of_the_list_are_original_and_only_one_pays(client):
    (row,) = client.ask(TOP).topResult.pvpRewards
    assert client.context.catalog.rewards()[row.rankingRewardId] == ()
    assert client.context.grants.resources(row.challengeRewardId) == (Resource(PVP_MEDAL, "", practice_pvp.MEDALS),)
    assert client.context.catalog.ids("Item")["item-pvp_ticket"]["type"] == 2005


def test_captured_and_practice_units_suit_the_lanes(client):
    """Captured units fit the attribute of a lane in 112 of 120 cases, so practice units do so wherever a card is left."""
    context, battles = client.context, client.battles
    masters = context.catalog.ids("Card")

    def fitting(quest, unit):
        return sum(live_prepare._attribute(masters[card]) == quest[lane]
                   for (card, _stars), lane in zip(unit.cards, practice_pvp._LANES))
    assert sum(fitting(quest, unit) for quest, unit in battles._battles) == 112
    kinds = set()
    for number in range(200, 224):
        quest = battles._quest(Season(number))
        for level in (10, 31, 60, 91, 150, 337):
            units = [battles._unit(level, "", quest, f"{number}-{level}-{seed}") for seed in range(6)]
            assert all(fitting(quest, unit) >= 4 for unit in units)
            assert all(len({masters[card]["characterId"] for card, _stars in unit.cards}) == 5 for unit in units)
            kinds.update(frozenset(card for card, _stars in unit.cards) for unit in units)
    assert len(kinds) > 800  # Of 864.


@needs_engine
def test_every_season_can_be_calculated_at_every_level(client):
    client.grow(60, 5, 5000)
    battles, context, snapshot = client.battles, client.context, client.context.read()
    scores = {}
    for number in range(200, 224):
        for level in (5, 50, 337):
            unit = battles._unit(level, "practice", battles._quest(Season(number)), str(number))
            live = battles._live(practice_pvp.Offer("", unit, 0), Season(number))
            _own, result = perform(context, snapshot, context.live_engine, live, 1, number)
            scores.setdefault(level, []).append(result.userInfos[1].userResult.score)
    middle = [sorted(row)[12] for row in scores.values()]
    assert all(4 * weaker < stronger for weaker, stronger in zip(middle, middle[1:]))


@needs_engine
@pytest.mark.parametrize("level,stars,fans", [(41, 4, 3000), (100, 7, 40_000)])
def test_a_season_is_fair_at_the_start_and_later(client, monkeypatch, level, stars, fans):
    """An account that has just cleared area 11, whose quests need manager level 40, and a grown one."""
    monkeypatch.setattr(practice_pvp.secrets, "randbits", random.Random(11).getrandbits)
    client.grow(level, stars, fans)
    first, _reply = client.fight(EASY)
    assert first < level
    client.now += DAY
    client.season(EVEN, days=3)  # The ladder finds the account within some battles.
    for choice, least, most in ((EASY, 24, 30), (EVEN, 9, 21), (HARD, 1, 14)):
        wins, levels = client.season(choice)
        assert least <= wins <= most and max(levels) - min(levels) <= 8 + level // 3, (choice, wins, levels)
    # The rate rises over a season even without a win.
    assert client.context.document("pvp")["point"] > 0


@needs_engine
def test_the_ladder_follows_an_account_that_grows(client, monkeypatch):
    monkeypatch.setattr(practice_pvp.secrets, "randbits", random.Random(5).getrandbits)
    faced = []
    for level, stars, fans in ((41, 4, 3000), (60, 5, 12_000), (80, 6, 21_000), (100, 7, 40_000)):
        client.grow(level, stars, fans)
        wins, levels = client.season(EVEN, days=6)
        assert 5 <= wins <= 15
        faced.append(sum(levels[-6:]) // 6)
    assert faced == sorted(faced) and faced[-1] > 2 * faced[0]


@needs_engine
def test_one_battle_through_the_whole_server(client):
    client.grow(41, 4, 3000)
    top = client.ask(TOP)
    season, opponent = top.topResult.pvpSeason.id, top.opponentInfos[EASY]
    looks = client.ask(ASSETS, pvpSeasonId=season, opponentId=opponent.opponentId, deckNumber=1)
    masters = client.context.catalog.ids("Card")
    assert [row.characterId for row in looks.opponentCharacterAssets] == [masters[card.cardId]["characterId"] for card in opponent.cardInfos]
    assert all(row.costumeId in client.context.catalog.ids("Costume") for row in looks.opponentCharacterAssets)
    reply = client.ask(START, pvpSeasonId=season, opponentId=opponent.opponentId, deckNumber=1, isSkip=True)
    ours, theirs = reply.result.userInfos
    assert (ours.isNpc, theirs.isNpc, theirs.name) == (False, True, opponent.name)
    assert [(card.cardId, card.level) for card in theirs.userDeck.cards] == [(card.cardId, card.level) for card in opponent.cardInfos]
    assert reply.result.cleared == (ours.userResult.score > theirs.userResult.score) and len(reply.result.charts) > 100
    assert (reply.point, reply.rank) == (162 if reply.result.cleared else 25, 1)
    assert client.ask(RANKING, pvpSeasonId=season).rankingInfos[0].point == reply.point
    assert client.ask("/api.Home/Enter").pvpInfo.remainingChallengeCount == 2


@needs_engine
def test_official_accounts_open_the_battle_after_area_11(tmp_path):
    folder = os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not folder:
        pytest.skip("Set IDOLY_OFFICIAL_USER_GET_DIR to play with official accounts")
    played = 0
    for index, path in enumerate(sorted(Path(folder).glob("*.bin"))):
        snapshot = real_schema().response_type("/api.User/Get").FromString(path.read_bytes())
        for row in snapshot.deckPositions:
            row.hairId = ""  # The public captures hide some of these identities.
        (tmp_path / str(index)).mkdir()
        client = Client(tmp_path / str(index), snapshot.SerializeToString())
        client.ask("/api.Home/Login")
        assert not client.ask("/api.Home/Enter").pvpInfo.latestPvpSeason.id and client.ask("/api.Quest/Top").pvpInfo.latestPvpSeason.id
        with pytest.raises(RpcFailure, match="after area 11"):
            client.ask(TOP)
        if snapshot.user.managerLevel < 30:
            continue
        client.clear_areas()
        cards = {row.cardId: row.level for row in snapshot.cards}
        units = {row.number: 0 for row in snapshot.deckPositions}
        for row in snapshot.deckPositions:
            units[row.number] += cards.get(row.cardId, -1000)
        level, reply = client.fight(EASY, deck=max(units, key=units.get))
        assert level < 41 and reply.rank == 1 and reply.challengeRewards[0].amountI64 == 50
        assert client.ask("/api.Home/Enter").pvpInfo.remainingChallengeCount == 2
        played += 1
    assert played


def test_the_media_account_keeps_its_private_capture(tmp_path):
    client = Client(tmp_path, media_mode=True)
    assert client.battles is None
    with pytest.raises(RpcFailure, match="VENUS capture unavailable"):
        client.ask(TOP)
    assert not client.ask("/api.Quest/Top").pvpInfo.HasField("latestPvpSeason")


def test_the_line_ups_of_other_quests_do_not_change_the_ladder(client):
    """The towers bring line-ups of their own; practice units keep to the main battles."""
    assert all(quest["areaId"].startswith("area-main-") for quest, _unit in client.battles._battles)
    assert client.battles._battles[0][1] == live_opponents.rival("qt-main-1-007-04")
