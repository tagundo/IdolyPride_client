"""Seven small main areas with a battle at the end, daily areas, towers, high-score songs, one saved unit and a
scripted engine.

Not a test module. ``game`` runs the real rules, preparation and settlement on
hand-written masters; only the scores come from ``Calculator``.
"""
import base64
import json
from types import SimpleNamespace

from google.protobuf import message_factory
import pytest

from idoly_local import live_opponents, live_prepare
from idoly_local.main_live import MainLives
from idoly_local.state import State
from feature_kit import DAY, UNKNOWN, Kit, masters
from feature_kit import schema as real_schema

USER = "/api.User/Get"
START = "/api.Quest/Start"
QUESTS = ("qt-main-1-001-01", "qt-main-1-001-02", "qt-main-1-001-03")
QUEST = QUESTS[0]
BATTLE = "qt-main-1-007-04"
# In the form of live_opponents._UNITS: manager level 9 and card level 3.
RIVAL = {"007-04": (9, 3, (30, 20, 10), (3, 3, 3, 3, 5), "b-3 c-3 d-3 e-3 a-5")}
TOWER_RIVAL = {"qt-tower-006": RIVAL["007-04"]}
AREA = "area-main-001"
NOW = 1794234000000
IDOLS = "abcde"


def _quest(area, number, **values):
    song = "music-" + str(number)
    return {"id": f"qt-main-1-{area:03}-{number:02}", "areaId": f"area-main-{area:03}", "order": number,
            "musicId": song, "musicChartPatternId": f"chart-{number}-002", "stageId": "stage", "liveSkipType": 2,
            "difficultyLevel": 1, "maxCapacity": 100, "mentalThreshold": 47, "questPressureId": "pressure",
            "QuestAudienceAdvantageId": "audience", "clearScore": str(area * 1000), "rewardManagerExp": area * 10,
            "rewardCardExp": 40, "clearRewardId": f"reward-{area}", "unlockConditionId": "", **values}


def _condition(area):
    return {"id": f"cd-clear-area-main-{area:03}", "settings": [{"clearArea": {"areaId": f"area-main-{area:03}"}}]}


def _daily(area, number, **values):
    """A stage with clear score 1000 that pays gold: 100, and 50, 40 or 30 for the rank S, A or B, and 7 for each plus."""
    return {**_quest(1, 1), "id": f"daily-{area}-{number}", "areaId": "daily-" + area, "clearScore": "1000", "order": number,
            "rewardManagerExp": 20, "rewardCardExp": 0, "clearRewardId": "rd_auto;gold;;100", "ticketAmount": 1,
            "rankSRewardId": "rd_auto;gold;;50", "rankARewardId": "rd_auto;gold;;40", "rankBRewardId": "rd_auto;gold;;30",
            "rankAdditionalRewardId": "rd_auto;gold;;7", **values}


def _song(name, order, **values):
    """A song with clear score 1000 that pays 60 gold, 3 lesson pieces and sometimes an extra, and 50, 40 or 30 for S, A or B."""
    return {**_quest(1, 1), "id": "contest-" + name, "areaId": "contest", "clearScore": "1000", "order": order,
            "rewardManagerExp": 0, "rewardCardExp": 0, "clearRewardId": "reward-contest", "ticketAmount": 1,
            "rankSRewardId": "rd_auto;gold;;50", "rankARewardId": "rd_auto;gold;;40", "rankBRewardId": "rd_auto;gold;;30",
            "achievedRankRewards": [{"highRank": 1, "lowRank": 1, "rewardId": "rd_auto;stone;;1000"}], **values}


def _floor(area, number, **values):
    """A floor with clear score 1000 that pays 100 gold and ten VENUS points. The sixth one is a battle."""
    return {**_quest(1, 1), "id": f"qt-{area}-{number:03}", "areaId": area, "clearScore": "0" if number == 6 else "1000",
            "order": number, "rewardManagerExp": 20, "rewardCardExp": 0, "clearRewardId": "reward-floor", **values}


