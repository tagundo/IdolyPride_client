"""The fish mini-game: its entry, its record, its titles and a playable local difficulty."""
import json
import os
import random
import statistics
from pathlib import Path
from typing import NamedTuple
from zipfile import ZipFile

import pytest

from feature_kit import DAY, UNKNOWN, Kit, assert_reply_covers_changes, masters
from idoly_local import fish_heaven as fish
from idoly_local.fish_heaven import LEVELS, Level, check_fish_heaven, check_levels
from idoly_local.rpc import RpcCode

HOME, GIFTS, RECEIVE = "/api.Home/Enter", "/api.Gift/List", "/api.Gift/Receive"
TOP, START, FINISH, RANKING, CLEAR = ("/api.FishHeaven/" + name for name in (
    "Top", "StartMiniGame", "FinishMiniGame", "ListRanking", "ClearMiniGameTutorial"))
PRINCE, PERFECT = "emb-april-26-0401-02", "emb-april-26-0401-03"  # The titles for 50 and for 100 fish.
REWARD = "rd-event-ms-april-26-0401-00-fish_heaven_score_achievement-"


def tables(**extra):
    small = masters()
    return {
        "Costume": small["Costume"] + [{"id": fish.COSTUME, "characterId": "char-szk", "sdAssetId": "szk-ggyt-01"}],
        "Condition": small["Condition"] + [
            {"id": fish.OPEN_CONDITION, "settings": [{"term": {"nowAfter": "1775530800000", "nowBefore": "0"}}]}],
        "Emblem": small["Emblem"] + [{"id": name, "autoProvideConditionId": ""} for name in (PRINCE, PERFECT)],
        "Reward": small["Reward"] + [{"id": REWARD + str(score), "resources": [
            {"resourceType": 17, "resourceId": name, "amount": 1}]} for score, name in ((50, PRINCE), (100, PERFECT))],
        # The original row. Its event is over, so the mission list never shows it.
        "Mission": [{"id": "event-ms-april-26-0401-00-fish_heaven_score_achievement", "categoryType": 3,
                     "missionType": 92, "targetIds": ["fishheaven-26-0401"], "order": 6,
                     "progresses": [{"threshold": str(score), "rewardSetId": REWARD + str(score)}
                                    for score in (50, 100)],
                     "eventMissionId": "event_april-mission-26-0401", "viewConditionId": "", "companyEnjoyCharacterId": "",
                     "companyEnjoyCharacterMissionCategoryType": 0, "companyTrustMissionCategoryType": 0}], **extra}


def new_kit(tmp_path, extra=None, **options):
    return Kit(tmp_path, tables=tables(**(extra or {})), **options)


@pytest.fixture
def kit(tmp_path):
    return new_kit(tmp_path)


def home(kit):
    return kit.schema.response_type(HOME).FromString(kit.routes.fill_home(b""))


def finish(kit, score):
    kit.games = getattr(kit, "games", 0) + 1
    reply = kit.rpc(FINISH, request_id=str(kit.games), score=score)
    return reply.selfRank, reply.isHighestScore, reply.isHigherRank


def waiting(kit):
    return [row.resourceId for row in kit.rpc(GIFTS).gifts]


# ---- Entry ----

def test_home_lists_the_game_and_never_sends_the_field_that_keeps_the_loading_screen(kit):
    before, reply = kit.dump(), home(kit)
    row, = reply.eventInfo.generalEventInfos
    assert (row.id, row.assetId, row.linkType, row.linkDetail, row.viewConditionId) == (
        "fishheaven-26-0401", "img_banner_l_event-april-26-0401-01", 119, "", fish.OPEN_CONDITION)
    assert row.text == "ぎょぎょ！雫のミラクル魚群伝"
    assert kit.context.conditions.satisfied(row.viewConditionId, kit.snapshot(), kit.now)
    assert not reply.HasField("homeFishHeavenInfo") and kit.dump() == before


@pytest.mark.parametrize("language", ("ja", "ko", "en"))
def test_the_entry_has_a_name_in_every_language(kit, language):
    class Facts:
        reopened_conditions, photo_pictures = frozenset(), None
    Facts.language = language
    kit.context.runtime = Facts
    row, = home(kit).eventInfo.generalEventInfos
    assert row.text == fish.NAME[language] and len(set(fish.NAME.values())) == 3


def test_an_older_payload_shows_no_entry_and_refuses_the_game(tmp_path):
    for number, missing in enumerate(("Costume", "Condition")):
        kit = new_kit(tmp_path / str(number), {missing: masters()[missing]})
        assert not home(kit).HasField("eventInfo")
        for path in (TOP, START, RANKING, CLEAR):
            kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, path)
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, FINISH, request_id="1", score=1)


