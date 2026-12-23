"""Optional checks with the real calculator; no captured account or forced outcome.

IDOLY_LIVE_LIBRARY names a locally built C ABI v1 library and
IDOLY_LIVE_MASTER_DIR the ``master-json`` of the current server data.
"""
import base64
import copy
import hashlib
from itertools import cycle
import os
from pathlib import Path
import platform
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from idoly_local import live_prepare, main_live_rules
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.gameplay import seed_starter_profile
from idoly_local.grants import CARD, Resource
from idoly_local.live_engine import RULESET, NativeLiveEngine
from idoly_local.live_input import _LATEST_MASTER_VERSION, prepare_main_live
from idoly_local.main_live import MainLives
from idoly_local.main_live_qa import assert_main_live_retries, run_main_live_checks
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import State
from feature_kit import schema as real_schema
from main_live_kit import decode, performer
from test_daily_live_native import Client, server

START = "/api.Quest/Start"
SEED = 123456
# Linux x86_64 results of the ruleset live-v6. Whatever changes them needs a new
# ruleset name, because replies are stored under it.
STOCK_SCORE = 4807
LIVE_V6 = {
    "qt-main-1-001-01": "80f8930515a655a262bbafe738032260c679df0fcfe6796925c61701fb4606c4",
    "qt-main-1-001-02": "134106f229a886c56124a6295e2b0c6fb10b5b62dee661f939b616dfccb50d37",
    "qt-main-1-001-03": "4858fa0d23cdd57496aa4665278a2af759b2403528002b37cdcb39d3468ba63a"}


@pytest.fixture
def native(tmp_path):
    library, master = os.environ.get("IDOLY_LIVE_LIBRARY"), os.environ.get("IDOLY_LIVE_MASTER_DIR")
    if not library or not master:
        pytest.skip("Optional native live library and current master-json are not configured")
    if (Path(master) / "!version.txt").read_text().strip() != _LATEST_MASTER_VERSION:
        pytest.skip("Main lives need the current server data")
    schema, state = real_schema(), State(tmp_path / "state.db")
    seed_starter_profile(state, schema, "player", Path(master))
    return FeatureRoutes(schema, state, "player", Path(master)).context, NativeLiveEngine(Path(library))


def provider(context, engine=None):
    return MainLives(context.schema, context.state, "player", context.master_dir, engine, True, features=context)


def play(context, engine, identity, is_skip=False, quest="qt-main-1-001-01"):
    raw = context.schema.request_type(START)(questId=quest, deckNumber=1, playCount=1, buddyDeckName="Local deck",
                                             isSkip=is_skip).SerializeToString()
    with patch("idoly_local.main_live.secrets.randbits", return_value=SEED):
        return provider(context, engine).handle(START, raw, identity)


def parse(context, raw):
    return type(context.schema.response_type(START)().result).FromString(raw)


@pytest.mark.parametrize("is_skip", [False, True])
def test_actual_native_first_live_and_transactional_retry(native, is_skip):
    context, engine = native
    first = play(context, engine, "1", is_skip)
    response = context.schema.response_type(START).FromString(first)
    # The calculation of the shipped rules, not a score that Python supplies.
    assert response.result.cleared and response.result.userInfos[0].userResult.score == STOCK_SCORE
    assert len(response.result.charts) == 183 and len(response.reward.clearRewards) == 4
    assert [row.exp for row in response.reward.rewardCards] == [40] * 5
    assert play(context, engine, "1", is_skip) == first
    replay = context.schema.response_type(START).FromString(play(context, engine, "2", is_skip))
    assert replay.result.cleared and not replay.reward.clearRewards
    assert [row.exp for row in replay.reward.rewardCards] == [0] * 5
    snapshot = context.read()
    assert (snapshot.user.managerExp, snapshot.user.managerLevel, snapshot.areas[0].clearQuestCount) == (50, 2, 1)
    assert sum(card.totalExp == 40 for card in snapshot.cards) == 5
    assert play(context, None, "1", is_skip) == first


