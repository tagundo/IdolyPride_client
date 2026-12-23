"""The VENUS office of the ordinary account: bonds, performance, attendance, and what they pay.

Three kinds of points make the rank of the office: the bond points of each idol,
performance points and the points of the salary. The masters give every level,
reward, present and mission; the 6.1.1 client gives the flags and lists that its
screens need. The missions themselves belong to missions.py, the salary to
salary.py and the outings, which start on the page of an idol, to outings.py.
company.py keeps serving the media account. docs/union-and-office.md says what
is known and what is not.
"""
from __future__ import annotations

from collections.abc import Callable
from functools import cached_property
from typing import NamedTuple

from .card_growth import function_open
from .character_projection import refresh_bond_bonus
from .feature_context import Feature, FeatureContext
from .grants import COMPANY_POINT, COSTUME, EMBLEM, HAIR, ITEM, Resource, write_results
from .missions import Missions
from .rpc import RpcCode, RpcFailure
from .salary import Salaries

# Local rules, because no master, help text or capture holds them -----------------------------
# The account alone has no rank among other managers: the game then says "out of the ranking".
NO_RANK = 0
# The own row of a ranking still needs a number, because the client has no colour for a row 0 (0x534c21c).
ONLY_ROW = 1
# An imported account that already has bond or performance points when this server first sees its open office
# has received the reward of every level that it has reached, except one whose outfit or title it does not own.
# Its official claims are in no part of the data. Any other account has received nothing yet.
# A present counts for the missions by its pieces.
# ---------------------------------------------------------------------------------------------

_TOP, _IDOL = "/api.Company/Top", "/api.Company/EnjoyCharacterTop"
_RANKING, _IDOL_RANKING = "/api.Company/ListRanking", "/api.Company/ListEnjoyCharacterRanking"
_STORY = "/api.Story/ReadCharacterCompanyEnjoyStory"
_LOCK, _TUTORIAL, _BOND_TUTORIAL = 39, 41, 44
_DOCUMENT = "company"
_BOND_POINT = "company_grade_point-enjoy-"
_READ = 2
_CLAIMABLE = (2, 3)  # MissionStatusType Clear and NotReceived.
_TABLES = ("CompanyGrade", "CompanyTrustLevel", "CompanyEnjoyCharacterLevel", "CompanyEnjoyCharacterLevelSetting",
           "CompanyEnjoyObtainPointItemSetting", "CompanyPoint", "FunctionLock", "Condition", "Character")
GRADE, TRUST = "grade", "trust"  # Names of the first two ladders. Every other one has the name of its idol.


class _Step(NamedTuple):
    """One level of a ladder; ``reward`` is empty for a level that pays nothing."""

    points: int
    reward: str


class _View(NamedTuple):
    """What a reply that changes nothing needs of a transaction."""

    context: FeatureContext
    snapshot: object
    now_ms: int
    load: Callable[[str], dict | None]


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local office: " + reason)


def check_company(document):
    """Accept only the document that this version writes: the received levels of every ladder."""
    if (set(document) != {"version", "received"} or type(document["version"]) is not int or document["version"] != 1
            or type(document["received"]) is not dict):
        raise ValueError("unknown office document")
    for name, keys in document["received"].items():
        kind = str if name == GRADE else int
        if (not name or type(keys) is not list or any(type(key) is not kind or not key for key in keys)
                or len(set(keys)) != len(keys)):
            raise ValueError("unknown office rewards")


