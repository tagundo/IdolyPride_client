"""The same idol in several places of a 3D MV: the switch the client asks for, and the server's own check of such a cast."""
import http.client
import threading

import pytest

from idoly_local.assets import SAME_IDOL_PICK_ROUTE, create_asset_server
from test_photo_shooting import game, schema, call, dump, CHECK  # noqa: F401  (fixtures)


@pytest.fixture
def server(tmp_path):
    value = create_asset_server("127.0.0.1", 0, tmp_path)
    thread = threading.Thread(target=value.serve_forever, daemon=True)
    thread.start()
    yield value
    value.shutdown()
    value.server_close()
    thread.join()


def ask(server, target, method="GET"):
    connection = http.client.HTTPConnection(*server.server_address[:2], timeout=5)
    try:
        connection.request(method, target)
        reply = connection.getresponse()
        return reply.status, reply.read()
    finally:
        connection.close()


def test_switch_is_off_until_the_runtime_turns_it_on(server):
    assert SAME_IDOL_PICK_ROUTE == "/client/same-idol-pick"
    assert ask(server, SAME_IDOL_PICK_ROUTE) == (200, b'{"enabled":false}')
    server.same_idol_pick = 1  # Only the exact True of the runtime counts.
    assert ask(server, SAME_IDOL_PICK_ROUTE) == (200, b'{"enabled":false}')
    server.same_idol_pick = True
    assert ask(server, SAME_IDOL_PICK_ROUTE) == (200, b'{"enabled":true}')  # The exact text the client compares.
    assert ask(server, SAME_IDOL_PICK_ROUTE + "?x=1")[0] == 404
    assert ask(server, SAME_IDOL_PICK_ROUTE + "/status")[0] == 404
    assert ask(server, SAME_IDOL_PICK_ROUTE, "HEAD")[0] == 404


def test_only_the_viewing_mode_turns_the_switch_on():
    from pathlib import Path
    import idoly_local.app_runtime as app_runtime
    source = Path(app_runtime.__file__).read_text()
    assert source.count("runtime._asset.same_idol_pick = SAME_IDOL_PICK and media_mode\n") == 1 and source.count("same_idol_pick") == 1


def test_live_check_accepts_one_idol_in_every_place(game):
    before = dump(game[1])
    cast = dict(actionType=3, photoMusicId="music-a", photoStageId="stage-a",
                characterIds=["char-a"] * 2, costumeIds=["cos-a"] * 2, hairIds=["hair-a"] * 2)
    call(game, CHECK, **cast)
    assert dump(game[1]) == before


def test_live_check_keeps_distinct_costumes_and_hair_for_one_idol(game, schema):
    import json

    _, state, master, _ = game
    for table, row in (
        ("Costume", dict(id="cos-alt", characterId="char-a", costumeTypeId="idol")),
        ("Hair", dict(id="hair-alt", characterId="char-a", wearableCostumeIds=["cos-alt"], notWearableCostumeIds=[])),
    ):
        path = master / (table + ".json")
        path.write_text(json.dumps([*json.loads(path.read_text()), row]))

    def own_alternate(raw):
        snapshot = schema.response_type("/api.User/Get").FromString(raw)
        snapshot.costumes.add(costumeId="cos-alt")
        snapshot.hairs.add(hairId="hair-alt")
        return snapshot.SerializeToString()

    state.mutate_snapshot("player", schema.fingerprint, own_alternate)
    before = dump(state)
    call(game, CHECK, actionType=3, photoMusicId="music-a", photoStageId="stage-a",
         characterIds=["char-a", "char-a"], costumeIds=["cos-a", "cos-alt"], hairIds=["hair-a", "hair-alt"])
    assert dump(state) == before
