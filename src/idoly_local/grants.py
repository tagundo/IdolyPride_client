"""Validated rewards and costs on the snapshot of one open transaction.

Every master reference and limit is checked before the first change, so a
refused reward leaves the snapshot untouched and its caller may continue with
the next one. Resource kinds that no restored feature needs raise
UNIMPLEMENTED. Official captures fix the result order, the merging of equal
rewards, the duplicate-card medals and the item expiry. The original gacha text
turns rarity EXP above a card's maximum into Bloom Pieces. The masters give the
evolution of the ``link`` cards by copies; no capture shows such a draw. The
bundled help gives the starting values of the three idols who joined last.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import random
import re

from .card_projection import grow_card
from .character_projection import audience_candidates, average, job_level, ordinary, refresh_bond_bonus
from .conditions import jst_day_end
from .rpc import RpcCode, RpcFailure

ITEM, CARD, ACCESSORY, CHARACTER, COSTUME, GOLD, PVP_MEDAL, STORY, GUILD_MEDAL = 1, 2, 3, 4, 5, 8, 9, 10, 11
MANAGER_EXP, STONE, EMBLEM = 14, 15, 17
ANIME_POINT, GAME_POINT, GROUP_POINT, HIERARCHY_POINT = 18, 19, 20, 22
CARD_RARITY_EXP, DECORATION, HAIR, PHOTO_POSE = 24, 26, 28, 34
PHOTO_RECIPE, STORY_TICKET, COMPANY_POINT, SHOWCASE_TOY, SHOWCASE_MUSIC = 27, 29, 31, 32, 33

_POINTS = {GOLD: 1, ANIME_POINT: 2, GAME_POINT: 3, GROUP_POINT: 4, GUILD_MEDAL: 5, PVP_MEDAL: 6, STORY_TICKET: 7}
# kind: (snapshot collection, identity field, master table)
_UNIQUE = {CHARACTER: ("characters", "characterId", "Character"), COSTUME: ("costumes", "costumeId", "Costume"),
           HAIR: ("hairs", "hairId", "Hair"), STORY: ("stories", "storyId", "Story"),
           EMBLEM: ("emblems", "emblemId", "Emblem"), DECORATION: ("decorations", "decorationId", "Decoration"),
           PHOTO_POSE: ("photoPoses", "photoPoseId", "PhotoPose"),
           SHOWCASE_MUSIC: ("showcaseMusics", "showcaseMusicId", "ShowcaseMusic")}
# kind: (snapshot collection, identity field, master table) of what is owned in a number.
_COUNTED = {ACCESSORY: ("accessories", "accessoryId", "Accessory"),
            PHOTO_RECIPE: ("photoRecipes", "photoRecipeId", "PhotoRecipe"),
            SHOWCASE_TOY: ("showcaseToys", "showcaseToyId", "ShowcaseToy")}
_NAMED = {ITEM: "Item", COMPANY_POINT: "CompanyPoint", **{kind: row[2] for kind, row in _COUNTED.items()}}
_STARS = (CARD, CARD_RARITY_EXP)  # Both raise the stars of a card.
KINDS = frozenset((*_STARS, MANAGER_EXP, STONE, HIERARCHY_POINT, *_POINTS, *_UNIQUE, *_NAMED))
_MAX = (1 << 63) - 1
_I32 = (1 << 31) - 1
_UNREAD = 1
_BLOOM_PIECE = "item-card_limit_break"
_LAST_GROUP = "character_group_6"  # Its members join with the average of all idols, as the help says.
# CompanyPoint identities, spelled as in the master. The rest of the first one names an idol.
_BOND_POINT, _OFFICE_POINTS = "company_grade_point-enjoy-", {"company_grade_point-trust": "trustPoint",
                                                             "company_grade_point-salaly": "salaryPoint"}
_EXPIRY = re.compile(r"有効期限：入手後(7|180)日(?:\r?\n|$)")


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local reward: " + reason)


def _number(value, label, *, positive=False):
    if type(value) not in (int, str):
        _fail("invalid " + label)
    try:
        result = int(value)
    except ValueError:
        _fail("invalid " + label)
    if not int(positive) <= result <= _MAX or isinstance(value, str) and str(result) != value:
        _fail("invalid " + label)
    return result


def resource_types(schema) -> dict[str, int]:
    """Inline reward names of the client's ResourceType enum, never guessed numbers."""
    enums = [enum for file in schema.files for enum in file.enum_types_by_name.values()
             if enum.name == "ResourceType"]
    if not enums:
        # The original supported minimal schema predates reward enum exposure.
        return {"stone": STONE}
    if len(enums) != 1:
        _fail("ambiguous resource enum")
    result = {}
    for value in enums[0].values:
        if value.number <= 0:
            continue
        # Recovered descriptors spell ResourceType_Item. The client sees the
        # member Item and maps it with CamelToLowerSnakeCase.
        name = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", value.name.removeprefix("ResourceType_"))
        name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower()
        if not name or name in result:
            _fail("ambiguous resource display identity")
        result[name] = value.number
    return result


