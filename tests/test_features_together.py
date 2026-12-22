"""Features of different topics in one account, where each only works if the others keep their promises.

The long test needs the original masters and the live engine:
IDOLY_TEST_MASTER_DIR names a current ``master-json`` and IDOLY_LIVE_LIBRARY a
locally built library. Neither belongs in the repository.
"""
from collections import Counter
import os
from pathlib import Path
import shutil

import pytest

from feature_kit import DAY, HOUR, NOON, Kit, assert_reply_covers_changes, schema
from idoly_local import feature_routes
from idoly_local.account_manager import AccountManager
from idoly_local.application import Application
from idoly_local.catalog import FixtureStore
from idoly_local.gameplay import seed_starter_profile
from idoly_local.grants import CARD, STONE, Resource
from idoly_local.live_engine import NativeLiveEngine
from idoly_local.photo_store import PictureFiles, PictureFolder, names
from idoly_local.runtime_facts import RuntimeFacts
from idoly_local.state import State
from photo_kit import jpeg

START, TOP, LOGIN = "/api.Quest/Start", "/api.Quest/Top", "/api.Home/Login"
IDOLS = ("ktn", "ngs", "mei", "suz", "ski")
SCENE = {"actionType": 3, "photoMusicId": "music-hsm-003", "photoStageId": "stage-live-house-00-00",
         "characterIds": ["char-" + idol for idol in IDOLS],
         "costumeIds": [f"cos-{idol}-schl-00" for idol in IDOLS], "hairIds": [f"hair-{idol}-schl-00" for idol in IDOLS]}


def test_the_order_of_settling_lets_each_feature_see_what_the_action_has_brought():
    place = {kind.__name__: number for number, kind in enumerate(feature_routes.FEATURES)}
    # The clock pays before missions count, titles look at both, and conversations come last.
    assert place["LessonClock"] < place["Missions"] < place["Gifts"] < place["MessageArrivals"]
    assert place["CardSupport"] < place["TutorialGates"] and place["Salaries"] < place["Gifts"]
    assert place["MessageArrivals"] == len(place) - 1


class Server(Kit):
    """The whole server on the original masters with one ordinary account past the opening tutorial."""

    def __init__(self, root, masters, library):
        self.schema, self.now, self.master, self.media_mode, self.count = schema(), NOON, masters, False, 0
        self.root, self.state, self.runtime = root, State(root / "state.db"), RuntimeFacts()
        if self.state.snapshot("player") is None:
            seed_starter_profile(self.state, self.schema, "player", masters)
        self.pictures = self.runtime.photo_pictures = PictureFiles(root, self.state, self.schema, "player")
        self.pictures.ask()
        self.app = Application(self.schema, self.state, FixtureStore(root / "none", self.schema), "player",
                               master_dir=masters, experimental_main_live=True, runtime=self.runtime,
                               live_engine=NativeLiveEngine(library))
        self.context = self.app.features.context
        self.context.now_ms = lambda: self.now

    def ask(self, path, **fields):
        """Send a request as the game does. Every changed row must be in the reply."""
        self.count += 1
        before = self.snapshot()
        reply = self.send(self.app, path, str(self.count), **fields)
        assert_reply_covers_changes(before, self.snapshot(), reply)
        return reply

    def edit(self, change):
        self.context.mutate(LOGIN, b"", change)

    def item(self, identity):
        return sum(row.amount for row in self.snapshot().items if row.itemId == identity)

    def shoot(self, films):
        self.ask("/api.Photo/CheckShooting", **SCENE)
        images = list(self.snapshot().user.nextPhotoImageIds)[:len(films)]
        for image in images:
            for name in names(image):
                assert self.pictures.receive(name, jpeg(fill=image.encode()[:1]))[0] == 200
        return self.ask("/api.Photo/CreateShootings", **SCENE, createShootingParams=[
            {"photoImageId": image, "itemId": film, "mainCharacterId": "char-ktn"}
            for image, film in zip(images, films)]).photos


@pytest.fixture
def paths():
    masters, library = os.environ.get("IDOLY_TEST_MASTER_DIR"), os.environ.get("IDOLY_LIVE_LIBRARY")
    if not masters or not library:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR and IDOLY_LIVE_LIBRARY to play with the original masters")
    return Path(masters), Path(library)


def progressed(tx):
    """Level 60 after main area 8 but for its last live, with a unit that wins that one and the first daily lives."""
    snapshot, context = tx.snapshot, tx.context
    next(row for row in snapshot.tutorials if row.tutorialType == 1).step = 150
    snapshot.user.tutorialClearedTime = tx.now_ms - 30 * DAY
    areas = context.catalog.main_areas()[:8]
    for area in areas:
        done = area["questIds"][:-1] if area is areas[-1] else area["questIds"]
        snapshot.areas.add(areaId=area["id"], clearQuestCount=len(done), lastClearedTime=tx.now_ms - 9 * DAY)
        for quest in done:
            snapshot.quests.add(questId=quest, lastClearedTime=tx.now_ms - 9 * DAY)
    level = next(row for row in context.catalog.rows("ManagerLevel") if row["level"] == 60)
    snapshot.user.managerLevel, snapshot.user.managerExp = 60, int(level["requiredExp"])
    unit = [f"card-{idol}-05-idol-00" for idol in IDOLS]
    context.grants.grant(tx, [*(Resource(CARD, card, 1) for card in unit), Resource(STONE, "", 5000)])
    for card in snapshot.cards:
        context.cards.normalize_starter(card)
        card.totalExp = context.cards.levels[60 if card.cardId in unit else 1]
        context.cards.apply(card, 0)
    for row in snapshot.deckPositions:
        if row.number == 1:
            row.cardId, row.costumeId, row.hairId = unit[row.position - 1], "", ""


