"""Names, prices and amounts of the job levels that no master holds, with their sources.

The masters say when a level opens and what it is called. What it costs and pays
came from the official server. Every row here says where it comes from:

- CAPTURED: a public capture of the official 6.1.1 server shows this row.
- REPORTED: data files of vertesan/solis-server (AGPL-3.0, commit 0810dda2, see
  NOTICE) state it. Its levels 1 and 2 of the refreshes equal the captures.
- LOCAL: this server's own value between the known ones. Not an official value.

docs/jobs.md repeats the tables.
"""
from __future__ import annotations

from typing import NamedTuple

from .runtime_facts import Text

CAPTURED, REPORTED, LOCAL = "captured", "reported", "local"

# Every job and how many levels the masters have for it. A saved job outside of these is not ours.
LEVELS = {"refresh": {"act-ref-01": 4, "act-ref-02": 4},
          "promotion": {"act-pro-01": 65, "act-pro-02": 60, "act-pro-03": 60},
          "fan_event": {"act-fan-01": 40, "act-fan-02": 38, "act-fan-03": 35}}

# The Japanese names are those of the masters; the translations are our own.
JOB_NAMES = {name: Text(name, *translations) for name, *translations in (
    ("宣伝", "홍보", "Publicity"), ("撮影", "촬영", "Filming"), ("出演", "출연", "Appearance"),
    ("休息", "휴식", "Break"), ("休暇", "휴가", "Holiday"),
    ("握手会", "악수회", "Handshake Event"), ("撮影会", "촬영회", "Photo Session"), ("サイン会", "사인회", "Signing Event"),
)}


class Place(NamedTuple):
    """Where a level takes place: its name and its ActivityPerformance. The masters do not link the two.

    Six pairs are captured; the others follow from the names, which match one to one.
    """

    name: Text
    stage: str


PLACES = {name: Place(Text(name, korean, english), stage) for name, korean, english, stage in (
    ("チラシ配り", "전단지 배포", "Handing Out Flyers", "flyers"),
    ("イベントブース", "이벤트 부스", "Event Booth", "event-booth"),
    ("イベントステージ", "이벤트 무대", "Event Stage", "event_stage"),
    ("一日署長", "일일 경찰서장", "Police Chief for a Day", "police"),
    ("ファッションショー", "패션쇼", "Fashion Show", "fashion-show"),
    ("親善大使", "친선 대사", "Goodwill Ambassador", "ambassador"),
    ("始球式", "시구식", "Ceremonial First Pitch", "stadium"),
    ("ポップアップストア", "팝업 스토어", "Pop-up Store", "popup"),
    ("PR写真撮影", "PR 사진 촬영", "PR Photo Shoot", "pr_shooting"),
    ("水着グラビア撮影", "수영복 화보 촬영", "Swimwear Shoot", "swimwear_shooting"),
    ("ファッションモデル", "패션모델", "Fashion Model", "fashion_model"),
    ("PV撮影", "PV 촬영", "Music Video Shoot", "promotion-video"),
    ("写真集", "사진집", "Photo Book", "hawaii"),
    ("CM撮影", "CM 촬영", "Commercial Shoot", "cm"),
    ("番組配信", "방송 출연", "Streaming Show", "video_distribution"),
    ("ラジオ収録", "라디오 녹음", "Radio Recording", "radio_distribution"),
    ("クイズ番組", "퀴즈 프로그램", "Quiz Show", "quiz_program"),
    ("音楽番組", "음악 프로그램", "Music Show", "music-program"),
    ("トーク番組", "토크 프로그램", "Talk Show", "talk-program"),
    ("公開ラジオ収録", "공개 라디오 녹음", "Public Radio Recording", "public-radio"),
    ("カフェ", "카페", "Café", "cafe"),
    ("ショッピング", "쇼핑", "Shopping", "shopping"),
    ("岩盤浴", "찜질방", "Stone Sauna", "bedrock_bath"),
    ("カラオケ", "노래방", "Karaoke", "karaoke"),
    ("寮で過ごす", "기숙사에서 보내기", "A Day at the Dorm", "dormitory"),
    ("テーマパーク", "테마파크", "Theme Park", "theme_park"),
    ("温泉", "온천", "Hot Spring", "hot_spring"),
    ("キャンプ", "캠핑", "Camping", "camp"),
)}


