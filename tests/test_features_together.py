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
from idoly_local.grants import CARD, GOLD, ITEM, STONE, Resource
from idoly_local.live_engine import NativeLiveEngine
from idoly_local.photo_store import PictureFiles, PictureFolder, names
from idoly_local.rpc import RpcFailure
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
        forget = self.context.forget

        def checked():
            """Whatever has shared the parsed account must have left it as it was."""
            shared = getattr(self.context._open, "glance", None)
            assert shared is None or shared[1] == self.context.parse(shared[0])
            forget()
        self.context.forget = checked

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

    def upload(self, count):
        """Send so many pictures as the game does, under the next reserved ids."""
        images = list(self.snapshot().user.nextPhotoImageIds)[:count]
        for image in images:
            for name in names(image):
                assert self.pictures.receive(name, jpeg(fill=image.encode()[:1]))[0] == 200
        return images

    def shoot(self, films):
        self.ask("/api.Photo/CheckShooting", **SCENE)
        images = self.upload(len(films))
        return self.ask("/api.Photo/CreateShootings", **SCENE, createShootingParams=[
            {"photoImageId": image, "itemId": film, "mainCharacterId": "char-ktn"}
            for image, film in zip(images, films)]).photos


@pytest.fixture
def paths():
    masters, library = os.environ.get("IDOLY_TEST_MASTER_DIR"), os.environ.get("IDOLY_LIVE_LIBRARY")
    if not masters or not library:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR and IDOLY_LIVE_LIBRARY to play with the original masters")
    return Path(masters), Path(library)


def progressed(tx, last=8, manager_level=60, complete=False):
    """Main area 8 but for its last live, or a later area, with a unit that wins that one and the first daily lives."""
    snapshot, context = tx.snapshot, tx.context
    next(row for row in snapshot.tutorials if row.tutorialType == 1).step = 150
    snapshot.user.tutorialClearedTime = tx.now_ms - 30 * DAY
    areas = context.catalog.main_areas()[:last]
    del snapshot.areas[:], snapshot.quests[:]
    for area in areas:
        done = area["questIds"][:-1] if area is areas[-1] and not complete else area["questIds"]
        snapshot.areas.add(areaId=area["id"], clearQuestCount=len(done), lastClearedTime=tx.now_ms - 9 * DAY)
        for quest in done:
            snapshot.quests.add(questId=quest, lastClearedTime=tx.now_ms - 9 * DAY)
    level = next(row for row in context.catalog.rows("ManagerLevel") if row["level"] == manager_level)
    snapshot.user.managerLevel, snapshot.user.managerExp = manager_level, int(level["requiredExp"])
    unit = [f"card-{idol}-05-idol-00" for idol in IDOLS]
    context.grants.grant(tx, [*(Resource(CARD, card, 1) for card in unit), Resource(STONE, "", 5000)])
    for card in snapshot.cards:
        context.cards.normalize_starter(card)
        card.totalExp = context.cards.levels[60 if card.cardId in unit else 1]
        context.cards.apply(card, 0)
    for row in snapshot.deckPositions:
        if row.number == 1:
            row.cardId, row.costumeId, row.hairId = unit[row.position - 1], "", ""


def carried(source, tablet, paths):
    """Bring the account to another device with its ZIP, and start the server there."""
    manager = AccountManager(source.root, schema=source.schema)
    revision = manager.command("accounts_status", {})["status"]["accounts"][0]["revision"]
    path = manager.command("accounts_export", {"mode": "normal", "profile": "player",
                                               "expected_revision": revision})["path"]
    shutil.copyfile(path, tablet / "incoming.zip")
    receiver = AccountManager(tablet, schema=source.schema)
    token = receiver.command("accounts_preview", {"path": str(tablet / "incoming.zip")})["token"]
    receiver.command("accounts_import", {"token": token, "mode": "normal", "profile": "player", "replace": False,
                                         "expected_revision": None})
    moved = Server(tablet, *paths)
    moved.now = source.now
    assert moved.snapshot() == source.snapshot()
    return moved


def test_one_account_uses_lives_films_photos_messages_and_growth_together(paths, tmp_path):
    phone, tablet = tmp_path / "phone", tmp_path / "tablet"
    for root in (phone, tablet):
        root.mkdir()
    server = Server(phone, *paths)
    features = server.context.features
    # One feature alone brings the tutorial or the notice of a function, and those of this test are there.
    named = Counter(kind for feature in features for kind in (*feature.tutorials, *feature.announces))
    assert max(named.values()) == 1 and named.keys() >= {2, 46, 48, 10, 19, 12, 16, 8}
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
    moved, reserved = carried(server, tablet, paths), set(server.snapshot().user.nextPhotoImageIds)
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


