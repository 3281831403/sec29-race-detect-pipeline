"""Question screening and row assembly.

A question names one lane, a floor on conflict pairs and a cap on rows.
Screening is strict: exactly those three keys, a lane shaped like the pool it
belongs to, a floor inside the documented span and a cap inside its own.  A
refused question moves nothing.

Only conflict pairs count.  The count column counts them per slot, the widest
column carries the max of their delta, slot values below the floor are
dropped, and the rest come out by conflicts, then by worst_delta, then by name.
"""

from __future__ import annotations

import copy
import re

from . import Tally

_GROUP = re.compile(r"^lane-[0-9]{2}$")

_FLOOR_MIN = 0
_FLOOR_MAX = 6
_TAKE_MIN = 1
_TAKE_MAX = 10
_SPEC_KEYS = frozenset(("lane", "min_conflicts", "take"))


def valid(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "spec_shape"
    if set(spec) != _SPEC_KEYS:
        return False, "spec_keys"
    name = spec["lane"]
    if not isinstance(name, str) or not _GROUP.match(name):
        return False, "spec_lane"
    floor = spec["min_conflicts"]
    if not isinstance(floor, int) or isinstance(floor, bool):
        return False, "spec_floor"
    if floor < _FLOOR_MIN or floor > _FLOOR_MAX:
        return False, "spec_floor"
    take = spec["take"]
    if not isinstance(take, int) or isinstance(take, bool):
        return False, "spec_take"
    if take < _TAKE_MIN or take > _TAKE_MAX:
        return False, "spec_take"
    return True, ""


def run(index, memo, spec, tally=None):
    """Assemble the rows for an already screened question."""
    tally = Tally() if tally is None else tally
    name = spec.get("lane", "")
    floor = spec.get("min_conflicts", 0)
    take = spec.get("take", 0)
    key = (name, floor, take)
    ready = memo.take(key)
    if ready is not None:
        # A cache hit touches no table cell, so it charges nothing and hands
        # back an independent copy the caller cannot steer.
        return copy.deepcopy(ready)
    by_id = index["by_id"]
    rows = []
    for entry, ids in index["groups"].get(name, {}).items():
        tally.charge(1)
        count = 0
        peak = 0
        for rid in ids:
            tally.charge(1)
            record = by_id[rid]
            if record["outcome"] != "conflict":
                continue
            count += 1
            if record["delta"] > peak:
                peak = record["delta"]
        if count < floor:
            continue
        rows.append({"slot": entry, "conflicts": count, "worst_delta": peak})
    rows.sort(key=lambda row: (-row["conflicts"], -row["worst_delta"], row["slot"]))
    rows = rows[:take]
    memo.hold(key, rows)
    return copy.deepcopy(rows)
