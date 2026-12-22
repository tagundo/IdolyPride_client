"""Weak cards borrow a level, and a renewed contract returns exactly what the game shows."""
import itertools
import os
from pathlib import Path

import pytest

from feature_kit import HOUR, NOON, UNKNOWN, USER, Kit, assert_reply_covers_changes, masters, schema
from idoly_local.card_support import CardSupport
from idoly_local.restored_master_data import MASTER_VERSION
from idoly_local.rpc import RpcCode

RELEASE, SET, REMOVE, RESET = ("/api.Card/" + name for name in (
    "ReleaseSupport", "SetSupport", "RemoveSupport", "Reset"))
ENHANCE, SKILL, LOGIN = "/api.Card/Enhance", "/api.Card/SkillEnhance", "/api.Home/Login"
POINT, PIECE, SKILL_POWDER, YELL_POWDER, RANK_PIECE = (
    "item-card_support_release", "item-card_enhance", "item-card_skill", "item-card_ability", "item-card_rank")
WEAK, SPARE = "card-a-3", "card-a-5"
TRAINERS = ("card-b-3", "card-c-3", "card-d-3", "card-e-3", "card-new-5")
REQUESTS = itertools.count(1_000)
FIELDS = tuple("skillLevel" + slot for slot in "1234") + ("liveAbilityLevel", "activityAbilityLevel")


def tables():
    rows = masters()
    rows["Setting"][0] |= {"cardSupportRemovableMinutes": 720, "cardResetStoneAmount": 50, "cardSupportLevelLimit": 60}
    rows["LiveAbility"][0]["levels"][1]["requiredCardLevel"] = 40
    rows["Item"].append({"id": POINT, "type": 12, "value": 1, "salePrice": 0, "description": ""})
    return {name: rows[name] for name in ("Setting", "LiveAbility", "Item")} | {
        "CardSupportRelease": [{"count": count, "itemId": POINT, "itemAmount": count * 100, "stoneAmount": count * 10}
                               for count in (1, 2)],
        "FunctionLock": [{"type": kind, "unlockConditionId": "cd-open"} for kind in (11, 15)] + [
            {"type": 29, "unlockConditionId": "cd-rank"}],
        "Condition": [{"id": "cd-open", "settings": [{"clearArea": {"areaId": "area-main-001"}}]},
                      {"id": "cd-rank", "settings": [{"managerLevel": {"levelGte": 25, "levelLte": 0}}]}]}


def stand(tx, identity, level, stars=6, rank=0, **stored):
    """Give a card its stored facts; everything else follows from them."""
    row = next((row for row in tx.snapshot.cards if row.cardId == identity), None)
    if row is None:
        row = tx.snapshot.cards.add(cardId=identity, obtainedTime=1)
    cards = tx.context.cards
    row.totalExp, row.rarityTotalExp, row.rankTotalExp = (level - 1) * 100, cards.rarities[stars], cards.ranks[rank]
    for name, value in stored.items():
        setattr(row, name, value)
    cards.apply(row, tx.snapshot.user.cardSupportLevel)
    return row


def cleared(snapshot):
    snapshot.areas.add(areaId="area-main-001", clearQuestCount=2)


def rich(snapshot):
    """Area 1 is clear, which opens both functions here."""
    cleared(snapshot)
    snapshot.user.managerLevel, snapshot.user.managerExp = 25, 24_000
    snapshot.balance.freeBalance, snapshot.balance.paidBalance = 200, 999
    for identity, amount in ((POINT, 250), (PIECE, 50_000), (SKILL_POWDER, 5_000), (YELL_POWDER, 500), (RANK_PIECE, 100)):
        snapshot.items.add(itemId=identity, amount=amount)


@pytest.fixture
def kit(tmp_path):
    """Five trainers from level 42 to 50, one weak card, and three open slots."""
    kit = Kit(tmp_path, tables=tables(), edit=rich)

    def grow(tx):
        for index, identity in enumerate(TRAINERS):
            stand(tx, identity, 42 + index * 2, lastEnhanceTime=index)
        tx.snapshot.user.cardSupportMaxNumber, tx.snapshot.user.cardSupportLevel = 0, 0
    kit.mutate(grow)
    return kit


