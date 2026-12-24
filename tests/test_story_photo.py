"""Photos of story episodes and card stories, and the tickets that release an episode."""
import os
from pathlib import Path

import pytest

from feature_kit import DAY, HOUR, UNKNOWN, assert_reply_covers_changes, masters, quiet, schema
from idoly_local.gameplay import seed_starter_profile
from idoly_local.media_runtime import prepare_media_profile
from idoly_local.photo_create import PhotoCreation
from idoly_local.photo_store import PictureFiles
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.runtime_facts import RuntimeFacts
from idoly_local.state import State
from idoly_local.story_photo import MOST_TICKETS, StoryPhotos
from photo_kit import jpeg, photo_kit, upload
from test_photo_create import FILM, IDOL_FILM, SECOND, mission, shots, tables as scenes

ACTIVATE, CHECK, CREATE = ("/api.Photo/" + name for name in (
    "ActivateStoryEpisodeShooting", "CheckStoryEpisodeShooting", "CreateStoryEpisodeShootings"))
CARD_CHECK, CARD_CREATE = "/api.Photo/CheckCardStoryShooting", "/api.Photo/CreateCardStoryShootings"
LIST, LOGIN = "/api.Photo/ListShooting", "/api.Home/Login"
EPISODE = {"storyPartId": "part-main", "chapter": 2, "route": 1, "episode": 1}
CARD = {"cardId": "card-a-5", "number": 1}
TICKETS = 7


def tables():
    rows = scenes()
    rows["Setting"][0]["storyPhotoShootingDefaultCharacterId"] = "char-koh"
    rows["Character"] += [{"id": "char-koh", "type": 2}]
    rows["FunctionLock"].append({"type": 37, "unlockConditionId": "cd-open"})
    rows["Mission"].append(mission("ms-idol", 1, 68, "char-b"))

    def episode(number, story, **changes):
        return {"episode": number, "storyId": story, "isReleased": True, "viewConditionId": "", "unlockConditionId": "",
                **changes}
    rows["StoryPart"] = [{"id": "part-main", "name": "東京\n編", "viewConditionId": "", "unlockConditionId": "", "chapters": [
        {"chapter": 1, "route": 1, "episodes": [episode(1, "st-1")]},
        {"chapter": 2, "route": 1, "episodes": [episode(1, "st-2"), episode(2, "st-3", isReleased=False),
                                                episode(3, "st-4", unlockConditionId="cd-later")]}]}]
    rows["Card"] = [row | {"name": "初日の\n飛躍"} for row in masters()["Card"]]
    rows["Story"] = masters()["Story"] + [{"id": f"st-{number}"} for number in range(1, 5)]
    return rows


def reader(snapshot):
    snapshot.points.add(pointType=TICKETS, amount=2)
    snapshot.points.add(pointType=1, amount=500)
    snapshot.tutorials.add(tutorialType=2, step=1)
    for item in (FILM, SECOND, IDOL_FILM):
        snapshot.items.add(itemId=item, amount=9)
    snapshot.stories.add(storyId="st-2", statusType=2).MergeFromString(UNKNOWN)
    snapshot.cards.add(cardId="card-a-5", rarityTotalExp=110, totalExp=3_000)  # Level 31 opens the first story.


def story_kit(tmp_path, *, edit=None, **options):
    def fill(snapshot):
        reader(snapshot)
        if edit is not None:
            edit(snapshot)
    return photo_kit(tmp_path, tables=tables(), edit=fill, **options)


@pytest.fixture
def kit(tmp_path, monkeypatch):
    quiet(monkeypatch, PhotoCreation, StoryPhotos)
    return story_kit(tmp_path)


def tickets(kit):
    return sum(row.amount for row in kit.snapshot().points if row.pointType == TICKETS)


def story(kit, identity="st-2"):
    return next((row for row in kit.snapshot().stories if row.storyId == identity), None)


def reserve(kit, path=CHECK, **request):
    return list(kit.rpc(path, **(request or EPISODE)).commonResponse.updatedData.user.nextPhotoImageIds)


# Tickets.

def test_one_ticket_releases_an_episode_for_good(kit):
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, CHECK, **EPISODE)
    before = kit.snapshot()
    reply = kit.rpc(ACTIVATE, request_id="1", **EPISODE)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    row = story(kit)
    assert row.isUseActivatePhotoShootingStoryTicket and row.statusType == 2 and not row.isPhotoShot
    row.isUseActivatePhotoShootingStoryTicket = False
    assert row == before.stories[0], "Nothing else of the story changes"
    assert tickets(kit) == 1 and [row.amount for row in reply.commonResponse.updatedData.points] == [1]
    assert kit.rpc(ACTIVATE, request_id="1", **EPISODE) == reply
    kit.rpc(ACTIVATE, request_id="2", **EPISODE)
    assert tickets(kit) == 1, "A released episode costs nothing"
    assert len(reserve(kit)) == 20


