"""Outings of the ordinary account: places, outfits, reactions and photos."""
from collections import Counter

import pytest

from activity_kit import Original, official_accounts
from feature_kit import UNKNOWN, Kit, assert_reply_covers_changes, quiet
from idoly_local.live_assets import _wearable
from idoly_local.outings import Outings, check_outings
from idoly_local.rpc import RpcCode, RpcFailure
from photo_kit import photo_kit, upload
from test_photo_create import FILM, mission, tables as scenes

LIST, START, WATCH, FINISH = ("/api.Excursion/" + name for name in ("List", "Start", "SetWatchedGazeReaction", "Finish"))
CHECK, CREATE = "/api.Photo/CheckExcursionShooting", "/api.Photo/CreateExcursionShootings"
HOME, PROGRESS = "/api.Home/Enter", "/api.Tutorial/Progress"
PARK = {"characterId": "char-a", "excursionPlaceId": "ex-park"}
DAY_OUTFIT = {"costumeId": "cos-a-day", "hairId": "hair-a-day"}
LENT = {"costumeId": "cos-a-star", "hairId": "hair-a-star"}


def reaction(idol, place, number, **values):
    return {"characterId": "char-" + idol, "excursionPlaceId": place, "number": number, "unlockCostumeIds": [],
            "unlockNotCostumeIds": [], **values}


def tables(**changes):
    """Two places for the idols a, b and new. The pool allows no ordinary outfit and lends the third one."""
    rows = scenes()
    outfits = {"day": "casl", "live": "idol", "star": "mizg"}
    goers = ("a", "b", "new")
    return rows | {
        "Condition": rows["Condition"] + [{"id": "cd-out", "settings": [{"clearArea": {"areaId": "area-main-002"}}]}],
        "FunctionLock": rows["FunctionLock"] + [{"type": 53, "unlockConditionId": "cd-out"}],
        "Tutorial": rows["Tutorial"] + [{"type": 50, "stepInfo": [{"step": 1}]}],
        "Mission": rows["Mission"] + [mission("ms-idol", 1, 68, "char-a")],
        "Costume": [{"id": f"cos-{idol}-{kind}", "characterId": "char-" + idol, "defaultHairId": f"hair-{idol}-{kind}",
                     "costumeTypeId": kinds} for idol in ("a", "b", "c", "d", "e", "new") for kind, kinds in outfits.items()],
        # The hair of the live only fits its own outfit.
        "Hair": [row | {"wearableCostumeIds": ["cos-" + row["id"][5:]] if row["id"].endswith("live") else []}
                 for row in rows["Hair"]],
        "ExcursionPlace": [
            {"id": "ex-park", "name": "大きな\n公園", "notWearableCostumeTypeIds": ["idol"]},
            {"id": "ex-aqua", "name": "プール", "notWearableCostumeTypeIds": ["casl", "idol"]}],
        "ExcursionPlaceSetting": [{"characterId": "char-" + idol, "excursionPlaceId": place, "forceCostumeId": f"cos-{idol}-star"}
                                  for place in ("ex-aqua", "ex-park") for idol in goers],
        "ExcursionGazeReaction": [reaction(idol, place, number) for idol in goers for place in ("ex-park", "ex-aqua")
                                  for number in (0, 1, 2)] + [
            reaction("a", "ex-park", 3, unlockCostumeIds=["cos-a-star"]),
            reaction("a", "ex-park", 4, unlockNotCostumeIds=["cos-a-day"])],
        **changes}


def goer(snapshot):
    snapshot.areas.add(areaId="area-main-001", clearQuestCount=2)
    snapshot.areas.add(areaId="area-main-002", clearQuestCount=1)
    snapshot.items.add(itemId=FILM, amount=9)
    for row in snapshot.characters:
        row.favoriteCostumeId, row.favoriteHairId = f"cos-{row.characterId[5:]}-day", f"hair-{row.characterId[5:]}-day"


def outing_kit(tmp_path, edit=None, make=photo_kit, **options):
    def fill(snapshot):
        goer(snapshot)
        if edit is not None:
            edit(snapshot)
    return make(tmp_path, tables=tables(), edit=fill, **options)


@pytest.fixture
def kit(tmp_path):
    return outing_kit(tmp_path)


def seen(kit):
    return [(row.characterId, row.excursionPlaceId, row.gazeReactionNumber) for row in kit.snapshot().excursionGazeReactions]