def test_the_media_account_does_not_have_the_game(tmp_path):
    kit = new_kit(tmp_path, media_mode=True)
    assert not home(kit).HasField("eventInfo") and kit.routes.handle(TOP, b"", None) is None


def test_the_whole_server_plays_a_game_from_home_to_the_ranking(kit):
    app = kit.application()
    assert [row.id for row in kit.send(app, HOME).eventInfo.generalEventInfos] == ["fishheaven-26-0401"]
    assert kit.send(app, TOP).selfHighestScore == 0
    assert kit.send(app, START, request_id="1").difficultyInfos
    assert kit.send(app, FINISH, request_id="2", score=7).isHighestScore
    assert kit.send(app, TOP).selfHighestScore == 7
    assert [row.score for row in kit.send(app, RANKING).rankingInfos] == [7]


# ---- One game ----

def test_start_sends_the_levels_without_a_practice_target(kit):
    before, reply = kit.dump(), kit.rpc(START)
    assert reply.playerCostumeId == "cos-szk-ggyt-01" and reply.selfRank == 0
    # A target would end in a story that this server does not start, and the screen would load for ever.
    assert reply.tutorialClearScore == 0 and not reply.HasField("tipsDokanInfo")
    assert [(row.score, *(round(value, 4) for value in (row.duration, row.interval, row.bgmSpeed)))
            for row in reply.difficultyInfos] == [tuple(level) for level in LEVELS]
    assert reply.HasField("commonResponse") and kit.dump() == before


def test_a_new_player_has_no_score_and_no_rank(kit):
    before, top, ranking = kit.dump(), kit.rpc(TOP), kit.rpc(RANKING)
    assert (top.selfHighestScore, top.endDateTime) == (0, 0)
    assert ranking.selfRank == 0 and not ranking.rankingInfos and kit.dump() == before


def test_only_a_better_score_changes_the_record(kit):
    assert finish(kit, 0) == (0, False, False)
    assert finish(kit, 12) == (1, True, True)
    assert finish(kit, 11) == (1, False, False)
    assert finish(kit, 12) == (1, False, False)
    assert finish(kit, 30) == (1, True, False)
    kit.reopen()
    assert kit.rpc(TOP).selfHighestScore == 30 and kit.rpc(START).selfRank == 1


def test_the_ranking_is_the_player_alone(tmp_path):
    def edit(snapshot):
        snapshot.userPublic.publicUserId, snapshot.user.emblemId = "public-1", "emb-1"
    kit = new_kit(tmp_path, edit=edit)
    finish(kit, 40)
    reply = kit.rpc(RANKING)
    row, = reply.rankingInfos
    assert reply.selfRank == 1
    assert (row.userId, row.name, row.rank, row.score, row.emblemId) == ("public-1", "Tester", 1, 40, "emb-1")


def test_a_lost_reply_is_sent_again_as_it_was(kit):
    first = kit.rpc(FINISH, request_id="77", score=60)
    saved = kit.dump()
    kit.reopen()
    assert kit.rpc(FINISH, request_id="77", score=60) == first and first.isHighestScore
    assert kit.dump() == saved and waiting(kit) == [PRINCE]
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, FINISH, request_id="77", score=61)


def test_impossible_requests_change_nothing(kit):
    finish(kit, 20)
    for score in (-1, 100_000, 1 << 40):
        kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, FINISH, request_id="78", score=score)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, FINISH, score=5)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, CLEAR, request_id="79")
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.routes.handle, FINISH, b"\x08", "80")


def test_only_this_account_changes(kit):
    other, before = kit.state.snapshot("other"), kit.snapshot()
    reply = kit.rpc(FINISH, request_id="1", score=100)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert kit.state.snapshot("other") == other
    assert kit.state.feature_state("other", "fish_heaven", kit.schema.fingerprint) is None
    assert kit.state.snapshot("player")[0].count(UNKNOWN) == 1


@pytest.mark.parametrize("document", (
    {}, {"version": 1}, {"version": 2, "best": 1}, {"version": 1, "best": 0}, {"version": 1, "best": True},
    {"version": 1, "best": "5"}, {"version": 1, "best": 100_000}, {"version": 1, "best": 5, "more": 1}))
def test_an_unreadable_record_is_refused(document):
    with pytest.raises(ValueError):
        check_fish_heaven(document)


# ---- Titles ----

