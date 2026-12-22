"""Optional checks with the real calculator; no captured account or forced outcome.

IDOLY_LIVE_LIBRARY names a locally built C ABI v1 library and
IDOLY_LIVE_MASTER_DIR the ``master-json`` of the current server data.
"""
import base64
import copy
import hashlib
import os
from pathlib import Path
import platform
from unittest.mock import patch

import pytest

from idoly_local import live_prepare, main_live_rules
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.gameplay import seed_starter_profile
from idoly_local.grants import CARD, Resource
from idoly_local.live_engine import NativeLiveEngine
from idoly_local.live_input import _LATEST_MASTER_VERSION, prepare_main_live
from idoly_local.main_live import MainLives
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import State
from feature_kit import schema as real_schema
from main_live_kit import performer

START = "/api.Quest/Start"
SEED = 123456
# Linux x86_64 results of the library before its adapter learned input version 2.
VERSION_ONE = {
    "qt-main-1-001-01": "1205d011b5be6e21b01077186f242800e6c5321070e014966f37177d349886b8",
    "qt-main-1-001-02": "fa0ac3b8f6c4c5eea55ebc9ce01c6e0445decb7c38c52dcb54f640d44c700f52",
    "qt-main-1-001-03": "52023114b066b098149ae68cac046e6fc6a5fe36e9df72ade218d9992226dc39"}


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
    # The stock calculation of the unchanged rules, not a score that Python supplies.
    assert response.result.cleared and response.result.userInfos[0].userResult.score == 4781
    assert len(response.result.charts) == 183 and len(response.reward.clearRewards) == 4
    assert [row.exp for row in response.reward.rewardCards] == [40] * 5
    assert play(context, engine, "1", is_skip) == first
    replay = context.schema.response_type(START).FromString(play(context, engine, "2", is_skip))
    assert replay.result.cleared and not replay.reward.clearRewards and not replay.reward.rewardCards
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
def test_version_one_input_still_gives_the_same_bytes(native):
    context, engine = native
    snapshot = context.read()
    snapshot.userPublic.publicUserId = "local-test"
    for quest, digest in VERSION_ONE.items():
        prepared = prepare_main_live(context.schema, context.master_dir, snapshot, quest, 1, SEED)
        output = engine.simulate(prepared)
        assert prepared["input_version"] == 1 and hashlib.sha256(output).hexdigest() == digest
        assert engine.simulate({**prepared, "input_version": 2}) == output


def test_score_bonuses_need_version_two_and_change_only_scores(native):
    context, engine = native
    live = main_live_rules.resolve(context, "qt-main-1-001-01")
    plain = live_prepare.prepare(context, context.read(), live, 1, SEED).prepared
    def score(bonuses, version=2):
        prepared = {**plain, "input_version": version, "cards": [{**row, "bonuses": bonuses} for row in plain["cards"]]}
        return parse(context, engine.simulate(prepared)).userInfos[0].userResult.score
    base = score({})
    # The starter unit has beats and active skills, but no special skill yet.
    assert base == score({"22": 500}) == 4781 and all(score({kind: 500}) > base for kind in ("18", "20"))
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