# The way out and back.

def test_an_outing_as_the_game_makes_it(kit):
    before = kit.snapshot()
    reply = kit.rpc(LIST, characterId="char-a")
    assert list(reply.excursionPlaceIds) == ["ex-park", "ex-aqua"], "In the order of the master"
    assert kit.snapshot() == before and reply.HasField("commonResponse")
    checked = kit.rpc(CHECK, **PARK, **DAY_OUTFIT)
    assert len(checked.commonResponse.updatedData.user.nextPhotoImageIds) == 20
    assert_reply_covers_changes(before, kit.snapshot(), checked)
    started = kit.rpc(START, request_id="1", **PARK)
    assert not started.rewardResults and started.HasField("commonResponse")
    kit.reopen()
    before = kit.snapshot()
    ended = kit.rpc(FINISH, request_id="2", gazeReactionNumbers=[2, 1], **DAY_OUTFIT)
    assert not ended.rewardResults, "No reward is known, and none is invented"
    assert_reply_covers_changes(before, kit.snapshot(), ended)
    assert seen(kit) == [("char-a", "ex-park", 2), ("char-a", "ex-park", 1)]
    after = kit.snapshot()
    after.ClearField("excursionGazeReactions")
    assert after == before, "An outing changes nothing else"
    assert kit.context.document("outings") == {"version": 1, "visit": []}


def test_a_lost_reply_is_repeated_and_a_second_end_is_told(kit):
    kit.rpc(START, **PARK)
    first = kit.rpc(FINISH, request_id="2", gazeReactionNumbers=[1], **DAY_OUTFIT)
    state = kit.dump()
    kit.reopen()
    assert kit.rpc(FINISH, request_id="2", gazeReactionNumbers=[1], **DAY_OUTFIT) == first and kit.dump() == state
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, FINISH, request_id="2", gazeReactionNumbers=[2], **DAY_OUTFIT)
    failure = kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, FINISH, request_id="3", gazeReactionNumbers=[1], **DAY_OUTFIT)
    metadata = dict(failure.metadata)
    assert metadata["x-error-code"] == "3010" and "おでかけ" in metadata["x-error-message-bin"].decode()
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, FINISH, gazeReactionNumbers=[1], **DAY_OUTFIT)


def test_a_new_outing_replaces_one_that_was_left(kit):
    kit.rpc(START, **PARK)
    state = kit.dump()
    kit.rpc(START, **PARK)
    assert kit.dump() == state, "A repeated start changes nothing"
    kit.rpc(START, characterId="char-b", excursionPlaceId="ex-aqua")
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, FINISH, request_id="1", **DAY_OUTFIT)
    kit.rpc(FINISH, request_id="2", gazeReactionNumbers=[1], costumeId="cos-b-star", hairId="hair-b-star")
    assert seen(kit) == [("char-b", "ex-aqua", 1)]


def test_a_known_reaction_is_sent_again_with_everything_in_it(tmp_path):
    kit = outing_kit(tmp_path, lambda snapshot: snapshot.excursionGazeReactions.add(
        characterId="char-a", excursionPlaceId="ex-park", gazeReactionNumber=1).MergeFromString(UNKNOWN))
    before = kit.snapshot()
    for request in (kit.rpc(WATCH, number=1, **PARK), kit.rpc(START, **PARK) and kit.rpc(
            FINISH, request_id="1", gazeReactionNumbers=[0, 1], **DAY_OUTFIT)):
        assert list(request.commonResponse.updatedData.excursionGazeReactions) == list(before.excursionGazeReactions)
    assert kit.snapshot() == before, "The idle pose, number 0, is nothing to keep"
    kit.rpc(WATCH, number=2, **PARK)
    assert len(seen(kit)) == 2


@pytest.mark.parametrize("numbers", ([9], [1, -1], [3], [4]), ids=str)
def test_a_wrong_reaction_keeps_the_outing(kit, numbers):
    kit.rpc(START, **PARK)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, FINISH, request_id="1", gazeReactionNumbers=numbers, **DAY_OUTFIT)
    kit.rpc(FINISH, request_id="2", gazeReactionNumbers=[1], **DAY_OUTFIT)