def tables():
    """Master rows on top of ``feature_kit.masters``. Area 5 needs manager level 8."""
    pieces = {"resourceType": 1, "resourceId": "item-card_enhance"}
    trigger, effect = "tg-beat", "ef-score_get-1000-chart_dependence"
    skills = [{"id": f"skill-{slot}", "categoryType": 2, "levels": [
        {"level": level, "requiredCardLevel": required, "stamina": 10, "probabilityPermil": 1000, "triggerId": trigger,
         "skillDetails": [{"efficacyId": effect if slot < 3 else "ef-status_effect_change-target-self-dance_up-dance_boost",
                           "triggerId": ""}]}
        for level, required in ((1, 0), (2, 40))]} for slot in (1, 2, 3)]
    owners = {"characterGroupId": "group-1", "type": 1}
    area = lambda number, quests, condition="": {
        "id": f"area-main-{number:03}", "type": 1, "order": number, "areaGroupId": "main", "questIds": quests,
        "unlockConditionId": condition}
    return {
        "Setting": [{**masters()["Setting"][0], "liveLightFanAmountWeightPermil": 50,
                     "liveMiddleFanAmountWeightPermil": 200, "liveHeavyFanAmountWeightPermil": 500,
                     "liveMinimumGuaranteedAudienceAmount": 10, "questDailyTicketLimitUseCount": 100, "questContestTicketLimitUseCount": 100}],
        "CardLevel": [{"level": index + 1, "requiredExp": str(value)} for index, value in enumerate(
            (0, 40, 100, 180, 290, 440, 640, 900, 1250, 1720, 2490, 3590))]
        + [{"level": level, "requiredExp": str((level - 12) * 1000 + 3590)} for level in range(13, 121)],
        "ManagerLevel": [{"level": level, "requiredExp": str((level - 1) * 10), "maxCardLevel": level + 9}
                         for level in range(1, 100)],
        "Card": [{"id": f"card-{name}-{rarity}", "characterId": "char-" + name, "initialRarity": rarity, "type": 2,
                  "cardParameterId": "param", "cardLevelReleaseId": "release", "vocalRatioPermil": 400,
                  "danceRatioPermil": 320, "visualRatioPermil": 280, "staminaRatioPermil": 1000, "skillId1": "skill-1",
                  "skillId2": "skill-2", "skillId3": "skill-3", "liveAbilityId": "ability-" + name, "stories": []}
                 for name, rarity in (*((name, 3) for name in IDOLS), ("a", 5), ("new", 5))],
        "Character": [{"id": "char-" + name, "defaultCostumeId": f"cos-{name}-day",
                       "defaultLiveCostumeId": f"cos-{name}-live", **owners} for name in (*IDOLS, "new")],
        "Skill": skills,
        "SkillEfficacy": [{"id": effect, "type": 1, "skillTargetId": ""},
                          {"id": "ef-status_effect_change-target-self-dance_up-dance_boost", "type": 1,
                           "skillTargetId": "target-self"},
                          {"id": "ef-dance_boost-1-target-self-10", "type": 1, "skillTargetId": "target-self"}],
        "SkillTrigger": [{"id": trigger, "type": 1}], "SkillTarget": [{"id": "target-self", "type": 1}],
        # Released at card level 30 and trainable from level 40; one kind of bonus for each idol.
        "LiveAbility": [{"id": "ability-" + name, "levels": [
            {"level": 1, "requiredCardLevel": 0, "type": kind, "value": value},
            {"level": 2, "requiredCardLevel": 40, "type": kind, "value": value * 2}]}
            for name, kind, value in (("a", 4, 10), ("b", 7, 5), ("c", 18, 20), ("d", 23, 15), ("e", 25, 500),
                                      ("new", 20, 30))],
        "StaffLevel": [{"parameterType": kind, "level": level, "advantage": (level - 1) * 100}
                       for kind in range(1, 7) for level in (1, 2)],
        "Accessory": [
            {"id": "ac-vocal", "categoryType": 1, "param1Type": 2, "param1Value": 64, "param1Permil": 0,
             "param2Type": 0, "param2Value": 0, "param2Permil": 0, "characterId": "", "characterGroupId": ""},
            {"id": "ac-both", "categoryType": 1, "param1Type": 1, "param1Value": 101, "param1Permil": 0,
             "param2Type": 1, "param2Value": 0, "param2Permil": 55, "characterId": "", "characterGroupId": ""},
            {"id": "ac-mental", "categoryType": 2, "param1Type": 5, "param1Value": 7, "param1Permil": 0,
             "param2Type": 0, "param2Value": 0, "param2Permil": 0, "characterId": "", "characterGroupId": ""},
            {"id": "ac-only-b", "categoryType": 1, "param1Type": 3, "param1Value": 9, "param1Permil": 0,
             "param2Type": 0, "param2Value": 0, "param2Permil": 0, "characterId": "char-b", "characterGroupId": ""}],
        "AreaGroup": [{"id": "main", "order": 1, "areaIds": [f"area-main-{number:03}" for number in range(1, 8)]}],
        "Area": [area(1, list(QUESTS))]
        + [area(number, [f"qt-main-1-{number:03}-01"], "cd-level-8" if number == 5 else "") for number in range(2, 7)]
        + [area(7, ["qt-main-1-007-01", BATTLE])]
        + [{"id": "contest", "type": 2, "questIds": ["contest-1", "contest-2", "contest-3", "contest-over"]},
           {"id": "nowhere", "type": 99, "questIds": ["unknown-1"]}]
        # The special area opens after area 1 until NOW + 2 days. The others open with area 1 and level 8.
        + [{"id": "daily-" + name, "type": 3, "order": order, "questIds": [f"daily-{name}-{number}" for number in stages],
            "dailyLimitCount": 5, "dailyTicketItemType": kind, "dailySpecialTicketItemId": special, "viewConditionId": shown,
            "unlockConditionId": shown} for name, order, stages, kind, special, shown in (
                ("gold", 2, (1, 2, 3), 2001, "", ""), ("film", 3, (1,), 2003, "", ""),
                ("special", 1, (1, 2), 0, "pass-special", "cd-special"))]
        # The tower opens after area 6. The tenth floor is still to come, and the first special tower is over.
        + [{"id": identity, "type": kind, "order": order, "questIds": [f"qt-{identity}-{number:03}" for number in range(1, last + 1)],
            "viewConditionId": shown, "unlockConditionId": opened} for identity, kind, order, last, shown, opened in (
                ("tower", 4, 1, 10, "", ""), ("ex-tower-1", 5, 11, 2, "cd-floor-7", "cd-floor-7"),
                ("ex-tower-2", 5, 10, 6, "cd-floor-7", "cd-floor-8"), ("ex-tower-over", 5, 1, 1, "cd-over", "cd-over"))],
        "Quest": [_quest(1, 1, clearScore="3000"), _quest(1, 2, clearScore="5400"), _quest(1, 3, clearScore="10000")]
        + [_quest(number, 1, unlockConditionId="cd-level-8" if number == 5 else "") for number in range(2, 8)]
        + [{**_quest(7, 1), "id": BATTLE, "clearScore": "0"}] + [{**_quest(1, 1), "id": "unknown-1", "areaId": "nowhere"}]
        # Two songs show at once, the third one after a clear of the second.
        + [_song("1", 2, unlockConditionId="cd-clear-area-main-001"), _song("2", 1, unlockConditionId="cd-clear-area-main-004"),
           _song("3", 3, viewConditionId="cd-contest-2", unlockConditionId="cd-clear-area-main-004"),
           _song("over", 0, viewConditionId="cd-over")]
        + [_daily("gold", 1, unlockConditionId="cd-clear-area-main-001"),
           _daily("gold", 2, viewConditionId="cd-gold-1", unlockConditionId="cd-level-8"),
           _daily("gold", 3, viewConditionId="cd-gold-2", unlockConditionId="cd-level-8"),
           _daily("film", 1, unlockConditionId="cd-level-8", clearRewardId="reward-films",
                  rankCRewardId="rd_auto;gold;;5"), _daily("special", 1), _daily("special", 2)]
        + [_floor("tower", number, viewConditionId="cd-later" if number == 10 else "") for number in range(1, 11)]
        + [_floor("ex-tower-1", number, QuestCharacterAdvantageId="favour-a") for number in (1, 2)]
        + [_floor("ex-tower-2", number, viewConditionId="cd-floor-8") for number in range(1, 7)] + [_floor("ex-tower-over", 1)],
        "QuestCharacterAdvantage": [{"id": "favour-a", "advantagePermil": 1250, "characterIds": ["char-a"]}],
        "Item": masters()["Item"] + [{"id": identity, "type": kind, "value": 1, "salePrice": 0, "description": ""}
                                     for identity, kind in (("pass-gold", 2001), ("pass-film", 2003), ("pass-special", 2006),
                                                            ("pass-older", 2006), ("film-1", 10), ("film-2", 10),
                                                            ("pass-score", 2004), ("extra", 10))],
        "QuestContestRankingSeason": [{"id": f"season-{number}", "startTime": str(start)}
                                      for number, start in ((1, 1000), (2, NOW - 30 * DAY), (3, NOW + 30 * DAY))],
        "Condition": [
            {"id": "cd-special", "settings": [{"term": {"nowAfter": str(NOW - 1000), "nowBefore": str(NOW + 2 * DAY)},
                                               "satisfyCondition": {"conditionId": "cd-clear-area-main-001"}}]},
            {"id": "cd-over", "settings": [{"term": {"nowAfter": "1", "nowBefore": str(NOW - DAY)}}]},
            {"id": "cd-contest-2", "settings": [{"clearQuest": {"questId": "contest-2"}}]},
            {"id": "cd-later", "settings": [{"term": {"nowAfter": str(NOW + 9 * DAY), "nowBefore": "0"}}]},
            *({"id": f"cd-{name}", "settings": [{"clearQuest": {"questId": f"qt-tower-{number:03}"}}]}
              for name, number in (("floor-7", 7), ("floor-8", 8), ("function_lock-quest-sub-tower", 7))),
            *({"id": f"cd-gold-{number}", "settings": [{"clearQuest": {"questId": f"daily-gold-{number}"}}]}
              for number in (1, 2)),
            {"id": "cd-level-8", "settings": [{"managerLevel": {"levelGte": 8, "levelLte": 0}}]},
                      # The real FunctionLock table ends in these two for area 2.
                      {**_condition(2), "id": "cd-function_lock-photo_expression_shooting"},
                      {**_condition(2), "id": "cd-photo_panorama_music-start"},
                      *(_condition(number) for number in range(1, 8))],
        "Tutorial": [{"type": kind, "stepInfo": [{"step": step} for step in range(1, last + 1)]}
                     for kind, last in ((2, 1), (4, 1), (6, 2), (8, 2), (9, 2), (12, 1), (16, 1), (46, 1), (48, 1))],
        "Reward": [{"id": "reward-1", "resources": [
            {**pieces, "amount": 290}, {"resourceType": 8, "resourceId": "", "amount": 500},
            {"resourceType": 15, "resourceId": "", "amount": 50},
            {"resourceType": 3, "resourceId": "ac-vocal", "amount": 1}]}]
        + [{"id": f"reward-{number}", "resources": [{**pieces, "amount": number}]} for number in (2, 3, 4, 5, 7)]
        + [{"id": "reward-6", "resources": [{"resourceType": 22, "resourceId": "", "amount": 100}]},
           {"id": "reward-floor", "resources": [{"resourceType": 22, "resourceId": "", "amount": 10},
                                                {"resourceType": 8, "resourceId": "gold", "amount": 100}]},
           {"id": "reward-contest", "resources": [{"resourceType": 8, "resourceId": "", "amount": 60}, {**pieces, "amount": 3},
                                                  {"resourceType": 1, "resourceId": "extra", "amount": 0}]},
           {"id": "reward-films", "resources": [{"resourceType": 1, "resourceId": identity, "amount": 0}
                                                for identity in ("film-1", "film-2")]}],
        "Music": [{"id": f"music-{number}", "comboAdvantageId": "combo"} for number in (1, 2, 3)],
        "MusicMasteryLevel": [{"level": 1, "requiredMasteryPoint": 0}, {"level": 2, "requiredMasteryPoint": 1},
                              {"level": 3, "requiredMasteryPoint": 4}],
        "MusicMasteryReward": [{"musicId": f"music-{number}", "characterId": "char-" + name,
                                "musicMasteryRewardSetId": "set"} for number in (1, 2, 3) for name in "abcd"],
        "MusicMasteryRewardSet": [{"id": "set", "level": 2, "rewardId": "rd_auto;stone;;10"},
                                  {"id": "set", "level": 3, "rewardId": "rd_auto;stone;;10"}],
        "MusicChartPattern": [{"id": f"chart-{song}-{chart}", "number": number, "type": 1, "position": 0}
                              for song in (1, 2, 3) for chart in ("001", "002") for number in range(1, 4)],
        "Stage": [{"id": "stage"}], "QuestPressure": [{"id": "pressure", "weightPermil": 1}],
        "QuestAudienceAdvantage": [{"id": "audience", "audienceAmount": 0, "advantagePermil": 1000}],
        "ComboAdvantage": [{"id": "combo", "comboCount": 0, "advantagePermil": 1000}],
        "QuestStaminaConsumption": [{"remainStaminaRatioPercent": 100, "skillTargetParameterWeightPermil": 1000}],
    }