def test_one_account_uses_lives_films_photos_messages_and_growth_together(paths, tmp_path):
    phone, tablet = tmp_path / "phone", tmp_path / "tablet"
    for root in (phone, tablet):
        root.mkdir()
    server = Server(phone, *paths)
    features = server.context.features
    tutorials = Counter(kind for feature in features for kind in feature.tutorials)
    assert tutorials == dict.fromkeys((2, 46, 48, 10, 19, 12, 16), 1)
    # Nobody can play the tutorial of the daily lives to its end, but its conversation explains what works.
    assert [kind for feature in features for kind in feature.announces] == [8]
    documents = Counter(name for feature in features for name in feature.documents)
    assert max(documents.values()) == 1
    server.edit(progressed)
    server.ask(LOGIN)

    # The clear of area 8 opens level assist in the same reply, without finishing its tutorials.
    last = server.context.catalog.main_areas()[7]["questIds"][-1]
    clear = server.ask(START, questId=last, deckNumber=1, playCount=1)
    updated = clear.commonResponse.updatedData
    assert clear.result.cleared and updated.user.cardSupportMaxNumber == 3 and len(updated.characters) == 5
    assert not {2, 46, 48, 10, 19, 12, 16}.intersection(row.tutorialType for row in server.snapshot().tutorials)

    # A Home talk opens a conversation, and a live played after its time brings it.
    talk = next(row for row in server.context.catalog.rows("HomeTalk") if row["characterId"] == "char-ktn"
                and row["reliability"] == 5 and not row["cardId"] and not row["conditionId"])
    planned = server.ask("/api.Home/ReadTalk", homeTalkId=talk["homeTalkId"]).commonResponse.updatedData
    assert {row.messageId for row in planned.messages} == {row.messageId for row in planned.messageSchedules} != set()
    server.now += 5 * HOUR

    # Five plays of the film live bring five films and count five times.
    before = {name: server.item(name) for name in ("item-photo_shooting-01", "item-photo_shooting-02")}
    film = server.ask(START, questId="qt-daily-003-01", deckNumber=1, playCount=5)
    assert film.result.cleared and sum(row.amountI64 for row in film.reward.clearRewards) == 5
    films = [name for name, amount in before.items() for _ in range(server.item(name) - amount)]
    updated = film.commonResponse.updatedData
    weekly = next(row for row in updated.missions if "quest_all_clear" in row.missionId and "weekly" in row.missionId)
    assert len(films) == 5 and weekly.progress == 6
    assert {row.messageId for row in planned.messages} <= {row.messageId for row in updated.messages
                                                            if row.messageStatusType == 3}

    # The films become photos, which the unit wears and the live counts.
    photos = server.shoot(films)
    unit = sorted((row for row in server.snapshot().deckPositions if row.number == 1), key=lambda row: row.position)
    wearing = [{"position": row.position, "cardId": row.cardId, "photoIds": [photo.photoId]}
               for row, photo in zip(unit, photos)]
    server.ask("/api.Deck/Save", number=1, name="photos", userDeckPositions=wearing, deckEditType=1)
    coins = server.ask(START, questId="qt-daily-001-01", deckNumber=1, playCount=1)
    assert coins.result.cleared

    # Contract renewal keeps the photos in the unit, and the live still starts.
    server.ask("/api.Card/Reset", cardId=unit[0].cardId)
    assert sum(len(row.photoIds) for row in server.snapshot().deckPositions if row.number == 1) == 5
    server.ask(START, questId="qt-daily-002-01", deckNumber=1, playCount=1)
    result, player = coins.result, server.snapshot().userPublic.publicUserId

    # Another device gets the photos with their pictures, the replay and the units for bulk play.
    manager = AccountManager(phone, schema=server.schema)
    revision = manager.command("accounts_status", {})["status"]["accounts"][0]["revision"]
    path = manager.command("accounts_export", {"mode": "normal", "profile": "player",
                                               "expected_revision": revision})["path"]
    shutil.copyfile(path, tablet / "incoming.zip")
    receiver = AccountManager(tablet, schema=server.schema)
    token = receiver.command("accounts_preview", {"path": str(tablet / "incoming.zip")})["token"]
    receiver.command("accounts_import", {"token": token, "mode": "normal", "profile": "player", "replace": False,
                                         "expected_revision": None})
    moved, reserved = Server(tablet, *paths), set(server.snapshot().user.nextPhotoImageIds)
    moved.now = server.now
    assert moved.snapshot() == server.snapshot()
    folder = PictureFolder(tablet, False, "player")
    assert all(folder.saved(name) for photo in photos for name in names(photo.assetId))
    replay = moved.ask("/api.Quest/GetLatestClearLiveResult", questId="qt-daily-001-01", userId=player)
    assert replay.result == result
    moved.ask("/api.Photo/CheckShooting", **SCENE)
    assert not reserved.intersection(moved.snapshot().user.nextPhotoImageIds)
    moved.now += DAY
    moved.ask(LOGIN)
    bulk = moved.ask("/api.Quest/StartBulkDaily").results
    assert {row.questId for row in bulk} == {"qt-daily-001-01", "qt-daily-002-01", "qt-daily-003-01"}
