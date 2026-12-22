"""NPC units of the 24 main battles and their local strength (item 2.1).

The line-ups, with card level, stars and fans, come from official ``Quest.Top``
captures through npc_rosters.yaml of solis-server (AGPL-3.0), which the live
engine vendors as well. No source tells how strong these units are. Local policy:
the authored curve ``npc-balance-v1`` of the same project raises the plain card
stats, and every skill has the highest level that its card level allows.
"""
from __future__ import annotations

from dataclasses import dataclass

from google.protobuf import message_factory

from .live_prepare import _CARD_SKILL, Opponent, _attribute

NAME = "対戦アイドル"
FIRST_LANE = 6
_SLOTS = (1, 2, 3, 4)
_PREFIX = "qt-main-1-"
# Quest: manager level, card level, (light, middle, heavy) fans of each idol, stars, and the cards of lanes 1 to 5.
_UNITS = {
    "007-04": (31, 31, (1162, 198, 110), (5, 3, 3, 4, 4), "skr-05-idol-00 szk-03-schl-00 rei-03-schl-00 hrk-04-casl-00 chs-04-casl-00"),
    "015-06": (66, 66, (11080, 1894, 1051), (5, 4, 5, 4, 4), "ktn-05-idol-00 ski-04-casl-00 suz-05-idol-00 ngs-03-schl-00 mei-04-casl-00"),
    "025-07": (91, 91, (27710, 4735, 2630), 5, "ai-05-idol-00 rui-01-casl-00 yu-05-idol-00 rei-05-idol-00 hrk-03-schl-00"),
    "031-08": (122, 122, (57512, 9828, 5460), 6, "rio-05-idol-00 skr-03-schl-00 rui-05-idol-00 smr-05-mizg-01 ski-03-schl-00"),
    "037-08": (134, 134, (67940, 11610, 6450), 7, "suz-05-idol-00 skr-02-casl-00 smr-05-idol-00 chs-03-schl-00 kkr-05-idol-00"),
    "043-08": (151, 151, (81370, 13905, 7725), 8, "ai-05-idol-00 aoi-04-casl-00 rei-05-idol-00 ngs-05-mizg-01 ski-05-idol-00"),
    "049-08": (160, 160, (88480, 15120, 8400), 8, "rei-05-rock-00 chs-05-idol-00 smr-05-idol-00 yu-05-idol-00 ngs-05-idol-00"),
    "055-08": (170, 170, (96380, 16470, 9150), 8, "rio-05-idol-00 ktn-05-idol-00 rui-05-idol-00 suz-05-mizg-01 smr-05-mizg-01"),
    "061-08": (188, 188, (96380, 16470, 9150), 8, "rio-05-halw-00 ai-05-idol-00 ngs-05-mizg-01 rei-05-idol-00 ski-05-kifj-00"),
    "067-08": (206, 200, (130120, 22235, 12353), 9, "rei-05-rock-00 chs-05-idol-00 suz-05-idol-00 rio-01-casl-00 szk-05-chna-00"),
    "075-08": (223, 200, (155205, 26523, 14734), 9, "ktn-05-idol-00 chs-04-casl-00 skr-05-idol-00 ski-03-schl-00 hrk-05-idol-00"),
    "083-08": (250, 200, (197501, 33750, 18749), 9, "kor-05-idol-00 rei-05-rock-00 smr-03-schl-00 szk-05-chna-00 ski-05-waso-00"),
    "089-08": (265, 200, (208680, 35660, 19811), 10, "kkr-05-mizg-01 ngs-05-mizg-01 szk-05-rock-00 hrk-05-chna-00 smr-05-mizg-01"),
    "095-08": (280, 200, (219859, 37571, 20872), 10, "rio-05-fest-00 hrk-05-onep-00 ski-05-mizg-02 smr-05-mizg-01 szk-05-chna-00"),
    "098-08": (283, 201, (222095, 37953, 21084), 10, "ski-05-waso-00 rei-05-casl-02 hrk-02-eve-03 chs-05-flow-00 smr-05-mizg-01"),
    "101-08": (286, 202, (224330, 38335, 21297), 10, "ngs-05-yukt-00 szk-05-yukt-00 kkr-02-eve-00 rio-05-wedd-00 ski-05-poli-00"),
    "104-08": (289, 204, (226566, 38717, 21509), 10, "kor-05-idol-03 chs-05-yukt-00 ktn-05-add-00 ngs-05-casl-02 aoi-05-circ-00"),
    "107-08": (292, 205, (228803, 39099, 21721), 10, "chs-05-flow-00 kan-05-chna-00 rei-05-casl-02 ktn-05-circ-00 szk-05-sail-00"),
    "110-08": (295, 207, (231038, 39482, 21933), 10, "hrk-05-fest-00 mei-05-casl-02 mna-05-fest-02 rui-05-yukt-00 skr-05-anml-00"),
    "113-08": (301, 210, (235510, 40245, 22358), 10, "rei-05-fest-01 mhk-05-pajm-00 kor-05-xmas-00 ai-05-yukt-00 smr-05-nurs-00"),
    "116-08": (301, 210, (235510, 40245, 22358), 10, "ktn-05-poli-00 kkr-05-mizg-02 kan-05-chna-00 yu-05-chna-00 rio-05-fest-03"),
    "119-08": (319, 215, (248925, 42537, 23632), 10, "mhk-05-fest-02 chs-05-rock-00 kkr-05-flow-00 mei-05-casl-02 skr-05-anml-00"),
    "122-08": (328, 220, (255633, 43684, 24268), 10, "yu-05-vlnt-00 mhk-05-pajm-00 rui-05-fest-03 ai-05-chna-01 smr-05-maid-00"),
    "125-08": (337, 221, (262340, 44830, 24905), 10, "chs-05-fest-03 rio-05-pajm-00 yu-05-casl-02 ktn-05-poli-00 rei-05-casl-02"),
}
# npc-balance-v1: added at the start of the curve, and its growth up to the anchor.
_START, _ANCHOR = 33, 320  # Difficulty levels.
_PRIMARY, _STAMINA, _MENTAL, _TECHNIQUE = (350, 310_000), (0, 10_000), (30, 7_700), (30, 8_700)
_MENTAL_FLOOR_PERMIL = 900  # Of the mental threshold of the quest.
_HIGHEST = 99  # Above every trained level; the projection lowers it to what the card level allows.


