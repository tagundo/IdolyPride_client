"""NPC units of the 24 main battles and 73 tower battles, and their local strength (items 2.1 and 3.1).

The line-ups, with card level, stars and fans, come from official ``Quest.Top``
and ``Quest.TowerTop`` captures through npc_rosters.yaml of solis-server
(AGPL-3.0). The live engine vendors those of the main battles and of the VENUS
Tower as well; NOTICE names the source of the EX towers. No source tells how
strong these units are. Local policy: the authored curve ``npc-balance-v1`` of
the same project raises the plain card stats, and every skill has the highest
level that its card level allows.
"""
from __future__ import annotations

from dataclasses import dataclass

from google.protobuf import message_factory

from .live_prepare import _CARD_SKILL, Opponent, _attribute

NAME = "対戦アイドル"
FIRST_LANE = 6
_SLOTS = (1, 2, 3, 4)
_SINGER = 1  # CharacterType of the idols who have cards of their own.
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
# The same for every 50th floor of the towers, and every 25th one of the VENUS Tower above 800.
_TOWER_UNITS = {
    "qt-tower-050": (58, 58, (7241, 1237, 687), (4, 3, 4, 3, 4), "yu-04-casl-00 skr-03-schl-00 ngs-04-casl-00 ai-03-schl-00 mei-04-casl-00"),
    "qt-tower-100": (70, 70, (14457, 2471, 1372), (5, 4, 4, 4, 4), "ai-05-idol-00 yu-03-schl-00 ktn-04-casl-00 hrk-03-schl-00 skr-04-casl-00"),
    "qt-tower-150": (84, 84, (24411, 4172, 2317), 5, "smr-05-idol-00 mei-03-schl-00 szk-03-schl-00 yu-05-idol-00 rio-01-casl-00"),
    "qt-tower-200": (100, 100, (34010, 5812, 3228), 6, "rio-05-idol-00 yu-04-casl-00 ski-05-idol-00 hrk-05-idol-00 ngs-03-schl-00"),
    "qt-tower-250": (114, 114, (47938, 8191, 4551), 6, "mei-05-idol-00 suz-05-idol-00 aoi-05-idol-00 ktn-02-casl-00 ski-05-idol-00"),
    "qt-tower-300": (129, 129, (63990, 10935, 6075), 7, "smr-05-idol-00 suz-05-idol-00 szk-05-idol-00 chs-05-idol-00 yu-05-idol-00"),
    "qt-tower-350": (144, 144, (75840, 12960, 7200), 8, "skr-05-idol-00 ktn-05-idol-00 rui-05-idol-00 szk-05-idol-00 ngs-03-schl-00"),
    "qt-tower-400": (159, 159, (87690, 14985, 8325), 8, "ai-05-idol-00 mei-05-idol-00 aoi-05-idol-00 ski-05-idol-00 rei-05-idol-00"),
    "qt-tower-450": (174, 174, (99540, 17010, 9450), 8, "suz-05-idol-00 smr-05-idol-00 chs-05-idol-00 yu-05-idol-00 ngs-05-idol-00"),
    "qt-tower-500": (200, 200, (120080, 20520, 11400), 8, "skr-05-idol-00 rio-05-idol-00 rui-05-idol-00 szk-05-idol-00 hrk-05-idol-00"),
    "qt-tower-550": (209, 200, (134390, 22965, 12758), 8, "rio-05-halw-00 rei-03-schl-00 ngs-05-mizg-01 ski-05-kifj-00 hrk-03-schl-00"),
    "qt-tower-600": (222, 200, (153671, 26260, 14588), 8, "rei-05-rock-00 smr-05-idol-00 ngs-05-idol-00 szk-05-chna-00 ski-04-casl-00"),
    "qt-tower-650": (231, 200, (167756, 28667, 15926), 9, "ngs-05-flow-00 rio-05-idol-00 rui-05-idol-00 hrk-05-idol-00 smr-05-mizg-01"),
    "qt-tower-700": (250, 200, (197501, 33750, 18749), 9, "rio-05-halw-00 ai-05-idol-00 yu-03-schl-00 rei-05-idol-00 ngs-05-mizg-01"),
    "qt-tower-750": (270, 200, (212406, 36297, 20165), 10, "aoi-05-vlnt-00 rei-05-rock-00 szk-05-chna-00 smr-05-frut-00 ski-05-mizg-02"),
    "qt-tower-800": (290, 204, (227312, 38844, 21580), 10, "ski-05-waso-00 szk-05-rock-00 skr-05-idol-00 mhk-05-poli-00 mei-05-fest-00"),
    "qt-tower-825": (295, 207, (231038, 39482, 21933), 10, "rei-05-fest-00 ski-05-kifj-00 aoi-05-idol-00 suz-05-seik-00 kkr-05-mizg-01"),
    "qt-tower-850": (300, 209, (234765, 40118, 22287), 10, "kor-05-idol-03 ktn-05-add-00 ski-05-mizg-02 szk-05-chna-00 aoi-05-circ-00"),
    "qt-tower-875": (305, 212, (238491, 40755, 22641), 10, "rio-05-fest-01 rei-05-casl-02 kan-05-chna-00 chs-05-flow-00 ktn-05-circ-00"),
    "qt-tower-900": (310, 214, (242218, 41391, 22995), 10, "kkr-05-mizg-01 ngs-05-fest-02 rio-05-wedd-00 rei-05-chia-00 suz-05-seik-00"),
    "qt-tower-925": (315, 217, (245944, 42028, 23349), 10, "kor-05-nurs-00 hrk-05-onep-00 rei-05-fest-01 ai-05-chna-01 smr-05-maid-00"),
    "qt-tower-950": (320, 219, (249671, 42665, 23702), 10, "hrk-05-pajm-00 chs-05-maid-00 ktn-05-poli-00 kan-05-fest-02 yu-05-chna-00"),
    "qt-tower-975": (325, 220, (253397, 43302, 24056), 10, "mna-05-msic-00 skr-05-anml-00 mhk-05-wedd-00 ngs-05-fest-02 rei-05-sail-00"),
    "qt-ex-tower-001-050": (171, 171, (97170, 16605, 9225), 8, "ktn-05-idol-00 skr-05-idol-00 ski-03-schl-00 smr-05-mizg-01 hrk-05-idol-00"),
    "qt-ex-tower-001-100": (220, 200, (150622, 25739, 14299), 8, "suz-05-idol-00 mei-03-schl-00 ski-04-casl-00 chs-05-idol-00 ngs-05-idol-00"),
    "qt-ex-tower-001-150": (265, 200, (208680, 35660, 19811), 10, "rio-05-halw-00 ngs-05-mizg-01 mei-05-idol-00 ski-05-kifj-00 ktn-05-fest-00"),
    "qt-ex-tower-001-200": (285, 202, (223586, 38207, 21226), 10, "ngs-05-flow-00 ktn-05-idol-00 ski-05-waso-00 mei-05-fest-00 rui-05-date-00"),
    "qt-ex-tower-001-250": (303, 200, (238491, 40755, 22641), 10, "ktn-05-add-00 suz-05-idol-00 mei-05-fest-00 ski-05-poli-00 ngs-05-idol-00"),
    "qt-ex-tower-001-300": (313, 216, (244453, 41774, 23207), 10, "mei-05-idol-00 ktn-05-fest-01 ngs-05-casl-02 ski-05-poli-00 suz-05-seik-00"),
    "qt-ex-tower-001-350": (323, 220, (251906, 43047, 23915), 10, "mei-05-idol-00 suz-05-angl-00 ngs-05-casl-02 ski-05-mizg-02 ktn-05-add-00"),
    "qt-ex-tower-001-400": (340, 225, (264576, 45213, 25117), 10, "ngs-05-fest-02 ski-05-poli-00 ktn-05-add-00 mei-05-casl-02 suz-05-angl-00"),
    "qt-ex-tower-001-450": (357, 230, (277245, 47378, 26320), 10, "ktn-05-poli-00 ski-05-poli-00 ngs-05-fest-02 suz-05-angl-00 mei-05-casl-02"),
    "qt-ex-tower-001-500": (374, 230, (289915, 49543, 27523), 10, "ngs-05-fest-02 ski-05-mizg-02 mei-05-casl-02 ktn-05-poli-00 suz-05-idol-00"),
    "qt-ex-tower-001-550": (391, 230, (302586, 51707, 28726), 10, "suz-05-seik-00 mei-05-casl-02 ski-05-mizg-02 ktn-05-fest-01 ngs-05-fest-02"),
    "qt-ex-tower-001-600": (408, 232, (315256, 53872, 29929), 10, "suz-05-angl-00 ktn-05-poli-00 ngs-05-fest-02 ski-05-ster-00 ngs-05-maid-01"),
    "qt-ex-tower-002-050": (171, 171, (97170, 16605, 9225), 8, "rei-05-rock-00 skr-03-schl-00 szk-04-casl-00 hrk-04-casl-00 chs-05-idol-00"),
    "qt-ex-tower-002-100": (230, 200, (166161, 28395, 15774), 8, "skr-05-idol-00 szk-03-schl-00 rei-04-casl-00 hrk-03-schl-00 chs-04-casl-00"),
    "qt-ex-tower-002-150": (270, 200, (212406, 36297, 20165), 10, "chs-05-rock-00 szk-05-rock-00 ngs-05-mizg-01 hrk-05-chna-00 rei-03-schl-00"),
    "qt-ex-tower-002-200": (290, 202, (227312, 38844, 21580), 10, "skr-05-idol-00 rei-05-fest-00 szk-02-eve-01 hrk-05-chna-00 chs-05-flow-00"),
    "qt-ex-tower-002-250": (305, 212, (238491, 40755, 22641), 10, "hrk-05-onep-00 rei-05-casl-02 szk-05-chna-00 skr-05-fest-01 chs-05-yukt-00"),
    "qt-ex-tower-002-300": (315, 217, (245944, 42028, 23349), 10, "chs-05-rock-00 skr-05-fest-01 szk-05-yukt-00 rei-05-idol-00 hrk-05-chna-00"),
    "qt-ex-tower-002-350": (325, 220, (253397, 43302, 24056), 10, "hrk-05-chna-00 rei-05-casl-02 skr-05-sail-00 chs-05-yukt-00 szk-05-sail-00"),
    "qt-ex-tower-002-400": (342, 226, (266066, 45467, 25259), 10, "skr-05-sail-00 rei-05-casl-02 chs-05-yukt-00 hrk-05-idol-00 szk-05-chna-00"),
    "qt-ex-tower-002-450": (359, 230, (278736, 47632, 26462), 10, "chs-05-rock-00 szk-05-chna-00 rei-05-fest-01 skr-05-anml-00 hrk-05-sail-00"),
    "qt-ex-tower-002-500": (376, 230, (291406, 49797, 27665), 10, "chs-05-fest-03 rei-05-sail-00 skr-05-sail-00 szk-05-sail-00 hrk-05-sail-00"),
    "qt-ex-tower-002-550": (393, 230, (304076, 51963, 28867), 10, "rei-05-fest-01 hrk-05-sail-00 szk-05-alic-00 chs-05-maid-00 skr-05-anml-00"),
    "qt-ex-tower-003-050": (186, 186, (109020, 18630, 10350), 8, "rui-01-casl-00 rei-05-idol-00 smr-03-schl-00 yu-03-schl-00 ski-05-kifj-00"),
    "qt-ex-tower-003-100": (240, 200, (182445, 31178, 17320), 8, "rui-01-casl-00 smr-05-idol-00 yu-04-casl-00 szk-03-schl-00 mei-04-casl-00"),
    "qt-ex-tower-003-150": (275, 200, (216133, 36934, 20518), 10, "smr-05-fest-00 yu-05-wedd-01 rui-01-casl-00 suz-05-seik-00 rei-05-idol-00"),
    "qt-ex-tower-003-200": (295, 207, (231038, 39482, 21933), 10, "yu-05-vlnt-00 ktn-02-eve-01 rui-01-casl-00 smr-05-frut-00 mei-05-fest-00"),
    "qt-ex-tower-003-250": (308, 213, (240727, 41137, 22853), 10, "yu-05-fest-00 rui-02-eve-01 smr-05-fest-00 chs-05-flow-00 rio-05-wedd-00"),
    "qt-ex-tower-003-300": (318, 218, (248180, 42410, 23561), 10, "rui-01-casl-00 ngs-05-yukt-00 yu-05-wedd-01 rei-02-eve-01 smr-05-idol-04"),
    "qt-ex-tower-003-350": (328, 220, (255633, 43684, 24268), 10, "kor-05-idol-03 smr-05-maid-00 rui-05-vlnt-00 suz-05-angl-00 yu-05-idol-04"),
    "qt-ex-tower-003-400": (345, 228, (268303, 45849, 25471), 10, "rui-05-fest-01 yu-04-casl-00 rio-05-pajm-00 aoi-05-circ-00 smr-05-frut-00"),
    "qt-ex-tower-003-450": (362, 230, (280972, 48014, 26674), 10, "ktn-05-poli-00 yu-05-chna-00 smr-05-fest-00 rui-05-yukt-00 mhk-05-wedd-00"),
    "qt-ex-tower-003-500": (379, 230, (293642, 50179, 27877), 10, "smr-05-fest-00 rui-05-fest-03 ktn-05-poli-00 yu-05-chna-00 szk-05-angl-00"),
    "qt-ex-tower-003-550": (396, 230, (306312, 52344, 29080), 10, "yu-05-vlnt-00 smr-05-seik-00 chs-05-fest-03 rui-05-fest-03 ngs-05-maid-01"),
    "qt-ex-tower-004-050": (194, 194, (115340, 19710, 10950), 9, "rio-05-idol-00 aoi-04-casl-00 ai-03-schl-00 kkr-05-idol-00 hrk-05-idol-00"),
    "qt-ex-tower-004-100": (250, 200, (197501, 33750, 18749), 9, "ai-05-idol-00 aoi-05-idol-00 rio-05-halw-00 kkr-05-idol-00 ski-05-kifj-00"),
    "qt-ex-tower-004-150": (280, 200, (219859, 37571, 20872), 10, "aoi-05-vlnt-00 rio-05-fest-00 szk-05-chna-00 ski-05-mizg-02 ai-05-tact-00"),
    "qt-ex-tower-004-200": (300, 200, (234765, 40118, 22287), 10, "kkr-05-mizg-01 ai-02-eve-00 aoi-05-idol-00 hrk-05-chna-00 rio-05-idol-00"),
    "qt-ex-tower-004-250": (310, 214, (242218, 41391, 22995), 10, "rio-05-fest-00 kkr-02-eve-00 ski-05-poli-00 aoi-05-circ-00 ai-02-eve-01"),
    "qt-ex-tower-004-300": (320, 219, (249671, 42665, 23702), 10, "aoi-05-vlnt-00 rio-05-wedd-00 smr-04-casl-00 kkr-05-fest-00 kkr-05-mizg-01"),
    "qt-ex-tower-004-350": (330, 220, (257123, 43939, 24410), 10, "kor-05-idol-03 kkr-05-mizg-01 aoi-05-fest-00 rio-05-wedd-00 ai-05-tact-00"),
    "qt-ex-tower-004-400": (347, 229, (257123, 43939, 24410), 10, "rio-05-fest-00 ai-05-yukt-00 kkr-05-mizg-01 rui-05-birt-01 aoi-05-circ-00"),
    "qt-ex-tower-004-450": (364, 230, (282463, 48268, 26816), 10, "kkr-05-flow-00 aoi-05-fest-03 rio-05-wedd-00 skr-05-anml-00 ai-05-rock-00"),
    "qt-ex-tower-004-500": (381, 230, (295133, 50434, 28018), 10, "kkr-05-mizg-01 rio-05-fest-00 ngs-05-yukt-00 aoi-05-circ-00 ai-05-yukt-00"),
    "qt-ex-tower-004-550": (398, 230, (307803, 52599, 29221), 10, "aoi-05-yukt-00 kkr-05-flow-00 rio-05-wedd-00 ai-05-fest-03 suz-05-wedd-00"),
    "qt-ex-tower-005-050": (196, 160, (116920, 19980, 11100), 10, "kan-05-poli-00 kor-05-idol-03 mhk-05-mizg-01 kkr-05-mizg-02 ktn-05-circ-00"),
    "qt-ex-tower-005-100": (250, 180, (197501, 33750, 18749), 10, "ski-04-casl-00 kan-05-chna-00 kor-05-idol-03 mhk-05-poli-00 rui-05-date-00"),
    "qt-ex-tower-005-150": (280, 200, (219859, 37571, 20872), 10, "kan-05-chna-00 mhk-05-pajm-00 kor-05-idol-00 rio-05-pajm-00 aoi-05-circ-00"),
    "qt-ex-tower-005-200": (300, 209, (234765, 40118, 22287), 10, "kor-05-nurs-00 kan-05-chna-00 kkr-05-flow-00 mhk-05-wedd-00 ai-05-chna-01"),
    "qt-ex-tower-005-250": (310, 214, (242218, 41391, 22995), 10, "ai-05-fest-00 mhk-05-chna-00 suz-05-wedd-00 kan-05-chna-00 kor-05-fest-02"),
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
    name: str = NAME

    def write(self, info) -> None:
        """Fill ``QuestInfo.opponentInfo``. The client opens the battle screen only when it has a name (0x5790c84)."""
        info.name, info.managerLevel = self.name, self.manager_level
        light, middle, heavy = self.fans
        for position, (card, rarity) in enumerate(self.cards, 1):
            info.cardInfos.add(position=position, cardId=card, level=self.card_level, rarity=rarity,
                               lightFanAmount=light, middleFanAmount=middle, heavyFanAmount=heavy)


def rival(quest_id: str) -> Rival | None:
    """The unit that waits in a battle of a main area or of a tower, or None for every other quest."""
    row = _UNITS.get(quest_id.removeprefix(_PREFIX)) if quest_id.startswith(_PREFIX) else _TOWER_UNITS.get(quest_id)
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
    """The other side for ``live_prepare.prepare``: lanes 6 to 10, each idol in its default live outfit.

    One official unit has cards of level 232, two above the last level of the masters. Local policy:
    it has the stats and skills of the last level, and shows its own. Two units have two cards of one
    idol. Local policy, as for the player's own unit: the second card shows another idol, the first
    one in identity order that has no place in the unit, and scores as its own idol.
    """
    catalog, pool, setting = context.catalog, context.schema.pool, context.catalog.setting()
    user_type, card_type = (message_factory.GetMessageClass(pool.FindMessageTypeByName(name))
                            for name in ("api.LiveUserInfo", "transaction.UserCard"))
    curve = strength(quest["difficultyLevel"], quest["mentalThreshold"], setting["cardDefaultMental"],
                     setting["cardDefaultTechnique"])
    user, facts = user_type(index=2, isNpc=True, name=unit.name), []
    level, idols = min(unit.card_level, max(context.cards.levels)), catalog.ids("Character", required=True)
    owners = {context.cards.master(identity)["characterId"] for identity, _rarity in unit.cards}
    spares = iter(sorted(identity for identity, row in idols.items() if row.get("type") == _SINGER and identity not in owners))
    shown = set()
    for lane, (identity, rarity) in enumerate(unit.cards, FIRST_LANE):
        card = card_type(cardId=identity, totalExp=context.cards.levels[level],
                         rarityTotalExp=context.cards.rarities[rarity],
                         **{f"skillLevel{slot}": _HIGHEST for slot in _SLOTS})
        values, master = context.cards.project(card, 0), context.cards.master(identity)
        idol = idols[master["characterId"]]
        looks = idol if idol["id"] not in shown else idols[next(spares)]
        shown.add(looks["id"])
        # The client cannot draw an idol without an outfit (0x489c01c, 0x48adf5c).
        outfit = catalog.ids("Costume", required=True)[looks["defaultLiveCostumeId"]]
        skills = [(slot, values[f"skillId{slot}"], values[f"skillLevel{slot}"]) for slot in _SLOTS if values[f"skillId{slot}"]]
        user.userDeck.cards.add(
            index=lane, cardId=identity, level=unit.card_level, rarity=rarity, displayCharacterId=looks["id"],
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