def decode(schema, name, raw):
    """Parse one base64 protobuf entry of the prepared engine input."""
    return message_factory.GetMessageClass(schema.pool.FindMessageTypeByName(name)).FromString(base64.b64decode(raw))


def performer(schema, prepared):
    return decode(schema, "api.LiveUserInfo", prepared["proto"]["UserInfo"][0])


class Calculator:
    """Return a consistent timeline of the prepared unit with a chosen score, and one for its rival."""

    def __init__(self, schema):
        self.schema, self.calls, self.mutation = schema, [], None
        self.score, self.rival, self.audience = 5000, 4000, 20  # Both scores, and the audience of each card.

    def simulate(self, prepared):
        self.calls.append(prepared)
        result = self.schema.response_type(START)().result
        goal = decode(self.schema, "master.Quest", prepared["proto"]["Quest"][0]).clearScore
        sides = prepared["proto"]["UserInfo"]
        result.cleared = self.score >= goal if len(sides) == 1 else self.score > self.rival
        result.preChart.SetInParent()
        result.charts.add(number=1)
        for side, score in zip(sides, (self.score, self.rival)):
            user = result.userInfos.add()
            user.CopyFrom(decode(self.schema, "api.LiveUserInfo", side))
            for card in user.userDeck.cards:
                card.audienceAmount = self.audience
                share = score // 5 + (score % 5 if card.index % 5 == 1 else 0)
                user.userResult.cardResults.add(cardId=card.cardId, totalScore=share)
            user.userResult.score = score
        if self.mutation:
            self.mutation(result)
        return result.SerializeToString()


