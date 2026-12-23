"""The battle units of the main areas and the towers against their sources, and one battle with the real calculator.

IDOLY_TEST_MASTER_DIR and IDOLY_LIVE_MASTER_DIR name a current ``master-json``,
IDOLY_LIVE_LIBRARY a locally built live engine.
"""
import os
from pathlib import Path
import re

import pytest

from idoly_local import live_opponents, live_prepare, main_live_rules, tower_live
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.gameplay import seed_starter_profile
from idoly_local.live_engine import NativeLiveEngine
from idoly_local.live_input import _LATEST_MASTER_VERSION
from idoly_local.state import State
from feature_kit import schema as real_schema

VENDORED = Path(__file__).resolve().parents[1] / "native-live-engine/internal/makino/live"
CARD = ("cardId", "position", "level", "rarity", "lightFanAmount", "middleFanAmount", "heavyFanAmount", "evolutionLevel")


def vendored():
    """The rosters of npc_rosters.yaml, which has one ``key: value`` in each line."""
    quests = {}
    for line in (VENDORED / "npc_rosters.yaml").read_text(encoding="utf-8").splitlines():
        head = re.fullmatch(r"  (qt-[a-z0-9-]+):", line)
        if head:
            unit = quests[head[1]] = {"cards": []}
        elif field := re.fullmatch(r" +(- )?([a-zA-Z]+): (.+)", line):
            value = int(field[3]) if field[3].isdigit() else field[3].strip('"')
            if field[1]:
                unit["cards"].append({})
            (unit["cards"][-1] if unit["cards"] else unit)[field[2]] = value
    return quests


def test_the_units_are_those_that_the_live_engine_vendors():
    expected = vendored()
    main = {quest for quest in expected if quest.startswith("qt-main-")}
    assert len(main) == 24 == len(live_opponents._UNITS)
    # The engine vendors only the first of the seven lasting towers.
    assert expected.keys() - main == {quest for quest in live_opponents._TOWER_UNITS if quest.startswith("qt-tower-")}
    assert len(expected) == 47 and len(live_opponents._TOWER_UNITS) == 73
    info = real_schema().response_type("/api.Quest/Top")().contestArea.quests.add().opponentInfo
    for quest, unit in expected.items():
        info.Clear()
        live_opponents.rival(quest).write(info)
        assert (info.name, info.managerLevel) == (unit["name"], unit["managerLevel"])
        assert [{name: getattr(card, name) for name in CARD} for card in info.cardInfos] == sorted(
            unit["cards"], key=lambda card: card["position"]), quest
    assert all(live_opponents.rival(name) is None for name in ("qt-main-1-007-01", "007-04", "qt-tower-010", "tower-050", ""))


def test_the_curve_has_the_numbers_of_the_vendored_balance():
    numbers = [int(value) for value in re.findall(r": (\d+)$", (VENDORED / "npc_balance.yaml").read_text(), re.M)]
    assert numbers == [live_opponents._START, live_opponents._ANCHOR, *live_opponents._PRIMARY, *live_opponents._STAMINA,
                       *live_opponents._MENTAL, live_opponents._MENTAL_FLOOR_PERMIL, *live_opponents._TECHNIQUE]


@pytest.mark.parametrize("difficulty,threshold,expected", (
    (1, 47, (350, 0, 130, 130)), (33, 1000, (350, 0, 900, 130)), (33, 1001, (350, 0, 901, 130)),
    (320, 71, (310_350, 10_000, 7_830, 8_830)),
    # Half of the way gives a quarter of the growth; behind the anchor the tangent continues.
    (176, 71, (77_310, 2_482, 2_041, 2_289)), (337, 71, (347_074, 11_184, 8_742, 9_860))))
def test_strength_grows_with_the_difficulty_and_its_square(difficulty, threshold, expected):
    row = live_opponents.strength(difficulty, threshold, 100, 100)
    assert row["vocal"] == row["dance"] == row["visual"]
    assert (row["vocal"], row["stamina"], row["mental"], row["technique"]) == expected


@pytest.fixture(scope="module")
def context(tmp_path_factory):
    root = os.environ.get("IDOLY_LIVE_MASTER_DIR") or os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not root or (Path(root) / "!version.txt").read_text().strip() != _LATEST_MASTER_VERSION:
        pytest.skip("The current master-json is not configured")
    schema, state = real_schema(), State(tmp_path_factory.mktemp("battle") / "state.db")
    seed_starter_profile(state, schema, "player", Path(root))
    return FeatureRoutes(schema, state, "player", Path(root)).context


def test_every_main_quest_is_a_score_live_or_one_of_the_24_battles(context):
    lives = [main_live_rules.resolve(context, quest) for area in context.catalog.main_areas() for quest in area["questIds"]]
    assert len(lives) == 939 and sum(live.rival is not None for live in lives) == 24
    assert sum(bool(live.quest["liveBonusGroupId"]) for live in lives) == 46
    for live in lives:
        assert context.conditions.unsupported(live.quest["unlockConditionId"]) == ()
        assert (live.clear_score == 0) == (live.rival is not None)
        if live.rival is None:
            continue
        check_unit(context, live)


