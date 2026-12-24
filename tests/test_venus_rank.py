"""The VENUS rank of a player without rivals, and its rewards that are paid once."""
import os
from pathlib import Path

import pytest

from feature_kit import DAY, NOON, UNKNOWN, Kit, assert_reply_covers_changes, masters, quiet, schema
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.quest import Quest
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import State
from idoly_local.venus_rank import VenusRank

TOP, RANKING = "/api.Hierarchy/Top", "/api.Hierarchy/ListRanking"
OWN, GROUP = "/api.Hierarchy/ReceiveRewards", "/api.Hierarchy/ReceiveDivisionRewards"
CLAIMS = {OWN: "hierarchyRewardIds", GROUP: "hierarchyDivisionRewardIds"}
GRADES = {"low": 0, "mid": 50, "high": 100, "top": 500}


def tables(**extra):
    grades = [{"id": name, "hierarchyGradeId": "grade", "requiredHierarchyPoint": str(points),
               "requiredHierarchyRank": 4 if name == "top" else 0} for name, points in GRADES.items()]
    return {
        "HierarchyDetailGrade": grades,
        "HierarchyReward": [{"id": "own-" + name, "order": order, "conditionId": "cd-" + name,
                             "rewardId": f"rd_auto;stone;;{order * 100}"}
                            for order, name in reversed(list(enumerate(GRADES, 1)))],
        "HierarchyDivisionReward": [{"id": "group-" + name, "order": order, "detailGradeId": name,
                                     "rewardId": "rd_auto;stone;;50"} for order, name in enumerate(GRADES, 1)],
        "Condition": masters()["Condition"] + [
            {"id": "cd-" + name, "settings": [{"hierarchyDetailGradeId": {"hierarchyDetailGradeId": name}}]}
            for name in GRADES], **extra}


def ranked(snapshot):
    """120 points now and 150 at best, so three of the four grades are reached."""
    saved = snapshot.hierarchy
    saved.currentFixedPoint, saved.currentVariablePoint, saved.bestTotalPoint = 100, 20, 150
    saved.bestDetailGradeId = "high"


def new_kit(tmp_path, edit=ranked, extra=None, **options):
    return Kit(tmp_path, tables=tables(**(extra or {})), edit=edit, **options)


@pytest.fixture
def kit(tmp_path):
    return new_kit(tmp_path)


def rows(infos, name):
    return {getattr(row, name): (row.canReceive, row.haveReceived) for row in infos}


def own(kit):
    return rows(kit.rpc(TOP).rewardInfos, "hierarchyRewardId")


def group(kit):
    return rows(kit.rpc(TOP).divisionRewardInfos, "hierarchyDivisionRewardId")


def notice(kit):
    raw = kit.routes.fill_home(b"")
    info = kit.schema.response_type("/api.Home/Enter").FromString(raw).hierarchyNotiInfo
    return list(info.rewardIds), list(info.divisionRewardIds)


def claim(kit, path, *names, request_id="1"):
    return kit.rpc(path, request_id=request_id, **{CLAIMS[path]: names})


def test_top_shows_the_grade_and_every_reward_and_writes_nothing(kit):
    before = kit.dump()
    reply = kit.rpc(TOP)
    info = reply.userHierarchyInfo
    assert (info.currentDetailGradeId, info.currentPoint, info.currentRank) == ("high", 120, 0)
    assert list(own(kit).items()) == [("own-low", (True, False)), ("own-mid", (True, False)), ("own-high", (True, False)),
                                      ("own-top", (False, False))]
    assert list(group(kit).items()) == [("group-top", (False, False)), ("group-high", (True, False)),
                                        ("group-mid", (True, False)), ("group-low", (True, False))]
    assert not reply.highestGradeUserNames and reply.HasField("commonResponse") and not reply.commonResponse.ListFields()
    assert kit.dump() == before


def test_the_player_is_the_first_achiever_of_the_reached_grades_only(kit):
    # The client hides a row without a first achiever, so a claim needs one and a closed grade must have none.
    achievers = {row.hierarchyDivisionRewardId: row.HasField("firstUserInfo") for row in kit.rpc(TOP).divisionRewardInfos}
    assert achievers == {"group-top": False, "group-high": True, "group-mid": True, "group-low": True}


def test_home_lists_what_is_open_until_it_is_received(kit):
    assert notice(kit) == (["own-low", "own-mid", "own-high"], ["group-high", "group-mid", "group-low"])
    claim(kit, OWN, "own-mid")
    claim(kit, GROUP, "group-high", "group-low", request_id="2")
    assert notice(kit) == (["own-low", "own-high"], ["group-mid"])
    assert own(kit)["own-mid"] == group(kit)["group-high"] == (True, True)