def unit_account(snapshot):
    snapshot.user.name = "Local manager"
    snapshot.userPublic.publicUserId, snapshot.userPublic.serverUserId = "public-id", "server-id"
    snapshot.decks.add(number=1, name="Saved unit")
    for index, name in enumerate(IDOLS, 1):
        snapshot.deckPositions.add(number=1, position=index, cardId=f"card-{name}-3")
        snapshot.characters[index - 1].lightFanAmount = 100 + index
    for card in snapshot.cards:
        card.lastEnhanceTime = 456
        card.MergeFromString(UNKNOWN)
    snapshot.items.add(itemId="item-card_enhance", amount=100)
    snapshot.items.add(itemId="unrelated", amount=42)
    snapshot.points.add(pointType=1, amount=7)
    snapshot.balance.freeBalance, snapshot.balance.paidBalance = 100, 17
    snapshot.totalCount.pointGoldAmount = 8


@pytest.fixture
def schema():
    return real_schema()


@pytest.fixture
def game(tmp_path, monkeypatch):
    """The account, its provider and everything around it that tests read or damage."""
    monkeypatch.setattr(live_prepare, "require_master_cohort", lambda *_: None)
    monkeypatch.setattr(live_opponents, "_UNITS", RIVAL)
    monkeypatch.setattr(live_opponents, "_TOWER_UNITS", TOWER_RIVAL)
    kit = Kit(tmp_path, tables=tables(), edit=unit_account, now=NOW)
    kit.state.mutate_snapshot("player", kit.schema.fingerprint, lambda raw: raw, setting_info=b"opaque-settings")
    engine = Calculator(kit.schema)
    rows = {path.stem: json.loads(path.read_text()) for path in kit.master.glob("*.json")}
    result = SimpleNamespace(kit=kit, state=kit.state, schema=kit.schema, master=kit.master, rows=rows, engine=engine,
                             token=kit.state.login("player")[0])
    result.provider = provider(result, engine)
    return result