def card(kit, identity=WEAK):
    return next(row for row in kit.snapshot().cards if row.cardId == identity)


def slots(kit):
    return {row.number: (row.cardId, row.removableTime) for row in kit.snapshot().cardSupports}


def stock(message, identity):
    return sum(row.amount for row in message.items if row.itemId == identity)


def act(kit, path, request_id=None, **fields):
    """Send one request; the reply must show every change and leave every card valid."""
    before = kit.snapshot()
    reply = kit.rpc(path, request_id=request_id or str(next(REQUESTS)), **fields)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    for row in after.cards:
        assert kit.context.cards.differences(row, after.user.cardSupportLevel) == {}
    assert after.balance.paidBalance == before.balance.paidBalance
    return reply


def returned(reply, before, after):
    """The rewards of a reply, which must also be what the inventory gained."""
    rewards = {row.resourceId: row.amount for row in reply.rewards}
    assert len(rewards) == len(reply.rewards) and all(row.resourceType == 1 and row.amount for row in reply.rewards)
    assert {name: stock(after, name) - stock(before, name) for name in rewards} == rewards
    return rewards


# Slots

def test_the_first_slots_and_the_assist_level_come_with_the_function(tmp_path):
    kit = Kit(tmp_path, tables=tables(), edit=lambda snapshot: None)
    for level, identity in enumerate(TRAINERS, 30):
        kit.mutate(lambda tx, level=level, identity=identity: stand(tx, identity, level) and None, path=LOGIN)
    before = kit.snapshot()
    assert (before.user.cardSupportMaxNumber, before.user.cardSupportLevel) == (0, 0)
    reply = kit.mutate(lambda tx: (cleared(tx.snapshot), tx.touch(*tx.snapshot.areas)), path=LOGIN)
    user = kit.snapshot().user
    assert (user.cardSupportMaxNumber, user.cardSupportReleaseCount, user.cardSupportLevel) == (3, 0, 30)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    saved = kit.dump()
    kit.mutate(lambda tx: None, path=LOGIN)
    assert kit.dump() == saved


def test_an_account_with_its_own_slots_keeps_them(tmp_path):
    def official(snapshot):
        cleared(snapshot)
        user = snapshot.user
        user.cardSupportMaxNumber, user.cardSupportReleaseCount, user.cardSupportLevel = 12, 9, 28
    kit = Kit(tmp_path, tables=tables(), edit=official, starter_version=0)
    saved = kit.snapshot().user
    kit.mutate(lambda tx: None, path=LOGIN)
    assert kit.snapshot().user == saved


def test_the_first_action_after_an_update_can_buy_a_slot(tmp_path):
    kit = Kit(tmp_path, tables=tables(), edit=rich)  # Area 1 is clear, but no slot was ever saved.
    act(kit, RELEASE)
    assert (kit.snapshot().user.cardSupportReleaseCount, kit.snapshot().user.cardSupportMaxNumber) == (1, 4)


def test_a_slot_costs_points_or_free_stones_and_opens_once(kit):
    act(kit, RELEASE, request_id="1")
    user = kit.snapshot().user
    assert (user.cardSupportReleaseCount, user.cardSupportMaxNumber, stock(kit.snapshot(), POINT)) == (1, 4, 150)
    raw = kit.dump()
    assert kit.rpc(RELEASE, request_id="1").commonResponse.updatedData.user == user and kit.dump() == raw
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, RELEASE, request_id="1", useStone=True)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, RELEASE)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RELEASE, request_id="2")  # The second slot costs 200 points.
    act(kit, RELEASE, request_id="3", useStone=True)
    after = kit.snapshot()
    assert (after.user.cardSupportReleaseCount, after.user.cardSupportMaxNumber) == (2, 5)
    assert (after.balance.freeBalance, after.balance.paidBalance, stock(after, POINT)) == (180, 999, 150)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RELEASE, request_id="4", useStone=True)
    assert after.SerializeToString().endswith(UNKNOWN)


