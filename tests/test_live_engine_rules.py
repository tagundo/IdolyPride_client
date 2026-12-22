"""The local rules of the real calculator on a small invented live.

IDOLY_LIVE_LIBRARY names a locally built C ABI v1 library. Master data is not
needed: every quest, skill and card below is made up, so that each expected
number follows from the rule that its test names.
"""
import base64
from collections import Counter
import os
from pathlib import Path

from google.protobuf import message_factory
import pytest

from idoly_local.live_engine import NativeLiveEngine
from idoly_local.rpc import RpcCode, RpcFailure
from feature_kit import schema as real_schema

BEAT, ACTIVE = 1, 2
DANCE_UP, VOCAL_UP, STAMINA_CUT, BEAT_BOOST = 1, 2, 9, 57  # StatusEffectType
START, ALWAYS = "tg-live_start", "tg-beat"
STATUS = {"dance_up": 13, "vocal_up": 14, "stamina_consumption_reduction": 11, "beat_boost": 109}


@pytest.fixture(scope="module")
def live():
    library = os.environ.get("IDOLY_LIVE_LIBRARY")
    if not library:
        pytest.skip("IDOLY_LIVE_LIBRARY does not name a built native live library")
    return Live(real_schema(), NativeLiveEngine(Path(library)))


def passive(identity, *effects, trigger=START, category=3, **level):
    return {"id": identity, "categoryType": category, "levels": [{
        "level": 1, "triggerId": trigger, "probabilityPermil": 1000,
        "skillDetails": [{"efficacyId": effect} for effect in effects], **level}]}


class Live:
    def __init__(self, schema, engine):
        self.schema, self.engine = schema, engine

    def pack(self, name, *rows):
        kind = message_factory.GetMessageClass(self.schema.pool.FindMessageTypeByName(name))
        return [base64.b64encode(kind(**row).SerializeToString()).decode("ascii") for row in rows]

    def prepare(self, chart, *, technique=0, difficulty=48, stamina=1000, skills=(), facts=(), version=1, vocal=100000,
                sides=1, stage=(), clear_score=1, seed=5):
        """``skills`` are master rows by lane, learned at level 1 in the order given; ``facts`` add to one lane."""
        skills, facts = dict(skills), dict(facts)
        rows = {row["id"]: row for learned in (*skills.values(), stage) for row in learned}
        effects = sorted({detail["efficacyId"] for row in rows.values() for level in row["levels"]
                          for detail in level["skillDetails"]})
        def efficacy(identity):
            name, *rest = identity.removeprefix("ef-").split("-")
            if name in STATUS:
                return {"id": identity, "type": STATUS[name], "grade": int(rest[0]), "maxGrade": 20,
                        "skillTargetId": "-".join(rest[1:3])}
            return {"id": identity, "type": 67 if "less" in name else 1}
        def reference(index, row, kind):
            return {"index": index, "skillId": row["id"], "skillLevel": 1, "possessionType": kind}
        users, cards = [], []
        for side in range(sides):
            lanes = range(side * 5 + 1, side * 5 + 6)
            users.append({"index": side + 1, "userDeck": {"bonusSkills": [
                reference(3001 + number, row, 4) for number, row in enumerate(stage)], "cards": [{
                    "index": lane, "cardId": f"card-{lane}", "vocal": vocal, "stamina": stamina, "technique": technique,
                    "mental": 1000, "skills": [reference(number, row, 1) for number, row in enumerate(skills.get(lane, ()), 1)]}
                    for lane in lanes]}})
            cards += [{"index": lane, "character_id": f"char-{lane}", "group_id": "group", "type": 1, "attribute": 2,
                       "light_fans": 0, "middle_fans": 0, "heavy_fans": 0, **facts.get(lane, {})} for lane in lanes]
        rows_of_chart = [{"id": "chart", "number": number, "type": kind, "position": int(kind != BEAT)}
                         for number, kind in enumerate(chart, 1)]
        return {"input_version": version, "seed": seed, "music_id": "music-invented", "cards": cards, "proto": {
            "Quest": self.pack("master.Quest", {
                "id": "quest", "musicId": "music-invented", "difficultyLevel": difficulty, "maxCapacity": 50,
                "mentalThreshold": 1, "clearScore": clear_score, "beatVocalWeightPermil": 1000,
                "activeSkillWeightPermil": 1000, "skillStaminaWeightPermil": 1000, "position1AttributeType": 2}),
            "Setting": self.pack("master.Setting", {
                "liveMaxParameterBonusPermil": 1000000, "liveMinimumGuaranteedAudienceAmount": 10,
                "statusEffectTypeStrengthList": [DANCE_UP, VOCAL_UP, STAMINA_CUT, BEAT_BOOST]}),
            "Chart": self.pack("master.MusicChartPattern", *rows_of_chart),
            "ReferenceChart": self.pack("master.MusicChartPattern", *rows_of_chart),
            "QuestPressure": self.pack("master.QuestPressure", {"id": "pressure", "weightPermil": 1000}),
            "QuestAudienceAdvantage": self.pack("master.QuestAudienceAdvantage", {"id": "audience", "advantagePermil": 1000}),
            "ComboAdvantage": self.pack("master.ComboAdvantage", {"id": "combo", "advantagePermil": 1000}),
            "QuestStaminaConsumption": self.pack("master.QuestStaminaConsumption", {
                "remainStaminaRatioPercent": 100, "skillTargetParameterWeightPermil": 1000}),
            "Skill": self.pack("master.Skill", *rows.values()),
            "SkillEfficacy": self.pack("master.SkillEfficacy", *map(efficacy, effects)),
            "SkillTrigger": self.pack("master.SkillTrigger", {"id": ALWAYS, "type": 1}, {"id": START, "type": 2}),
            "SkillTarget": self.pack("master.SkillTarget", {"id": "target-all", "type": 2}),
            "UserInfo": self.pack("api.LiveUserInfo", *users)}}

    def play(self, chart, **values):
        result = message_factory.GetMessageClass(self.schema.pool.FindMessageTypeByName("api.LiveResult"))
        return result.FromString(self.engine.simulate(self.prepare(chart, **values)))