def test_a_calculated_failure_is_not_turned_into_a_success(native):
    context, engine = native
    class ZeroAttributes:
        def simulate(self, prepared):
            return engine.simulate(edit_unit(context, prepared, vocal=0, dance=0, visual=0))
    context.mutate("/api.Home/Login", b"", lambda tx: None)  # Posts the starter gift, which is due anyway.
    before = context.state.snapshot("player")
    failed = context.schema.response_type(START).FromString(play(context, ZeroAttributes(), "1"))
    assert not failed.result.cleared and failed.result.userInfos[0].userResult.score == 0
    assert not failed.reward.ListFields() and context.state.snapshot("player") == before


def edit_unit(context, prepared, **values):
    """A test-only change of the prepared input; the inventory never changes."""
    prepared, user = copy.deepcopy(prepared), performer(context.schema, prepared)
    for card in user.userDeck.cards:
        for name, value in values.items():
            setattr(card, name, value)
    prepared["proto"]["UserInfo"] = [base64.b64encode(user.SerializeToString()).decode("ascii")]
    return prepared


def test_the_device_check_accepts_the_real_server(server):
    """The release runs this check on devices. Whatever a clear begins to save has to be known there as well."""
    if not os.environ.get("IDOLY_LIVE_LIBRARY"):
        pytest.skip("No native live library is configured")
    client, schema, master = Client(server), server.schema, Path(server.features.context.master_dir)

    def invoke(path, request, identity):
        server.clock += 1000
        return client.send(server, path, identity, **{field.name: value for field, value in request.ListFields()})
    receipt = run_main_live_checks(schema, invoke, master, label="host")
    assert receipt["clear_reward_once"] and receipt["mastery_points_per_idol"] == 2
    assert_main_live_retries(schema, invoke, master, receipt)


def test_every_supported_quest_is_calculated_without_an_account_write(native):
    context, engine = native
    raw, snapshot = context.state.snapshot("player")[0], context.read()
    for area in context.catalog.main_areas()[:6]:
        for identity in area["questIds"]:
            live = main_live_rules.resolve(context, identity)
            prepared = live_prepare.prepare(context, snapshot, live, 1, SEED).prepared
            output = engine.simulate(prepared)
            result = parse(context, output)
            player = result.userInfos[0]
            assert len(player.userDeck.cards) == 5 and result.charts and result.HasField("preChart")
            assert sum(row.totalScore for row in player.userResult.cardResults) == player.userResult.score
            assert result.cleared == (player.userResult.score >= live.clear_score)
            assert engine.simulate(prepared) == output
    assert context.state.snapshot("player")[0] == raw


def test_a_skill_for_one_type_of_idol_reaches_only_the_cards_of_that_type(native):
    """The shipped names and ratios say who should be hit; the calculator says who was."""
    context, engine = native
    casters = {"card-chs-05-flow-00": "vocal", "card-mei-05-casl-04": "dance", "card-rei-05-newy-00": "visual"}
    def change(tx):
        context.grants.grant(tx, [Resource(CARD, identity, 1) for identity in casters])
        for row, identity in zip([row for row in tx.snapshot.deckPositions if row.number == 1], casters):
            row.cardId, row.costumeId, row.hairId = identity, "", ""
    context.mutate("/api.Home/Login", b"", change)
    live = main_live_rules.resolve(context, "qt-main-1-001-01")
    unit = live_prepare.prepare(context, context.read(), live, 1, SEED)
    ratios = [{name: context.cards.master(card.cardId)[name + "RatioPermil"] for name in ("vocal", "dance", "visual")}
              for card in unit.cards]
    types = {lane: max(ratio, key=ratio.get) for lane, ratio in enumerate(ratios, 1)}
    assert [types[lane] for lane in (1, 2, 3)] == list(casters.values())
    raises = {name: context.schema.pool.FindEnumTypeByName("enums.StatusEffectType").values_by_name[
        "StatusEffectType_" + name.capitalize() + "Up"].number for name in casters.values()}
    reached = {}
    for chart in parse(context, engine.simulate(unit.prepared)).charts:
        for status in chart.cardStatuses:
            for effect in status.effects:
                for reason in effect.statusReasons:
                    # The first skill of each caster raises the stat of its own type.
                    name = types[reason.cardIndex]
                    if reason.cardIndex <= 3 and reason.skillIndex == 1 and effect.statusType == raises[name]:
                        reached.setdefault(name, set()).add(types[status.cardIndex])
    assert reached == {name: {name} for name in casters.values()}


