"""The union of a player without other members."""
import pytest

from feature_kit import DAY, HOUR, NOON, assert_reply_covers_changes, quiet
from idoly_local.grants import GUILD_MEDAL, Resource
from idoly_local.guild import CHECK_IN_MEDALS, EMPTY_GAUGE, Guilds
from idoly_local.missions import Missions
from idoly_local.restored_masters import MasterCatalog
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.staff import Staffs
from office_kit import CLEAR, DAILY, LOGIN, mission, new_kit, open_union, point

LIST, JOIN, TOP = "/api.Guild/List", "/api.Guild/Join", "/api.Guild/Top"
MIDNIGHT = NOON + 12 * HOUR


@pytest.fixture
def kit(tmp_path):
    kit = new_kit(tmp_path, unlock=open_union)
    kit.rpc(JOIN, "join", guildId="guild-03", isRecommended=True)
    return kit


def test_the_list_shows_eight_empty_unions_without_a_former_season(tmp_path):
    kit = new_kit(tmp_path, unlock=open_union)
    before = kit.dump()
    guilds = kit.rpc(LIST).guilds
    assert [row.id for row in guilds] == [f"guild-{number:02}" for number in range(1, 9)]
    # An empty result would be shown as rank 0 and fill the ranking, a rank 0 would fill a gauge (0x55c5954, 0x55c5864).
    assert not any(row.HasField("prevSeasonResult") for row in guilds)
    assert {(row.weaknessRank, row.memberAmountRank) for row in guilds} == {(EMPTY_GAUGE, EMPTY_GAUGE)}
    assert kit.dump() == before


def test_everything_waits_for_the_area(tmp_path):
    kit = new_kit(tmp_path, unlock=lambda snapshot: None)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, JOIN, "1", guildId="guild-01")
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, TOP, "2")


def test_joining_only_chooses_and_the_visit_after_it_pays(tmp_path):
    kit = new_kit(tmp_path, unlock=open_union)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, TOP, "1")
    for wrong in ("", "guild-09"):
        kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, JOIN, "2", guildId=wrong)
    before = kit.snapshot()
    reply = kit.rpc(JOIN, "3", guildId="guild-08")
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert reply.commonResponse.updatedData.user.guildId == "guild-08"
    assert (kit.snapshot().user.lastGuildCheckTime, point(kit.snapshot())) == (0, 0)
    assert kit.rpc(TOP, "4").rewardGuildMedalAmount == CHECK_IN_MEDALS


def test_the_first_visit_of_a_day_pays_and_the_reply_tells_no_season(kit):
    before = kit.snapshot()
    reply = kit.rpc(TOP, "1")
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    # Without a season the client shows dashes and keeps the live closed (0x55ccc2c); a booth would need an original line-up.
    assert not reply.HasField("gvgSeasonInfo") and reply.exchangeBoothId == ""
    assert reply.rewardGuildMedalAmount == point(after) == CHECK_IN_MEDALS
    assert (after.user.lastGuildCheckTime, after.totalCount.guildCheckInCount) == (NOON, 1)
    assert kit.rpc(TOP, "2").rewardGuildMedalAmount == 0
    kit.rpc(JOIN, "3", guildId="guild-01")  # Another union on the same day pays nothing more.
    assert kit.rpc(TOP, "4").rewardGuildMedalAmount == 0
    assert point(kit.snapshot()) == CHECK_IN_MEDALS and kit.snapshot().totalCount.guildCheckInCount == 1


def test_a_lost_reply_brings_the_same_medals_again(kit):
    first = kit.rpc(TOP, "1")
    before = kit.dump()
    kit.reopen()
    assert kit.rpc(TOP, "1") == first and kit.dump() == before
    assert kit.rpc(TOP).rewardGuildMedalAmount == 0  # Other callers may leave the identity out.


def test_the_day_begins_at_midnight_in_japan_and_never_twice(kit):
    kit.now = MIDNIGHT - 1
    assert kit.rpc(TOP, "1").rewardGuildMedalAmount == CHECK_IN_MEDALS
    kit.now = MIDNIGHT
    assert kit.rpc(TOP, "2").rewardGuildMedalAmount == CHECK_IN_MEDALS
    for moment in (MIDNIGHT - HOUR, MIDNIGHT - 30 * DAY, MIDNIGHT + HOUR):  # A clock that moves back and returns.
        kit.now = moment
        assert kit.rpc(TOP, str(moment)).rewardGuildMedalAmount == 0
    assert kit.snapshot().user.lastGuildCheckTime == MIDNIGHT
    kit.now = MIDNIGHT + 3 * DAY  # Missed days bring nothing.
    assert kit.rpc(TOP, "5").rewardGuildMedalAmount == CHECK_IN_MEDALS and kit.snapshot().totalCount.guildCheckInCount == 3


