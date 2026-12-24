"""Staff training: levels, limit breaks and the monthly reset.

The masters give every price, cap and refund, and the bundled help the rest: two
resets a month from the first at 00:00 JST, the first one free, and missions
that stand still after a reset until the staff is better than before it. The
lives of this server read the levels from the account (live_prepare.py).

Local rules, because the help names no others (docs/union-and-office.md):

* A reset that costs stones takes free ones only. The original also took paid ones.
* The coins that a reset returns were earned before, so they do not count for the
  missions about earned coins again.
"""
from __future__ import annotations

from .card_growth import function_open
from .character_projection import PARAMETERS
from .client_errors import ClientError, ClientRefusal
from .feature_context import Feature
from .grants import GOLD, GUILD_MEDAL, ITEM, STONE, Granted, Resource, write_results
from .periods import Period, check_counters, number, use, used
from .photo_manage import NO_STONES
from .rpc import RpcCode, RpcFailure

_TRAIN, _BREAK, _RESET = "/api.Staff/Train", "/api.Staff/LevelLimitBreak", "/api.Staff/Reset"
_LOCK, _BREAK_LOCK = 12, 42
_RISER = "item-staff-limit-break"  # The only item of the type that the game spends here (0x47feba4).
_DOCUMENT, _COUNTER = "staff", "reset"
_GOLD_POINT = 1
TABLES = ("StaffLevel", "StaffLevelLimitBreakRank", "StaffTrainingReset", "StaffTrainingResetGroup", "FunctionLock",
          "Condition")


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local staff: " + reason)


def upgrades(snapshot) -> int:
    """How often the staff was trained since its last reset, as the training screen counts it (0x55cfb48)."""
    return sum(row.level - 1 for row in snapshot.staffs)


def check_staff(document):
    """Accept only the document that this version writes."""
    if set(document) != {"version", "counters"} or type(document["version"]) is not int or document["version"] != 1:
        raise ValueError("unknown staff document")
    check_counters(document["counters"])
    if set(document["counters"]) - {_COUNTER}:
        raise ValueError("unknown staff counter")