class Refresh(NamedTuple):
    minutes: int
    coins: int
    stamina: int
    source: str


REFRESH = {
    ("act-ref-01", 1): Refresh(120, 60_000, 1_000, CAPTURED),
    ("act-ref-01", 2): Refresh(120, 210_000, 1_800, CAPTURED),
    ("act-ref-01", 3): Refresh(120, 510_000, 2_500, REPORTED),
    ("act-ref-01", 4): Refresh(120, 1_280_000, 3_200, REPORTED),
    ("act-ref-02", 1): Refresh(480, 130_000, 2_500, CAPTURED),
    ("act-ref-02", 2): Refresh(480, 360_000, 3_800, CAPTURED),
    ("act-ref-02", 3): Refresh(480, 810_000, 5_000, REPORTED),
    ("act-ref-02", 4): Refresh(480, 1_770_000, 6_900, REPORTED),
}
# One finished refresh gives one EXP. That level 1 needs one is captured, the other levels are LOCAL.
REFRESH_EXP, REFRESH_NEXT = 1, 1


# The name of a fan event is the same on every level. Its six stages are captured for the levels 1 to 3 (the first)
# and reported for the last level (the sixth); that the levels between them are shared out evenly is LOCAL.
FAN_STAGES, FAN_STAGE_COUNT = {"act-fan-01": "handshake", "act-fan-02": "photo-session", "act-fan-03": "sign"}, 6


def stage(job_id: str, name: str, level: int, last: int) -> str:
    """The ActivityPerformance of a level."""
    if job_id in FAN_STAGES:
        return f"{FAN_STAGES[job_id]}-stage-{1 + (level - 1) * FAN_STAGE_COUNT // last}"
    return PLACES[name].stage


class Promotion(NamedTuple):
    """What one step of ten seconds brings on a level."""

    coins: int
    pieces: int
    manager_exp: int
    exp: int  # For the job and for each of the three idols alike.
    fans: int  # An idol gets no more fans here once this many people know her.
    next_exp: int
    source: str


_ONE, _TWO, _THREE = "act-pro-01", "act-pro-02", "act-pro-03"
# The captured rows show that all three jobs are one function of the area that opens the level: the areas 5, 6 and 7
# give 36, 45 and 54 coins and 8,000, 11,000 and 14,000 fans, whichever job it is.
PROMOTION = {
    # Coins, pieces, fans and what the levels need are CAPTURED for the three levels 1; manager EXP and EXP are LOCAL.
    (_ONE, 1): Promotion(1, 4, 0, 1, 1_000, 11, CAPTURED),
    (_ONE, 2): Promotion(4, 8, 1, 2, 1_700, 400, LOCAL),
    (_ONE, 3): Promotion(10, 12, 2, 2, 2_500, 900, LOCAL),
    (_ONE, 4): Promotion(18, 17, 3, 3, 3_500, 1_350, LOCAL),
    (_ONE, 5): Promotion(27, 21, 4, 3, 5_000, 1_713, LOCAL),  # The levels 1 to 5 need 4,374 together: see below.
    (_ONE, 6): Promotion(36, 25, 5, 4, 8_000, 2_500, CAPTURED),
    (_ONE, 7): Promotion(45, 29, 6, 5, 11_000, 12_215, CAPTURED),
    (_TWO, 1): Promotion(54, 33, 7, 5, 14_000, 4_296, CAPTURED),
    (_THREE, 1): Promotion(54, 33, 7, 5, 14_000, 4_296, CAPTURED),
}
# An idol of the captured account had 4,810 job EXP from this job alone, 10 of them from the tutorial, while the job
# stood 436 EXP above the start of level 6. So 4,374 EXP lie before level 6, 11 of them before level 2.
_AREA_FROM, _AREA_TO = 7, 124
_COINS_BEND, _COINS_TO, _PIECES, _PIECES_TO, _FANS, _FANS_TO = 20, 470, 33, 531, 14_000, 405_000
# REPORTED, with 405,000 fans.
_PROMOTION_END = {(_ONE, 65): (470, 531), (_TWO, 60): (471, 534), (_THREE, 60): (471, 534)}