def test_an_episode_that_was_never_read_can_be_released_and_read_later(kit):
    kit.rpc(ACTIVATE, request_id="1", **{**EPISODE, "chapter": 1})
    row = story(kit, "st-1")
    assert row.isUseActivatePhotoShootingStoryTicket and row.statusType == 1, "Unread, as story_reads.py needs it"


@pytest.mark.parametrize("change, code", (
    ({"storyPartId": "part-9"}, RpcCode.INVALID_ARGUMENT), ({"chapter": 9}, RpcCode.INVALID_ARGUMENT),
    ({"route": 0}, RpcCode.INVALID_ARGUMENT), ({"episode": 9}, RpcCode.INVALID_ARGUMENT),
    ({"episode": 2}, RpcCode.FAILED_PRECONDITION), ({"episode": 3}, RpcCode.FAILED_PRECONDITION)))
def test_an_episode_that_cannot_be_read_is_refused(kit, change, code):
    for path, identity in ((ACTIVATE, "1"), (CHECK, None)):
        kit.refused(code, kit.rpc, path, request_id=identity, **{**EPISODE, **change})


def test_without_a_ticket_nothing_is_released(tmp_path):
    kit = story_kit(tmp_path, edit=lambda snapshot: setattr(snapshot.points[0], "amount", 0))
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, ACTIVATE, request_id="1", **EPISODE)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, ACTIVATE, **EPISODE)


def test_every_first_login_of_a_day_brings_one_ticket_up_to_the_most(kit):
    login = lambda number: kit.rpc(LOGIN, request_id=str(number))
    before = kit.snapshot()
    reply = login(1)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert tickets(kit) == 3 and [row.amount for row in reply.commonResponse.updatedData.points
                                  if row.pointType == TICKETS] == [3]
    login(2)
    kit.now += HOUR
    login(3)
    assert tickets(kit) == 3, "One a day"
    kit.now -= 5 * DAY  # A clock that is moved back and forth again brings none.
    login(4)
    kit.now += 5 * DAY
    login(5)
    assert tickets(kit) == 3
    for day in range(MOST_TICKETS):
        kit.now += DAY
        login(100 + day)
    assert tickets(kit) == MOST_TICKETS == 30


def test_more_tickets_of_an_official_account_stay(tmp_path):
    kit = story_kit(tmp_path, edit=lambda snapshot: setattr(snapshot.points[0], "amount", 77), starter_version=0)
    kit.rpc(LOGIN, request_id="1")
    assert tickets(kit) == 77


def test_no_ticket_comes_before_the_function_opens_or_while_no_photo_can_be_saved(tmp_path):
    rows = tables()
    rows["FunctionLock"][-1]["unlockConditionId"] = "cd-later"
    closed = photo_kit(tmp_path / "closed", tables=rows, edit=reader)
    closed.rpc(LOGIN, request_id="1")
    closed.refused(RpcCode.FAILED_PRECONDITION, closed.rpc, ACTIVATE, request_id="2", **EPISODE)
    closed.refused(RpcCode.FAILED_PRECONDITION, closed.rpc, CARD_CHECK, **CARD)
    old_client = photo_kit(tmp_path / "old", tables=tables(), edit=reader, asked=False)
    old_client.rpc(LOGIN, request_id="1")
    feature = old_client.context.feature(StoryPhotos)
    assert all(feature.handle(path, b"", "2") is None for path in (ACTIVATE, CHECK, CREATE, CARD_CHECK, CARD_CREATE))
    assert tickets(closed) == tickets(old_client) == 2


# Photos.

def test_each_chosen_shot_is_a_request_of_its_own(kit):
    """The game notes the first ids before the first request (0x59d3c20) and uses them one after the other."""
    kit.rpc(ACTIVATE, request_id="1", **EPISODE)
    images = reserve(kit)[:3]
    upload(kit, *images)
    before = kit.snapshot()
    for number, (image, film) in enumerate(zip(images, (FILM, SECOND, FILM)), 2):
        reply = kit.rpc(CREATE, request_id=str(number), **EPISODE, createShootingParams=shots([image], film, "char-b"))
        assert_reply_covers_changes(before, kit.snapshot(), reply)
        before = kit.snapshot()
        photo, = reply.photos
        assert (photo.assetId, photo.placeName, photo.eventName, photo.focusCharacterId) == (
            image, "東京編", "ストーリー", "char-b")
        assert photo.imageType == 2 and photo.rerollable and photo.abilities
    after = kit.snapshot()
    assert [row.assetId for row in after.photos] == images and story(kit).isPhotoShot
    assert {row.itemId: row.amount for row in after.items} == {FILM: 7, SECOND: 8, IDOL_FILM: 9}
    assert after.totalCount.photoShootCount == 3
    assert next(row.reliability for row in after.characters if row.characterId == "char-b") == 3
    assert {row.missionId: row.progress for row in after.missions}["ms-idol"] == 3
    assert tickets(kit) == 1, "Photos of a released episode need no further ticket"