def test_paid_stones_never_pay(kit):
    kit.mutate(lambda tx: setattr(tx.snapshot.balance, "freeBalance", 9))
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RELEASE, request_id="1", useStone=True)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RESET, request_id="2", cardId="card-b-3")


def test_everything_waits_for_its_area(tmp_path):
    def locked(snapshot):
        rich(snapshot)
        del snapshot.areas[:]
        snapshot.user.cardSupportMaxNumber, snapshot.user.cardSupportLevel = 3, 40
    kit = Kit(tmp_path, tables=tables(), edit=locked)
    kit.mutate(lambda tx: stand(tx, "card-b-3", 30) and None)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RELEASE, request_id="1")
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SET, number=1, cardId=WEAK)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RESET, request_id="2", cardId="card-b-3")


# Assist

def test_an_assisted_card_stands_at_the_lowest_level_of_the_five_trainers(kit):
    reply = act(kit, SET, number=2, cardId=WEAK)
    row = card(kit)
    assert (row.supported, row.level, row.baseLevel, row.totalExp) == (True, 42, 1, 0)
    assert (row.skillId2, row.liveAbilityId, row.baseSkillId2) == ("skill-2", "live-ability", "")
    assert slots(kit) == {2: (WEAK, NOON + 12 * HOUR)}
    assert [(entry.number, entry.cardId) for entry in reply.commonResponse.updatedData.cardSupports] == [(2, WEAK)]
    # A resent request answers with the same rows and does not start the twelve hours again.
    kit.now += HOUR
    raw = kit.dump()
    again = kit.rpc(SET, number=2, cardId=WEAK).commonResponse.updatedData
    assert again == reply.commonResponse.updatedData and kit.dump() == raw
    kit.reopen()
    assert slots(kit) == {2: (WEAK, NOON + 12 * HOUR)}


def test_only_a_card_that_the_game_offers_can_take_a_free_slot(kit):
    kit.mutate(lambda tx: stand(tx, SPARE, 20) and None)
    for number, identity, code in ((0, WEAK, RpcCode.INVALID_ARGUMENT), (4, WEAK, RpcCode.INVALID_ARGUMENT),
                                   (1, "card-new-3", RpcCode.INVALID_ARGUMENT), (1, "", RpcCode.INVALID_ARGUMENT),
                                   (1, TRAINERS[0], RpcCode.FAILED_PRECONDITION),
                                   (1, TRAINERS[-1], RpcCode.FAILED_PRECONDITION)):
        kit.refused(code, kit.rpc, SET, number=number, cardId=identity)
    act(kit, SET, number=1, cardId=WEAK)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SET, number=1, cardId=SPARE)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SET, number=3, cardId=WEAK)
    act(kit, SET, number=3, cardId=SPARE)
    assert {number: identity for number, (identity, _time) in slots(kit).items()} == {1: WEAK, 3: SPARE}


def test_a_card_at_the_assist_level_is_not_offered_and_a_tie_does_not_make_a_trainer(kit):
    kit.mutate(lambda tx: stand(tx, WEAK, 42, lastEnhanceTime=99) and None)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SET, number=1, cardId=WEAK)

    def fall(tx):
        # After a renewal the assist level stays above the trainers, and three cards tie for the fifth place.
        for identity in (WEAK, TRAINERS[0], SPARE):
            stand(tx, identity, 10, lastEnhanceTime=0)
        for identity in TRAINERS[1:]:
            stand(tx, identity, 20)
    kit.mutate(fall)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SET, number=1, cardId=TRAINERS[1])
    for number, identity in enumerate((WEAK, TRAINERS[0], SPARE), 1):
        act(kit, SET, number=number, cardId=identity)
        assert card(kit, identity).level == 42

    def earlier(tx):
        del tx.snapshot.cardSupports[:]
        for identity, time in ((WEAK, 1), (TRAINERS[0], 2), (SPARE, 3)):
            stand(tx, identity, 10, lastEnhanceTime=time, supported=False)
    kit.mutate(earlier)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SET, number=1, cardId=WEAK)  # The first to reach it trains.
    act(kit, SET, number=1, cardId=SPARE)