def promotion(job_id: str, level: int, area: int, last: int) -> Promotion:
    """A level of a promotion. Between area 7, which is captured, and the reported last levels everything is LOCAL."""
    known = PROMOTION.get((job_id, level))
    if known is not None:
        return known
    passed, way = area - _AREA_FROM, _AREA_TO - _AREA_FROM
    bend = 54 + 9 * (_COINS_BEND - _AREA_FROM)
    coins = 54 + 9 * passed if area <= _COINS_BEND else (
        bend + (_COINS_TO - bend) * (area - _COINS_BEND) // (_AREA_TO - _COINS_BEND))
    pieces, fans = _PIECES + (_PIECES_TO - _PIECES) * passed // way, _FANS + (_FANS_TO - _FANS) * passed // way
    ends = _PROMOTION_END.get((job_id, level))
    if ends is not None:
        coins, pieces = ends
    exp = 5 + (area - 6) // 8
    # About as many steps as three rested idols make in one or two promotions, and more for each level.
    steps = 2_500 + 150 * (level - (8 if job_id == _ONE else 2))
    return Promotion(coins, pieces, area, exp, min(fans // 100 * 100, _FANS_TO), 0 if level >= last else exp * steps,
                     REPORTED if ends is not None else LOCAL)


class FanEvent(NamedTuple):
    """One level of a fan event. ``rank_a`` is the satisfaction that rank A needs; all other ranks follow from it."""

    stamina: int  # What an idol must have to come,
    step: int  # and what each fan costs her.
    coefficient: int  # Thousandths of the points of the idol's job level for one fan.
    rank_a: int
    manager_exp: int  # This and the three after it are the amounts of the lowest rank.
    idol_exp: int
    pieces: int
    powder: int
    exp: int  # Job EXP for each fan.
    next_exp: int
    core_limit: int  # Core fan rate, in a thousandth, that this level can bring an idol to.
    source: str


_SHAKE, _PHOTOS, _SIGN = "act-fan-01", "act-fan-02", "act-fan-03"
# (area, value) of the two known levels of act-fan-01: level 3 (area 9) is CAPTURED, level 40 (area 124) is REPORTED.
# Manager EXP, idol EXP, pieces and powder were divided by the rank bonus of the known results; see activity_fan_event.py.
_COEFFICIENT, _RANK_A = ((9, 1_400), (124, 17_600)), ((9, 90_000), (124, 4_080_000))
_MANAGER_EXP, _FAN_PIECES = ((9, 1_555), (123, 221_130)), ((9, 15_291), (124, 1_063_670))
_POWDER = (9, 85), (124, 991)
# The first two follow from the job EXP of other idols of the captured account, if their events ended with rank C.
_IDOL_EXP, _IDOL_EXP_LINE = {7: 5_465, 8: 16_191}, ((9, 23_095), (123, 234_000))
# What the last level of act-fan-03 (35, area 123, REPORTED) has more than act-fan-01 would have in that area:
# coefficient 22,000, rank A at 15,320,000 points, 690,141 pieces and 1,211 powder. act-fan-02 was never captured
# with results; that it lies half-way between the two others is LOCAL.
_EVENT = {_SHAKE: (1.0, 1.0, 1.0, 1.0), _PHOTOS: (1.1304, 1.9702, 0.8205, 1.110),
          _SIGN: (1.2778, 3.8816, 0.6732, 1.2319)}
# (first level, last level): needed stamina and stamina for a fan. The first ones are CAPTURED, as the 600 of the very
# first level, the last ones REPORTED and the 700 LOCAL.
_FIRST_STAMINA = {(_SHAKE, 1): 600, (_SHAKE, 2): 700}
_STAMINA = {_SHAKE: ((3, 800, 8), (40, 1_800, 10)), _PHOTOS: ((1, 800, 7), (38, 1_900, 7)),
            _SIGN: ((1, 1_000, 5), (35, 1_800, 5))}
# Job EXP for each fan and what the first levels need. 800, 1,700, 2,392 and 8,000 are CAPTURED, and so are three EXP
# for each fan of act-fan-01, if they do not depend on something else; the rest is LOCAL.
_FAN_EXP = {_SHAKE: 3, _PHOTOS: 5, _SIGN: 10}
_FAN_NEXT = {_SHAKE: (800, 1_300, 1_700), _PHOTOS: (2_392,), _SIGN: (8_000,)}
_FAN_NEXT_STEP = {_SHAKE: 300, _PHOTOS: 500, _SIGN: 1_000}
# From these levels on the masters show photo recipes in the reward, and the bundled help says so.
FAN_RECIPES_FROM = {_SHAKE: 6, _PHOTOS: 4, _SIGN: 2}
# LOCAL: the help knows a limit for each level but gives no number. An idol of the capture had 398 after level 3.
_CORE_LIMIT = (7, 500), (124, 1_000)


def _straight(area: int, low: tuple[int, int], high: tuple[int, int]) -> float:
    return low[1] + (high[1] - low[1]) * (area - low[0]) / (high[0] - low[0])


def _growing(area: int, low: tuple[int, int], high: tuple[int, int]) -> float:
    """The same growth in every area. The known values lie so far apart that a straight line would be absurd."""
    return low[1] * (high[1] / low[1]) ** ((area - low[0]) / (high[0] - low[0]))


def fan_event(job_id: str, level: int, area: int, last: int) -> FanEvent:
    """A level of a fan event. Everything between the known levels is LOCAL."""
    coefficient, rank_a, pieces, powder = _EVENT[job_id]
    (first, *start), (end, *stop) = _STAMINA[job_id]
    place = (level - first) / (end - first)
    stamina, step = (low + (high - low) * place for low, high in zip(start, stop))
    needs, known = _FAN_NEXT[job_id], (job_id, level) in ((_SHAKE, 3), (_SHAKE, last), (_SIGN, last))
    following = needs[level - 1] if level <= len(needs) else needs[-1] + _FAN_NEXT_STEP[job_id] * (level - len(needs))
    return FanEvent(
        stamina=_FIRST_STAMINA.get((job_id, level)) or round(stamina / 100) * 100, step=round(step),
        coefficient=round(_growing(area, *_COEFFICIENT) * coefficient / 10) * 10,
        rank_a=round(_growing(area, *_RANK_A) * rank_a / 1_000) * 1_000,
        manager_exp=round(_growing(min(area, 123), *_MANAGER_EXP)),
        idol_exp=_IDOL_EXP.get(area) or round(_straight(min(area, 123), *_IDOL_EXP_LINE)),
        pieces=round(_growing(area, *_FAN_PIECES) * pieces), powder=round(_straight(area, *_POWDER) * powder),
        exp=_FAN_EXP[job_id], next_exp=0 if level >= last else following,
        core_limit=int(_straight(area, *_CORE_LIMIT)) if area < 125 else 1_000,
        source=LOCAL if not known else CAPTURED if level < last else REPORTED)


def genre(place: str) -> str:
    """How the official replies spell a stage in ``subGenre``: its identity with hyphens, in every captured row."""
    return place.replace("_", "-")


def next_exp(job_id: str, level: int, area: int, last: int) -> int:
    """The job EXP that raises this level; 0 for the last one, which the game shows as MAX."""
    if level >= last:
        return 0
    if job_id.startswith("act-pro"):
        return promotion(job_id, level, area, last).next_exp
    if job_id.startswith("act-fan"):
        return fan_event(job_id, level, area, last).next_exp
    return REFRESH_NEXT