def lane(statuses, index=1):
    return next(row for row in statuses if row.cardIndex == index)


def effect(statuses, kind, index=1):
    return next((row for row in lane(statuses, index).effects if row.statusType == kind), None)


@pytest.mark.parametrize("technique,difficulty,rate", (
    (100, 1, 0.03 * 100 / 26), (100, 26, 0.03 * 100 / 26), (100, 48, 0.0625), (160, 48, 0.1), (100, 147, 0.0204),
    (800, 48, 0.5), (1979, 48, 0.5), (0, 1, 0)))
def test_the_critical_rate_grows_with_technique_up_to_one_half(live, technique, difficulty, rate):
    beats = sum(live.play([BEAT] * 1000, technique=technique, difficulty=difficulty, seed=seed).userInfos[0]
                .userResult.criticalCount for seed in range(4))
    assert abs(beats - 20000 * rate) <= 4 * (20000 * rate * (1 - rate)) ** 0.5


def test_beat_boost_takes_stamina_from_beats_and_stops_when_it_is_short(live):
    boost = {1: [passive("boost", "ef-beat_boost-9-target-all-40")]}
    chart = [BEAT] * 3 + [ACTIVE] + [BEAT] * 3
    rich, poor, short = (live.play(chart, skills=boost, stamina=stamina) for stamina in (1000, 17, 60))
    # Every skill chart leaves the stamina alone; each beat takes 18 for stage 9.
    assert [lane(row.cardStatuses).stamina for row in rich.charts] == [982, 964, 946, 946, 928, 910, 892]
    assert [lane(row.cardStatuses).stamina for row in short.charts] == [42, 24, 6, 6, 6, 6, 6]
    assert {lane(row.cardStatuses).stamina for row in poor.charts} == {17}
    for result in (rich, poor, short):  # The status is shown with its value and cost, also while it does nothing.
        assert {(row.grade, row.value, row.value2) for chart in result.charts for row in lane(chart.cardStatuses).effects} == {
            (9, 1350, 18)}
    # The same seed gives the same jitter, so 1350 permil more is the only difference.
    for full, none, some, paid in zip(rich.charts, poor.charts, short.charts, (True,) * 3 + (False,) * 4):
        for index, beat in enumerate(full.beats):
            assert abs(beat.score - none.beats[index].score * 2.35) < 3 and none.beats[index].score > 0
            assert some.beats[index].score == (full if paid else none).beats[index].score


def test_a_status_that_cuts_stamina_consumption_makes_beat_boost_cheaper(live):
    skills = {1: [passive("boost", "ef-beat_boost-9-target-all-40", "ef-stamina_consumption_reduction-6-target-all-2")]}
    result = live.play([BEAT] * 4, skills=skills, stamina=500)
    # 18 * 0.7 is 12.6 and becomes 12; the cut lasts two beats.
    assert [lane(row.cardStatuses).stamina for row in result.charts] == [488, 476, 458, 440]


@pytest.mark.parametrize("kind,holder,expected", (
    (27, 2, {2: (7, 10)}), (28, 2, {2: (4, 13)}), (29, 1, dict.fromkeys(range(1, 6), (7, 10))),
    (30, 1, dict.fromkeys(range(1, 6), (4, 13))), (29, 2, {}), (30, 2, {})))
def test_a_status_modifier_changes_stages_or_beats_for_the_receiver_or_the_giver(live, kind, holder, expected):
    skills = {1: [passive("up", "ef-dance_up-4-target-all-10", "ef-vocal_up-4-target-all-10")]}
    facts = {holder: {"modifiers": [{"type": kind, "status": DANCE_UP, "amount": 3}]}}
    statuses = live.play([BEAT], skills=skills, facts=facts, version=3).preChart.cardStatuses
    read = lambda status: {index: (row.grade, row.remainEffectedChartCount) for index in range(1, 6)
                           if (row := effect(statuses, status, index)) is not None}
    assert read(DANCE_UP) == {**dict.fromkeys(range(1, 6), (4, 10)), **expected}
    assert read(VOCAL_UP) == dict.fromkeys(range(1, 6), (4, 10))