@pytest.mark.parametrize("path, check, request_, sent, expected", (
    (CREATE, CHECK, EPISODE, "", "char-koh"), (CREATE, CHECK, EPISODE, "char-of-the-street", "char-koh"),
    (CARD_CREATE, CARD_CHECK, CARD, "", "char-a"), (CARD_CREATE, CARD_CHECK, CARD, "char-c", "char-c")))
def test_a_shot_without_a_known_idol_belongs_to_the_card_or_to_the_usual_one(kit, path, check, request_, sent, expected):
    kit.rpc(ACTIVATE, request_id="1", **EPISODE)
    image = reserve(kit, check, **request_)[0]
    upload(kit, image)
    before = {row.characterId: row.reliability for row in kit.snapshot().characters}
    photo, = kit.rpc(path, request_id="2", **request_, createShootingParams=shots([image], FILM, sent)).photos
    assert photo.focusCharacterId == expected
    after = {row.characterId: row.reliability for row in kit.snapshot().characters}
    assert after == {**before, **({expected: 1} if expected in before else {})}


def test_a_card_story_needs_the_card_and_no_ticket(kit):
    assert len(reserve(kit, CARD_CHECK, **CARD)) == 20 and tickets(kit) == 2
    image = reserve(kit, CARD_CHECK, **CARD)[0]
    upload(kit, image)
    photo, = kit.rpc(CARD_CREATE, request_id="1", **CARD, createShootingParams=shots([image])).photos
    assert (photo.placeName, photo.eventName) == ("初日の飛躍", "ストーリー") and story(kit, "st-card-a-1").isPhotoShot
    for request, code in (({"number": 2}, RpcCode.FAILED_PRECONDITION), ({"number": 0}, RpcCode.INVALID_ARGUMENT),
                          ({"number": 4}, RpcCode.INVALID_ARGUMENT), ({"number": -1}, RpcCode.INVALID_ARGUMENT),
                          ({"cardId": "card-new-5"}, RpcCode.FAILED_PRECONDITION),
                          ({"cardId": "card-b-3", "number": 1}, RpcCode.INVALID_ARGUMENT),
                          ({"cardId": "card-9"}, RpcCode.INVALID_ARGUMENT)):
        kit.refused(code, kit.rpc, CARD_CHECK, **{**CARD, **request})
    # A story that is open for another reason stays open, for example in an imported account.
    kit.mutate(lambda tx: tx.snapshot.stories.add(storyId="st-card-a-3", statusType=2) and None)
    assert reserve(kit, CARD_CHECK, **{**CARD, "number": 3})
    kit.mutate(lambda tx: [setattr(row, "isInvalid", True) for row in tx.snapshot.stories] and None)  # A card reset.
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, CARD_CHECK, **{**CARD, "number": 3})


def test_a_film_for_one_idol_and_a_story_that_is_not_released_cost_nothing(kit):
    image = reserve(kit, CARD_CHECK, **CARD)[0]
    upload(kit, image)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, CARD_CREATE, request_id="1", **CARD,
                createShootingParams=shots([image], IDOL_FILM, "char-ai"))  # She has sets for such a film.
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, CREATE, request_id="1", **EPISODE,
                createShootingParams=shots([image]))
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, CARD_CREATE, request_id="1", **CARD)


def test_a_lost_reply_is_repeated(kit):
    image = reserve(kit, CARD_CHECK, **CARD)[0]
    upload(kit, image)
    first = kit.rpc(CARD_CREATE, request_id="1", **CARD, createShootingParams=shots([image]))
    state = kit.dump()
    kit.reopen()
    assert kit.rpc(CARD_CREATE, request_id="1", **CARD, createShootingParams=shots([image])) == first
    assert kit.dump() == state