def test_the_live_menu_shows_the_same_notice_as_home(kit):
    info = kit.schema.response_type("/api.Quest/Top")().hierarchyNotiInfo
    Quest(kit.schema, kit.state, "player", kit.master, features=kit.context)._hierarchy(info, kit.snapshot())
    assert (list(info.rewardIds), list(info.divisionRewardIds)) == notice(kit) and info.rewardIds
    assert info.currentDetailGradeId == "high"


@pytest.mark.parametrize("path,names,stones", [(OWN, ("own-high", "own-low"), 400), (GROUP, ("group-low", "group-mid"), 100)])
def test_a_claim_pays_free_stones_once(kit, path, names, stones):
    before = kit.snapshot()
    reply = claim(kit, path, *names)
    after, saved = kit.snapshot(), kit.dump()
    result, = reply.results
    assert (result.resourceType, result.amountI64, result.beforeAmount, result.afterAmount) == (15, stones, 0, stones)
    assert after.balance.freeBalance == stones and after.balance.paidBalance == before.balance.paidBalance
    lists = list(after.hierarchy.receivedRewardIds), list(after.hierarchy.receivedDivisionRewardIds)
    assert lists == ((list(names), []) if path == OWN else ([], list(names)))
    assert_reply_covers_changes(before, after, reply)
    kit.reopen()
    kit.now += DAY
    assert claim(kit, path, *names) == reply and kit.dump() == saved  # The reply was lost.
    kit.refused(RpcCode.FAILED_PRECONDITION, claim, kit, path, names[0], request_id="2")
    kit.refused(RpcCode.INVALID_ARGUMENT, claim, kit, path, names[0], request_id="1")
    assert UNKNOWN in kit.state.snapshot("player")[0]
    other = kit.schema.response_type("/api.User/Get").FromString(kit.state.snapshot("other")[0])
    assert not other.hierarchy.receivedRewardIds and not other.balance.freeBalance


@pytest.mark.parametrize("path,opened,closed,foreign", [(OWN, "own-low", "own-top", "group-low"),
                                                        (GROUP, "group-low", "group-top", "own-low")])
def test_a_claim_with_one_bad_reward_pays_nothing(kit, path, opened, closed, foreign):
    for names, code in (((), RpcCode.INVALID_ARGUMENT), ((opened, opened), RpcCode.INVALID_ARGUMENT),
                        ((opened, ""), RpcCode.INVALID_ARGUMENT), ((opened, foreign), RpcCode.INVALID_ARGUMENT),
                        ((opened, closed), RpcCode.FAILED_PRECONDITION)):
        kit.refused(code, claim, kit, path, *names)
    kit.refused(RpcCode.INVALID_ARGUMENT, claim, kit, path, opened, request_id=None)


def test_a_reward_that_no_longer_fits_stays_open(tmp_path):
    def full(snapshot):
        ranked(snapshot)
        snapshot.balance.freeBalance = 100_000 - 350
    kit = new_kit(tmp_path, edit=full)
    assert claim(kit, OWN, "own-low", "own-high", "own-mid").results[0].amountI64 == 300  # 100 + 200; 300 did not fit.
    saved = kit.snapshot()
    reply = claim(kit, OWN, "own-high", request_id="2")
    assert not reply.results and not reply.commonResponse.HasField("updatedData")  # "The limit is reached" in the client.
    assert kit.snapshot() == saved and own(kit)["own-high"] == (True, False)


def test_without_any_point_nothing_is_open_as_in_a_new_official_account(tmp_path):
    kit = new_kit(tmp_path, edit=None)
    assert kit.snapshot().hierarchy.bestDetailGradeId == "low"
    assert notice(kit) == ([], []) and not any(can for can, _have in (*own(kit).values(), *group(kit).values()))
    kit.refused(RpcCode.FAILED_PRECONDITION, claim, kit, OWN, "own-low")
    kit.refused(RpcCode.FAILED_PRECONDITION, claim, kit, GROUP, "group-low")
    kit.mutate(lambda tx: kit.context.grants.grant(tx, kit.context.grants.resources("rd_auto;hierarchy_fixed_point;;15")))
    assert notice(kit) == (["own-low"], ["group-low"])