def test_an_account_that_checked_in_officially_today_waits_for_tomorrow(tmp_path):
    def official(snapshot):
        snapshot.user.guildId, snapshot.user.lastGuildCheckTime = "guild-02", NOON - HOUR
    kit = new_kit(tmp_path, unlock=open_union, edit=official, starter_version=None)
    assert kit.rpc(TOP, "1").rewardGuildMedalAmount == 0
    kit.now = MIDNIGHT
    assert kit.rpc(TOP, "2").rewardGuildMedalAmount == CHECK_IN_MEDALS


@pytest.mark.parametrize("levels,medals", [((1,) * 6, 50), ((2, 1, 1, 1, 1, 1), 50), ((5, 1, 1, 1, 1, 1), 51), ((11,) * 6, 64),
                                           ((51,) * 6, 100), ((70,) * 6, 100)])
def test_trained_staff_raises_the_medals_by_the_original_table(kit, levels, medals):
    def train(tx):
        for row, level in zip(tx.snapshot.staffs, levels):
            row.level = level
    kit.mutate(train)
    table = {row["enhanceCount"]: row["advantagePermil"] for row in kit.context.catalog.rows("TotalStaffEnhanceAdvantage")}
    assert medals == 50 + 50 * table[sum(levels) - 6] // 1000
    assert kit.rpc(TOP, "1").rewardGuildMedalAmount == medals


def test_the_check_in_moves_the_missions_that_count_it(tmp_path, monkeypatch):
    quiet(monkeypatch, Guilds)
    kit = new_kit(tmp_path, mission("ms-day", 46, [(1, "rd_auto;gold;;10")], category=DAILY),
                  mission("ms-all", 47, [(1, "rd_auto;guild_medal;;50"), (2, "rd_auto;guild_medal;;70")]), unlock=open_union)
    kit.rpc(JOIN, "1", guildId="guild-01")
    kit.rpc(TOP, "2")
    kit.rpc(TOP, "3")
    rows = {row.missionId: (row.progress, row.statusType) for row in kit.snapshot().missions}
    assert rows == {"ms-day": (1, CLEAR), "ms-all": (1, CLEAR)}
    kit.rpc("/api.Mission/Receive", "4", missionIds=["ms-all"])
    assert point(kit.snapshot()) == 100


def test_the_tutorial_of_the_union_plays_only_where_the_union_works(tmp_path, monkeypatch):
    assert new_kit(tmp_path / "new").context.feature(Guilds).tutorials == {11}
    monkeypatch.setattr(MasterCatalog, "available", lambda self, *tables: "Guild" not in tables)  # An older payload.
    kit = new_kit(tmp_path / "old")
    assert kit.context.feature(Guilds).tutorials == frozenset()
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, LIST)


def test_a_full_purse_refuses_nothing_because_medals_have_no_limit(kit):
    kit.mutate(lambda tx: tx.context.grants.grant(tx, [Resource(GUILD_MEDAL, "", 10**12)]))
    assert kit.rpc(TOP, "1").rewardGuildMedalAmount == CHECK_IN_MEDALS


def test_the_media_account_has_no_union(tmp_path):
    kit = new_kit(tmp_path, media_mode=True)
    assert all(kit.routes.handle(path, b"", "1") is None for path in (LIST, JOIN, TOP, "/api.Staff/Reset"))
    assert kit.context.feature(Guilds) is kit.context.feature(Staffs) is None


def test_the_whole_server_answers_home_and_the_live_menu_without_a_season(kit):
    app = kit.application()
    kit.send(app, LOGIN)
    kit.send(app, TOP, "9")
    assert not kit.send(app, "/api.Home/Enter").HasField("gvgInfo")


def test_a_failing_action_leaves_the_day_open(kit, monkeypatch):
    with monkeypatch.context() as broken:
        broken.setattr(Missions, "settle", lambda self, tx: (_ for _ in ()).throw(RpcFailure(RpcCode.FAILED_PRECONDITION, "no")))
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, TOP, "1")
    assert kit.rpc(TOP, "1").rewardGuildMedalAmount == CHECK_IN_MEDALS