@dataclass(frozen=True)
class Resource:
    """One original resource: a ResourceType number, an identity and an amount."""

    kind: int
    id: str
    amount: int


@dataclass
class Granted:
    """What one merged reward did; ``duplicates`` holds what a repeated card brought.

    ``truncated`` says that ``amount`` is less than the reward, because of a limit.
    ``evolution`` is the evolution level that a copy raised the card to, else zero.
    """

    kind: int
    id: str
    amount: int
    before: int
    after: int
    is_new: bool = False
    truncated: bool = False
    evolution: int = 0
    duplicates: list = field(default_factory=list)


def write_results(results, target) -> None:
    """Append grants to a repeated ``RewardResult`` field."""
    for row in results:
        entry = target.add(resourceType=row.kind, resourceId=row.id, amountI64=row.amount,
                           beforeAmount=row.before, afterAmount=row.after, isNew=row.is_new,
                           isTruncate=row.truncated)
        if row.evolution:
            entry.increasedAfterEvolutionLevel = row.evolution
        write_results(row.duplicates, entry.duplicateRewardResults)


@dataclass(frozen=True)
class _Stars:
    """What a grant does to one card: its final EXP and what the copies bring besides."""

    rarity_total_exp: int
    evolution_total_exp: int
    medals: list
    outfits: list


def merged(resources) -> list[Resource]:
    """Add up equal resources, keeping the order in which each first appears."""
    totals = {}
    for row in resources:
        totals[row.kind, row.id] = totals.get((row.kind, row.id), 0) + row.amount
    return [Resource(kind, identity, amount) for (kind, identity), amount in totals.items()]


def _find(rows, name, identity):
    found = [row for row in rows if getattr(row, name) == identity]
    if len(found) > 1:
        _fail("the account has ambiguous " + name + " rows")
    return found[0] if found else None