def test_the_titles_of_the_original_mission_arrive_once_as_gifts(kit):
    finish(kit, 49)
    assert waiting(kit) == []
    finish(kit, 50)
    finish(kit, 99)
    assert waiting(kit) == [PRINCE]
    finish(kit, 100)
    assert sorted(waiting(kit)) == [PRINCE, PERFECT]
    kit.rpc(RECEIVE, request_id="81", giftIds=[row.giftId for row in kit.rpc(GIFTS).gifts])
    assert {PRINCE, PERFECT} <= {row.emblemId for row in kit.snapshot().emblems}
    finish(kit, 300)
    assert waiting(kit) == []


def test_one_good_game_brings_both_titles_except_an_owned_one(tmp_path):
    kit = new_kit(tmp_path, edit=lambda snapshot: snapshot.emblems.add(emblemId=PRINCE))
    finish(kit, 150)
    assert waiting(kit) == [PERFECT]


def test_a_title_that_was_not_taken_in_time_comes_again(kit):
    finish(kit, 55)
    kit.now += (fish.TITLE_GIFT_DAYS + 1) * DAY
    assert waiting(kit) == []
    finish(kit, 1)  # This game removes the old gift, the next one brings a new one.
    finish(kit, 1)
    assert waiting(kit) == [PRINCE]


@pytest.mark.parametrize("table", ("Mission", "Reward", "Emblem"))
@pytest.mark.parametrize("lost", ("table", "row"))
def test_an_incomplete_payload_costs_the_title_but_never_the_score(tmp_path, table, lost):
    kit = new_kit(tmp_path, {table: masters()[table] if lost == "row" else None})
    assert finish(kit, 60) == (1, True, True) and finish(kit, 500) == (1, True, False)
    assert kit.rpc(TOP).selfHighestScore == 500 and waiting(kit) == []
    (kit.master / (table + ".json")).write_text(json.dumps(tables()[table]), encoding="utf-8")
    kit.reopen()
    finish(kit, 0)  # The next game with the whole tables brings what is missing.
    assert sorted(waiting(kit)) == [PRINCE, PERFECT]


# ---- Difficulty ----

def test_the_levels_get_steadily_harder():
    assert LEVELS[0] == Level(0, 2.8, 1.6, 1.0)
    for old, new in zip(LEVELS, LEVELS[1:]):
        assert new.score > old.score and new.interval < old.interval
        assert new.duration < old.duration and new.music >= old.music


@pytest.mark.parametrize("levels", (
    (),
    (Level(0, 2.8, 1.6, 1),),  # The client never applies a single row and spawns in every frame.
    (Level(1, 2.8, 1.6, 1), Level(10, 2.7, 1.5, 1)),
    (Level(0, 2.8, 1.6, 1), Level(0, 2.7, 1.5, 1)),
    (Level(0, 2.8, 1.6, 1), Level(10, 1.2, 1.5, 1)),  # The fast row overtakes the slow ones.
    (Level(0, 1.2, 0.5, 1), Level(10, 1.1, 0.0, 1)),
    (Level(0, 1.2, 0.5, 1), Level(10, 0.1, 0.5, 1)),
    (Level(0, 2.8, 1.6, 0), Level(10, 2.7, 1.5, 0)),
))
def test_levels_that_the_client_cannot_play_are_refused(levels):
    with pytest.raises(ValueError):
        check_levels(levels)


HIT = 985 / 1270  # Where a row of fish meets the player's line, from the client's prefab.
FRAME = 1 / 60


class Player(NamedTuple):
    """A simple guess at a person. The numbers are assumptions, not measurements."""

    look: float  # Seconds until a new row of fish is noticed.
    think: tuple[float, float]  # Mean and spread of choosing a place; half of it to see that one may stay.
    tap: tuple[float, float]
    slip: float  # Share of wrong taps.


PLAYERS = {
    "first try": Player(.45, (.75, .22), (.16, .06), .06),
    "casual": Player(.36, (.55, .16), (.13, .05), .03),
    "practised": Player(.30, (.42, .11), (.11, .04), .015),
    "expert": Player(.25, (.32, .08), (.09, .03), .007),
    "machine": Player(.20, (.15, 0), (.06, 0), 0),
}


