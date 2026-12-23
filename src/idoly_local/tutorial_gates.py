"""Finish the tutorials of functions that open before they can be played.

Home and the live menu start these tutorials by themselves (GetHomeTutorialType
0x45f3308, StartLiveTopTutorialIfNeed 0x45f2dbc). They lead into functions that
are not restored, so an open function with an unfinished tutorial would trap the
player. A feature that restores one names it in ``Feature.tutorials``, and it
plays again for every account that has not finished it yet.
"""
from __future__ import annotations

from typing import NamedTuple

from .feature_context import Feature


class Gate(NamedTuple):
    """A FunctionLock type, the tutorial it starts, and the step from which it no longer starts by itself.

    The live menu follows the client's UserTutorialCollection.IsFinished
    (0x469cd0c). Home asks FeatureLockUtility.GetLockStatus (0x46a59cc), where
    the first step is enough for tutorials with a second page.
    """

    lock: int
    tutorial: int
    enough: int


GATES = (
    Gate(16, 2, 1), Gate(47, 46, 1), Gate(49, 48, 1),  # Area 2: photo, expression and 360 shooting.
    Gate(2, 4, 1),  # Area 3: promotion.
    Gate(4, 6, 2),  # Area 4: high-score lives.
    Gate(5, 8, 2), Gate(14, 12, 1),  # Area 5: daily lives and the VENUS rank.
    Gate(6, 9, 2), Gate(10, 16, 1),  # Area 6: VENUS Tower and accessory fusion.
    Gate(1, 3, 1),  # Area 7: fan events.
    Gate(11, 10, 1), Gate(15, 19, 1),  # Area 8: level assist and card reset, whose second page waits on the screen.
    Gate(3, 5, 1),  # Area 9: refresh.
    Gate(7, 7, 2),  # Area 11: VENUS battle. The league is lock 30, in area 15.
    Gate(12, 11, 2), Gate(40, 42, 1),  # Area 12: union and goods case.
    # Area 13: the office, and its exchange, which Home starts as soon as 41 is finished (0x45f2a64).
    Gate(39, 41, 1), Gate(39, 44, 1),
    # Area 13: the outing. The page of an idol in the office starts it and then allows nothing else (0x52fec18).
    Gate(53, 50, 1),
    Gate(29, 33, 1),  # Manager level 100: card ranks.
)


class TutorialGates(Feature):
    """Runs in ``settle``: with the clear itself, and at the next action of an account already past an area."""

    def settle(self, tx):
        played = {kind for feature in self.context.features for kind in feature.tutorials}
        saved = {row.tutorialType: row for row in tx.snapshot.tutorials}
        waiting = [gate for gate in GATES if gate.tutorial not in played
                   and (gate.tutorial not in saved or saved[gate.tutorial].step < gate.enough)]
        catalog = self.context.catalog
        if not waiting or not catalog.available("FunctionLock", "Tutorial"):
            return
        locks = {row["type"]: row["unlockConditionId"] for row in catalog.rows("FunctionLock", required=True)}
        masters = {row["type"]: row for row in catalog.rows("Tutorial", required=True)}
        for gate in waiting:
            if (gate.lock not in locks or gate.tutorial not in masters
                    or not self.context.conditions.satisfied(locks[gate.lock], tx.snapshot, tx.now_ms)):
                continue
            row = saved.get(gate.tutorial)
            if row is None:
                row = tx.snapshot.tutorials.add(tutorialType=gate.tutorial)
            row.step = max(entry["step"] for entry in masters[gate.tutorial]["stepInfo"])
            tx.touch(row)
