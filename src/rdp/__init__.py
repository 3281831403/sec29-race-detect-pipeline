"""Race screening for shared-counter writes.  A nightly run walks every lane and records how far apart the two halves of a read-modify-write sat, and whether that pair came out serial or conflict.

Stages exchange plain dicts; these shapes are the frozen contract:

    Record = {"id": int, "lane": str, "slot": str, "delta": int,
              "outcome": str}
    Row    = {"slot": str, "conflicts": int, "worst_delta": int}
    Spec   = {"lane": str, "min_conflicts": int, "take": int}

One line is one attempted counter touch: which lane ran it, which account slot it hit, how far apart the two halves sat in microseconds, and whether the pair came out serial or conflict.  A row is one slot on one lane: how many conflicting pairs it carried and the widest gap behind them.

Every stage charges abstract work units for what it touches.  A caller may hand
in a :class:`Tally`; without one the stage keeps a throw-away counter.
"""

from __future__ import annotations

__all__ = ["Tally", "OUTCOMES", "__version__"]

__version__ = "1"

OUTCOMES = ("serial", "conflict")


class Tally:
    """Counts abstract work units charged by the stages that touch a line."""

    __slots__ = ("units",)

    def __init__(self):
        self.units = 0

    def charge(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.units += amount

    def reset(self):
        self.units = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Tally(units=%d)" % self.units