def test_the_media_account_always_holds_tickets_and_uses_none(tmp_path):
    rows = tables()
    rows["FunctionLock"][-1]["unlockConditionId"] = "cd-later"  # Everything is open there.
    kit = photo_kit(tmp_path, tables=rows, media_mode=True,
                    edit=lambda snapshot: reader(snapshot) or setattr(snapshot.points[0], "amount", 1))
    from idoly_local.photo_shooting import PhotoSceneAccess
    app = kit.application(photo_scene_access=PhotoSceneAccess())
    reply = kit.send(app, LIST)
    assert [(row.pointType, row.amount) for row in reply.commonResponse.updatedData.points] == [(TICKETS, 30)]
    state = kit.snapshot()
    assert kit.send(app, LIST, request_id="2").commonResponse == reply.commonResponse and kit.snapshot() == state
    kit.send(app, ACTIVATE, request_id="3", **EPISODE)
    assert tickets(kit) == 30 and story(kit).isUseActivatePhotoShootingStoryTicket
    assert len(kit.send(app, CHECK, **EPISODE).commonResponse.updatedData.user.nextPhotoImageIds) == 20


# The original masters.

@pytest.mark.parametrize("media", (False, True))
def test_every_original_episode_and_card_story_can_be_photographed(tmp_path, media):
    directory = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not directory:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to check the original masters")
    state = State(tmp_path / "state.db")
    if media:
        prepare_media_profile(state, schema(), "player", Path(directory))
    else:
        seed_starter_profile(state, schema(), "player", Path(directory))
    files = PictureFiles(tmp_path, state, schema(), "player", media)
    files.ask()
    from idoly_local.feature_routes import FeatureRoutes
    routes = FeatureRoutes(schema(), state, "player", Path(directory), media_mode=media,
                           runtime=RuntimeFacts(photo_pictures=files))
    catalog = routes.context.catalog

    def prepare(raw):
        snapshot = schema().response_type("/api.User/Get").FromString(raw)
        if not media:
            snapshot.points.add(pointType=TICKETS, amount=3)
            snapshot.items.add(itemId=SECOND, amount=9)
            for area in ("area-main-001", "area-main-002"):
                snapshot.areas.add(areaId=area, clearQuestCount=len(catalog.ids("Area")[area]["questIds"]))
        return snapshot.SerializeToString()
    state.mutate_snapshot("player", schema().fingerprint, prepare)
    numbers = iter(range(1, 100))

    def rpc(path, **fields):
        raw = routes.handle(path, schema().request_type(path)(**fields).SerializeToString(), str(next(numbers)))
        return schema().response_type(path).FromString(raw)

    def take(check, create, **request):
        image = rpc(check, **request).commonResponse.updatedData.user.nextPhotoImageIds[0]
        assert {files.receive(name, jpeg())[0] for name in (image, image + "_t")} == {200}
        film = FILM if media else SECOND
        photo, = rpc(create, **request, createShootingParams=shots([image], film, "")).photos
        return photo.placeName, photo.eventName, photo.focusCharacterId
    episode = {"storyPartId": "st-part-main-01", "chapter": 1, "route": 1, "episode": 1}
    if media:
        assert routes.handle(LIST, b"", "x") is None
    rpc(ACTIVATE, **episode)
    assert take(CHECK, CREATE, **episode) == ("東京編", "ストーリー", "char-koh")
    snapshot = schema().response_type("/api.User/Get").FromString(state.snapshot("player")[0])
    assert next(row.amount for row in snapshot.points if row.pointType == TICKETS) == (30 if media else 2)
    # Every other episode passes the same check, without a photo each.
    feature = routes.context.feature(StoryPhotos)
    tx = type("Tx", (), {"snapshot": snapshot, "now_ms": routes.context.now_ms(), "context": routes.context})()
    seen = 0
    for part in catalog.rows("StoryPart"):
        for chapter in part["chapters"]:
            for row in chapter["episodes"]:
                tx.request = schema().request_type(CHECK)(storyPartId=part["id"], chapter=chapter["chapter"],
                                                          route=chapter["route"], episode=row["episode"])
                assert feature._episode(tx) == (part, row["storyId"])
                seen += 1
    assert seen == 481
    owned = {row.cardId for row in snapshot.cards}
    stories = [(card["id"], number) for card in catalog.rows("Card") if card["id"] in owned
               for number in range(1, len(card["stories"]) + 1)]
    opened = 0
    for card, number in stories:
        tx.request = schema().request_type(CARD_CHECK)(cardId=card, number=number)
        try:
            opened += feature._card_story(tx)[0]["id"] == card
        except RpcFailure:
            continue
    assert opened == (1155 if media else 0), "A new account has only cards of level 1"
    if media:
        assert take(CARD_CHECK, CARD_CREATE, cardId=stories[0][0], number=1)[2].startswith("char-")