def test_assisted_cards_follow_the_trainers_up_and_cannot_be_enhanced(kit):
    act(kit, SET, number=1, cardId=WEAK)
    act(kit, ENHANCE, cardId=TRAINERS[0], level=60)
    assert (kit.snapshot().user.cardSupportLevel, card(kit).level, card(kit).baseLevel) == (44, 44, 1)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, ENHANCE, cardId=WEAK, level=2)


def test_a_card_stays_for_twelve_hours_and_leaves_an_empty_slot(kit):
    act(kit, SET, number=1, cardId=WEAK)
    kit.now += 12 * HOUR - 1
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, REMOVE, request_id="1", number=1)
    kit.now += 1
    before = card(kit)
    reply = act(kit, REMOVE, request_id="1", number=1)
    row = card(kit)
    assert not row.supported and (row.level, row.skillId2) == (1, "") and not reply.rewards
    assert slots(kit) == {1: ("", 0)}
    assert [(entry.number, entry.cardId) for entry in reply.commonResponse.updatedData.cardSupports] == [(1, "")]
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, REMOVE, request_id="2", number=1)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, REMOVE, request_id="3", number=2)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, REMOVE, number=1)
    # The slot can be used again at once, and a late copy of the old request does not empty it.
    act(kit, SET, number=1, cardId=WEAK)
    assert card(kit) == before and slots(kit) == {1: (WEAK, kit.now + 12 * HOUR)}
    raw = kit.dump()
    kit.reopen()
    assert kit.rpc(REMOVE, request_id="1", number=1) == reply and kit.dump() == raw


def test_skills_that_the_own_level_does_not_allow_come_back_as_powder(kit):
    """Skill 1 needs card level 40 and 60, the ability 40; the own level is 41."""
    kit.mutate(lambda tx: [stand(tx, WEAK, 41), stand(tx, SPARE, 1)] and None)
    act(kit, SET, number=1, cardId=WEAK)
    act(kit, ENHANCE, cardId=TRAINERS[0], level=70)
    for trainer in TRAINERS[1:]:
        act(kit, ENHANCE, cardId=trainer, level=60)
    # The limit of level assist in this master is 60.
    assert kit.snapshot().user.cardSupportLevel == 60 == card(kit).level
    act(kit, SKILL, cardId=WEAK, skillId="skill-1")
    act(kit, SKILL, cardId=WEAK, skillId="skill-1")
    act(kit, SKILL, cardId=WEAK, skillId="skill-2")
    act(kit, "/api.Card/LiveAbilityEnhance", cardId=WEAK, abilityId="live-ability")
    row = card(kit)
    assert (row.skillLevel1, row.skillLevel2, row.liveAbilityLevel) == (3, 2, 2)
    assert (row.baseSkillLevel1, row.baseSkillLevel2, row.baseLiveAbilityLevel) == (2, 1, 2)
    kit.now += 12 * HOUR
    before = kit.snapshot()
    reply = act(kit, REMOVE, number=1)
    after, row = kit.snapshot(), card(kit)
    # Level 3 of skill 1 cost 300 and level 2 of skill 2 cost 200; the ability may stay.
    assert returned(reply, before, after) == {SKILL_POWDER: 500}
    assert (row.skillLevel1, row.skillLevel2, row.liveAbilityLevel, row.level) == (2, 1, 2, 41)
    # A second visit does not find the levels that were paid back.
    act(kit, SET, number=1, cardId=WEAK)
    assert (card(kit).skillLevel1, card(kit).skillLevel2) == (2, 1)
    kit.now += 12 * HOUR
    assert not act(kit, REMOVE, number=1).rewards


# Contract renewal