def provider(game, engine=None, state=None):
    """The handler as Application creates it, optionally over another database."""
    kit = game.kit
    if state is not None:
        kit.state = state
    kit.reopen()
    game.state, kit.context.live_engine = kit.state, engine
    return MainLives(kit.schema, kit.state, "player", kit.master, engine, True, features=kit.context)


def call(game, identity="1", **values):
    fields = {"questId": QUEST, "deckNumber": 1, "playCount": 1, "buddyDeckName": "Saved unit", **values}
    raw = game.schema.request_type(START)(**fields).SerializeToString()
    return game.schema.response_type(START).FromString(game.provider.handle(START, raw, identity))


def current(game):
    return game.schema.response_type(USER).FromString(game.state.snapshot("player")[0])


def change(game, edit):
    """Edit the stored account by hand and restore the fields that follow from it."""
    def apply(raw):
        snapshot = game.schema.response_type(USER).FromString(raw)
        edit(snapshot)
        return snapshot.SerializeToString()
    game.state.mutate_snapshot("player", game.schema.fingerprint, apply)


def grow(game, level, *cards, **stored):
    """Set the stored growth of cards, by default of the unit, and reproject them."""
    projector = game.kit.context.cards
    def edit(snapshot):
        for card in snapshot.cards:
            if card.cardId in (cards or [f"card-{name}-3" for name in IDOLS]):
                card.totalExp = projector.levels[level]
                for name, value in stored.items():
                    setattr(card, name, value)
                projector.apply(card, snapshot.user.cardSupportLevel)
    change(game, edit)


def dump(game):
    return game.kit.dump()


def rewrite(game, table):
    """Install the edited rows of one table and forget every cached master."""
    (game.master / (table + ".json")).write_text(json.dumps(game.rows[table]))
    game.provider = provider(game, game.provider.engine)


def restart(game):
    """Another server process without an engine: only stored replies can answer."""
    game.provider = provider(game, state=State(game.state.path))
