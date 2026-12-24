"""Rows that no master holds: the two shops, the market stock and the exchange booths.

Sources, see docs/shops.md for what each of them proves:
- Shop rows come from one public official reply, without the names it had lost.
- The booths are the standing ones of vertesan/solis-server (AGPL-3.0, commit
  9b67c06939403d7035e1795745f791340a775868, exchange.yaml, SHA-256 90ff29fd5034...),
  whose own source is not stated. NOTICE has the attribution. Photos, which
  grants.py cannot pay, are left out.
- The market is a local policy between four known points: two official replies at
  manager levels 38 and 40, and the two price tiers of the same project.
"""
from __future__ import annotations

from typing import NamedTuple

from .grants import GOLD, ITEM, PVP_MEDAL, STONE
from .periods import Period
from .runtime_facts import Text

DAY, MONTH, NEVER = Period.DAY, Period.MONTH, Period.NEVER


class ShopItem(NamedTuple):
    id: str
    name: Text
    description: Text
    reward: str  # Reward identity
    consumption: str  # Consumption identity, or empty for a present
    thumbnail: str
    order: int
    limit: int
    period: Period
    contents: tuple[str, ...]  # The items of the reward; all must be in the masters.


class Exchange(NamedTuple):
    """One line of a booth. The client writes its name and text from the reward."""

    id: str
    reward: str  # kind;identity;amount
    price: int
    limit: int = 0  # 0 is no limit.
    period: Period = NEVER
    view: str = ""  # Condition to see it,
    unlock: str = ""  # and condition to buy it, whose text the client shows until then.
    image: str = ""  # Shown instead of the picture of the reward.


class Booth(NamedTuple):
    id: str
    name: Text
    banner: str
    icon: str
    kind: int
    resource: str
    order: int
    color: str
    background: str
    period: Period
    view: str
    unlock: str
    exchanges: tuple[Exchange, ...]


# --- Shop -------------------------------------------------------------------------------------------------------------

STONE_SHOP, SHOP = "shop_top_dia", "shop_top_shop"
SHOP_COLORS = ("FEC440", "FD9125")
# Identity, ShopType, name, order, colours, thumbnail. The shop page looks both types up and fails without one.
SHOPS = (
    (STONE_SHOP, 1001, Text("ダイヤショップ", "다이아 상점", "Diamond Shop"), 100_000_000,
     ("FD9090", "FD5858"), "default-dia"),
    (SHOP, 1002, Text("ショップ", "상점", "Shop"), 1_000, SHOP_COLORS, "default-normal"),
)
SHOP_ITEMS = (
    ShopItem("shop_item_gacha_ticket_piece-010",
             Text("ガチャ補助券×10", "캐스팅 피스×10", "Gacha Ticket Piece ×10"),
             Text("毎日もらえるプレゼント", "매일 받을 수 있는 선물", "A present for every day"),
             "rd-shop_item_gacha_ticket_piece-010", "", "img_shop_item_thumb_normal-pack-01", 1, 1, DAY,
             ("item-gacha_ticket_piece",)),
    ShopItem("shop_item_normal-monthly-stone-08",
             Text("【月】ブーストパック", "【월간】 부스트 팩", "Monthly Boost Pack"),
             Text("【月】ブーストパック", "【월간】 부스트 팩", "Monthly Boost Pack"),
             "rd-shop_item_normal-monthly-stone-08", "con-stone-500", "img_shop_item_thumb_normal-monthly-stone-08",
             13, 5, MONTH, ("item-act_lesson-boost", "item-act_fan-reward-up", "item-act_promotion_shorten-sp")),
)

# --- Market -----------------------------------------------------------------------------------------------------------

RESETS, RESET_STONES = 10, 50  # The first reset of a half day is free.
DISCOUNTS = {0: 90, 300: 5, 500: 5}  # Permil off: chance in percent, for each item.
DISCOUNT_DAYS, DISCOUNT_DAY_RATE = (10, 20, 30), 500
# (manager level, value). Levels 38 and 40 are official. The project's lower tier has no skill powder, which starts
# at level 30, and its upper tier comes with booth lines that need level 180. Level 1 is a guess.
_PIECES = ((1, 1_200), (29, 23_000), (38, 79_000), (40, 99_000), (180, 1_360_000))
_PIECES_PRICE = ((1, 1_000), (29, 19_000), (38, 64_000), (40, 80_000), (180, 1_088_000))
_POWDER = ((40, 100), (180, 4_400))
_POWDER_PRICE = ((40, 20_000), (180, 1_320_000))
_ACCESSORY = ((1, 1), (29, 9), (38, 10), (40, 11), (180, 19))
# (rarity, price); rarities 9, 10, 11 and 19 are known.
_ACCESSORY_PRICE = ((1, 12_600), (9, 540_000), (10, 900_000), (11, 1_440_000), (19, 64_375_000))