def test_a_cooldown_cut_shortens_only_the_skill_of_its_own_slot(live):
    skill = lambda name, category: passive(name, "ef-score_get-1000-chart_dependence", trigger="", category=category, coolTime=20)
    skills = {1: [skill("one", 2), skill("two", 3)]}
    def cooldowns(bonuses):
        result = live.play([ACTIVE, BEAT], skills=skills, facts={1: {"bonuses": bonuses}}, version=3)
        assert result.userInfos[0].userResult.hitCount == 1
        return [row.coolTime for row in lane(result.charts[1].cardStatuses).skillStatuses]
    first, second = cooldowns({})
    assert first == 18 and second > 0
    assert cooldowns({"31": 5}) == [first - 5, second] and cooldowns({"32": 5}) == [first, second - 5]
    assert cooldowns({"33": 5}) == [first, second] and cooldowns({"31": 500})[0] == 0


def test_every_input_version_gives_the_same_result_for_the_same_unit(live):
    skills = {1: [passive("boost", "ef-beat_boost-9-target-all-5")]}
    raw = [live.engine.simulate(live.prepare([BEAT] * 9, technique=300, skills=skills, version=version)) for version in (1, 2, 3)]
    assert raw[0] == raw[1] == raw[2]
    bonuses = {1: {"bonuses": {"18": 500}}}
    raw = [live.engine.simulate(live.prepare([BEAT] * 9, facts=bonuses, version=version)) for version in (2, 3)]
    assert raw[0] == raw[1]


MODIFIER = {"type": 27, "status": DANCE_UP, "amount": 1}


@pytest.mark.parametrize("version,facts", (
    (0, {}), (4, {}), (1, {"bonuses": {}}), (2, {"bonuses": {"31": 1}}), (1, {"modifiers": []}), (2, {"modifiers": [MODIFIER]}),
    *((3, {"bonuses": {kind: value}}) for kind, value in (("1", 1), ("16", 1), ("24", 1), ("27", 1), ("34", 1), ("31", -1))),
    *((3, {"modifiers": [{**MODIFIER, **change}]}) for change in (
        {"type": 26}, {"type": 31}, {"status": 0}, {"status": 5}, {"status": 9999}, {"amount": 0}, {"amount": -1},
        {"amount": 1001}, {"extra": 1})),
    (3, {"modifiers": [MODIFIER] * 65})))
def test_facts_that_a_version_does_not_know_are_refused_and_never_ignored(live, version, facts):
    with pytest.raises(RpcFailure) as failure:
        live.play([BEAT], facts={1: facts}, version=version)
    assert failure.value.code == RpcCode.INVALID_ARGUMENT


def test_a_value_with_a_stray_dot_counts_like_the_number_before_it(live):
    """The master writes 16100. in one identity, and 1610% in the text of that skill."""
    def play(value):
        skill = passive("score", f"ef-score_get_by_less_combo_count-{value}-chart_dependence", trigger="", category=2)
        return live.play([BEAT, ACTIVE], skills={1: [skill]})
    dotted, plain = play("16100."), play("16100")
    assert dotted == plain and dotted.charts[1].activatedSkill.score > 0
    with pytest.raises(RpcFailure) as failure:
        play("16100.5")
    assert failure.value.code == RpcCode.UNIMPLEMENTED


def test_a_reply_carries_the_attempts_but_no_text_of_the_engine(live):
    skills = {1: [passive("start", "ef-dance_up-1-target-all-5"), passive("late", "ef-vocal_up-1-target-all-5", trigger=ALWAYS, coolTime=3),
                  passive("score", "ef-score_get-1000-chart_dependence", trigger="", category=2, limitCount=1)]}
    result = live.play([BEAT, ACTIVE, ACTIVE], skills=skills)
    attempts = [*result.activatedPassiveSkills, *(row for chart in result.charts for row in chart.activatedPassiveSkills),
                *(chart.activatedSkill for chart in result.charts if chart.HasField("activatedSkill"))]
    assert {row.activated for row in attempts} == {True, False} and not any(row.descriptions for row in attempts)
    assert result.charts[2].activatedSkill.failures and "位置" not in str(result) and not result.detailLogId


def test_a_battle_keeps_two_sides_apart_and_a_tie_is_not_a_win(live):
    stage = [passive("stage", "ef-dance_up-2-target-all-9")]
    result = live.play([BEAT] * 5, sides=2, stage=stage, clear_score=0)
    assert [row.cardIndex for row in result.activatedPassiveSkills] == [999, 1000]
    assert Counter(beat.cardIndex for row in result.charts for beat in row.beats) == dict.fromkeys(range(1, 11), 5)
    assert [effect(result.preChart.cardStatuses, DANCE_UP, index).statusReasons[0].skillIndex for index in (1, 6)] == [3001] * 2
    own, other = (row.userResult.score for row in result.userInfos)
    assert own != other and result.cleared == (own > other)
    tie = live.play([BEAT] * 5, sides=2, vocal=0, clear_score=0)
    assert [row.userResult.score for row in tie.userInfos] == [0, 0] and not tie.cleared
