"""Ordinary Home conversations: original conditions, one reliability gain, the talk draw."""
import os

import pytest

from feature_kit import HOUR, NOON, UNKNOWN, Kit, assert_reply_covers_changes, masters
from idoly_local.conditions import Conditions
from idoly_local.restored_masters import MasterCatalog
from idoly_local.rpc import RpcCode

READ, HOME, LOGIN = "/api.Home/ReadTalk", "/api.Home/Enter", "/api.Home/Login"


def talk(identity, **values):
    return {"homeTalkId": identity, "characterId": "char-a", "cardId": "", "conditionId": "", "releaseDate": "0",
            "reliability": 5, "characterTalks": [{"text": "words"}], **values}


def tables(times=2):
    rows = masters()
    rows["Setting"][0]["secondsPerActivityLessonStep"] = 10
    if times:
        rows["Setting"][0]["homeTalkDrawTimesPerDay"] = times
    rows["Condition"].append({"id": "cd-trust", "settings": [
        {"reliability": {"characterId": "char-a", "reliabilityGte": 6}}]})
    return {"Setting": rows["Setting"], "Condition": rows["Condition"], "HomeTalk": [
        talk("talk-1"), talk("talk-trust", conditionId="cd-trust"), talk("talk-later", releaseDate=str(NOON + 1)),
        talk("talk-card", cardId="card-a-5"), talk("talk-new", characterId="char-new"),
        talk("talk-odd", reliability=-1)]}


@pytest.fixture
def kit(tmp_path):
    def edit(snapshot):
        idol = snapshot.characters[0]
        idol.reliability, idol.lightFanAmount = 1, 9
        idol.MergeFromString(UNKNOWN)
        snapshot.homeTalks.add(homeTalkId="read-before")
    result = Kit(tmp_path, tables=tables(), edit=edit)
    result.app = result.application()
    return result


def read(kit, identity):
    raw = kit.app.home_talks.handle(READ, kit.schema.request_type(READ)(homeTalkId=identity).SerializeToString(), None)
    return kit.schema.response_type(READ).FromString(raw)


def test_a_first_read_raises_reliability_once_like_the_official_capture(kit):
    before, other = kit.snapshot(), kit.state.snapshot("other")
    reply = read(kit, "talk-1")
    after = kit.snapshot()
    idol = after.characters[0]
    assert reply.isReliabilityUp and (idol.reliability, idol.lastHomeTalkFirstReadTime) == (6, NOON)
    assert [row.homeTalkId for row in after.homeTalks] == ["read-before", "talk-1"]
    updated = reply.commonResponse.updatedData
    assert [row.homeTalkId for row in updated.homeTalks] == ["talk-1"] and list(updated.characters) == [idol]
    assert_reply_covers_changes(before, after, reply)
    assert UNKNOWN in idol.SerializeToString() and idol.lightFanAmount == 9
    stored = kit.dump()
    kit.now += HOUR
    again = read(kit, "talk-1")
    assert not again.isReliabilityUp and again.commonResponse == reply.commonResponse and kit.dump() == stored
    assert kit.state.snapshot("other") == other


def test_a_talk_waits_for_its_condition_date_card_and_idol(kit):
    kit.refused(RpcCode.PERMISSION_DENIED, read, kit, "talk-trust")
    kit.refused(RpcCode.PERMISSION_DENIED, read, kit, "talk-later")
    kit.refused(RpcCode.FAILED_PRECONDITION, read, kit, "talk-card")
    kit.refused(RpcCode.PERMISSION_DENIED, read, kit, "talk-new")
    kit.refused(RpcCode.FAILED_PRECONDITION, read, kit, "talk-odd")
    kit.refused(RpcCode.NOT_FOUND, read, kit, "missing")
    kit.refused(RpcCode.INVALID_ARGUMENT, read, kit, "")
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.app.home_talks.handle, READ, b"\x0a\x80")
    read(kit, "talk-1")
    assert read(kit, "talk-trust").isReliabilityUp
    kit.now += 1
    read(kit, "talk-later")
    assert kit.snapshot().characters[0].reliability == 16
    # A read talk stays readable, whatever its condition says now.
    kit.mutate(lambda tx: setattr(tx.snapshot.characters[0], "reliability", 0))
    assert not read(kit, "talk-trust").isReliabilityUp


def test_the_whole_application_answers_a_talk(kit):
    assert kit.send(kit.app, READ, homeTalkId="talk-1").isReliabilityUp


def test_a_login_renews_the_talk_draw_twice_a_day_and_home_only_reads(kit):
    assert kit.rpc(LOGIN).commonResponse.updatedData.user.lastHomeTalkDrawTime == NOON
    for passed, expected in ((12 * HOUR - 1, NOON), (12 * HOUR, NOON + 12 * HOUR), (0, NOON + 12 * HOUR)):
        kit.now = NOON + passed
        kit.rpc(LOGIN)
        assert kit.snapshot().user.lastHomeTalkDrawTime == expected
    stored = kit.state.snapshot("player")
    kit.now = NOON + 48 * HOUR
    kit.send(kit.app, HOME)
    assert kit.state.snapshot("player") == stored and UNKNOWN in stored[0]


def test_a_payload_without_the_draw_setting_draws_nothing(tmp_path):
    kit = Kit(tmp_path, tables=tables(times=0))
    kit.rpc(LOGIN)
    kit.send(kit.application(), HOME)
    assert kit.snapshot().user.lastHomeTalkDrawTime == 0


def test_every_original_talk_has_a_condition_this_server_can_judge():
    directory = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not directory:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to check the original talks")
    catalog = MasterCatalog(directory)
    rows, conditions = catalog.rows("HomeTalk", required=True), Conditions(catalog)
    assert len(rows) == 560 and {row["reliability"] for row in rows} == {5}
    assert not [row["homeTalkId"] for row in rows if conditions.unsupported(row["conditionId"])]
    assert sum(not row["conditionId"] for row in rows) == 21 and catalog.setting()["homeTalkDrawTimesPerDay"] == 2