@pytest.mark.skipif(platform.machine() != "x86_64", reason="Other processors may round a score differently")
def test_every_input_version_gives_the_known_bytes_of_the_ruleset(native):
    context, engine = native
    assert RULESET == "live-v6"
    snapshot = context.read()
    snapshot.userPublic.publicUserId = "local-test"
    for quest, digest in LIVE_V6.items():
        prepared = prepare_main_live(context.schema, context.master_dir, snapshot, quest, 1, SEED)
        output = engine.simulate(prepared)
        assert prepared["input_version"] == 1 and hashlib.sha256(output).hexdigest() == digest
        assert engine.simulate({**prepared, "input_version": 2}) == engine.simulate({**prepared, "input_version": 3}) == output


def test_score_bonuses_need_version_two_and_change_only_scores(native):
    context, engine = native
    live = main_live_rules.resolve(context, "qt-main-1-001-01")
    plain = live_prepare.prepare(context, context.read(), live, 1, SEED).prepared
    def score(bonuses, version=2):
        prepared = {**plain, "input_version": version, "cards": [{**row, "bonuses": bonuses} for row in plain["cards"]]}
        return parse(context, engine.simulate(prepared)).userInfos[0].userResult.score
    base = score({})
    # The starter unit has beats and active skills, but no special skill yet.
    assert base == score({"22": 500}) == STOCK_SCORE and all(score({kind: 500}) > base for kind in ("18", "20"))
    for bonuses, version in (({"18": 500}, 1), ({}, 1), ({"1": 5}, 2), ({"24": 5}, 2), ({"18": -1}, 2), ({"18": 1 << 40}, 2)):
        with pytest.raises(RpcFailure) as failure:
            score(bonuses, version)
        assert failure.value.code == RpcCode.INVALID_ARGUMENT


@pytest.mark.parametrize("level", (20, 30, 40))
def test_grown_units_play_the_open_area_better(native, level):
    context, engine = native
    def grow(tx):
        unit = {row.cardId for row in tx.snapshot.deckPositions}
        for card in tx.snapshot.cards:
            if card.cardId in unit:
                context.cards.normalize_starter(card)
                card.totalExp = context.cards.levels[level]
                context.cards.apply(card, 0)
    context.mutate("/api.Card/Enhance", b"", grow)
    prepared = []
    class Recorder:
        def simulate(self, value):
            prepared.append(value)
            return engine.simulate(value)
    response = context.schema.response_type(START).FromString(play(context, Recorder(), "1", quest="qt-main-1-001-03"))
    assert response.result.cleared and response.result.userInfos[0].userResult.score > 40000
    assert [card.level for card in response.result.userInfos[0].userDeck.cards] == [level] * 5
    # Live abilities open at level 30 and are the first bonuses of a local account.
    assert (prepared[0]["input_version"] == 2) == any("bonuses" in row for row in prepared[0]["cards"])


def test_every_learnable_skill_of_the_master_can_be_calculated(native):
    """Cards, photos and quest bonuses draw on these; one unreadable level would refuse a whole unit."""
    context, engine = native
    live = main_live_rules.resolve(context, "qt-main-1-001-01")
    prepared = live_prepare.prepare(context, context.read(), live, 1, SEED).prepared
    levels = [(row["id"], level["level"]) for row in context.catalog.rows("Skill", required=True) for level in row["levels"]]
    assert len(levels) == 13053
    unit, lanes, refused = performer(context.schema, prepared), 5, []
    beat = [raw for raw in prepared["proto"]["Chart"] if decode(context.schema, "master.MusicChartPattern", raw).type == 1][:1]
    def simulate(learned):
        for index, card in enumerate(unit.userDeck.cards):
            del card.skills[:]
            for number, (identity, level) in enumerate(learned[index::lanes], 1):
                card.skills.add(index=number, skillId=identity, skillLevel=level, possessionType=1)
        proto = live_prepare._tables(context.schema, context.catalog, live, [unit], set(learned))
        engine.simulate({**prepared, "proto": {**proto, "Chart": beat}})
    for start in range(0, len(levels), 64 * lanes):
        part = levels[start:start + 64 * lanes]
        try:
            simulate(part)
        except RpcFailure as failure:
            refused.append(failure.details)
    assert not refused