@dataclass(frozen=True)
class Rival:
    """One battle unit, as the quest lists show it."""

    manager_level: int
    card_level: int
    fans: tuple[int, int, int]  # Light, middle and heavy fans of each idol.
    cards: tuple[tuple[str, int], ...]  # Card and stars, in lane order.

    def write(self, info) -> None:
        """Fill ``QuestInfo.opponentInfo``. The client opens the battle screen only when it has a name (0x5790c84)."""
        info.name, info.managerLevel = NAME, self.manager_level
        light, middle, heavy = self.fans
        for position, (card, rarity) in enumerate(self.cards, 1):
            info.cardInfos.add(position=position, cardId=card, level=self.card_level, rarity=rarity,
                               lightFanAmount=light, middleFanAmount=middle, heavyFanAmount=heavy)


def rival(quest_id: str) -> Rival | None:
    """The unit that waits in a main battle, or None for every other quest."""
    row = _UNITS.get(quest_id.removeprefix(_PREFIX)) if quest_id.startswith(_PREFIX) else None
    if row is None:
        return None
    manager_level, card_level, fans, stars, names = row
    cards = ["card-" + name for name in names.split()]
    return Rival(manager_level, card_level, fans, tuple(zip(cards, stars if type(stars) is tuple else [stars] * len(cards))))


def strength(difficulty: int, mental_threshold: int, mental: int, technique: int) -> dict[str, int]:
    """What the curve adds to vocal, dance, visual and stamina, and the final mental and technique."""
    span, above = _ANCHOR - _START, max(0, difficulty - _START)
    # The square of the way to the anchor, and its tangent after it.
    way = above * above if above <= span else span * span + 2 * span * (above - span)
    primary, stamina, more_mental, more_technique = (
        base + growth * way // (span * span) for base, growth in (_PRIMARY, _STAMINA, _MENTAL, _TECHNIQUE))
    return {"vocal": primary, "dance": primary, "visual": primary, "stamina": stamina,
            "mental": max(mental + more_mental, -(-mental_threshold * _MENTAL_FLOOR_PERMIL // 1000)),
            "technique": technique + more_technique}


def opponent(context, quest: dict, unit: Rival) -> Opponent:
    """The other side for ``live_prepare.prepare``: lanes 6 to 10, each idol in its default live outfit."""
    catalog, pool, setting = context.catalog, context.schema.pool, context.catalog.setting()
    user_type, card_type = (message_factory.GetMessageClass(pool.FindMessageTypeByName(name))
                            for name in ("api.LiveUserInfo", "transaction.UserCard"))
    curve = strength(quest["difficultyLevel"], quest["mentalThreshold"], setting["cardDefaultMental"],
                     setting["cardDefaultTechnique"])
    user, facts = user_type(index=2, isNpc=True, name=NAME), []
    for lane, (identity, rarity) in enumerate(unit.cards, FIRST_LANE):
        card = card_type(cardId=identity, totalExp=context.cards.levels[unit.card_level],
                         rarityTotalExp=context.cards.rarities[rarity],
                         **{f"skillLevel{slot}": _HIGHEST for slot in _SLOTS})
        values, master = context.cards.project(card, 0), context.cards.master(identity)
        idol = catalog.ids("Character", required=True)[master["characterId"]]
        # The client cannot draw an idol without an outfit (0x489c01c, 0x48adf5c).
        outfit = catalog.ids("Costume", required=True)[idol["defaultLiveCostumeId"]]
        skills = [(slot, values[f"skillId{slot}"], values[f"skillLevel{slot}"]) for slot in _SLOTS if values[f"skillId{slot}"]]
        user.userDeck.cards.add(
            index=lane, cardId=identity, level=unit.card_level, rarity=rarity, displayCharacterId=idol["id"],
            displayCostumeId=outfit["id"], displayHairId=outfit["defaultHairId"],
            **{name: values[name] + curve[name] for name in ("vocal", "dance", "visual", "stamina")},
            mental=curve["mental"], technique=curve["technique"],
            **{f"skillLevel{slot}": level for slot, _skill, level in skills},
            skills=[{"index": slot, "skillId": skill, "skillLevel": level, "possessionType": _CARD_SKILL}
                    for slot, skill, level in skills])
        light, middle, heavy = unit.fans
        facts.append({"index": lane, "character_id": idol["id"], "group_id": idol["characterGroupId"],
                      "type": master["type"], "attribute": _attribute(master),
                      "light_fans": light, "middle_fans": middle, "heavy_fans": heavy})
    return Opponent(user, tuple(facts))