@pytest.mark.parametrize("best", ["high", "top"])
def test_claims_of_an_imported_account_are_not_paid_again(tmp_path, best):
    def imported(snapshot):
        ranked(snapshot)
        snapshot.hierarchy.bestDetailGradeId, snapshot.hierarchy.bestTotalPoint = best, 600
        snapshot.hierarchy.receivedRewardIds.append("own-high")
        snapshot.hierarchy.receivedDivisionRewardIds.extend(["group-top", "group-retired"])
    kit = new_kit(tmp_path, edit=imported, starter_version=0)
    # Another manager reached the best grade first, so the player is not shown as its achiever.
    assert own(kit)["own-high"] == (True, True) and group(kit)["group-top"] == (best == "top", True)
    assert kit.rpc(TOP).divisionRewardInfos[0].HasField("firstUserInfo") == (best == "top")
    kit.refused(RpcCode.FAILED_PRECONDITION, claim, kit, OWN, "own-high")
    kit.refused(RpcCode.FAILED_PRECONDITION, claim, kit, GROUP, "group-top")
    assert notice(kit)[1] == ["group-high", "group-mid", "group-low"]
    assert kit.rpc(TOP).userHierarchyInfo.currentDetailGradeId == "high"  # The present points decide the grade.
    claim(kit, GROUP, "group-low")
    assert list(kit.snapshot().hierarchy.receivedDivisionRewardIds) == ["group-top", "group-retired", "group-low"]


def test_the_ranking_holds_the_player_with_the_first_unit(tmp_path):
    def units(snapshot):
        ranked(snapshot)
        snapshot.user.emblemId, snapshot.userPublic.publicUserId = "emb-1", "42"
        snapshot.decks.add(number=2, name="Second")
        snapshot.decks.add(number=1, name="First")
        for number, position, card in ((1, 2, "card-b-3"), (2, 1, "card-c-3"), (1, 1, "card-a-3"), (1, 3, "gone")):
            snapshot.deckPositions.add(number=number, position=position, cardId=card)
    kit = new_kit(tmp_path, edit=units)
    before = kit.dump()
    row, = kit.rpc(RANKING).rankUserInfos
    # Row 0 would end in an index error of the client (0x458a474).
    assert (row.userId, row.currentRank, row.managerName, row.managerLevel, row.emblemId) == ("42", 1, "Tester", 1, "emb-1")
    assert (row.currentDetailGradeId, row.currentPoint, row.deckName) == ("high", 120, "First")
    assert [(card.position, card.cardId, card.level, card.rarity) for card in row.cardInfos] == [
        (1, "card-a-3", 1, 3), (2, "card-b-3", 1, 3)]
    assert kit.dump() == before


def test_the_ranking_works_without_a_unit(kit):
    row, = kit.rpc(RANKING).rankUserInfos
    assert row.currentRank == 1 and not row.deckName and not row.cardInfos


def achiever(tmp_path, change):
    def edit(snapshot):
        ranked(snapshot)
        snapshot.userPublic.publicUserId = "42"
        snapshot.profile.favoriteCharacterIds.append("char-a")
        change(snapshot)
    kit = new_kit(tmp_path, edit=edit)
    return kit.rpc(TOP).divisionRewardInfos[1].firstUserInfo


def test_the_achiever_shows_the_own_profile_card(tmp_path):
    def change(snapshot):
        profile = snapshot.profile
        profile.backgroundType, profile.favoriteCardId, profile.favoriteCardDisplayType = 2, "card-a-3", 1
        profile.layoutType, profile.colorType, profile.informationType, profile.decorationId = 2, 3, 4, "deco-1"
        profile.favoritePhotoId = "photo"
        snapshot.photos.add(photoId="photo", assetId="asset", imageType=2)
    info = achiever(tmp_path, change)
    assert (info.userId, info.name, info.managerLevel, info.lastLoginTime) == ("42", "Tester", 1, NOON - DAY)
    assert (info.backgroundType, info.layoutType, info.colorType, info.informationType, info.decorationId) == (
        2, 2, 3, 4, "deco-1")
    assert (info.favoriteCard.cardId, info.favoriteCard.rarity, info.favoriteCard.displayType) == ("card-a-3", 3, 1)
    assert (info.favoritePhoto.photoId, info.favoritePhoto.assetId, info.favoritePhoto.imageType) == ("photo", "asset", 2)
    assert list(info.favoriteCharacterIds) == ["char-a"]


