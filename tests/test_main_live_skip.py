"""Presentation skip uses the same calculation and the same settlement."""
from contextlib import closing
import sqlite3

import pytest

from idoly_local import main_live as module
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import State
from main_live_kit import Calculator, call, current, dump, game, provider, restart, rewrite


def test_skip_and_visible_play_have_identical_calculation_and_settlement(game, tmp_path, monkeypatch):
    # Clone the complete pre-play database, so only the presentation bit differs.
    clone = tmp_path / "skip.db"
    with game.state.connect() as source, closing(sqlite3.connect(clone)) as target:
        source.backup(target)
    monkeypatch.setattr(module.secrets, "randbits", lambda _bits: 123456)
    visible, original = call(game), game.state
    seen, stored = game.engine.calls, original.main_live_attempt("player", "1")
    game.engine = Calculator(game.schema)
    game.provider = provider(game, game.engine, State(clone))
    hidden = call(game, isSkip=True)
    assert game.engine.calls == seen and len(seen) == 1
    assert hidden.SerializeToString() == visible.SerializeToString()
    assert game.state.snapshot("player") == original.snapshot("player")
    assert game.state.settings("player") == original.settings("player")
    # Presentation is still part of the request identity, so a changed request
    # never gets the stored result of the other mode.
    assert game.state.main_live_attempt("player", "1")["request_sha256"] != stored["request_sha256"]


def test_skip_retry_restart_and_changed_mode_do_not_duplicate_rewards(game):
    first = call(game, isSkip=True).SerializeToString()
    after = dump(game)
    assert call(game, isSkip=True).SerializeToString() == first
    assert dump(game) == after and len(game.engine.calls) == 1
    with pytest.raises(RpcFailure) as conflict:
        call(game, isSkip=False)
    assert conflict.value.code == RpcCode.INVALID_ARGUMENT and dump(game) == after
    repeated = call(game, "2", isSkip=False)
    assert len(game.engine.calls) == 2 and not repeated.reward.clearRewards
    assert not any(row.exp for row in repeated.reward.rewardCards)
    assert current(game).user.managerExp == 10 and all(row.totalExp == 40 for row in current(game).cards)
    restart(game)
    assert call(game, isSkip=True).SerializeToString() == first


def test_skip_retains_a_calculated_failure_without_granting_rewards(game):
    game.engine.score = 0
    before = game.state.snapshot("player")
    response = call(game, isSkip=True)
    assert len(game.engine.calls) == 1 and not response.result.cleared
    assert response.result.userInfos[0].userResult.score == 0
    assert not response.reward.clearRewards and not response.reward.rewardCards
    assert game.state.snapshot("player") == before


@pytest.mark.parametrize("skip_type", [None, 0, 1, 3, 4, "2"])
def test_only_the_highlight_skip_type_is_supported(game, skip_type):
    game.rows["Quest"][0]["liveSkipType"] = skip_type
    rewrite(game, "Quest")
    before = dump(game)
    with pytest.raises(RpcFailure) as failure:
        call(game, isSkip=True)
    assert failure.value.code == RpcCode.UNIMPLEMENTED
    assert not game.engine.calls and dump(game) == before