class Staffs(Feature):
    """Answers /api.Staff/Train, LevelLimitBreak and Reset."""

    documents = {_DOCUMENT: check_staff}
    emits = frozenset({"staff_train"})

    def __init__(self, context):
        super().__init__(context)
        self._loaded = None

    @property
    def _masters(self):
        """The level rows and the limit break rows by parameter and number; None while a table is missing."""
        if self._loaded is None:
            catalog, self._loaded = self.context.catalog, ()
            if _TRAIN in self.context.schema.methods and catalog.available(*TABLES):
                self._loaded = tuple({(row["parameterType"], row[key]): row for row in catalog.rows(table)}
                                     for table, key in (("StaffLevel", "level"), ("StaffLevelLimitBreakRank", "rank")))
        return self._loaded or None

    # What the account needs

    def on_login(self, tx, login):
        """The resets of an imported account belong to the month of its last official login."""
        if self._masters:
            self._resets(tx, login.previous_ms or tx.now_ms)

    def settle(self, tx):
        """Give an account its six staff members once the union opens, and the resets of a new month.

        The training screen reads every row without looking for it (0x55cfa2c), and
        the game does not know the month: it only compares the count that it gets.
        """
        if not self._masters:
            return
        known = {row.parameterType for row in tx.snapshot.staffs}
        if not known.issuperset(PARAMETERS) and function_open(tx, _LOCK):
            for parameter in PARAMETERS:
                if parameter not in known:
                    tx.touch(tx.snapshot.staffs.add(parameterType=parameter, level=1))
        saved = tx.snapshot.staffTrainingReset
        if saved.staffTrainingResetCount:
            count = self._resets(tx, tx.now_ms)[1]
            if saved.staffTrainingResetCount != count:
                saved.staffTrainingResetCount = count
                tx.touch(saved)

    @staticmethod
    def _resets(tx, imported_ms):
        """The document and the resets of this month. A count without a document came with an imported account."""
        count = tx.snapshot.staffTrainingReset.staffTrainingResetCount
        document = tx.load(_DOCUMENT)
        if document is None:
            document = {"version": 1, "counters": {}}
            if count > 0:
                document["counters"][_COUNTER] = [number(Period.MONTH, imported_ms), count]
                tx.store(_DOCUMENT, document)
        return document, used(document["counters"], _COUNTER, Period.MONTH, tx.now_ms)

    # Requests

    def handle(self, path, plain, request_id):
        change = {_TRAIN: self._train, _BREAK: self._break, _RESET: self._reset}.get(path)
        if change is None:
            return None
        if not self._masters:
            _fail("the original tables are missing")
        return self.context.mutate(path, plain, change, request_id=request_id, receipt=True)

    @staticmethod
    def _member(tx):
        if not function_open(tx, _LOCK):
            _fail("the union is still locked")
        rows = [row for row in tx.snapshot.staffs if row.parameterType == tx.request.parameterType]
        if len(rows) != 1:
            _fail("this staff member does not exist", RpcCode.INVALID_ARGUMENT)
        return rows[0]

    def _train(self, tx):
        """Raise one member by ``trainCount`` levels for the medals of every one of them (0x47fed98)."""
        member, count = self._member(tx), tx.request.trainCount
        levels, ranks = self._masters
        if count < 1:
            _fail("a positive number of levels is required", RpcCode.INVALID_ARGUMENT)
        rank = ranks.get((member.parameterType, member.levelLimitBreakRank))
        if rank is None or member.level + count > rank["levelLimit"]:
            _fail("the level limit is reached")
        steps = [levels.get((member.parameterType, member.level + step)) for step in range(1, count + 1)]
        if None in steps or not all(self.context.conditions.satisfied(step["unlockConditionId"], tx.snapshot, tx.now_ms)
                                    for step in steps):
            _fail("this level is still locked")
        self.context.grants.consume(tx, [Resource(GUILD_MEDAL, "", sum(step["requiredMedalAmount"] for step in steps))])
        member.level += count
        total = tx.snapshot.totalCount
        # Missions about upgrades stand still until the staff is better than before its last reset.
        total.staffTrainCount = max(total.staffTrainCount, upgrades(tx.snapshot))
        tx.emit("staff_train", count=count)
        tx.touch(member, total)

    def _break(self, tx):
        """Raise the level limit of a member who stands at it (0x47fe94c)."""
        member = self._member(tx)
        _levels, ranks = self._masters
        rank, following = (ranks.get((member.parameterType, member.levelLimitBreakRank + step)) for step in (0, 1))
        if not function_open(tx, _BREAK_LOCK) or rank is None or following is None or member.level < rank["levelLimit"]:
            _fail("the level limit cannot be raised now")
        self.context.grants.consume(tx, [cost for cost in self._price(following) if cost.amount])
        member.levelLimitBreakRank += 1
        tx.touch(member)

    @staticmethod
    def _price(rank):
        return (Resource(ITEM, _RISER, int(rank["consumptionItemAmount"])),
                Resource(GOLD, "", int(rank["consumptionGoldAmount"])))

    def _reset(self, tx):
        """Take the whole staff back to level 1 and return everything that it cost (0x47fee98, 0x47fef0c)."""
        if not function_open(tx, _LOCK):
            _fail("the union is still locked")
        document, count = self._resets(tx, tx.now_ms)
        group = next((row["id"] for row in self.context.catalog.rows("StaffTrainingResetGroup")
                      if int(row["startDatetime"]) <= tx.now_ms <= int(row["endDatetime"])), None)
        price = next((row["consumptionStoneAmount"] for row in self.context.catalog.rows("StaffTrainingReset")
                      if (row["staffTrainingResetGroupId"], row["resetCount"]) == (group, count + 1)), None)
        if price is None:
            _fail("no reset is left this month")
        trained = [row for row in tx.snapshot.staffs if row.level > 1 or row.levelLimitBreakRank]
        if not trained:
            _fail("the staff has nothing to return")
        medals, risers, coins = self._spent(trained)
        if price:
            cost = [Resource(STONE, "", price)]
            if self.context.grants.missing(tx, cost):
                # The game shows the text and goes Home. If it went on, it would show a result of the reset (0x55d52e4).
                raise ClientRefusal(RpcCode.FAILED_PRECONDITION, "Local staff: not enough free stones",
                                    ClientError.CONDITION_INVALID, message=self.context.runtime.text(NO_STONES))
            self.context.grants.consume(tx, cost)
        returned = self.context.grants.grant(tx, [row for row in (medals, risers) if row.amount])
        if coins.amount:
            returned.append(self._return_coins(tx, coins))
        write_results(returned, tx.response.rewardResults)
        for row in trained:
            row.level, row.levelLimitBreakRank = 1, 0
        use(document["counters"], _COUNTER, Period.MONTH, tx.now_ms)
        tx.store(_DOCUMENT, document)
        tx.snapshot.staffTrainingReset.staffTrainingResetCount = count + 1
        tx.touch(tx.snapshot.staffTrainingReset, *trained)

    def _spent(self, members):
        """Medals, Staff Risers and coins that these members cost."""
        levels, ranks = self._masters
        if any((row.parameterType, row.level) not in levels or (row.parameterType, row.levelLimitBreakRank) not in ranks
               for row in members):
            _fail("the account has staff that these masters do not know")
        medals = sum(levels[row.parameterType, level]["requiredMedalAmount"]
                     for row in members for level in range(2, row.level + 1))
        prices = [self._price(ranks[row.parameterType, rank]) for row in members
                  for rank in range(1, row.levelLimitBreakRank + 1)]
        return (Resource(GUILD_MEDAL, "", medals),
                Resource(ITEM, _RISER, sum(riser.amount for riser, _coins in prices)),
                Resource(GOLD, "", sum(coins.amount for _riser, coins in prices)))

    def _return_coins(self, tx, coins) -> Granted:
        """Give coins back without ``grant``, which would count them as earned."""
        self.context.grants.check(tx, [coins])
        row = next((row for row in tx.snapshot.points if row.pointType == _GOLD_POINT), None)
        if row is None:
            row = tx.snapshot.points.add(pointType=_GOLD_POINT)
        before, row.amount = row.amount, row.amount + coins.amount
        tx.touch(row)
        return Granted(GOLD, "", coins.amount, before, row.amount)
