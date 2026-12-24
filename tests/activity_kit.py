"""Small masters for the three jobs, and one account that has cleared some areas. Not a test module.

The levels, their names and their areas come from the embedded original tables. Everything else is hand-written.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from feature_kit import NOON, USER, Kit, assert_reply_covers_changes, masters, schema
from idoly_local.application import Application
from idoly_local.catalog import FixtureStore
from idoly_local.runtime_facts import RuntimeFacts
from idoly_local.state import State

IDOLS = ("char-a", "char-b", "char-c")
COINS = 2_000_000
ACTIVITY = "/api.Activity/"
LOGIN, HOME = "/api.Home/Login", "/api.Home/Enter"
HOURGLASS, WATCH, LONG_WATCH = "item-act_refresh_shorten", "item-act_promotion_shorten", "item-act_promotion_shorten-sp"
JELLY, CANDY, SWEETS, FEVER = "item-act_speed_up", "item-act_cheer_point_up", "item-act_fan-reward-up", "item-act_super_mode"
# identity: (type, value)
ITEMS = {HOURGLASS: (1001, 120), WATCH: (1002, 120), LONG_WATCH: (1008, 600), FEVER: (1003, 4000), JELLY: (1004, 1000),
         CANDY: (1005, 1000), SWEETS: (1006, 10000), "item-gacha_ticket_piece-area-01": (10, 1),
         "item-gacha_ticket_piece-area-02": (10, 1), "item-gacha_ticket_piece": (10, 1), "item-quest_contest_ticket": (2004, 1),
         "item-photo_shooting-01": (11, 1), "item-photo_ink-basic-01": (15, 1), "item-accessory_limit_break-01": (14, 1)}
OUTFITS = {"day": "casl", "live": "idol", "star": "mizg"}  # The accounts of the kit own the first two.


def job_tables() -> dict[str, list]:
    """The rows that the jobs need besides those of ``feature_kit.masters``."""
    rows = masters()
    areas = range(1, 126)
    rows["Setting"][0] |= {
        "characterSecondToRecover": 30, "activityRefreshOverflowLimitCoefficientPermil": 1500,
        "secondsPerActivityPromotionStep": 10, "activityPromotionFetchStepsSize": 10, "secondsPerActivityFanEventStep": 5,
        "secondsPerActivityFanEventBackgroundStep": 25, "activityFanEventFetchStepsSize": 10,
        "activityFanEventIntermediatePointCoefficientPermil": 850, "activityFanEventCheerEffectValuePermil": 4000,
        "activityFanEventRequiredCheerPoint": 100, "liveLightFanAmountWeightPermil": 50,
        "liveMiddleFanAmountWeightPermil": 200, "liveHeavyFanAmountWeightPermil": 500,
        "liveMinimumGuaranteedAudienceAmount": 10, "tutorialActivityPromotionCharacterIds": list(IDOLS),
        "tutorialActivityPromotionRewardGold": 720, "tutorialActivityPromotionRewardCardEnhanceItem": 2880,
        "tutorialActivityPromotionRewardFanAmount": 10, "tutorialActivityPromotionRewardManagerExp": 0,
        "tutorialActivityPromotionRewardActivityExp": 10, "tutorialActivityPromotionRewardCharacterActivityExp": 10,
        "tutorialActivityFanEventCharacterIds": list(IDOLS), "PhotoRecipeLimit": 400,
        "tutorialActivityFanEventCostumeIds": [f"cos-{idol[5:]}-live" for idol in IDOLS]}
    accessories = [f"ac-{slot}-{name}-{number:02}" for slot, names in ((1, ("dance", "vocal", "visual")),
                                                                      (2, ("stamina", "mental", "technique")))
                   for name in names for number in range(1, 6)]
    return {
        "Setting": rows["Setting"],
        "Character": rows["Character"] + [{"id": "char-guest", "type": 2, "defaultCostumeId": "", "defaultLiveCostumeId": ""}],
        "Costume": [{**row, "costumeTypeId": OUTFITS[row["id"].split("-")[2]], "order": 1} for row in rows["Costume"]],
        "CharacterActivityLevel": [{"level": level, "maxStamina": 724 + 76 * level, "baseActivityPoint": 98 + 2 * level,
                                    "requiredExp": 300 * level * (level - 1)} for level in range(1, 21)],
        "Item": rows["Item"] + [{"id": identity, "type": kind, "value": value, "salePrice": 0, "description": ""}
                                for identity, (kind, value) in ITEMS.items()],
        "Accessory": rows["Accessory"] + [{"id": identity, "categoryType": 1, "rarity": 1} for identity in accessories],
        "Area": [{"id": f"area-main-{number:03}", "type": 1, "order": number, "questIds": [f"q-{number:03}"],
                  "areaGroupId": "group"} for number in areas],
        "Quest": [{"id": f"q-{number:03}", "areaId": f"area-main-{number:03}"} for number in areas],
        "Condition": [{"id": f"cd-clear-area-main-{number:03}", "settings": [
            {"clearArea": {"areaId": f"area-main-{number:03}"}}]} for number in areas],
        "ManagerLevel": [{"level": level, "requiredExp": str((level - 1) * 1_000), "maxCardLevel": level * 10}
                         for level in range(1, 200)],
        "Tutorial": [{"type": kind, "stepInfo": [{"step": step} for step in steps]}
                     for kind, steps in ((1, (150,)), (3, (1,)), (4, (1,)), (5, (1,)))],
        "ActivityAbility": [{"id": f"yell-{kind}", "levels": [{"level": 1, "requiredItemAmount": 0, "requiredCardLevel": 0,
                                                              "type": kind, "value": 100, "targetId": ""}]}
                            for kind in (1, 1002, 2001, 2002, 2003, 3001)],
        "Reward": rows["Reward"] + [{"id": identity, "resources": [
            {"resourceType": kind, "resourceId": name, "amount": amount} for kind, name, amount in entries]}
            for identity, entries in _rewards(accessories)],
    }


def _rewards(accessories):
    """The pools of the promotion levels 1 to 7 and the fixed rewards of the first fan events."""
    for level in range(1, 8):
        yield f"rd-act-pro-01-{level:02}-1", [(3, name, 0) for name in accessories] + [(1, "item-photo_shooting-01", 0)]
        yield f"rd-act-pro-01-{level:02}-2", [(1, "item-gacha_ticket_piece-area-01", 1)]
    for job, level, tickets in (("01", 1, 21), ("01", 2, 21), ("01", 3, 21), ("02", 1, 21), ("03", 1, 21)):
        yield f"rd-act-fan-{job}-lv{level}", [
            (1, "item-card_enhance", 0), (1, "item-card_skill", 0), (1, "item-gacha_ticket_piece-area-02", tickets),
            (1, "item-quest_contest_ticket", 1)] + ([(1, "item-gacha_ticket_piece", 2)] if job == "01" else [])


def clear(snapshot, areas):
    """Clear the main areas up to this one."""
    done = {row.areaId for row in snapshot.areas}
    for number in range(1, areas + 1):
        if f"area-main-{number:03}" not in done:
            snapshot.areas.add(areaId=f"area-main-{number:03}", clearQuestCount=1)


class JobKit(Kit):
    """A local account with coins, items and rested idols of job level 1; every request is checked for lost rows."""

    def __init__(self, tmp_path, areas=9, edit=None, **options):
        def start(snapshot):
            clear(snapshot, areas)
            snapshot.points.add(pointType=1, amount=COINS)
            for identity in ITEMS:
                snapshot.items.add(itemId=identity, amount=10)
            for row in snapshot.characters:
                row.activityStamina, row.staminaUpdatedTime = 800, NOON
            if edit is not None:
                edit(snapshot)

        rows = job_tables() | options.pop("tables", {})
        rows["Setting"][0]["goldLimit"] = str(10 ** 12)
        super().__init__(tmp_path, tables=rows, edit=start, **options)
        self.requests = 0

    def ask(self, name, request_id=None, **fields):
        """A request of the game with a new identity. Every changed row must be in the reply."""
        self.requests += 1
        before = self.snapshot()
        path = name if name.startswith("/") else ACTIVITY + name
        reply = self.rpc(path, request_id or str(self.requests), **fields)
        assert_reply_covers_changes(before, self.snapshot(), reply)
        return reply

    def home(self):
        home = self.schema.response_type(HOME)()
        return self.schema.response_type(HOME).FromString(self.routes.fill_home(home.SerializeToString()))

    def login(self):
        return self.mutate(lambda tx: [feature.on_login(tx, None) for feature in self.context.features
                                       if type(feature).__name__ == "Activities"], path=LOGIN)

    def idol(self, name="char-a"):
        return next(row for row in self.snapshot().characters if row.characterId == name)

    def coins(self):
        return next(row.amount for row in self.snapshot().points if row.pointType == 1)

    def item(self, identity):
        return sum(row.amount for row in self.snapshot().items if row.itemId == identity)

    def badge(self):
        return next(((row.valid, row.startTime) for row in self.snapshot().notifications if row.notificationType == 1), None)


def dressed(idols=IDOLS, outfit="day", hair=None):
    """The three parallel lists of a start request."""
    return {"characterIds": list(idols), "costumeIds": [f"cos-{idol[5:]}-{outfit}" for idol in idols],
            "hairIds": [f"hair-{idol[5:]}-{hair or outfit}" for idol in idols]}


class Original(Kit):
    """The whole server on the original masters, with a new account, a locally provided official one or a saved one."""

    def __init__(self, root, *, official=None, language="ja", now=NOON):
        folder = os.environ.get("IDOLY_TEST_MASTER_DIR")
        if not folder:
            pytest.skip("Set IDOLY_TEST_MASTER_DIR to a current master-json directory")
        from idoly_local.gameplay import seed_starter_profile
        self.schema, self.now, self.master, self.media_mode, self.count = schema(), now, Path(folder), False, 0
        self.root, self.state, self.runtime = root, State(root / "state.db"), RuntimeFacts(language=language)
        if official is None and self.state.snapshot("player") is None:
            seed_starter_profile(self.state, self.schema, "player", self.master)
        elif official is not None:
            self.state.save_snapshot("player", official, self.schema.fingerprint, starter_version=0)
        self.restart()

    def restart(self):
        self.app = Application(self.schema, self.state, FixtureStore(self.root / "none", self.schema), "player",
                               master_dir=self.master, runtime=self.runtime)
        self.context = self.app.features.context
        self.context.now_ms = lambda: self.now

    def ask(self, name, request_id=None, **fields):
        self.count += 1
        before = self.snapshot()
        reply = self.send(self.app, name if name.startswith("/") else ACTIVITY + name, request_id or str(self.count), **fields)
        assert_reply_covers_changes(before, self.snapshot(), reply)
        return reply

    def edit(self, change):
        self.context.mutate(LOGIN, b"", change)

    def clear(self, areas):
        rows = self.context.catalog.ids("Area")

        def change(tx):
            for number in range(1, areas + 1):
                identity = f"area-main-{number:03}"
                row = next((row for row in tx.snapshot.areas if row.areaId == identity), None)
                row = row if row is not None else tx.snapshot.areas.add(areaId=identity)
                row.clearQuestCount = len(rows[identity]["questIds"])
        self.edit(change)

    def outfits(self, idols, stage):
        """An owned outfit that fits the place for each idol, or the one that the game lends."""
        costumes, snapshot = self.context.catalog.ids("Costume"), self.snapshot()
        place = self.context.catalog.ids("ActivityPerformance")[stage]
        result = {"characterIds": list(idols), "costumeIds": [], "hairIds": []}
        for idol in idols:
            found = next((row.costumeId for row in snapshot.costumes if costumes[row.costumeId]["characterId"] == idol
                          and costumes[row.costumeId]["costumeTypeId"] in place["costumeTypeIds"]), None)
            found = found or min((row for row in costumes.values() if row["characterId"] == idol
                                  and row["costumeTypeId"] == place["forceCostumeTypeId"]), key=lambda row: row["order"])["id"]
            result["costumeIds"].append(found)
            result["hairIds"].append(costumes[found]["defaultHairId"])
        return result


def official_accounts() -> list[bytes]:
    """The locally provided User.Get captures that already hold jobs."""
    folder = os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not folder:
        pytest.skip("Set IDOLY_OFFICIAL_USER_GET_DIR to check official accounts")
    captures = [path.read_bytes() for path in sorted(Path(folder).glob("*.bin"))]
    kind = schema().response_type(USER)
    return [raw for raw in captures if any(row.inActivity for row in kind.FromString(raw).characters)]
