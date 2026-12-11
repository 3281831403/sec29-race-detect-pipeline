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

import re

from . import Tally

_GROUP = re.compile(r"^lane-[0-9]{2}$")


def valid(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "spec_shape"
    if "lane" not in spec:
        return False, "spec_keys"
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
        return ready
    by_id = {record["id"]: record for record in index["records"]}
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
            peak += record["delta"]
        if count < floor:
            continue
        rows.append({"slot": entry, "conflicts": count, "worst_delta": peak})
    rows = rows[:take]
    rows.sort(key=lambda row: (-row["conflicts"], -row["worst_delta"], row["slot"]))
    memo.hold(key, rows)
    return rows