class Grants:
    """Parse original rewards and costs, and apply them to a FeatureTransaction."""

    def __init__(self, schema, catalog, cards):
        self.schema, self.catalog, self.cards = schema, catalog, cards
        self._names = None

    def resources(self, reward_id: str) -> tuple[Resource, ...]:
        """Resolve a Reward identity or an inline ``rd_auto;kind;id;amount``."""
        if type(reward_id) is not str or not reward_id:
            _fail("a reward identity is required")
        parts = reward_id.split(";")
        if parts[0] == "rd_auto":
            if self._names is None:
                self._names = resource_types(self.schema)
            if len(parts) != 4 or parts[1] not in self._names:
                _fail("unknown inline reward: " + reward_id)
            return (Resource(self._names[parts[1]], parts[2], _number(parts[3], "reward amount", positive=True)),)
        fixed, candidates = self.split(reward_id)
        if candidates:
            _fail("this reward has candidates without an amount: " + reward_id)
        return fixed

    def split(self, reward_id: str) -> tuple[tuple[Resource, ...], tuple[Resource, ...]]:
        """The entries of a Reward row with an amount, and one piece of each entry without one.

        No table says how likely or how many the second ones are. The feature that
        pays them decides that and names it as a local rule.
        """
        entries = self.catalog.rewards().get(reward_id)
        if not entries:
            _fail("unknown reward: " + str(reward_id))
        rows = [Resource(_number(kind, "resource type", positive=True), identity, _number(amount, "reward amount"))
                for kind, identity, amount in entries]
        # 2,500 tower rewards name their coins "gold"; every other coin has no identity.
        rows = [Resource(GOLD, "", row.amount) if (row.kind, row.id) == (GOLD, "gold") else row for row in rows]
        return (tuple(row for row in rows if row.amount),
                tuple(Resource(row.kind, row.id, 1) for row in rows if not row.amount))

    def roll(self, reward_id: str, times: int = 1, rng=random.SystemRandom(), *,
             chance: int | None = None) -> tuple[Resource, ...]:
        """A reward paid ``times`` times, where rows of amount zero are candidates.

        Some rewards list candidates without a number, like the two films of a
        film live. Local policy, because no table states a weight: each time
        brings one piece of one candidate, all equally likely. A list that mixes
        candidates and fixed amounts has no known meaning and is refused, unless
        ``chance`` says in how many of a thousand times a candidate comes besides
        the fixed part. Keep the result with the reply, so that a retry repeats it.
        """
        if type(times) is not int or times < 1:
            _fail("a positive number of rewards is required")
        fixed, candidates = (self.resources(reward_id), ()) if reward_id.startswith("rd_auto;") else self.split(reward_id)
        if candidates and chance is None and (fixed or len(candidates) < 2):
            _fail("this list of candidates is not supported", RpcCode.UNIMPLEMENTED)
        drawn = times if chance is None else sum(rng.randrange(1000) < chance for _time in range(times))
        return (*(Resource(row.kind, row.id, row.amount * times) for row in fixed),
                *merged(rng.choices(candidates, k=drawn) if candidates and drawn else ()))

    def cost(self, consumption_id: str, times: int = 1) -> tuple[Resource, ...]:
        """Resolve a Consumption row whose every resource has exactly one choice."""
        row = self.catalog.ids("Consumption", required=True).get(consumption_id)
        resources = row.get("resources") if row is not None else None
        if type(resources) is not list or not resources or type(times) is not int or times < 1:
            _fail("unknown cost")
        result = []
        for entry in resources:
            identities = entry.get("resourceIds") or [""]
            if len(identities) != 1 or entry.get("subResourceIds"):
                _fail("a cost with alternative resources is not supported", RpcCode.UNIMPLEMENTED)
            amount = _number(entry.get("amount"), "cost amount", positive=True) * times
            result.append(Resource(_number(entry.get("resourceType"), "resource type"), identities[0], amount))
        return tuple(result)

    def manager_level(self, experience: int) -> int:
        """Highest manager level covered by a total experience value."""
        experience = _number(experience, "manager experience")
        levels = [_number(row.get("level"), "manager level", positive=True)
                  for row in self.catalog.rows("ManagerLevel", required=True)
                  if _number(row.get("requiredExp"), "manager level threshold") <= experience]
        if not levels:
            _fail("manager levels are missing")
        return max(levels)

    def grant(self, tx, resources, *, truncate=False) -> list[Granted]:
        """Apply all resources or raise RpcFailure with nothing changed.

        Equal resources are merged first. Results are in the original order: a
        new card is followed by its character, costumes, hairs and first story,
        and the first repeated card by the total of all medals and Bloom Pieces
        that this call brings.

        ``truncate`` cuts an item, accessory, gold or stone reward to the space
        below its limit, down to zero, instead of refusing it. What was cut to
        zero comes last.
        """
        cut = {}
        if truncate:
            resources, cut = self._cut(tx, resources)
        rows, stars, medals = self._plan(tx, resources) if resources or not cut else ([], {}, [])
        results, medals_shown = [], False
        medal_starts = {row.id: self._usable(tx, row.id) for row in medals}
        for row in rows:
            if row.kind not in _STARS:
                results.append(self._apply(tx, row))
                continue
            plan = stars[row.kind, row.id]
            results.extend(self._apply_stars(tx, row, plan))
            if plan.medals and not medals_shown:
                medals_shown = True
                results.extend(Granted(ITEM, medal.id, medal.amount, medal_starts[medal.id],
                                       medal_starts[medal.id] + medal.amount, is_new=medal_starts[medal.id] == 0)
                               for medal in medals)
        for row in results:
            row.truncated = (row.kind, row.id) in cut
        return results + [Granted(kind, identity, 0, before, before, truncated=True)
                          for (kind, identity), (before, amount) in cut.items() if not amount]

    def _cut(self, tx, resources):
        """The resources that still fit, and the saved and paid amount of each one that was cut."""
        rows, cut, recipes = [], {}, 0
        for row in merged(resources):
            self._check(row)
            before, limit = self._space(tx, row, recipes) or (0, _MAX)
            amount = min(row.amount, max(limit - before, 0))
            recipes += amount if row.kind == PHOTO_RECIPE else 0
            if amount < row.amount:
                cut[row.kind, row.id] = before, amount
            if amount:
                rows.append(Resource(row.kind, row.id, amount))
        return rows, cut

    def check(self, tx, resources) -> None:
        """Raise exactly when ``grant`` would, without changing anything.

        A partial claim collects the rewards that still fit together and then
        grants them in one call.
        """
        self._plan(tx, resources)

    def _plan(self, tx, resources):
        rows = merged(resources)
        if not rows:
            _fail("no resources")
        for row in rows:
            self._check(row)
        trials = {}
        stars = {(row.kind, row.id): self._plan_stars(tx, row, trials) for row in rows if row.kind in _STARS}
        medals = merged(medal for plan in stars.values() for medal in plan.medals)
        for row in medals:
            self._check(row)
        self._limits(tx, merged((*rows, *medals)))
        return rows, stars, medals

    def _check(self, row):
        if row.kind not in KINDS:
            _fail("resource kind " + str(row.kind) + " is not supported", RpcCode.UNIMPLEMENTED)
        if type(row.id) is not str or type(row.amount) is not int or not 0 < row.amount <= _MAX:
            _fail("invalid resource")
        table = _NAMED.get(row.kind) or (_UNIQUE[row.kind][2] if row.kind in _UNIQUE else None)
        if row.kind in _STARS:
            self.cards.master(row.id)
        elif table is None:
            if row.id:
                _fail("this resource has no identity")
        elif self._master(table, row.id) is None:
            _fail("unknown " + table + ": " + row.id)
        if row.kind == ITEM:
            self._expiry(row.id, 0)
        elif row.kind == CHARACTER:
            self._outfits(row.id)
            job_level(self.catalog, 0)

    def _master(self, table, identity):
        from .profile_preferences import preference_master_rows
        if table == "Decoration":
            return next((row for row in preference_master_rows(self.catalog, table) if row.get("id") == identity), None)
        if table == "PhotoRecipe":
            return self.catalog.photo_recipe(identity)
        if table == "ShowcaseMusic":
            return next((row for row in self.catalog.rows(table, required=True) if row["musicId"] == identity), None)
        return self.catalog.ids(table, required=True).get(identity)

    def _limits(self, tx, totals):
        recipes = 0
        for row in totals:
            before, limit = self._space(tx, row, recipes) or (0, _MAX)
            recipes += row.amount if row.kind == PHOTO_RECIPE else 0
            if before + row.amount > limit:
                _fail("the reward would exceed the resource limit")

    def _space(self, tx, row, recipes=0):
        """Saved amount and limit of a counted resource; None for one that is owned or not.

        ``recipes`` is how many photo recipes of other kinds the same grant has brought already.
        """
        setting = self.catalog.setting()
        if row.kind in _UNIQUE:
            collection, name, _table = _UNIQUE[row.kind]
            _find(getattr(tx.snapshot, collection), name, row.id)
            return None
        if row.kind == ITEM:
            before, limit = self._usable(tx, row.id), setting.get("itemLimit")
            expiry = self._expiry(row.id, tx.now_ms)
            if sum(item.itemId == row.id and item.expiredTime == expiry for item in tx.snapshot.items) > 1:
                _fail("the account has ambiguous itemId rows")
        elif row.kind in _COUNTED:
            collection, name, _table = _COUNTED[row.kind]
            rows = getattr(tx.snapshot, collection)
            owned = _find(rows, name, row.id)
            before = owned.amount if owned is not None else 0
            if row.kind == ACCESSORY:
                limit = setting.get("accessoryLimit")
            elif row.kind == SHOWCASE_TOY:
                limit = self.catalog.rows("ShowcaseSetting", required=True)[0]["showcaseToyObtainLimit"]
            else:  # The limit of recipes counts all of them together.
                others = sum(entry.amount for entry in rows) - before + recipes
                limit = max(0, _number(setting.get("PhotoRecipeLimit"), "recipe limit") - others)
        elif row.kind == COMPANY_POINT:
            target, name = self._office_points(tx, row.id)
            before, limit = getattr(target, name), _MAX
        elif row.kind == STONE:
            before = tx.snapshot.balance.freeBalance
            limit = min(_I32, _number(setting.get("freeStoneLimit"), "stone limit"))
        elif row.kind == MANAGER_EXP:
            before, limit = tx.snapshot.user.managerExp, _MAX
            if tx.snapshot.user.managerLevel != self.manager_level(before):
                _fail("manager level and experience disagree")
        elif row.kind == HIERARCHY_POINT:
            before, limit = tx.snapshot.hierarchy.currentFixedPoint, _MAX
            self._grade(tx.snapshot, row.amount)
        elif row.kind in _POINTS:
            owned = _find(tx.snapshot.points, "pointType", _POINTS[row.kind])
            before = owned.amount if owned is not None else 0
            limit = setting.get("goldLimit") if row.kind == GOLD else _MAX
            if row.kind == GOLD:
                _number(tx.snapshot.totalCount.pointGoldAmount + row.amount, "lifetime gold")
        else:
            return None
        return _number(before, "saved amount"), _number(limit, "resource limit")

    @staticmethod
    def _office_points(tx, identity):
        """The message and the field that a CompanyPoint raises; the office and the idol must exist."""
        company = tx.snapshot.company
        if identity in _OFFICE_POINTS:
            return company, _OFFICE_POINTS[identity]
        idol = _find(tx.snapshot.characters, "characterId", "char-" + identity.removeprefix(_BOND_POINT))
        if idol is None:
            _fail("the idol of these bond points is not in the account")
        return idol, "companyEnjoyPoint"

    @staticmethod
    def _usable(tx, identity):
        return sum(row.amount for row in tx.snapshot.items if row.itemId == identity
                   and (row.expiredTime == 0 or row.expiredTime > tx.now_ms))

    def _expiry(self, identity, now_ms):
        """Items state their lifetime only in the original description."""
        text = self._master("Item", identity).get("description", "")
        if "有効期限" not in text:
            return 0
        found = _EXPIRY.search(text)
        if found is None:
            _fail("this item expiry is not supported", RpcCode.UNIMPLEMENTED)
        return jst_day_end(now_ms, int(found.group(1)))

    def _apply(self, tx, row) -> Granted:
        if row.kind == ITEM:
            return self._apply_item(tx, row)
        if row.kind in _UNIQUE:
            return self._apply_unique(tx, row)
        if row.kind == COMPANY_POINT:
            return self._apply_office_points(tx, row)
        if row.kind in _COUNTED:
            collection, name, _table = _COUNTED[row.kind]
            rows = getattr(tx.snapshot, collection)
            owned = _find(rows, name, row.id)
            if owned is None:
                owned = rows.add(**{name: row.id})
            before, owned.amount = owned.amount, owned.amount + row.amount
            tx.touch(owned)
        elif row.kind in _POINTS:
            kind = _POINTS[row.kind]
            owned = _find(tx.snapshot.points, "pointType", kind)
            if owned is None:
                owned = tx.snapshot.points.add(pointType=kind)
            before, owned.amount = owned.amount, owned.amount + row.amount
            tx.touch(owned)
            if row.kind == GOLD:
                tx.snapshot.totalCount.pointGoldAmount += row.amount
                tx.touch(tx.snapshot.totalCount)
                tx.emit("gold_gain", count=row.amount)
        elif row.kind == STONE:
            balance = tx.snapshot.balance
            before, balance.freeBalance = balance.freeBalance, balance.freeBalance + row.amount
            tx.touch(balance)
        elif row.kind == MANAGER_EXP:
            user = tx.snapshot.user
            before, user.managerExp = user.managerExp, user.managerExp + row.amount
            user.managerLevel = self.manager_level(user.managerExp)
            tx.touch(user)
        else:
            return self._apply_hierarchy(tx, row)
        return Granted(row.kind, row.id, row.amount, before, before + row.amount,
                       is_new=row.kind in _COUNTED and before == 0)

    def _apply_office_points(self, tx, row):
        """Points of the office. Bond points also belong to one idol and change the bonus of all of them."""
        target, name = self._office_points(tx, row.id)
        before, company = getattr(target, name), tx.snapshot.company
        setattr(target, name, before + row.amount)
        if target is not company:
            company.enjoyPoint += row.amount
            tx.touch(target)
            refresh_bond_bonus(tx)
        tx.touch(company)
        return Granted(row.kind, row.id, row.amount, before, before + row.amount)

    def _apply_item(self, tx, row):
        before, expiry = self._usable(tx, row.id), self._expiry(row.id, tx.now_ms)
        owned = [item for item in tx.snapshot.items if item.itemId == row.id and item.expiredTime == expiry]
        item = owned[0] if owned else tx.snapshot.items.add(itemId=row.id, expiredTime=expiry)
        item.amount += row.amount
        tx.touch(item)
        return Granted(ITEM, row.id, row.amount, before, before + row.amount, is_new=before == 0)

    def _apply_unique(self, tx, row):
        collection, name, _table = _UNIQUE[row.kind]
        rows = getattr(tx.snapshot, collection)
        if _find(rows, name, row.id) is not None:
            return Granted(row.kind, row.id, row.amount, 1, 1)
        values = {name: row.id}
        if row.kind == COSTUME:
            values["obtainedTime"] = tx.now_ms
        elif row.kind == HAIR:
            values["checked"] = True
        elif row.kind == STORY:
            values["statusType"] = _UNREAD
        elif row.kind == CHARACTER:
            values.update(self._character(tx, row.id))
        tx.touch(rows.add(**values))
        if row.kind == CHARACTER and any(idol.companyEnjoyPoint for idol in rows):
            refresh_bond_bonus(tx)
        return Granted(row.kind, row.id, row.amount, 0, 1, is_new=True)

    def _grade(self, snapshot, added):
        saved = snapshot.hierarchy
        total = saved.currentFixedPoint + saved.currentVariablePoint + added
        return self.catalog.hierarchy_grade(max(total, saved.bestTotalPoint), saved.bestDetailGradeId), total

    def _apply_hierarchy(self, tx, row):
        saved = tx.snapshot.hierarchy
        saved.bestDetailGradeId, total = self._grade(tx.snapshot, row.amount)
        saved.currentFixedPoint += row.amount
        saved.bestTotalPoint = max(saved.bestTotalPoint, total)
        saved.currentPointUpdateDatetime = tx.now_ms
        tx.touch(saved)
        # The official reply reports no earlier amount for this kind.
        return Granted(row.kind, row.id, row.amount, 0, saved.currentFixedPoint)

    def _outfits(self, identity):
        """Default outfit pairs of a character: favorite first, then live."""
        master = self._master("Character", identity)
        pairs = []
        favorite = master.get("defaultCostumeId")
        for costume in (favorite, master.get("defaultLiveCostumeId") or favorite):
            row = self._master("Costume", costume)
            if (row is None or row.get("characterId") != identity
                    or self._master("Hair", row.get("defaultHairId")) is None):
                _fail("the character has no usable default outfit")
            pairs.append((costume, row["defaultHairId"]))
        return pairs

    def _character(self, tx, identity):
        """A new idol starts at job level 1 without fans, like a local starter idol.

        The last three idols start with the average of all: their job EXP, 937, 94 and 8
        fans and full stamina equal the averages of the captured account to the unit.
        """
        (favorite, hair), (live, live_hair) = self._outfits(identity)
        idol = type(tx.snapshot)().characters.add(
            favoriteCostumeId=favorite, favoriteHairId=hair, liveCostumeId=live, liveHairId=live_hair,
            staminaUpdatedTime=tx.now_ms)
        if self._master("Character", identity).get("characterGroupId") == _LAST_GROUP:
            others = ordinary(self.catalog, tx.snapshot.characters)
            for name in ("activityExp", "lightFanAmount", "middleFanAmount", "heavyFanAmount"):
                setattr(idol, name, average(others, name))
            idol.audienceCandidateAmount = audience_candidates(self.catalog.setting(), idol)
        level = job_level(self.catalog, idol.activityExp)
        idol.activityLevel, idol.activityStamina = level["level"], _number(level.get("maxStamina"), "activity stamina")
        return {field.name: value for field, value in idol.ListFields()}

    def _plan_stars(self, tx, row, trials) -> _Stars:
        """What copies or rarity EXP do to one card.

        ``trials`` holds private copies of the cards of this grant, so that
        applying it cannot fail and a second reward for a card starts where the
        first one ends.
        """
        snapshot, master = tx.snapshot, self.cards.master(row.id)
        initial = _number(master.get("initialRarity"), "initial rarity", positive=True)
        trial, copies = trials.get(row.id), row.amount
        if trial is None:
            trial = trials[row.id] = type(snapshot)().cards.add(cardId=row.id)
            owned = _find(snapshot.cards, "cardId", row.id)
            if owned is not None:
                trial.CopyFrom(owned)
                self.cards.normalize_starter(trial)
                self.cards.verify(trial)
            elif row.kind == CARD:
                copies -= 1
                self._limits(tx, self._card_resources(row.id))
                trial.rarityTotalExp = _number(self.cards.rarities.get(initial), "initial rarity EXP")
            else:
                _fail("rarity EXP needs an owned card")
        medals, outfits = [], []
        if row.kind == CARD_RARITY_EXP:
            trial.rarityTotalExp, medals = self._raise_stars(trial.rarityTotalExp, row.amount)
        elif copies:
            medals, trial.rarityTotalExp = self._duplicates(initial, trial.rarityTotalExp, copies)
            if master.get("cardEvolutionLevelGroupId"):
                before = trial.evolutionLevelTotalExp
                trial.evolutionLevelTotalExp = self.cards.evolution_after(master, before, copies)
                outfits = self._evolution_outfits(trial, before)
        self.cards.project(trial, snapshot.user.cardSupportLevel)
        return _Stars(trial.rarityTotalExp, trial.evolutionLevelTotalExp, medals, outfits)

    def _raise_stars(self, start, gained):
        """New rarity EXP; what a card at its last star cannot hold becomes Bloom Pieces."""
        kept = min(gained, max(max(self.cards.rarities.values()) - start, 0))
        return start + kept, [Resource(ITEM, _BLOOM_PIECE, gained - kept)] if gained > kept else []

    def _evolution_outfits(self, trial, before) -> list[Resource]:
        """Outfits of every evolution level that the copies reached; they may belong to another idol."""
        probe = type(trial)()
        probe.CopyFrom(trial)
        probe.evolutionLevelTotalExp = before
        old, new = (self.cards.project(card, 0)["evolutionLevel"] for card in (probe, trial))
        result = []
        for row in self.catalog.rows("CardEvolution", required=True):
            if row["cardId"] != trial.cardId or not old < row["evolutionLevel"] <= new:
                continue
            costume = row.get("rewardCostumeId")
            if costume:
                self._check(Resource(COSTUME, costume, 1))
                result += [Resource(COSTUME, costume, 1),
                           Resource(HAIR, self._master("Costume", costume).get("defaultHairId"), 1)]
            if row.get("rewardHairId"):
                result.append(Resource(HAIR, row["rewardHairId"], 1))
        for row in result:
            self._check(row)
        return merged(result)

    def _duplicates(self, initial, start, copies):
        exp = [entry.get("exp") for entry in self.catalog.rows("CardDuplicateExp", required=True)
               if entry.get("initialRarity") == initial]
        rewards = {entry.get("currentRarity"): entry.get("rewardId")
                   for entry in self.catalog.rows("CardDuplicateReward", required=True)
                   if entry.get("initialRarity") == initial}
        if len(exp) != 1:
            _fail("duplicate card EXP is missing")
        gained, medals = _number(exp[0], "duplicate card EXP", positive=True), []
        for _copy in range(copies):
            # Official draws pay by the rarity before this copy raises it.
            rarity = max(number for number, threshold in self.cards.rarities.items() if threshold <= start)
            medal = self.resources(rewards.get(rarity))
            if len(medal) != 1 or medal[0].kind != ITEM:
                _fail("unsupported duplicate card reward", RpcCode.UNIMPLEMENTED)
            start, pieces = self._raise_stars(start, gained)
            medals += [*medal, *pieces]
        return medals, start

    def _card_resources(self, identity):
        """Everything a first copy brings besides the card itself."""
        master = self.cards.master(identity)
        owner = master.get("characterId")
        costumes = [pair[0] for pair in self._outfits(owner)]
        if master.get("rewardCostumeId"):
            costumes.append(master["rewardCostumeId"])
        result = [Resource(CHARACTER, owner, 1)]
        for costume in dict.fromkeys(costumes):
            row = self._master("Costume", costume)
            if row is None or row.get("characterId") != owner:
                _fail("invalid card costume")
            result += [Resource(COSTUME, costume, 1), Resource(HAIR, row.get("defaultHairId"), 1)]
        hairs = (master.get("rewardHairId"), *master.get("rewardHairIds", ()))
        result += [Resource(HAIR, hair, 1) for hair in hairs if hair]
        stories = master.get("stories") or []
        if stories and stories[0].get("storyId"):
            result.append(Resource(STORY, stories[0]["storyId"], 1))
        for row in result:
            self._check(row)
        return merged(result)

    def _apply_stars(self, tx, row, plan):
        owned = _find(tx.snapshot.cards, "cardId", row.id)
        result = Granted(row.kind, row.id, row.amount, int(owned is not None), 1, is_new=owned is None)
        extras = []
        if owned is None:
            owned = tx.snapshot.cards.add(cardId=row.id, obtainedTime=tx.now_ms)
            owned.rarityTotalExp = self.cards.rarities[self.cards.master(row.id)["initialRarity"]]
            self.cards.apply(owned, tx.snapshot.user.cardSupportLevel)
            extras = [entry for entry in self._apply_new_card(tx, row.id) if entry.is_new]
        before, level = owned.rarityTotalExp, owned.evolutionLevel
        grow_card(tx, owned, rarity_total_exp=plan.rarity_total_exp, evolution_total_exp=plan.evolution_total_exp)
        if row.kind == CARD_RARITY_EXP:
            result.before, result.after = before, owned.rarityTotalExp
        if owned.evolutionLevel > level:
            result.evolution = owned.evolutionLevel
        outfits = [self._apply_unique(tx, outfit) for outfit in plan.outfits]
        extras += [entry for entry in outfits if entry.is_new]
        result.duplicates = [self._apply_item(tx, medal) for medal in merged(plan.medals)]
        return [result, *extras]

    def _apply_new_card(self, tx, identity):
        resources = self._card_resources(identity)
        defaults = {name for pair in self._outfits(self.cards.master(identity)["characterId"]) for name in pair}
        joining = _find(tx.snapshot.characters, "characterId", resources[0].id) is None
        for row in resources:
            entry = self._apply_unique(tx, row)
            if row.kind == COSTUME and joining and entry.is_new and row.id in defaults:
                _find(tx.snapshot.costumes, "costumeId", row.id).checked = True
            yield entry

    def missing(self, tx, resources) -> bool:
        """True when the account cannot pay; an unsupported kind still raises."""
        return any(self._payable(tx, row) < row.amount for row in merged(resources))

    def _payable(self, tx, row):
        if row.kind == ITEM and self._master("Item", row.id) is not None:
            return self._usable(tx, row.id)
        if row.kind in _POINTS and not row.id:
            owned = _find(tx.snapshot.points, "pointType", _POINTS[row.kind])
            return owned.amount if owned is not None else 0
        if row.kind == STONE and not row.id:
            return tx.snapshot.balance.freeBalance
        _fail("cost kind " + str(row.kind) + " is not supported", RpcCode.UNIMPLEMENTED)

    def consume(self, tx, resources) -> list[Granted]:
        """Pay all resources or raise RpcFailure with nothing changed.

        Local policy: items that expire first are used first, and only free
        stones are spent. A used-up item row stays with amount zero, as in the
        official account data.
        """
        rows = merged(resources)
        for row in rows:
            if type(row.amount) is not int or row.amount <= 0:
                _fail("invalid cost")
            if self._payable(tx, row) < row.amount:
                _fail("not enough resources")
        results = []
        for row in rows:
            before = self._payable(tx, row)
            if row.kind == ITEM:
                self._spend_items(tx, row)
            elif row.kind in _POINTS:
                owned = _find(tx.snapshot.points, "pointType", _POINTS[row.kind])
                owned.amount -= row.amount
                tx.touch(owned)
            else:
                tx.snapshot.balance.freeBalance -= row.amount
                tx.touch(tx.snapshot.balance)
            results.append(Granted(row.kind, row.id, row.amount, before, before - row.amount))
        return results

    @staticmethod
    def _spend_items(tx, row):
        usable = [item for item in tx.snapshot.items if item.itemId == row.id and item.amount > 0
                  and (item.expiredTime == 0 or item.expiredTime > tx.now_ms)]
        left = row.amount
        for item in sorted(usable, key=lambda item: item.expiredTime or _MAX):
            spent = min(left, item.amount)
            item.amount -= spent
            left -= spent
            tx.touch(item)
            if not left:
                return


def write_costs(results, target) -> None:
    """Append payments to a repeated ``ConsumptionResult`` field."""
    for row in results:
        target.add(resourceType=row.kind, resourceId=row.id, amount=row.amount,
                   beforeAmount=row.before, afterAmount=row.after)