@pytest.mark.parametrize("background,shown", [(0, 0), (1, 1), (2, 1), (3, 1)])
def test_a_background_without_its_picture_falls_back_to_the_default(tmp_path, background, shown):
    # The client opens the chosen picture without asking whether it is there.
    info = achiever(tmp_path, lambda snapshot: setattr(snapshot.profile, "backgroundType", background))
    assert info.backgroundType == shown and not info.HasField("favoriteCard") and not info.HasField("favoritePhoto")


def test_the_rank_stays_off_without_its_masters(tmp_path):
    # The embedded original rewards name grades that this small payload does not have.
    kit = new_kit(tmp_path, extra={"HierarchyDivisionReward": None, "HierarchyReward": None})
    for path in (TOP, RANKING):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, path)
    for path in (OWN, GROUP):
        kit.refused(RpcCode.FAILED_PRECONDITION, claim, kit, path, "own-low")
    assert notice(kit) == ([], [])
    assert not any(feature.tutorials for feature in kit.context.features if isinstance(feature, VenusRank))


def test_the_media_account_has_no_rank(tmp_path):
    kit = new_kit(tmp_path, media_mode=True)
    assert all(kit.routes.handle(path, b"", "1") is None for path in (TOP, RANKING, OWN, GROUP))
    assert notice(kit) == ([], [])


def test_the_tutorial_plays_once_when_area_five_opens_the_rank(tmp_path, monkeypatch):
    quiet(monkeypatch, VenusRank)
    level = [{"managerLevel": {"levelGte": 13, "levelLte": 0}}]
    kit = new_kit(tmp_path, extra={
        "Condition": [*tables()["Condition"], {"id": "cd-13", "settings": level}],
        "FunctionLock": [{"type": 14, "unlockConditionId": "cd-13"}, {"type": 39, "unlockConditionId": "cd-13"}],
        "Tutorial": [{"type": kind, "stepInfo": [{"step": 1}]} for kind in (12, 41)]})
    app = kit.application()
    kit.mutate(lambda tx: setattr(tx.snapshot.user, "managerLevel", 13))
    kit.send(app, "/api.Home/Login")
    # Another function that opens at the same moment is finished; this one waits for the player.
    assert {row.tutorialType: row.step for row in kit.snapshot().tutorials} == {1: 150, 41: 1}
    kit.send(app, "/api.Tutorial/Progress", type=12, step=1)
    kit.send(app, "/api.Home/Login")
    assert {row.tutorialType: row.step for row in kit.snapshot().tutorials} == {1: 150, 41: 1, 12: 1}


def test_a_malformed_request_is_refused(kit):
    with pytest.raises(RpcFailure) as failure:
        kit.routes.handle(TOP, b"\xff", None)
    assert failure.value.code == RpcCode.INVALID_ARGUMENT


def test_official_accounts_see_the_rewards_that_the_official_server_offered(tmp_path):
    """Home.Enter of two public accounts offered exactly three rewards at 670 points, and none to a new account."""
    masters_dir, captures = os.environ.get("IDOLY_TEST_MASTER_DIR"), os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not masters_dir or not captures:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR and IDOLY_OFFICIAL_USER_GET_DIR to check official accounts")
    files = sorted(Path(captures).glob("*.bin"))
    assert files
    for path in files:
        store, raw = State(tmp_path / (path.stem + ".db")), path.read_bytes()
        store.save_snapshot("player", raw, schema().fingerprint, starter_version=0)
        routes = FeatureRoutes(schema(), store, "player", Path(masters_dir), clock=lambda: NOON)
        home = schema().response_type("/api.Home/Enter").FromString(routes.fill_home(b""))
        points = schema().response_type("/api.User/Get").FromString(raw).hierarchy.bestTotalPoint
        names = ["hie-007-003", "hie-007-002", "hie-007-001"] if points else []
        assert list(home.hierarchyNotiInfo.rewardIds) == ["hr-achievement-" + name for name in names]
        # The official list of the group held all 15, because other managers had reached every grade.
        assert list(home.hierarchyNotiInfo.divisionRewardIds) == ["hdr-achievement-" + name for name in reversed(names)]
        # The game overwrites its badge with the reply of the live menu, which must not clear it.
        quest = Quest(schema(), store, "player", Path(masters_dir), features=routes.context)
        for menu in ("/api.Quest/Top", "/api.Quest/TowerTop"):
            info = schema().response_type(menu).FromString(quest.handle(menu, b"")).hierarchyNotiInfo
            assert (info.rewardIds, info.divisionRewardIds) == (
                home.hierarchyNotiInfo.rewardIds, home.hierarchyNotiInfo.divisionRewardIds), menu