def test_a_renewed_card_returns_everything_but_its_stars(kit):
    def grown(tx):
        row = stand(tx, SPARE, 100, rank=2, skillLevel1=3, skillLevel2=2, skillLevel3=2, liveAbilityLevel=2,
                    lastEnhanceTime=77)
        row.totalExp += 30  # Lives leave EXP between two levels.
        tx.snapshot.stories.add(storyId="st-card-a-3", statusType=2)
        tx.snapshot.decks.add(number=1, name="unit")
        tx.snapshot.deckPositions.add(number=1, position=1, cardId=SPARE, photoIds=["p1", "p2", "p3"])
    kit.mutate(grown)
    before = kit.snapshot()
    reply = act(kit, RESET, request_id="1", cardId=SPARE)
    after, row = kit.snapshot(), card(kit, SPARE)
    assert returned(reply, before, after) == {PIECE: 9_930, SKILL_POWDER: 900, YELL_POWDER: 200, RANK_PIECE: 50}
    assert [entry.resourceId for entry in reply.rewards] == [PIECE, SKILL_POWDER, YELL_POWDER, RANK_PIECE]
    assert (row.level, row.totalExp, row.rank, row.rankTotalExp) == (1, 0, 0, 0)
    assert all(getattr(row, field) == 1 for field in FIELDS)
    assert (row.rarity, row.rarityTotalExp, row.lastEnhanceTime) == (6, 210, 77)
    assert after.balance.freeBalance == 150 and after.stories == before.stories
    assert after.deckPositions == before.deckPositions and row.photoEquipableCount == 2
    raw = kit.dump()
    assert kit.rpc(RESET, request_id="1", cardId=SPARE) == reply and kit.dump() == raw
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, RESET, request_id="1", cardId=WEAK)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RESET, request_id="2", cardId=SPARE)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, RESET, request_id="3", cardId="card-new-3")
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, RESET, cardId=SPARE)


def test_renewing_a_trainer_keeps_the_assist_level(kit):
    act(kit, SET, number=1, cardId=WEAK)
    act(kit, RESET, request_id="1", cardId=TRAINERS[0])
    assert (kit.snapshot().user.cardSupportLevel, card(kit).level) == (42, 42)
    act(kit, ENHANCE, cardId=TRAINERS[0], level=2)
    assert kit.snapshot().user.cardSupportLevel == 42


def test_an_assisted_card_can_be_renewed_and_keeps_its_slot(kit):
    """The game lists it with its own level (IsShowBaseValue, 0x5192ab8) and excludes no card."""
    kit.mutate(lambda tx: stand(tx, WEAK, 11) and None)
    act(kit, SET, number=1, cardId=WEAK)
    act(kit, SKILL, cardId=WEAK, skillId="skill-1")
    saved = slots(kit)
    before = kit.snapshot()
    reply = act(kit, RESET, request_id="1", cardId=WEAK)
    row = card(kit)
    assert returned(reply, before, kit.snapshot()) == {PIECE: 1_000, SKILL_POWDER: 200}
    assert (row.supported, row.level, row.baseLevel, row.skillLevel1) == (True, 42, 1, 1) and slots(kit) == saved
    kit.now += 12 * HOUR
    assert not act(kit, REMOVE, request_id="2", number=1).rewards


def test_a_refund_that_does_not_fit_changes_nothing(kit):
    def full(tx):
        next(row for row in tx.snapshot.items if row.itemId == PIECE).amount = 1_000_000 - 4_099
    kit.mutate(full)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RESET, request_id="1", cardId=TRAINERS[0])
    kit.mutate(lambda tx: setattr(next(row for row in tx.snapshot.items if row.itemId == PIECE), "amount", 995_900))
    act(kit, RESET, request_id="1", cardId=TRAINERS[0])
    assert stock(kit.snapshot(), PIECE) == 1_000_000


def test_a_card_whose_experience_does_not_explain_its_level_is_left_alone(kit):
    def broken(tx):
        for identity in (WEAK, TRAINERS[0]):
            next(row for row in tx.snapshot.cards if row.cardId == identity).rarity = 2
    kit.mutate(broken)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SET, number=1, cardId=WEAK)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RESET, request_id="1", cardId=TRAINERS[0])