def test_a_reaction_to_an_outfit_comes_with_it(kit):
    kit.rpc(START, **PARK)
    kit.rpc(FINISH, request_id="1", gazeReactionNumbers=[3, 4], **LENT)
    assert [number for _idol, _place, number in seen(kit)] == [3, 4]


@pytest.mark.parametrize("path, fields, code", (
    (LIST, {"characterId": "char-c"}, RpcCode.INVALID_ARGUMENT), (LIST, {}, RpcCode.INVALID_ARGUMENT),
    (LIST, {"characterId": "char-new"}, RpcCode.PERMISSION_DENIED),
    (START, {"characterId": "char-new", "excursionPlaceId": "ex-park"}, RpcCode.PERMISSION_DENIED),
    (START, {"characterId": "char-a", "excursionPlaceId": "ex-moon"}, RpcCode.INVALID_ARGUMENT),
    (START, {"characterId": "char-a"}, RpcCode.INVALID_ARGUMENT),
    (WATCH, {**PARK, "number": 0}, RpcCode.INVALID_ARGUMENT), (WATCH, {**PARK, "number": 9}, RpcCode.INVALID_ARGUMENT),
    (WATCH, {"characterId": "char-new", "excursionPlaceId": "ex-park", "number": 1}, RpcCode.PERMISSION_DENIED)))
def test_what_the_game_does_not_offer_is_refused(kit, path, fields, code):
    kit.refused(code, kit.rpc, path, request_id="1", **fields)


@pytest.mark.parametrize("path, fields", (
    (LIST, {"characterId": "char-a"}), (START, PARK), (WATCH, {**PARK, "number": 1}), (FINISH, DAY_OUTFIT),
    (CHECK, {**PARK, **DAY_OUTFIT}), (CREATE, {**PARK, **DAY_OUTFIT})))
def test_nothing_opens_before_the_area_is_cleared(tmp_path, path, fields):
    kit = outing_kit(tmp_path)
    kit.rpc(START, **PARK)
    kit.mutate(lambda tx: tx.snapshot.ClearField("areas"))
    kit.refused(RpcCode.INVALID_ARGUMENT if path == CREATE else RpcCode.FAILED_PRECONDITION, kit.rpc, path, request_id="1",
                **fields)


# Outfits.

@pytest.mark.parametrize("place, outfit, hair, code", (
    ("ex-park", "cos-a-day", "hair-a-day", None),
    ("ex-park", "cos-a-star", "hair-a-star", None),  # The outfit that the place lends, with its own hair,
    ("ex-aqua", "cos-a-star", "hair-a-day", None),  # or with the favourite hairstyle, which fits it.
    ("ex-aqua", "cos-a-star", "hair-a-live", RpcCode.INVALID_ARGUMENT),  # This hair is made for one outfit.
    ("ex-aqua", "cos-a-day", "hair-a-day", RpcCode.INVALID_ARGUMENT),
    ("ex-park", "cos-a-live", "hair-a-live", RpcCode.INVALID_ARGUMENT),
    ("ex-park", "cos-b-star", "hair-b-star", RpcCode.INVALID_ARGUMENT),
    ("ex-park", "cos-a-day", "hair-b-day", RpcCode.INVALID_ARGUMENT),
    ("ex-park", "cos-a-day", "hair-a-star", RpcCode.PERMISSION_DENIED),
    ("ex-park", "", "", RpcCode.INVALID_ARGUMENT)))
def test_an_idol_wears_what_the_game_would_choose(kit, place, outfit, hair, code):
    request = {"characterId": "char-a", "excursionPlaceId": place, "costumeId": outfit, "hairId": hair}
    if code is None:
        assert kit.rpc(CHECK, **request).HasField("commonResponse")
    else:
        kit.refused(code, kit.rpc, CHECK, **request)


def test_an_outfit_or_a_hairstyle_that_is_not_owned_stays_at_home(tmp_path):
    def lose(snapshot):
        del snapshot.costumes[:], snapshot.hairs[:]
        snapshot.characters[1].favoriteCostumeId = ""
    kit = outing_kit(tmp_path, lose)
    kit.refused(RpcCode.PERMISSION_DENIED, kit.rpc, CHECK, **PARK, **DAY_OUTFIT)
    # The game takes the hair of the favourite outfit where no hairstyle is chosen, and only asks whether it fits.
    kit.rpc(CHECK, **PARK, costumeId="cos-a-star", hairId="hair-a-day")
    kit.refused(RpcCode.PERMISSION_DENIED, kit.rpc, CHECK, characterId="char-b", excursionPlaceId="ex-park",
                costumeId="cos-b-star", hairId="hair-b-day")