def check_unit(context, live):
    """Every idol can stand on the stage, in an outfit of its own and with the skills of its card level."""
    side = live_opponents.opponent(context, live.quest, live.rival)
    cards = side.user.userDeck.cards
    assert [card.index for card in cards] == [row["index"] for row in side.cards] == [6, 7, 8, 9, 10]
    assert len({card.displayCharacterId for card in cards}) == 5
    for card in cards:
        assert context.catalog.ids("Costume")[card.displayCostumeId]["characterId"] == card.displayCharacterId
        assert context.catalog.ids("Hair")[card.displayHairId]["characterId"] == card.displayCharacterId
        assert len(card.skills) >= 2
        for skill in card.skills:
            required = {row["level"]: row["requiredCardLevel"] for row in context.catalog.ids("Skill")[skill.skillId]["levels"]}
            assert skill.skillLevel == max(level for level, needed in required.items() if needed <= card.level)


def test_every_battle_of_the_lasting_towers_has_its_unit(context):
    quests, battles = context.catalog.ids("Quest"), set()
    lasting = [row for row in context.catalog.rows("Area") if row["type"] in (4, 5) and len(row["questIds"]) > 60]
    assert len(lasting) == 7
    for area in lasting:
        for quest in area["questIds"]:
            live = main_live_rules.read_once(context, quests[quest], area, tower_live._RESTORED_RULES)
            if live.rival is not None:
                battles.add(quest)
                check_unit(context, live)
    assert battles == set(live_opponents._TOWER_UNITS)
    # One unit has cards above the last level of the masters, and shows them so.
    high = live_opponents.opponent(context, quests["qt-ex-tower-001-600"], live_opponents.rival("qt-ex-tower-001-600"))
    assert {card.level for card in high.user.userDeck.cards} == {232} and high.user.userDeck.cards[4].displayCharacterId == "char-ai"
    assert high.cards[4]["character_id"] == "char-ngs"  # The second card of an idol still scores as that idol.


def test_a_unit_can_have_a_name_of_its_own_and_a_level_above_the_masters(context):
    first = live_opponents.rival("qt-main-1-125-08")
    quest, last = context.catalog.ids("Quest")["qt-main-1-125-08"], max(context.cards.levels)
    high = live_opponents.Rival(240, last + 2, first.fans, first.cards, name="練習ユニット")
    side, same = (live_opponents.opponent(context, quest, live_opponents.Rival(240, level, first.fans, first.cards))
                  for level in (last + 2, last))
    assert {card.level for card in side.user.userDeck.cards} == {last + 2} and side.cards == same.cards
    for shown, base in zip(side.user.userDeck.cards, same.user.userDeck.cards):
        assert (shown.vocal, list(shown.skills)) == (base.vocal, list(base.skills))
    named = live_opponents.opponent(context, quest, high).user
    info = real_schema().response_type("/api.Quest/Top")().contestArea.quests.add().opponentInfo
    high.write(info)
    assert named.name == info.name == "練習ユニット" and side.user.name == live_opponents.NAME and named.isNpc


def test_a_grown_unit_wins_the_first_battle_and_a_starter_loses_it(context):
    library = os.environ.get("IDOLY_LIVE_LIBRARY")
    if not library:
        pytest.skip("No native live library is configured")
    engine, live = NativeLiveEngine(Path(library)), main_live_rules.resolve(context, "qt-main-1-007-04")
    side = live_opponents.opponent(context, live.quest, live.rival)

    def wins(snapshot):
        results = []
        for seed in range(8):
            raw = engine.simulate(live_prepare.prepare(context, snapshot, live, 1, seed, side).prepared)
            result = type(context.schema.response_type("/api.Quest/Start")().result).FromString(raw)
            own, rival = result.userInfos
            assert result.cleared == (own.userResult.score > rival.userResult.score) and rival.userResult.score > 100_000
            assert [(card.index, card.displayCostumeId) for card in rival.userDeck.cards] == [
                (card.index, card.displayCostumeId) for card in side.user.userDeck.cards]
            results.append(result.cleared)
        return sum(results)
    snapshot = context.read()
    assert wins(snapshot) == 0
    # Two five-star and three three-star cards at level 40, which needs manager level 30, with area accessories.
    positions = sorted((row for row in snapshot.deckPositions if row.number == 1), key=lambda row: row.position)
    for name, position in zip(("card-rio-05-idol-00", "card-skr-05-idol-00"), positions):
        snapshot.cards.add(cardId=name, rarityTotalExp=context.cards.rarities[5])
        position.cardId = name
        position.costumeId = position.hairId = ""
    for card in snapshot.cards:
        context.cards.normalize_starter(card)
        card.totalExp = context.cards.levels[40]
        context.cards.apply(card, 0)
    for character in snapshot.characters:
        character.lightFanAmount = 500
    for position in positions:
        position.part1AccessoryId, position.part2AccessoryId = "ac-1-vocal-04", "ac-2-mental-04"
    snapshot.accessories.add(accessoryId="ac-1-vocal-04", amount=5)
    snapshot.accessories.add(accessoryId="ac-2-mental-04", amount=5)
    assert wins(snapshot) == 8