def test_all_paid_material_comes_back(kit):
    """Level, skills, ability and rank bought one by one, then the contract is renewed."""
    kit.mutate(lambda tx: stand(tx, SPARE, 1) and None)
    before = kit.snapshot()
    act(kit, ENHANCE, cardId=SPARE, level=50)
    act(kit, ENHANCE, cardId=SPARE, level=101)
    for skill in ("skill-1", "skill-1", "skill-2", "skill-3"):
        act(kit, SKILL, cardId=SPARE, skillId=skill)
    act(kit, "/api.Card/LiveAbilityEnhance", cardId=SPARE, abilityId="live-ability")
    act(kit, RESET, cardId=SPARE)
    after = kit.snapshot()
    for identity in (PIECE, SKILL_POWDER, YELL_POWDER, RANK_PIECE):
        assert stock(after, identity) == stock(before, identity)
    assert after.balance.freeBalance == before.balance.freeBalance - 50


def test_the_other_account_and_the_media_account_stay_as_they_are(kit, tmp_path):
    other = kit.state.snapshot("other")
    act(kit, SET, number=1, cardId=WEAK)
    act(kit, RESET, request_id="1", cardId=TRAINERS[0])
    assert kit.state.snapshot("other") == other
    media = Kit(tmp_path / "media", tables=tables(), edit=rich, media_mode=True)
    for path in (RELEASE, SET, REMOVE, RESET):
        assert media.routes.handle(path, b"", "1") is None
    assert not any(isinstance(feature, CardSupport) for feature in media.context.features)


# The original masters

class Client:
    """The sums of the 6.1.1 screens, written from UserCard and SkillData and from the rows a reply contains."""

    def __init__(self, context):
        rows = context.catalog.rows
        self.cards = {row["id"]: row for row in rows("Card")}
        self.levels = {table: {row["id"]: row["levels"] for row in rows(table)}
                       for table in ("Skill", "LiveAbility", "ActivityAbility")}
        self.ranks = {row["rank"]: row["requiredExp"] for row in rows("CardRank")}
        self.evolving = {row["cardId"] for row in rows("CardEvolution")}

    def trained(self, card, base):
        """get_SkillDatas (0x47a0b78) and get_AbilityData (0x479ec6c): (material, levels, now, base) of each."""
        master = self.cards[card.cardId]
        found = [(SKILL_POWDER, "Skill", master["skillId" + slot], "SkillLevel" + slot) for slot in "123"]
        if card.cardId in self.evolving:
            found.append((SKILL_POWDER, "Skill", master["skillId4"], "SkillLevel4"))
        if master["liveAbilityId"]:
            found.append((YELL_POWDER, "LiveAbility", master["liveAbilityId"], "LiveAbilityLevel"))
        elif master["activityAbilityId"]:
            found.append((YELL_POWDER, "ActivityAbility", master["activityAbilityId"], "ActivityAbilityLevel"))
        return [(material, self.levels[table][identity], getattr(card, name[0].lower() + name[1:]),
                 getattr(card, "base" + name) if base else 1) for material, table, identity, name in found]

    def powders(self, card, base):
        """GetItemCountWhenReset (0x504a6b4) and GetItemCountWhenRemoveSupportCard (0x504ab74)."""
        totals = {SKILL_POWDER: 0, YELL_POWDER: 0}
        for material, levels, now, kept in self.trained(card, base):
            totals[material] += sum(row["requiredItemAmount"] for row in levels if row["level"] >= 2
                                    and row["level"] > kept and row["level"] <= now)
        return totals

    def renewal(self, card):
        """GetItemsWhenReset (0x47a02a0); a sum below one is no item (0x47a04b4)."""
        totals = {PIECE: card.totalExp, **self.powders(card, False), RANK_PIECE: self.ranks[card.rank]}
        return {name: amount for name, amount in totals.items() if amount}

    def removal(self, card):
        """GetItemsWhenRemoveSupportCard (0x479efa8)."""
        return {name: amount for name, amount in self.powders(card, True).items() if amount}