# Photos.

def shoot(kit, count=1, request_id="1", **fields):
    images = list(kit.rpc(CHECK, **PARK, **DAY_OUTFIT).commonResponse.updatedData.user.nextPhotoImageIds)[:count]
    upload(kit, *images)
    return images, {**PARK, **DAY_OUTFIT, "createExcursionShootingParams": [
        {"photoImageId": image, "itemId": FILM} for image in images], **fields}


def test_photos_of_an_outing_use_up_films_and_show_the_idol(kit):
    kit.rpc(START, **PARK)
    images, request = shoot(kit, 3, manualCount=2)
    before = kit.snapshot()
    reply = kit.rpc(CREATE, request_id="1", **request)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert [(photo.assetId, photo.imageType, photo.placeName, photo.eventName, photo.focusCharacterId, photo.rerollable)
            for photo in reply.photos] == [(image, 2, "大きな公園", "おでかけ", "char-a", True) for image in images]
    assert list(after.photos) == list(reply.photos) and not reply.isGift
    assert next(row.amount for row in after.items if row.itemId == FILM) == 6
    assert after.totalCount.photoShootCount == 3 and after.characters[0].reliability == before.characters[0].reliability + 3
    assert next(row.progress for row in after.missions if row.missionId == "ms-idol") == 3
    state = kit.dump()
    assert kit.rpc(CREATE, request_id="1", **request) == reply and kit.dump() == state
    assert kit.context.document("outings")["visit"], "The outing goes on after its photos"


def test_a_photo_is_checked_like_its_outing(kit):
    _images, request = shoot(kit)
    for change in ({"excursionPlaceId": "ex-aqua"}, {"characterId": "char-b"}, {"hairId": "hair-a-star"}):
        with pytest.raises(RpcFailure):
            kit.rpc(CREATE, request_id="1", **{**request, **change})
    assert not kit.snapshot().photos


def test_an_outing_without_a_client_that_saves_pictures(tmp_path):
    kit = outing_kit(tmp_path, make=Kit)
    before = kit.snapshot()
    assert not kit.rpc(CHECK, **PARK, **DAY_OUTFIT).commonResponse.HasField("updatedData") and kit.snapshot() == before
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, CHECK, characterId="char-a", excursionPlaceId="ex-aqua", **DAY_OUTFIT)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, CREATE, request_id="1", **PARK, **DAY_OUTFIT)


# Home, the tutorial and the account.

def test_home_shows_the_button_when_an_idol_can_go_out(kit):
    home = kit.schema.response_type(HOME)
    feature = kit.context.feature(Outings)

    def shown(snapshot):
        reply = home()
        feature.fill_home(reply, snapshot)
        return reply.isDisplayExcursionLink
    snapshot = kit.snapshot()
    assert shown(snapshot)
    del snapshot.characters[:2]
    assert not shown(snapshot), "The button opens the page of an idol who has places"
    snapshot = kit.snapshot()
    snapshot.ClearField("areas")
    assert not shown(snapshot)


def test_the_tutorial_waits_for_the_page_of_an_idol(tmp_path, monkeypatch):
    quiet(monkeypatch, Outings)
    kit = outing_kit(tmp_path / "open")
    kit.mutate(lambda tx: None)
    assert all(row.tutorialType != 50 for row in kit.snapshot().tutorials)
    # Without the original tables the outing would trap the player, so it stays finished.
    closed = Kit(tmp_path / "closed", tables=tables(ExcursionPlace=None), edit=goer)
    closed.mutate(lambda tx: None)
    assert [row.step for row in closed.snapshot().tutorials if row.tutorialType == 50] == [1]
    closed.refused(RpcCode.FAILED_PRECONDITION, closed.rpc, LIST, characterId="char-a")
    reply = closed.schema.response_type(HOME)()
    closed.context.feature(Outings).fill_home(reply, closed.snapshot())
    assert not reply.isDisplayExcursionLink