def test_every_photo_ability_of_the_master_can_be_calculated(native):
    context, engine = native
    # One card of each type, because a third of the abilities asks for one.
    cards = {row["type"]: row["id"] for row in context.catalog.rows("Card", required=True) if row["initialRarity"] == 5}
    def change(tx):
        context.grants.grant(tx, [Resource(CARD, identity, 1) for identity in cards.values()])
        for row, kind in zip([row for row in tx.snapshot.deckPositions if row.number == 1], sorted(cards)):
            row.cardId, row.costumeId, row.hairId = cards[kind], "", ""
    context.mutate("/api.Home/Login", b"", change)
    live, snapshot, turns = main_live_rules.resolve(context, "qt-main-1-001-01"), context.read(), cycle(range(1, 6))
    plain = live_prepare.prepare(context, snapshot, live, 1, SEED).prepared
    photos = {lane: snapshot.photos.add(photoId=f"photo-{lane}") for lane in range(1, 6)}
    for row in snapshot.deckPositions:
        if row.number == 1:
            row.photoIds.append(photos[row.position].photoId)
    abilities = context.catalog.rows("PhotoAbility", required=True)
    for row in abilities:
        photos[row["conditionCardType"] or next(turns)].abilities.add(
            photoAbilityId=row["id"], effectValue=max(level["value"] for level in row["photoAbilityLevels"]), isAvailable=True)
    prepared = live_prepare.prepare(context, snapshot, live, 1, SEED).prepared
    assert prepared["input_version"] == 3 and len(abilities) == 375
    skills = [skill for card in performer(context.schema, prepared).userDeck.cards for skill in card.skills]
    assert sum(skill.possessionType == 2 for skill in skills) == 156
    assert sum(len(row.get("modifiers", ())) for row in prepared["cards"]) > 50
    result = parse(context, engine.simulate(prepared))
    assert any(row.skillIndex > 1000 and row.activated for chart in result.charts for row in chart.activatedPassiveSkills)
    assert result.userInfos[0].userResult.score > parse(context, engine.simulate(plain)).userInfos[0].userResult.score


def test_every_live_bonus_of_a_main_quest_acts_for_both_sides(native):
    context, engine = native
    quests = [row for row in context.catalog.rows("Quest", required=True)
              if row["id"].startswith("qt-main-") and row["liveBonusGroupId"]]
    assert len(quests) == 46
    snapshot = context.read()
    first = live_prepare.prepare(context, snapshot, main_live_rules.resolve(context, "qt-main-1-001-01"), 1, SEED).prepared
    rival = performer(context.schema, first)
    rival.index = 2
    for card in rival.userDeck.cards:
        card.index += 5
    opponent = live_prepare.Opponent(rival, tuple({**row, "index": row["index"] + 5} for row in first["cards"]))
    for quest in {row["liveBonusGroupId"]: row for row in quests}.values():
        live = SimpleNamespace(id=quest["id"], quest=quest,
                               reference_chart_id="chart-" + quest["musicId"].removeprefix("music-") + "-001")
        result = parse(context, engine.simulate(live_prepare.prepare(context, snapshot, live, 1, SEED, opponent).prepared))
        sides = {row.cardIndex for chart in result.charts for row in chart.activatedPassiveSkills} | {
            row.cardIndex for row in result.activatedPassiveSkills}
        assert {999, 1000} <= sides and [len(row.userDeck.bonusSkills) for row in result.userInfos] == [1, 1]
        assert result.cleared == (result.userInfos[0].userResult.score > result.userInfos[1].userResult.score)