@pytest.fixture(scope="module")
def original(tmp_path_factory):
    """One account with every original card, at manager level 100 and with area 8 clear."""
    root = Path(os.environ.get("IDOLY_TEST_MASTER_DIR") or Path(__file__).resolve().parents[1] / "data/master-json")
    version = root / "!version.txt"
    if not version.is_file() or version.read_text().strip() != MASTER_VERSION:
        pytest.skip("The current public master JSON is unavailable")
    kit = Kit(tmp_path_factory.mktemp("original"))
    kit.master = root
    kit.reopen()

    def fill(tx):
        snapshot, areas = tx.snapshot, kit.context.catalog.ids("Area")
        snapshot.user.managerLevel, snapshot.balance.freeBalance = 100, 1_000_000
        snapshot.areas.add(areaId="area-main-008", clearQuestCount=len(areas["area-main-008"]["questIds"]))
        del snapshot.cards[:]
        for identity in sorted(kit.context.catalog.ids("Card")):
            row = snapshot.cards.add(cardId=identity, rarityTotalExp=max(kit.context.cards.rarities.values()))
            kit.context.cards.apply(row, 0)
    kit.context.features = tuple(feature for feature in kit.context.features if type(feature).__name__ in (
        "CardGrowth", "CardSupport"))
    kit.mutate(fill)
    return kit


def trained_as_far_as_possible(cards, row, level, share):
    """Every skill at the highest level that this card level allows, or at a lower one."""
    row.level = level
    master = cards.master(row.cardId)
    for field, name, table in [("skillLevel" + slot, "skillId" + slot, "Skill") for slot in "1234"] + [
            ("liveAbilityLevel", "liveAbilityId", "LiveAbility"),
            ("activityAbilityLevel", "activityAbilityId", "ActivityAbility")]:
        setattr(row, field, 1)
        if getattr(row, name):
            steps = cards.catalog.ids(table)[master[name]]["levels"]
            highest = max([1] + [step["level"] for step in steps if step["requiredCardLevel"] <= level])
            setattr(row, field, max(1, highest - share))


def test_refunds_equal_the_sums_of_the_game_for_every_card(original):
    """504 cards, each at eight own levels below eight assist levels, as the two features compute them."""
    kit, client = original, Client(original.context)
    cards, support = kit.context.cards, next(
        feature for feature in kit.context.features if isinstance(feature, CardSupport))
    levels = (1, 19, 45, 80, 111, 150, 200, 230)
    checked, amounts = 0, set()
    for index, saved in enumerate(kit.snapshot().cards):
        assert saved.skillId4 == "" or saved.cardId in client.evolving
        for step, level in enumerate(levels):
            assist = levels[(index + step) % len(levels)]
            row = type(saved)()
            row.CopyFrom(saved)
            row.totalExp, row.rankTotalExp = cards.levels[level], cards.ranks[min(step * 2, 15)]
            row.evolutionLevelTotalExp = 10 ** 9 if index % 2 and saved.cardId in client.evolving else 0
            row.supported = assist > level
            cards.apply(row, assist)
            trained_as_far_as_possible(cards, row, max(level, assist), (index + step) % 3)
            cards.apply(row, assist)
            assert cards.differences(row, assist) == {}
            # What the server pays back, against what the screen has shown from the same row.
            start = {field: 1 for field in FIELDS}
            powders = {entry.id: entry.amount for entry in support._powders(row, start)}
            assert powders == client.powders(row, False)
            kept = cards.project(row, 0)
            assert {entry.id: entry.amount for entry in support._powders(row, kept)} == client.powders(row, True)
            assert {field: kept[field] for field in FIELDS} == {
                field: getattr(row, "base" + field[0].upper() + field[1:]) for field in FIELDS}
            amounts.add((powders[SKILL_POWDER], powders[YELL_POWDER], sum(client.powders(row, True).values())))
            checked += 1
    assert checked == 504 * 8 and len(amounts) > 100 and any(row[2] > 1_000_000 for row in amounts)


@pytest.mark.parametrize("identity,level,assist,ranks", [
    ("card-ktn-05-idol-00", 230, 0, 15), ("card-ktn-03-schl-00", 106, 0, 3), ("card-rio-05-idol-00", 41, 0, 0),
    ("card-hrk-05-casl-04", 180, 215, 4), ("card-skr-03-schl-00", 1, 215, 0), ("card-ngs-03-schl-00", 23, 200, 0)])