def test_the_document_refuses_what_it_did_not_write(kit):
    for visit in ([], ["char-a", "ex-park"]):
        check_outings({"version": 1, "visit": visit})
    for wrong in ({}, {"version": 2, "visit": []}, {"version": True, "visit": []}, {"version": 1}, {"version": 1, "visit": ["a"]},
                  {"version": 1, "visit": ["a", ""]}, {"version": 1, "visit": "ab"}, {"version": 1, "visit": [], "more": 1}):
        with pytest.raises(ValueError):
            check_outings(wrong)
    with pytest.raises(RpcFailure):
        kit.mutate(lambda tx: tx.store("outings", {"version": 9, "visit": []}))


# The original masters.

def chosen(catalog, row, place):
    """What the game wears at a place (0x5343764), written from the client and not from the server."""
    costumes, hairs = catalog.ids("Costume"), catalog.ids("Hair")
    outfit = costumes[row.favoriteCostumeId]
    hair = hairs[row.favoriteHairId or outfit["defaultHairId"]]
    denied = catalog.ids("ExcursionPlace")[place]["notWearableCostumeTypeIds"]
    if not denied or outfit["costumeTypeId"] in denied:
        outfit = costumes[next(setting["forceCostumeId"] for setting in catalog.rows("ExcursionPlaceSetting")
                               if (setting["characterId"], setting["excursionPlaceId"]) == (row.characterId, place))]
        hair = hair if _wearable(hair, outfit["id"]) else hairs[outfit["defaultHairId"]]
    return {"costumeId": outfit["id"], "hairId": hair["id"]}


@pytest.mark.parametrize("official", (False, True), ids=("new", "official"))
def test_every_idol_visits_every_place_on_the_original_masters(tmp_path, official):
    server = Original(tmp_path, official=official_accounts()[0] if official else None)
    with pytest.raises(RpcFailure):
        server.ask(LIST, characterId="char-ktn")
    server.clear(13)
    assert not any(row.tutorialType == 50 for row in server.snapshot().tutorials)
    server.ask(PROGRESS, type=50, step=1)
    assert server.send(server.app, HOME).isDisplayExcursionLink
    catalog, visited = server.context.catalog, Counter()
    for row in server.snapshot().characters:
        if catalog.ids("Character")[row.characterId]["type"] != 1:
            with pytest.raises(RpcFailure):
                server.ask(LIST, characterId=row.characterId)
            continue
        places = list(server.ask(LIST, characterId=row.characterId).excursionPlaceIds)
        assert places == ["ex-pool", "ex-seaside", "ex-shopping", "ex-themepark"]
        for place in places:
            going = {"characterId": row.characterId, "excursionPlaceId": place}
            outfit = chosen(catalog, row, place)
            server.ask(CHECK, **going, **outfit)
            server.ask(START, **going)
            numbers = [reaction["number"] for reaction in catalog.rows("ExcursionGazeReaction")
                       if (reaction["characterId"], reaction["excursionPlaceId"]) == (row.characterId, place)
                       and (not reaction["unlockCostumeIds"] or outfit["costumeId"] in reaction["unlockCostumeIds"])]
            reply = server.ask(FINISH, gazeReactionNumbers=numbers, **outfit)
            assert len(reply.commonResponse.updatedData.excursionGazeReactions) == len(numbers) - 1 >= 4
            visited[place] += 1
    assert set(visited.values()) == {17}, "Both accounts have 17 ordinary idols"
    server.restart()
    assert len(server.snapshot().excursionGazeReactions) == 17 * (4 + 4 + 4 + 4)


def test_original_tables_have_a_name_and_a_lent_outfit_for_every_place(tmp_path):
    server = Original(tmp_path)
    feature, catalog = server.context.feature(Outings), server.context.catalog
    costumes, hairs = catalog.ids("Costume"), catalog.ids("Hair")
    assert len(feature._places) == 20 and {len(places) for places in feature._places.values()} == {4}
    for idol, places in feature._places.items():
        for place, outfit in places.items():
            denied = catalog.ids("ExcursionPlace")[place]["notWearableCostumeTypeIds"]
            assert denied and costumes[outfit]["characterId"] == idol and costumes[outfit]["costumeTypeId"] not in denied
            assert _wearable(hairs[costumes[outfit]["defaultHairId"]], outfit)
            assert (idol, place, 0) in feature._reactions
    assert not any(row["unlockGazeNumbers"] for row in feature._reactions.values()), "No reaction waits for another one"