def _segment(points, position):
    """The known values around a position and how far it is between them."""
    before = points[0]
    for point in points:
        if position <= point[0]:
            return before[1], point[1], (position - before[0]) / (point[0] - before[0]) if point != before else 0
        before = point
    return before[1], before[1], 0


def _between(points, position) -> int:
    """Known values stay exact; others grow evenly in percent and keep three digits."""
    low, high, share = _segment(points, position)
    if not share or share == 1:
        return high if share else low
    value = round(low * (high / low) ** share)
    unit = 10 ** max(len(str(value)) - 3, 0)
    return value // unit * unit


def accessory_rarity(level: int) -> int:
    low, high, share = _segment(_ACCESSORY, level)
    return int(low + (high - low) * share)


def market_stock(level: int, accessories, battles=False) -> list[tuple[int, int, int, tuple[str, ...]]]:
    """(slot, currency, full price, possible rewards) of one stock for a manager level.

    ``accessories`` returns the identities of a rarity. The slots and the levels
    30, 40 and 56 at which some of them start follow the original condition names.
    ``battles`` says that the account can play VENUS battles: only then is there a
    pass for them, a local policy. The project offers it in its upper tier alone,
    in turn with three skip watches at the price of slot 8, which are left out.
    """
    rarity = accessory_rarity(level)
    offered = tuple(f"rd_auto;accessory;{identity};1" for identity in accessories(rarity))
    price = _between(_ACCESSORY_PRICE, rarity)
    rows = [(1, GOLD, _between(_PIECES_PRICE, level), (f"rd_auto;item;item-card_enhance;{_between(_PIECES, level)}",))]
    if level >= 30:
        rows.append((2, GOLD, _between(_POWDER_PRICE, level),
                     (f"rd_auto;item;item-card_skill;{_between(_POWDER, level)}",)))
    rows += [(slot, GOLD, price, offered) for slot in (3, 4, 5, 6)]
    if battles:
        rows.append((7, STONE, 120, ("rd_auto;item;item-pvp_ticket;1",)))
    rows.append((8, STONE, 50, ("rd_auto;item;item-act_promotion_shorten;1",)))
    if level >= 40:
        rows.append((9, STONE, 100, tuple(f"rd_auto;item;item-daily_quest_ticket_0{kind};1" for kind in (1, 2))))
    if level >= 56:
        rows.append((10, STONE, 100, ("rd_auto;item;item-daily_quest_ticket_03;1",)))
    return rows


# --- Exchange booths --------------------------------------------------------------------------------------------------

# Conditions: main areas 16 and 83, and the booths of the VENUS battle (area 11) and the league (area 15).
_RETOUCH, _LIMIT_BREAK = "cd-function_lock-photo_retouch-exchange", "cd-function_lock-accessory-limit-break-exchange"
_PVP, _LEAGUE = "cd-time-exchange-pvp-open", "cd-time-exchange-league-open"
_LEVEL = "cd-manager_level_gte-"
_TOUR = "exchange-mini-tour_medal-22-0408"


def _tour(number, reward, price, limit=0, period=MONTH, view="", unlock=""):
    return Exchange(f"{_TOUR}-item-{number}", reward, price, limit, period if limit else NEVER, view, unlock)


def _stars(prefix, rows, amount, price, limit=0, owned=False):
    """Bloom points of one card each, as long as the card is owned and can still grow."""
    return tuple(Exchange(f"{prefix}-item-{number}", f"card_rarity_exp;card-{card};{amount}", price, limit, NEVER,
                          f"cd-possession-card-{card}-not-rarity-max", "cd-card-" + card if owned else "")
                 for number, card in (row.split(":") for row in rows.split()))