def dressed(server, stage, idol):
    """An outfit that fits a place, owned or lent by the game, with its own hair."""
    owned = {row.costumeId for row in server.snapshot().costumes}
    fitting = [row for row in server.context.catalog.rows("Costume") if row["characterId"] == idol]
    costume = next(row for row in fitting if row["costumeTypeId"] in stage["costumeTypeIds"] and row["id"] in owned
                   or row["costumeTypeId"] == stage["forceCostumeTypeId"])
    return costume["id"], costume["defaultHairId"]


def start_job(server, path, place, idols, **request):
    stage = server.context.catalog.ids("ActivityPerformance")[place]
    costumes, hairs = zip(*(dressed(server, stage, idol) for idol in idols))
    return server.ask("/api.Activity/" + path, characterIds=idols, costumeIds=costumes, hairIds=hairs, **request)


def test_one_account_goes_through_everything_of_the_third_round(paths, tmp_path):
    phone, tablet = tmp_path / "phone", tmp_path / "tablet"
    for root in (phone, tablet):
        root.mkdir()
    server = Server(phone, *paths)
    catalog, features = server.context.catalog, server.context.features
    everyone = ["char-" + idol for idol in IDOLS]

    def equipped(tx):
        progressed(tx, last=16, manager_level=80, complete=True)
        tx.context.grants.grant(tx, [Resource(GOLD, "", 1_000_000)] + [Resource(ITEM, name, amount) for name, amount in (
            ("item-photo_shooting-03-21-0721", 12), ("item-quest_contest_ticket", 3), ("item-dream-generate-dream-25-0320", 9),
            ("item-photo_enhance", 3_000), ("item-photo_reroll", 500), ("item-act_promotion_shorten", 3),
            ("item-act_refresh_shorten", 9), ("item-enjoy-present-general-01-01", 20))])
    server.edit(equipped)

    # The tutorials: exactly those of the features are open, one after the other can be finished, and none comes back.
    server.ask(LOGIN)
    named = {kind for feature in features for kind in feature.tutorials}
    assert named >= {3, 4, 5, 6, 7, 8, 9, 11, 41, 44, 50}
    steps = {row["type"]: max(entry["step"] for entry in row["stepInfo"]) for row in catalog.rows("Tutorial") if row["stepInfo"]}
    finished = lambda: {row.tutorialType for row in server.snapshot().tutorials if row.step}
    assert not named & finished() and 42 in finished()
    server.ask("/api.Tutorial/ReceivePromotionReward")
    for kind in sorted(named - {4}):
        server.ask("/api.Tutorial/Progress", type=kind, step=steps[kind])
    home = server.ask("/api.Home/Enter")
    assert named <= finished() and home.isDisplayExcursionLink and home.pvpInfo.remainingChallengeCount == 3

    # Work begins: one idol of the unit rests and three others leave for a promotion.
    working, resting = ["char-skr", "char-rui", "char-aoi"], ["char-ngs"]
    server.edit(lambda tx: [(setattr(row, "activityStamina", 100), setattr(row, "staminaUpdatedTime", tx.now_ms))
                            for row in tx.snapshot.characters if row.characterId in resting] and None)
    promotion, refresh = home.promotionInfo.promotions[0], home.refreshInfo.refreshes[0]
    start_job(server, "StartPromotion", promotion.activityPerformanceId, working, activityPromotionId=promotion.id)
    start_job(server, "StartRefresh", refresh.levels[0].activityPerformanceId, resting, activityRefreshId=refresh.id,
              activityRefreshLevel=1)
    assert {row.characterId for row in server.snapshot().characters if row.inActivity} == {*working, *resting}

    # A busy idol still sings: a floor of the tower, a high-score live, a battle and a lesson.
    player = server.snapshot().userPublic.publicUserId
    floor = server.ask("/api.Quest/ListTower").area.quests[0].questId
    tower = server.ask(START, questId=floor, deckNumber=1, playCount=1, isAuto=True)
    song = server.ask("/api.Quest/ListContest").area.quests[0].questId
    contest = server.ask(START, questId=song, deckNumber=1, playCount=2)
    top = server.ask("/api.Pvp/Top")
    battle = server.ask("/api.Pvp/Start", pvpSeasonId=top.topResult.pvpSeason.id, opponentId=top.opponentInfos[0].opponentId,
                        deckNumber=1)
    server.ask("/api.Exercise/SaveDeck", exerciseId="exercise-basic-01", positions=[
        {"position": 4, "cardId": "card-ski-03-schl-00"}, {"position": 5, "cardId": "card-chs-03-schl-00"}])
    lesson = server.ask("/api.Exercise/Start", exerciseId="exercise-basic-01")
    assert tower.result.cleared and contest.result.cleared and battle.result.cleared and lesson.result.cleared
    assert server.item("item-quest_contest_ticket") == 1 and battle.challengeRewards[0].amountI64 == 50
    moved = lambda name: next(row.progress for row in server.snapshot().missions if name in row.missionId)
    assert moved("ms-weekly-phase-003_quest_all_clear_count") == 3 and moved("ms-daily-phase-003_quest_pvp_play_count") == 1
    # The best runs can be watched again.
    replay = server.ask("/api.Quest/GetRankingLiveResult", questId=song, userId=player)
    assert replay.result == contest.result

    # The union and its staff make the unit stronger, and the office pays what the lives have moved.
    union = server.ask("/api.Guild/List").guilds[0].id
    server.ask("/api.Guild/Join", guildId=union)
    assert server.ask("/api.Guild/Top").rewardGuildMedalAmount == 50
    server.ask("/api.Staff/Train", parameterType=1, trainCount=1)
    office = server.ask("/api.Company/Top")
    waiting = [row.missionId for info in office.trustMissionInfos for row in info.userMissions if row.statusType in (2, 3)]
    server.ask("/api.Company/BulkReceiveMission", missionIds=waiting)
    bond = server.ask("/api.Company/UseEnjoyObtainPointItem", characterId="char-ktn", itemId="item-enjoy-present-general-01-01",
                      consumptionItemAmount=20)
    page = server.ask("/api.Company/EnjoyCharacterTop", characterId="char-ktn")
    assert len(waiting) == 3 and bond.commonResponse.updatedData.characters[0].companyEnjoyPoint == 400
    assert len(page.missionInfos[0].userMissions) == 9  # Not the whole ladders, only their next steps.

    # Two photos make a training area. The base is worn, rises in quality and stays; another photo is sold.
    film = "item-photo_shooting-03-21-0721"
    base, material, sold, kept = (photo.photoId for photo in server.shoot([film] * 4))
    unit = sorted((row for row in server.snapshot().deckPositions if row.number == 1), key=lambda row: row.position)
    server.ask("/api.Deck/Save", number=1, name="photos", deckEditType=1, userDeckPositions=[
        {"position": row.position, "cardId": row.cardId, "photoIds": identities}
        for row, identities in zip(unit, ([base], [sold], [], [], []))])
    offered = {row.photoId for row in server.ask("/api.Dream/ListMaterialPhoto", basePhotoId=base).userMaterialPhotos}
    assert {material, kept} <= offered and not {base, sold} & offered
    server.ask("/api.Dream/GenerateArea", basePhotoId=base, materialPhotoId=material)
    stages = server.ask("/api.Dream/ListQuest", basePhotoId=base).questInfos
    server.ask("/api.Dream/SkipQuest", basePhotoId=base, deckNumber=1, questNumber=sum(row.isSkipAvailable for row in stages))
    stage = server.ask("/api.Dream/StartQuest", basePhotoId=base, deckNumber=1)
    values = lambda identity: [row.effectValue for photo in server.snapshot().photos if photo.photoId == identity
                               for row in photo.abilities]
    trained, films = values(base), server.item("item-photo_enhance")
    server.ask("/api.Photo/Enhance", photoId=base, level=70)
    assert all(new >= old for new, old in zip(values(base), trained)) and server.item("item-photo_enhance") < films
    for path in ("Delete", "Reroll"):
        with pytest.raises(RpcFailure):
            server.ask("/api.Photo/" + path, **({"photoIds": [base]} if path == "Delete" else {"photoId": base}))
    server.ask("/api.Photo/Reroll", photoId=kept)
    server.ask("/api.Photo/Delete", photoIds=[sold])
    worn = [identity for row in server.snapshot().deckPositions if row.number == 1 for identity in row.photoIds]
    assert worn == [base] and server.item("item-photo_reroll") > 0
    assert stage.result.charts and stage.clearedQuestNumber - stage.result.cleared == sum(row.isSkipAvailable for row in stages)

    # A case with one piece of goods gets a preview and a photo, and an idol who works goes out for another one.
    page = server.ask("/api.Showcase/Top")
    goods = server.ask("/api.Shop/ListItem", shopId=page.shops[0].id).shopItems[0]
    server.ask("/api.Shop/Purchase", shopItemId=goods.id)
    toy = server.snapshot().showcaseToys[0].showcaseToyId
    face = next(number for number, kind in ((0, 1), (1, 2)) if kind in catalog.ids("ShowcaseToy")[toy]["putTypes"])
    preview, = server.upload(1)
    case = {"showcaseToyAssetInfos": [{"uniqueNumber": 1, "showcaseToyId": toy, "count": 1}],
            "showcaseToyArrangementInfos": [{"uniqueNumber": 1, "toyAssetInfoUniqueNumber": 1, "showcaseFaceNumber": face}]}
    server.ask("/api.Showcase/Save", number=1, frameId=page.frameInfos[0].id, assetId=preview, layoutInfo=case)
    server.ask("/api.Showcase/CheckShooting", number=1)
    picture, = server.upload(1)
    server.ask("/api.Showcase/CreatePhoto", number=1, manualCount=1, createPhotoParams=[
        {"assetId": picture, "itemId": film, "mainCharacterId": "char-ktn"}])
    idol = working[0]
    place = server.ask("/api.Excursion/List", characterId=idol).excursionPlaceIds[0]
    outfit = next(row["forceCostumeId"] for row in catalog.rows("ExcursionPlaceSetting")
                  if (row["characterId"], row["excursionPlaceId"]) == (idol, place))
    visit = {"characterId": idol, "excursionPlaceId": place, "costumeId": outfit,
             "hairId": catalog.ids("Costume")[outfit]["defaultHairId"]}
    server.ask("/api.Photo/CheckExcursionShooting", **visit)
    server.ask("/api.Excursion/Start", characterId=idol, excursionPlaceId=place)
    picture, = server.upload(1)
    server.ask("/api.Photo/CreateExcursionShootings", **visit, manualCount=1, createExcursionShootingParams=[
        {"photoImageId": picture, "itemId": film}])
    server.ask("/api.Excursion/Finish", costumeId=visit["costumeId"], hairId=visit["hairId"], gazeReactionNumbers=[1])

    # The jobs end on the same day, and the next one begins with a report of the first five things of this one.
    server.ask("/api.Activity/UseRefreshItem", itemId="item-act_refresh_shorten", amount=1)
    server.ask("/api.Activity/FinishRefresh")
    server.now += 5 * HOUR
    paid = server.ask("/api.Activity/ReceivePromotionReward")
    server.now += 3 * HOUR - 1
    server.ask("/api.Activity/FinishPromotion")
    assert not any(row.inActivity for row in server.snapshot().characters)
    server.now += DAY - 8 * HOUR
    server.ask(LOGIN)
    report = server.snapshot().photoReport
    assert [row.eventName for row in report.photos] == ["VENUSタワー", "ハイスコアライブ", "休息", "宣伝", "宣伝"] and paid.rewards
    album = len(server.snapshot().photos)
    server.ask("/api.Photo/Report")
    assert len(server.snapshot().photos) == album + 5 and server.ask("/api.Guild/Top").rewardGuildMedalAmount == 50

    # While a fan event runs, the account moves to another device. There the event ends, and the material of the training
    # comes back with its picture, although no album has shown it for a day.
    event = server.ask("/api.Home/Enter").fanEventInfo.fanEvents[0]
    start_job(server, "StartFanEvent", event.activityPerformanceId, everyone[2:], activityFanEventId=event.id)
    held = server.context.document("dream")["areas"][base]["picture"]
    moved, folder = carried(server, tablet, paths), PictureFolder(tablet, False, "player")
    shown = moved.snapshot()
    pictures = [held, preview, *(photo.assetId for photo in shown.photos if photo.imageType == 2)]
    assert len(pictures) == 6 and all(folder.saved(name) for picture in pictures for name in names(picture))
    moved.now += 20 * HOUR
    moved.ask(LOGIN)
    moved.ask("/api.Activity/FinishFanEvent")
    moved.ask("/api.Dream/ResetArea", basePhotoId=base)
    after = moved.snapshot()
    assert not any(row.inActivity for row in after.characters) and after.totalCount.activityFanEventCount == 1
    assert {base, material} <= {photo.photoId for photo in after.photos} and not moved.context.document("dream")["areas"]
    assert moved.ask("/api.Showcase/Top").showcaseInfos[0].layoutInfo.showcaseToyArrangementInfos
    assert moved.ask("/api.Quest/GetRankingLiveResult", questId=song, userId=player).result == contest.result
    moved.ask("/api.Home/Enter")

    # A clock that is set back or runs ahead stops nobody, and no day is paid twice.
    medals = lambda: next(row.amount for row in moved.snapshot().points if row.pointType == 5)
    for days in (-3, 1, 9):
        moved.now += days * DAY
        moved.ask(LOGIN)
        moved.ask("/api.Home/Enter")
        paid, before = moved.ask("/api.Guild/Top").rewardGuildMedalAmount, medals()
        assert (paid > 0) is (days == 9) and moved.ask("/api.Guild/Top").rewardGuildMedalAmount == 0 and medals() == before
