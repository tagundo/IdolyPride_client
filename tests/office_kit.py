"""Small masters and accounts for the union, the staff and the VENUS office. Not a test module.

Area 1 of the small masters opens the union and area 2 the office. The unions,
the staff levels and their resets are the original embedded tables.
"""
from feature_kit import Kit, masters

LOGIN = "/api.Home/Login"
DAILY, NORMAL = 1, 3
PROGRESS, CLEAR, RECEIVED = 1, 2, 4
MEDAL, GOLD_POINT = 5, 1  # UserPointType
# Bond points of the levels 1 to 5 and what they add to the idol.
BONDS = ((0, 0, 0), (10, 2, 20), (30, 1, 20), (60, 3, 40), (100, 2, 30))


def condition(identity, **settings):
    return {"id": identity, "settings": [settings]}


def mission(identity, kind, tiers, *, idol="", bond=0, trust=0, view="", targets=(), category=NORMAL):
    return {"id": identity, "categoryType": category, "missionType": kind, "targetIds": list(targets), "viewConditionId": view,
            "eventMissionId": "", "companyEnjoyCharacterId": idol, "companyEnjoyCharacterMissionCategoryType": bond,
            "companyTrustMissionCategoryType": trust,
            "progresses": [{"threshold": str(threshold), "rewardSetId": reward} for threshold, reward in tiers]}


def points(kind, amount):
    return "rd_auto;company_point;company_grade_point-" + kind + ";" + str(amount)


def tables(*missions):
    rows = masters()
    idols = [{**row, "companyEnjoyStories": [
        {"number": number, "storyId": f"st-bond-{row['id'][5:]}-{number}", "viewConditionId": "cd-office",
         "unlockConditionId": f"cd-bond-{row['id'][5:]}-{number + 1}"} for number in (1, 2)]} for row in rows["Character"]]
    names = [row["id"][5:] for row in idols]
    memory = {**rows["Character"][0], "id": "char-memory", "type": 3, "companyEnjoyStories": []}
    level_rewards = {1: "rd_auto;item;item-card_skill;2", 2: "rd_auto;stone;;30", 3: "", 4: "rd-outfit-{}", 5: "rd-title-{}"}
    return {
        "Character": [*idols, memory],
        "Setting": [{**rows["Setting"][0], "companyBulkReceiveMissionCountLimit": 3,
                     "companyUseObtainEnjoyPointItemLimitCount": 100}],
        "FunctionLock": [{"type": 12, "unlockConditionId": "cd-union"}, {"type": 42, "unlockConditionId": "cd-union"},
                         {"type": 39, "unlockConditionId": "cd-office"}],
        "Condition": [*rows["Condition"], condition("cd-union", clearArea={"areaId": "area-main-001"}),
                      condition("cd-office", clearArea={"areaId": "area-main-002"}),
                      condition("cd-staff-level-limit-break-24-0624", clearArea={"areaId": "area-main-001"}),
                      condition("cd-unlock-staff-level-23-0113", term={"nowAfter": "1673578800000", "nowBefore": "0"}),
                      *(condition(f"cd-bond-{name}-{level}",
                                  companyEnjoyCharacterLevelGte={"characterId": "char-" + name, "levelGte": level})
                        for name in names for level in (2, 3))],
        "Item": [*rows["Item"], *({"id": identity, "type": kind, "value": 1, "salePrice": 0, "description": ""}
                                  for identity, kind in (("item-staff-limit-break", 18), ("item-present", 13001)))],
        "Story": [*rows["Story"], *({"id": f"st-bond-{name}-{number}", "rewardId": "rd_auto;stone;;30"}
                                    for name in names for number in (1, 2))],
        "Emblem": [*rows["Emblem"], *({"id": identity, "autoProvideConditionId": ""}
                                      for identity in ("emb-office", *("emb-bond-" + name for name in names)))],
        "CompanyPoint": [{"id": "company_grade_point-" + name}
                         for name in ("trust", "salaly", *("enjoy-" + name for name in names))],
        "CompanyGrade": [{"id": "grade-1", "requiredPoint": "0", "achieveRewardId": ""},
                         {"id": "grade-2", "requiredPoint": "100", "achieveRewardId": "rd_auto;item;item-staff-limit-break;1"},
                         {"id": "grade-3", "requiredPoint": "200", "achieveRewardId": "rd_auto;emblem;emb-office;1"}],
        "CompanyTrustLevel": [{"levelKey": 1, "requiredPoint": "0", "achieveRewardId": ""},
                              {"levelKey": 2, "requiredPoint": "50", "achieveRewardId": "rd_auto;item;item-present;3"},
                              {"levelKey": 3, "requiredPoint": "90", "achieveRewardId": "rd_auto;stone;;40"}],
        "CompanyEnjoyCharacterLevel": [
            {"levelKey": level, "requiredPoint": str(required), "bonusParameterType": parameter, "bonusParameterUpPermil": permil}
            for level, (required, parameter, permil) in enumerate(BONDS, 1)],
        "CompanyEnjoyCharacterLevelSetting": [
            {"characterId": "char-" + name, "levelKey": level, "achieveRewardId": reward.format(name)}
            for name in names for level, reward in level_rewards.items()],
        "CompanyEnjoyObtainPointItemSetting": [
            {"characterId": "char-" + name, "itemId": "item-present", "growthType": 1, "obtainPoint": 40 if name == "b" else 20}
            for name in names],
        "Reward": [*rows["Reward"], *({"id": "rd-outfit-" + name, "resources": [
            {"resourceType": 5, "resourceId": f"cos-{name}-star", "amount": 1},
            {"resourceType": 15, "resourceId": "", "amount": 200}]} for name in names),
            *({"id": "rd-title-" + name, "resources": [
                {"resourceType": 17, "resourceId": "emb-bond-" + name, "amount": 1}]} for name in names)],
        "Mission": list(missions)}


def open_union(snapshot):
    snapshot.areas.add(areaId="area-main-001", clearQuestCount=2)


def open_office(snapshot):
    open_union(snapshot)
    snapshot.areas.add(areaId="area-main-002", clearQuestCount=1)


def new_kit(tmp_path, *missions, edit=lambda snapshot: None, unlock=open_office, **options):
    def change(snapshot):
        unlock(snapshot)
        edit(snapshot)
    return Kit(tmp_path, tables=tables(*missions), edit=change, **options)


def point(snapshot, kind=MEDAL):
    return next((row.amount for row in snapshot.points if row.pointType == kind), 0)


def item(snapshot, identity):
    return sum(row.amount for row in snapshot.items if row.itemId == identity)


def idol(snapshot, name="a"):
    return next(row for row in snapshot.characters if row.characterId == "char-" + name)