def test_real_requests_pay_back_what_the_screen_showed(original, identity, level, assist, ranks):
    kit, client = original, Client(original.context)
    cards = kit.context.cards

    def prepare(tx):
        for row in tx.snapshot.cards:
            if row.supported or row.baseLevel > 1:
                row.supported, row.totalExp, row.rankTotalExp = False, 0, 0
                trained_as_far_as_possible(cards, row, 1, 0)
        del tx.snapshot.cardSupports[:]
        tx.snapshot.user.cardSupportLevel = max(assist, 1)
        row = next(row for row in tx.snapshot.cards if row.cardId == identity)
        row.totalExp, row.rankTotalExp = cards.levels[level], cards.ranks[ranks]
        for index, other in enumerate([row for row in tx.snapshot.cards if row.cardId != identity][:5]):
            other.totalExp, other.lastEnhanceTime = cards.levels[216], index
        for row in tx.snapshot.cards:
            cards.apply(row, assist)
        row = next(row for row in tx.snapshot.cards if row.cardId == identity)
        trained_as_far_as_possible(cards, row, level, 0)
        cards.apply(row, assist)
    kit.mutate(prepare)
    if assist:
        act(kit, SET, number=1, cardId=identity)
        kit.mutate(lambda tx: trained_as_far_as_possible(cards, next(
            row for row in tx.snapshot.cards if row.cardId == identity), assist, 0))
        kit.mutate(lambda tx: cards.apply(next(row for row in tx.snapshot.cards if row.cardId == identity), assist))
        kit.now += 12 * HOUR
        before, shown = kit.snapshot(), client.removal(card(kit, identity))
        assert returned(act(kit, REMOVE, number=1), before, kit.snapshot()) == shown and shown
        assert client.removal(card(kit, identity)) == {}
    if level == 1:
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RESET, request_id="7", cardId=identity)
        return
    before, shown = kit.snapshot(), client.renewal(card(kit, identity))
    assert returned(act(kit, RESET, cardId=identity), before, kit.snapshot()) == shown
    assert shown[PIECE] == cards.levels[level] and client.renewal(card(kit, identity)) == {}
    if (level, ranks) == (230, 15):
        assert shown[RANK_PIECE] == 950 and shown[SKILL_POWDER] == 347_500 + 455_000 + 965_000


def test_locally_provided_official_accounts_keep_and_use_their_slots(tmp_path):
    """Set both variables to directories that stay outside the repository."""
    root, captures = os.environ.get("IDOLY_TEST_MASTER_DIR"), os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not root or not captures:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR and IDOLY_OFFICIAL_USER_GET_DIR to check official accounts")
    assisted = 0
    for number, path in enumerate(sorted(Path(captures).glob("*.bin"))):
        raw = path.read_bytes()
        saved = schema().response_type(USER).FromString(raw)
        kit = Kit(tmp_path / str(number), now=max(saved.user.lastLoginTime, NOON))
        kit.state.save_snapshot("player", raw, schema().fingerprint, starter_version=0)
        kit.master = Path(root)
        kit.reopen()
        kit.mutate(lambda tx: None, path=LOGIN)
        after = kit.snapshot()
        assert (after.user, list(after.cards), list(after.cardSupports)) == (
            saved.user, list(saved.cards), list(saved.cardSupports))
        assert after.user.cardSupportMaxNumber == 3 + after.user.cardSupportReleaseCount
        client = Client(kit.context)
        for slot in saved.cardSupports:
            assisted += 1
            before, shown = kit.snapshot(), client.removal(card(kit, slot.cardId))
            assert returned(act(kit, REMOVE, number=slot.number), before, kit.snapshot()) == shown
            assert not card(kit, slot.cardId).supported
            act(kit, SET, number=slot.number, cardId=slot.cardId)
            assert card(kit, slot.cardId) == next(row for row in saved.cards if row.cardId == slot.cardId)
        if saved.cardSupports:  # The fresh accounts have not cleared area 8.
            best = max(kit.snapshot().cards, key=lambda row: row.totalExp)
            before, shown = kit.snapshot(), client.renewal(best)
            assert returned(act(kit, RESET, cardId=best.cardId), before, kit.snapshot()) == shown
            assert kit.snapshot().user.cardSupportLevel == saved.user.cardSupportLevel
    assert assisted