BOOTHS = (
    Booth("exchange-idle_medal", Text("アイドルメダル交換", "아이돌 메달 교환소", "Idol Medal Exchange"),
          "idolmedal", "medal_idol", ITEM, "item-gacha_medal", 100, "FD9090", "FD5858", MONTH, "", "", (
              Exchange("exchange-idle_medal-item-03", "item;item-card_limit_break;10", 200, 20, MONTH),
              Exchange("exchange-idle_medal-item-04", "item;item-gacha_ticket_piece-r5;5", 200, 9, MONTH),
              Exchange("exchange-idle_medal-item-05", "item;item-photo_enhance;5", 50, 8, MONTH),
              Exchange("exchange-idle_medal-item-06", "item;item-photo_enhance;5", 125))),
    Booth("exchange-acc-limit-001",
          Text("スピリットアクセ交換所", "스피릿 액세서리 교환소", "Spirit Accessory Exchange"),
          "exchange-acc-limit-001", "acc-limit", ITEM, "item-exchange-acc-limit-001", 101, "A0B4C1", "526072", NEVER,
          "cd-exchange-acc-limit-001", "cd-exchange-acc-limit-001", tuple(
              Exchange(f"exchange-acc-limit-001-item-{number}", f"accessory;ac-{name}-21;1", 1)
              for number, name in enumerate(
                  ("1-dance", "1-visual", "1-vocal", "2-mental", "2-stamina", "2-technique"), 1))),
    Booth("exchange-rarity_exp_medal-21-1228",
          Text("開花Ptメダル交換", "개화 Pt 메달 교환소", "Bloom Pt Medal Exchange"),
          "rarity_exp-21-1228", "medal_rarity_exp", ITEM, "item-rarity_exp_medal-21-1228", 105, "A0B4C1", "526072",
          NEVER, "cd-exchange-ever-event_rarity_exp-21-1228", "", (
              *_stars("exchange-rarity_exp_medal-21-1228", """
                  37:ktn-05-prem-00 36:mna-05-prem-00 75:rei-05-chia-00 76:hrk-05-pajm-00 79:smr-05-idol-04
                  80:ngs-05-casl-02 81:kan-05-chna-00 82:aoi-05-circ-00 86:szk-05-yukt-00 58:kor-05-idol-03
                  60:chs-05-pajm-00 61:ai-05-rock-00 63:skr-05-chna-00 40:hrk-05-onep-00 47:mei-05-mizg-02
                  28:ai-05-tact-00 35:ski-05-waso-00 1:ngs-05-flow-00 2:szk-05-chna-00 9:smr-05-mizg-01""",
                      100, 1, owned=True),
              Exchange("exchange-rarity_exp_medal-21-1228-item-27", "item;item-gacha_ticket_piece-r5;10", 1))),
    Booth("exchange-photo-ink-basic-03",
          Text("虹のレタッチインク交換", "무지갯빛 리터치 잉크 교환소", "Rainbow Retouch Ink Exchange"),
          "photo-ink-basic-03", "photo-ink-basic-03", ITEM, "item-photo_ink-basic-03", 131, "487EFF", "6D98FF", NEVER,
          "cd-exchange-photo_ink-basic-03", "", tuple(
              Exchange(f"exchange-photo-ink-basic-03-{number:02}", f"photo_recipe;photo-recipe-5-rare-3-{recipe:03};1",
                       2, 1, MONTH, "cd-clear-area-main-040", "", "img_item_thumb_photo-recipe-exchange-r5-125-145")
              for number, recipe in enumerate((*range(1, 10), *range(19, 25), *range(34, 37)), 1))),
    Booth("exchange-pvp_medal", Text("VENUSメダル交換", "VENUS 메달 교환소", "VENUS Medal Exchange"),
          "pvpmedal", "medal_venus", PVP_MEDAL, "", 120, "C39DFD", "B889FC", MONTH, "", _PVP, tuple(
              Exchange("exchange-pvp_medal-item-" + number, "item;item-" + item, price, limit, MONTH, *level)
              for number, item, price, limit, *level in (
                  ("05", "gacha_ticket_piece-r5;5", 850, 6), ("11", "gacha_ticket_piece;10", 120, 15),
                  ("17", "card_skill;2000", 200, 20, _LEVEL + "120", _LEVEL + "120"),
                  ("06", "photo_enhance;5", 300, 10), ("19", "act_lesson-boost;1", 240, 2),
                  ("20", "act_fan-reward-up;1", 360, 2), ("08", "act_speed_up;1", 120, 10),
                  ("09", "act_super_mode;1", 240, 10), ("10", "act_cheer_point_up;1", 120, 10),
                  ("21", "act_promotion_shorten-sp;1", 600, 1), ("07", "quest_contest_ticket;1", 120, 30),
                  ("18", "card_ability;20", 700, 10, _LEVEL + "110", _LEVEL + "110"),
                  ("22", "enjoy-present-snack-01-01;1", 500, 2), ("23", "enjoy-present-adult-01-01;1", 500, 2),
                  ("24", "enjoy-present-sweet-01-01;1", 500, 2), ("25", "enjoy-present-stoic-01-01;1", 500, 2)))),
    Booth("exchange-league_medal", Text("リーグメダル交換", "리그 메달 교환소", "League Medal Exchange"),
          "leaguemedal", "medal_league", ITEM, "item-league_medal", 130, "FFCF2E", "FFB100", MONTH, "", _LEAGUE, tuple(
              Exchange("exchange-league_medal-item-" + number, reward, price, limit, MONTH, "", *unlock)
              for number, reward, price, limit, *unlock in (
                  ("01", "item;item-card_rank;25", 650, 5, _LEVEL + "100"),
                  ("02", "item;item-accessory_limit_break-01;1", 500, 1, _LIMIT_BREAK),
                  ("03", "item;item-card_ability;50", 250, 8), ("04", "item;item-act_lesson-boost;1", 100, 2),
                  ("05", "item;item-act_promotion_shorten-sp;1", 150, 2),
                  ("06", "item;item-act_fan-reward-up;1", 100, 2), ("07", "item;item-card_enhance;6000000", 50, 10),
                  ("08", "item;item-card_skill;3000", 50, 5), ("09", "gold;;10000000", 50, 10)))),
    Booth(_TOUR, Text("ミニイベントメダル交換", "미니 이벤트 메달 교환소", "Mini Event Medal Exchange"),
          "event-mini-tour-default", "medal_event_mini-tour", ITEM, "item-mini-tour_medal-tour-21-0721", 150,
          "A0B4C1", "526072", NEVER, "cd-exchange-ever-event_mini-tour-22-0408", "", (
              _tour(1, "item;item-gacha_ticket_piece-r5;5", 300, 3),
              _tour(2, "item;item-gacha_ticket_piece-r5;5", 600, 3),
              _tour(97, "item;item-photo_ink-basic-03;1", 1500, 2, view=_TOUR + "-item-97"),
              _tour(63, "item;item-accessory_limit_break-01;1", 1000, 2, view=_LIMIT_BREAK),
              _tour(3, "item;item-card_ability;20", 250, 20, view=_LEVEL + "110"),
              _tour(4, "item;item-gacha_ticket_piece;10", 100, 15),
              _tour(112, "activate_photo_shooting_story_ticket;;1", 100, 1,
                    view="cd-function_lock-photo-shooting-story-exchange"),
              _tour(9, "item;item-photo_shooting-08;1", 300, 3, view=_LEVEL + "170"),
              _tour(40, "item;item-act_refresh_shorten;1", 100, 5),
              *(_tour(number, f"accessory;ac-1-{name};1", price, 1, view=_LEVEL + "140")
                for number, name, price in ((37, "vocal-18", 700), (38, "dance-18", 700), (39, "visual-18", 700),
                                            (34, "vocal-17", 500), (35, "dance-17", 500), (36, "visual-17", 500))),
              _tour(49, "item;item-card_skill;2800", 150, view=_LEVEL + "180"),
              *(_tour(number, f"photo_pose;photo-pose-{date}-liz;1", 200, 1, NEVER,
                      "cd-exchange-mini-tour_medal-26-0731", f"cd-cd-{_TOUR}-item-{number}-not")
                for number, date in enumerate(
                    ("25-0115", "25-0206", "25-0318", "25-0405", "25-0518", "25-0624", "25-0718", "25-0815",
                     "25-0917", "25-1017", "25-1119", "26-0115", "26-0217", "26-0605"), 161)),
              *_stars(_TOUR, """
                  57:szk-02-mizg-01 58:ski-02-mizg-01 59:rio-02-eve-01 60:hrk-02-eve-01 61:rei-02-eve-01
                  62:suz-02-eve-01 72:chs-02-eve-01 73:rio-02-eve-02 74:rui-02-eve-01 75:ktn-02-eve-01
                  76:ngs-02-eve-01 83:szk-02-eve-01 84:skr-02-eve-01 85:rio-02-eve-03 86:aoi-02-eve-01
                  87:mei-02-eve-01 88:ktn-02-eve-02 93:ai-02-eve-00 94:smr-02-eve-00 95:kkr-02-eve-00
                  96:hrk-02-eve-03 117:skr-02-eve-02 118:kan-02-eve-01 119:rui-02-eve-02 120:mhk-02-eve-01
                  122:mna-02-eve-02 127:mna-02-eve-01 128:smr-02-eve-02 129:suz-02-eve-02 130:szk-02-eve-03
                  137:mhk-02-eve-02 138:aoi-02-eve-02 139:ktn-02-eve-03 140:chs-02-eve-02 141:kor-02-eve-00
                  142:rui-02-eve-03 147:mei-02-eve-02 148:yu-02-eve-02 149:rei-02-eve-02 150:skr-02-eve-03
                  157:kor-02-eve-01 158:kan-02-eve-02 159:rui-02-eve-04 160:kkr-02-eve-01""", 20, 150, 5))),
    Booth("exchange-gacha_point",
          Text("共通ガチャPt交換", "공통 캐스팅 Pt 교환소", "Common Gacha Pt Exchange"),
          "gacha", "pt_gacha", ITEM, "item-gacha_point", 160, "C39DFD", "B889FC", MONTH, "", "", (
              Exchange("exchange-gacha_medal-item-01", "item;item-quest_contest_ticket;1", 2, 60, MONTH),
              Exchange("exchange-gacha_medal-item-02", "item;item-quest_contest_ticket;1", 4),
              Exchange("exchange-gacha_medal-item-03", "item;item-act_refresh_shorten;1", 3, 10, MONTH),
              Exchange("exchange-gacha_medal-item-04", "item;item-act_promotion_shorten;1", 4, 30, MONTH))),
    Booth("exchange-friend-medal-23-0926",
          Text("フレンドメダル交換", "프렌드 메달 교환소", "Friend Medal Exchange"),
          "medal-friend", "medal_friend", ITEM, "item-medal-friend", 200, "FD9090", "FD5858", NEVER,
          "cd-exchange-friend-medal-23-0926", "", (
              *(Exchange("exchange-friend-medal-23-0926-item-" + number, "item;item-" + item, price, limit,
                         period if limit else NEVER, view, view)
                for number, item, price, limit, period, view in (
                    ("11", "gacha_ticket-r5-23-0624;1", 150, 1, NEVER, ""),
                    ("1", "card_limit_break;10", 25, 10, MONTH, ""),
                    ("2", "card_limit_break;10", 50, 10, MONTH, ""), ("3", "photo_enhance;10", 25, 10, MONTH, ""),
                    ("7", "card_enhance;10000000", 25, 1, MONTH, ""), ("8", "card_enhance;5000000", 25, 0, NEVER, ""),
                    ("9", "card_skill;8000", 25, 1, MONTH, ""), ("10", "card_skill;4000", 25, 0, NEVER, ""),
                    ("6", "photo_ink-basic-01;300", 50, 0, NEVER, _RETOUCH),
                    ("5", "photo_ink-basic-02;25", 50, 0, NEVER, _RETOUCH),
                    ("4", "photo_ink-basic-03;1", 100, 1, MONTH, _RETOUCH))),
              Exchange("exchange-friend-medal-23-0926-item-12", "item;item-showcase_ticket_buttonbadge-001;1", 15, 20,
                       MONTH, "cd-teim-exchange-friend-medal-23-0926-item-12"),
              Exchange("exchange-friend-medal-25-0318-item-1", "item;item-showcase_ticket_buttonbadge-002;1", 15, 20,
                       MONTH, "cd-showcase-005-view", "cd-showcase-005-view"))),
    Booth("exchange-photo-medal",
          Text("プレミアムフォトメダル交換", "프리미엄 포토 메달 교환소", "Premium Photo Medal Exchange"),
          "photomedal", "medal_photo", ITEM, "item-photo-medal", 300, "A0B4C1", "526072", NEVER,
          "cd-exchange-photo-medal-22-0624", "", (
              *(Exchange(f"exchange-photo-medal-item-{recipe + 4}",
                         f"photo_recipe;photo-recipe-exchange-5-{recipe};1", 2, 1) for recipe in (1, 2, 3)),
              Exchange("exchange-photo-medal-item-48", "item;item-photo_shooting-09-25-0318;1", 1, 1, MONTH,
                       "cd-time-exchange-photo-medal-25-0318-open"),
              Exchange("exchange-photo-medal-item-2", "item;item-photo_enhance;30", 1))),
)