def play(levels, player, rng, seconds):
    """One game by the rules of the client: score, seconds and the closest two hits.

    A row has one or two fish on three places. It scores its fish, less one when it hits. A hit costs one of
    three lives, except in the second after another hit. Reaching a level changes the rows that start later.
    """
    level = score = 0
    lives, place, start, ready, last, safe, closest = 3, 2, 0.0, 0.0, -1.0, -1.0, 9.0
    rows = []
    while True:
        while not rows or start <= rows[0][1]:  # Everything that starts before the next hit.
            fish_at = rng.sample((1, 2, 3), rng.randint(1, 2))
            rows.append((start, start + levels[level].duration * HIT, fish_at))
            rows.sort(key=lambda row: row[1])
            start += levels[level].interval + rng.random() * FRAME
        seen, hit, fish_at = rows.pop(0)
        if hit > seconds:
            return score, hit, closest
        closest, blocked, slipped = min(closest, hit - last), place in fish_at, rng.random() < player.slip
        ready = max(seen + player.look, ready) + max(.05, rng.gauss(*player.think)) * (1 if blocked else .5)
        moved = place
        if slipped:
            moved = rng.choice([other for other in (1, 2, 3) if other != place])
        elif blocked:
            moved = rng.choice([other for other in (1, 2, 3) if other not in fish_at])
        if moved != place:
            ready = max(ready, last) + max(.03, rng.gauss(*player.tap))  # Not before the row in front has passed.
        struck = (moved if ready <= hit else place) in fish_at
        place, last = moved, hit
        if struck and hit >= safe:
            lives, safe = lives - 1, hit + 1
            if not lives:
                return score, hit, closest  # The client reports the score before this row.
        score += len(fish_at) - struck
        while level + 1 < len(levels) and levels[level + 1].score <= score:
            level += 1


def test_the_curve_is_easy_at_first_harder_later_and_ends_for_people():
    # docs/fish-mini-game.md shows the same models with more games.
    games = {name: [play(LEVELS, player, random.Random(seed), 1200) for seed in range(120)]
             for name, player in PLAYERS.items() if name != "machine"}
    middle = {name: statistics.median(score for score, _seconds, _gap in rows) for name, rows in games.items()}
    assert 40 <= middle["first try"] <= 70 < 100 <= middle["casual"] <= 140 < 200 <= middle["practised"] <= 300
    assert 350 <= middle["expert"] <= 500
    assert max(seconds for rows in games.values() for _score, seconds, _gap in rows) < 300


def test_the_game_is_never_impossible():
    # A machine without slips dodges every row for ten minutes, far behind the last level.
    for seed in range(5):
        score, _seconds, closest = play(LEVELS, PLAYERS["machine"], random.Random(seed), 600)
        assert score > 4 * LEVELS[-1].score
        assert closest >= LEVELS[-1].interval - 1e-9  # Also while a level changes.


# ---- Original data ----

def test_the_shipped_tables_hold_everything_that_the_client_looks_up():
    directory = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not directory:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to a master-json directory")
    rows = {name: {row["id"]: row for row in json.loads((Path(directory) / (name + ".json")).read_text("utf-8"))}
            for name in ("Costume", "Condition", "Emblem", "Mission", "Character")}
    costume = rows["Costume"][fish.COSTUME]
    assert costume["characterId"] in rows["Character"] and costume["sdAssetId"] == "szk-ggyt-01"
    assert rows["Condition"][fish.OPEN_CONDITION]["settings"] == [
        {"term": {"nowAfter": "1775530800000", "nowBefore": "0"}}]
    mission = rows["Mission"]["event-ms-april-26-0401-00-fish_heaven_score_achievement"]
    assert [int(tier["threshold"]) for tier in mission["progresses"]] == [50, 100]
    assert mission["name"].startswith(fish.NAME["ja"]) and mission["targetIds"] == ["fishheaven-26-0401"]
    assert {PRINCE, PERFECT} <= rows["Emblem"].keys()


def test_both_resource_catalogues_hold_the_pictures_and_sounds():
    archive = os.environ.get("IDOLY_LATEST_SERVER_DATA")
    if not archive:
        pytest.skip("Set IDOLY_LATEST_SERVER_DATA to the pinned latest ServerData.zip")
    needed = ["img_ui_fishheaven_" + name for name in (
        "title_logo", "background", "lane", "fish-1", "fish-2", "cutin_start", "cutin_finish-1", "cutin_finish-2")]
    needed += ["sud_bgm_cmn_fishheaven-main", *("sud_se_sys_fishheaven-" + name for name in (
        "start", "damage", "gameover", "highscore"))]
    needed += ["img_banner_l_event-april-26-0401-01", "spi_sd_chr_cos_szk-ggyt-01"]
    with ZipFile(archive) as bundle:
        catalogues = [name for name in bundle.namelist() if name.endswith("/manifest.pb") and "public-octo" in name]
        assert len(catalogues) == 2
        for name in catalogues:
            raw = bundle.read(name)
            assert not [asset for asset in needed if asset.encode() not in raw], name