class CompanyGrowth(Feature):
    """Answers /api.Company/* and /api.Story/ReadCharacterCompanyEnjoyStory."""

    documents = {_DOCUMENT: check_company}
    emits = frozenset({"company_present"})
    office = True

    def __init__(self, context):
        super().__init__(context)
        self._seen = None  # The last account that a screen has read, and its parsed form.

    @property
    def tutorials(self):
        """Home starts the one of the bonds as soon as the one of the office is finished (0x45f2a64)."""
        return frozenset((_TUTORIAL, _BOND_TUTORIAL)) if self._ladders else frozenset()

    @cached_property
    def _ladders(self) -> dict[str, dict]:
        """The steps of the office rank, of the performance level and of every bond, upwards; {} without masters."""
        catalog = self.context.catalog
        if _TOP not in self.context.schema.methods or not catalog.available(*_TABLES):
            return {}
        bonds = {row["levelKey"]: int(row["requiredPoint"]) for row in catalog.rows("CompanyEnjoyCharacterLevel")}
        ladders = {
            GRADE: {row["id"]: _Step(int(row["requiredPoint"]), row["achieveRewardId"])
                    for row in catalog.rows("CompanyGrade")},
            TRUST: {row["levelKey"]: _Step(int(row["requiredPoint"]), row["achieveRewardId"])
                    for row in catalog.rows("CompanyTrustLevel")}}
        for row in catalog.rows("CompanyEnjoyCharacterLevelSetting"):  # Only the ordinary idols have rows.
            ladders.setdefault(row["characterId"], {})[row["levelKey"]] = _Step(
                bonds[row["levelKey"]], row["achieveRewardId"])
        return {name: dict(sorted(steps.items(), key=lambda entry: entry[1].points)) for name, steps in ladders.items()}

    @cached_property
    def _presents(self) -> dict[tuple[str, str], int]:
        """Bond points of one piece by idol and item."""
        return {(row["characterId"], row["itemId"]): row["obtainPoint"]
                for row in self.context.catalog.rows("CompanyEnjoyObtainPointItemSetting")}

    # What the account has

    @staticmethod
    def _points(snapshot) -> dict[str, int]:
        """The points of every ladder."""
        company = snapshot.company
        return {GRADE: company.enjoyPoint + company.trustPoint + company.salaryPoint, TRUST: company.trustPoint,
                **{row.characterId: row.companyEnjoyPoint for row in snapshot.characters}}

    def _open(self, snapshot, received) -> dict[str, list]:
        """The levels with a reward that is reached and not received yet, by ladder; only ladders that have one."""
        found = {}
        for name, points in self._points(snapshot).items():
            had = set(received.get(name, ()))
            keys = [key for key, step in self._ladders.get(name, {}).items()
                    if step.reward and step.points <= points and key not in had]
            if keys:
                found[name] = keys
        return found

    def _begin(self, tx) -> dict:
        """The document of an office that this server sees open for the first time."""
        company, received = tx.snapshot.company, {}
        if not tx.starter_version and (company.enjoyPoint or company.trustPoint):
            owned = {*(row.costumeId for row in tx.snapshot.costumes), *(row.emblemId for row in tx.snapshot.emblems)}
            for name, keys in self._open(tx.snapshot, {}).items():
                received[name] = [key for key in keys if all(
                    row.id in owned for row in self.context.grants.resources(self._ladders[name][key].reward)
                    if row.kind in (COSTUME, EMBLEM))]
        return {"version": 1, "received": received}

    def _office(self, tx) -> dict | None:
        """The document of an open office; None while it is locked. The first call begins it."""
        document = tx.load(_DOCUMENT)
        if document is None and self._ladders and function_open(tx, _LOCK):
            document = self._begin(tx)
            tx.store(_DOCUMENT, document)
            refresh_bond_bonus(tx)
        return document

    def settle(self, tx):
        """Open the office with the area that unlocks it.

        Home then reads the rank of the office without looking whether there is one
        (0x47ca03c), so an imported account that never had it could not go Home.
        """
        self._seen = None
        if "company" not in tx.snapshot.DESCRIPTOR.fields_by_name:  # Reduced protocols lack the office.
            return
        if not tx.snapshot.HasField("company"):
            if not self.context.catalog.available("FunctionLock", "Condition") or not function_open(tx, _LOCK):
                return
            tx.snapshot.company.SetInParent()
            tx.touch(tx.snapshot.company)
        self._office(tx)

    def on_login(self, tx, login):
        """Lives read the stored bonus rows, so an account from elsewhere must have the right ones."""
        if self._ladders and tx.load(_DOCUMENT) is not None:
            refresh_bond_bonus(tx)

    def fill_home(self, home, snapshot):
        """The badges of the office and of the bond button, by the rule of the game itself (0x536e3fc)."""
        document = self.context.document(_DOCUMENT) if self._ladders else None
        if document is None:
            return
        owners = {idol for _row, idol in self._cleared(snapshot)}
        waiting = self._open(snapshot, document["received"])
        home.companyInfo.isReceivableRewards = bool(waiting or owners)
        home.companyInfo.isReceivableEnjoyRewards = bool((waiting.keys() - {GRADE, TRUST}) | (owners - {""}))

    def _cleared(self, snapshot):
        """Every mission of the office with a reward to receive, and the idol it belongs to, if any."""
        masters = self.context.catalog.ids("Mission")
        for row in snapshot.missions:
            master = masters.get(row.missionId) if row.statusType in _CLAIMABLE else None
            if master is not None and (master["companyEnjoyCharacterId"] or master["companyTrustMissionCategoryType"]):
                yield row, master["companyEnjoyCharacterId"]

    # Requests

    def handle(self, path, plain, request_id):
        screen = {_TOP: self._top, _IDOL: self._idol, _RANKING: self._ranking,
                  _IDOL_RANKING: self._idol_ranking}.get(path)
        change = {"/api.Company/ReceiveGradeRewards": self._receive_grades,
                  "/api.Company/ReceiveTrustLevelRewards": self._receive_trust,
                  "/api.Company/ReceiveEnjoyCharacterLevelRewards": self._receive_bond,
                  "/api.Company/BulkReceiveEnjoyCharacterLevelRewards": self._receive_bonds,
                  "/api.Company/BulkReceiveMission": self._receive_missions,
                  "/api.Company/BulkReceiveEnjoy": self._receive_bond_missions,
                  "/api.Company/UseEnjoyObtainPointItem": self._give, _STORY: self._read}.get(path)
        if screen is None and change is None:
            return None
        if not self._ladders:
            _fail("the original tables are missing")
        if screen is not None:
            return self._show(path, plain, screen)

        def run(tx):
            document = self._office(tx)
            if document is None:
                _fail("the office is still locked")
            change(tx, document)

        return self.context.mutate(path, plain, run, request_id=request_id, receipt=True)

    # Screens

    def _show(self, path, plain, fill):
        """Fill a screen from the saved account.

        The office opens with a ``Top`` that reports the missions, and repeats it
        without them after every claim (0x536dcb0). Only that first one counts, in
        a transaction of its own, whose reply brings the changed rows. The game
        asks for up to twenty idols in a row, so these judge nothing, and the
        account is parsed for the first of them only.
        """
        request, held = self.context.request(path, plain), []
        view = _View(self.context, self._account(), self.context.now_ms(), self.context.document)
        if view.load(_DOCUMENT) is None and not function_open(view, _LOCK):
            _fail("the office is still locked")
        if path == _TOP and not request.isSkipReportMissions or view.load(_DOCUMENT) is None:
            response = self.context.schema.response_type(path).FromString(self.context.mutate(path, plain, held.append))
            view = view._replace(snapshot=held[0].snapshot)
            # The request has no identity, so a repeated one must bring again what the badges of the game need.
            updated = response.commonResponse.updatedData.missions
            sent = {row.missionId for row in updated}
            updated.extend(row for row, _idol in self._cleared(view.snapshot) if row.missionId not in sent)
        else:
            response = self.context.schema.response_type(path)()
            response.commonResponse.SetInParent()
        fill(request, response, view, view.load(_DOCUMENT)["received"])
        return response.SerializeToString()

    def _account(self):
        """The saved account, only for reading."""
        saved, seen = self.context.state.snapshot(self.context.profile), self._seen
        if seen is None or seen[0] != saved:
            seen = self._seen = saved, self.context.read()
        return seen[1]

    def _top(self, request, response, view, received):
        waiting = self._open(view.snapshot, received)
        # The game sorts the levels itself, highest first, but shows the ranks as they come (0x53506ac).
        for key in reversed(self._ladders[GRADE]):
            response.companyGradeInfos.add(id=key, **self._flags(GRADE, key, waiting, received))
        for key in self._ladders[TRUST]:
            response.trustLevelInfos.add(levelKey=key, **self._flags(TRUST, key, waiting, received))
        self._missions(view, "", range(1, 5), response.trustMissionInfos)
        response.currentRank = NO_RANK
        response.receivableLevelRewardEnjoyCharacterIds.extend(name for name in waiting if name not in (GRADE, TRUST))
        salaries = self.context.feature(Salaries)
        response.thisMonthSalaryPoint = salaries.office_points() if salaries is not None else 0

    def _idol(self, request, response, view, received):
        idol = self._owned(view.snapshot, request.characterId)
        waiting = self._open(view.snapshot, received)
        # The game takes the idol from the first level and all three groups for granted (0x536cfd0, 0x52eeb78).
        for key in self._ladders[idol.characterId]:
            response.enjoyLevelInfos.add(characterId=idol.characterId, levelKey=key,
                                         **self._flags(idol.characterId, key, waiting, received))
        self._missions(view, idol.characterId, range(1, 4), response.missionInfos)
        response.currentRank = NO_RANK

    @staticmethod
    def _flags(name, key, waiting, received):
        return {"isReceivable": key in waiting.get(name, ()), "isAlreadyReceived": key in received.get(name, ())}

    def _missions(self, view, idol, categories, target):
        missions = self.context.feature(Missions)
        for category in categories:
            missions.fill_office(view, idol, category, target.add(categoryType=category).userMissions)

    def _ranking(self, request, response, view, received):
        user, company = view.snapshot.user, view.snapshot.company
        total = self._points(view.snapshot)[GRADE]
        response.rankingInfos.add(
            userId=view.snapshot.userPublic.publicUserId, currentRank=ONLY_ROW, managerName=user.name,
            emblemId=user.emblemId, currentPoint=total, currentEnjoyPoint=company.enjoyPoint,
            currentTrustPoint=company.trustPoint, currentSalaryPoint=company.salaryPoint)
        response.selfPoint, response.selfRank = total, NO_RANK

    def _idol_ranking(self, request, response, view, received):
        user, idol = view.snapshot.user, self._owned(view.snapshot, request.characterId)
        response.rankingInfos.add(
            userId=view.snapshot.userPublic.publicUserId, currentRank=ONLY_ROW, managerName=user.name,
            emblemId=user.emblemId, currentEnjoyPoint=idol.companyEnjoyPoint)
        response.selfPoint, response.selfRank = idol.companyEnjoyPoint, NO_RANK

    def _owned(self, snapshot, identity):
        """An owned idol with bond levels: neither a memory nor a collaboration idol has them."""
        if identity not in self._ladders or identity in (GRADE, TRUST):
            _fail("this idol has no bond levels", RpcCode.INVALID_ARGUMENT)
        row = next((row for row in snapshot.characters if row.characterId == identity), None)
        if row is None:
            _fail("the idol is not in the account")
        return row

    # Rewards of levels

    def _receive_grades(self, tx, document):
        self._receive(tx, document, GRADE, list(tx.request.gradeIds))

    def _receive_trust(self, tx, document):
        self._receive(tx, document, TRUST, list(tx.request.levelKeys))

    def _receive_bond(self, tx, document):
        self._receive(tx, document, self._owned(tx.snapshot, tx.request.characterId).characterId,
                      list(tx.request.levelKeys))

    def _receive(self, tx, document, name, keys):
        """Pay the named levels. One that is not open is passed over; it is refused when none is."""
        if not keys or len(set(keys)) != len(keys) or any(key not in self._ladders[name] for key in keys):
            _fail("different known levels are required", RpcCode.INVALID_ARGUMENT)
        waiting = self._open(tx.snapshot, document["received"]).get(name, ())
        keys = [key for key in keys if key in waiting]
        if not keys:
            _fail("there is no reward to receive")
        write_results(self._pay(tx, document, name, keys), tx.response.results)

    def _pay(self, tx, document, name, keys):
        """Grant these open levels of one ladder and remember them.

        A reward that does not fit into the account stays open; it is refused when none fits.
        """
        check, rewards = self.context.grants.check, {key: self._reward(self._ladders[name][key].reward) for key in keys}
        accepted, paid = [row for reward in rewards.values() for row in reward], keys
        try:
            check(tx, accepted)
        except RpcFailure as failure:
            accepted, paid = [], []
            for key, reward in rewards.items():
                try:
                    check(tx, [*accepted, *reward])
                except RpcFailure:
                    continue
                accepted += reward
                paid.append(key)
            if not paid:
                raise failure
        document["received"].setdefault(name, []).extend(paid)
        tx.store(_DOCUMENT, document)
        return self.context.grants.grant(tx, accepted)

    def _reward(self, identity) -> list[Resource]:
        """A stage outfit comes with its own hair, as in every captured draw; no other one fits it."""
        rows, costumes = list(self.context.grants.resources(identity)), self.context.catalog.ids("Costume")
        return rows + [Resource(HAIR, costumes[row.id]["defaultHairId"], 1) for row in rows if row.kind == COSTUME]

    def _pay_bonds(self, tx, document, idols):
        """Pay every open level of these idols; what each one brought, without those that brought nothing."""
        waiting, paid = self._open(tx.snapshot, document["received"]), {}
        for name in idols:
            if name in waiting:
                try:
                    paid[name] = self._pay(tx, document, name, waiting[name])
                except RpcFailure:  # Nothing of this idol fits. The levels stay open, the others are paid.
                    continue
        return paid

    def _receive_bonds(self, tx, document):
        """Everything that is open. The game also asks when nothing is, after ``BulkReceiveEnjoy`` (0x53142c4)."""
        points = self._points(tx.snapshot)
        idols = [name for name in points if name not in (GRADE, TRUST)]
        for name, results in self._pay_bonds(tx, document, idols).items():
            entry = tx.response.results.add(characterId=name, beforeCharacterEnjoyPoint=points[name])
            write_results(results, entry.enjoyCharacterLevelRewardResults)

    # Missions

    def _claim(self, tx, wanted):
        """Pay these missions, at most as many as the game sends, and return what they brought."""
        masters, identities = self.context.catalog.ids("Mission"), list(tx.request.missionIds)
        if len(identities) > self.context.catalog.setting()["companyBulkReceiveMissionCountLimit"]:
            _fail("too many missions", RpcCode.INVALID_ARGUMENT)
        if any(identity not in masters or not wanted(masters[identity]) for identity in identities):
            _fail("a mission does not belong here", RpcCode.INVALID_ARGUMENT)
        return self.context.feature(Missions).claim(tx, identities), [masters[identity] for identity in identities]

    def _receive_missions(self, tx, document):
        """Missions of the office or of one idol; the levels that they reach are received by themselves (0x52f0b44)."""
        results, _missions = self._claim(
            tx, lambda row: row["companyTrustMissionCategoryType"] or row["companyEnjoyCharacterId"])
        write_results(results, tx.response.results)

    def _receive_bond_missions(self, tx, document):
        """Missions of many idols, and with them every level reward of these idols."""
        points = self._points(tx.snapshot)
        _results, missions = self._claim(tx, lambda row: row["companyEnjoyCharacterId"])
        idols = list(dict.fromkeys(row["companyEnjoyCharacterId"] for row in missions))
        after, paid = self._points(tx.snapshot), self._pay_bonds(tx, document, idols)
        for name in idols:
            if name in paid or after.get(name) != points.get(name):
                entry = tx.response.results.add(characterId=name, beforeCharacterEnjoyPoint=points[name])
                write_results(paid.get(name, ()), entry.enjoyCharacterLevelRewardResults)

    # Presents and stories

    def _give(self, tx, document):
        """Presents become bond points; how many each idol gives for them is original."""
        request, amount = tx.request, tx.request.consumptionItemAmount
        idol, setting = self._owned(tx.snapshot, request.characterId).characterId, self.context.catalog.setting()
        points = self._presents.get((idol, request.itemId))
        if points is None or not 1 <= amount <= setting["companyUseObtainEnjoyPointItemLimitCount"]:
            _fail("this is not a present for the idol, or not a possible number of them", RpcCode.INVALID_ARGUMENT)
        self.context.grants.consume(tx, [Resource(ITEM, request.itemId, amount)])
        bond = Resource(COMPANY_POINT, _BOND_POINT + idol.removeprefix("char-"), points * amount)
        self.context.grants.grant(tx, [bond])
        tx.emit("company_present", character_id=idol, count=amount)

    def _read(self, tx, document):
        """Read a bond story to the end or skip it; the first time pays its reward."""
        identity = self._owned(tx.snapshot, tx.request.characterId).characterId
        story = next((row for row in self.context.catalog.ids("Character")[identity]["companyEnjoyStories"]
                      if row["number"] == tx.request.number), None)
        if story is None:
            _fail("unknown bond story", RpcCode.INVALID_ARGUMENT)
        if not all(self.context.conditions.satisfied(story[name], tx.snapshot, tx.now_ms)
                   for name in ("viewConditionId", "unlockConditionId")):
            _fail("the bond story is still locked", RpcCode.PERMISSION_DENIED)
        row = next((row for row in tx.snapshot.stories if row.storyId == story["storyId"]), None)
        if row is None:
            row = tx.snapshot.stories.add(storyId=story["storyId"])
        if row.statusType != _READ:
            row.statusType = _READ
            reward = self.context.catalog.ids("Story", required=True)[story["storyId"]]["rewardId"]
            # A full balance must not keep the story unread.
            write_results(self.context.grants.grant(tx, self.context.grants.resources(reward), truncate=True),
                          tx.response.rewards)
        tx.touch(row, tx.snapshot.balance)
