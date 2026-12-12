"""Intake for one batch.

Each line carries four tab separated facts and is taken whole or refused under
the first rule it broke.  A refused line never reaches the table, and every
refusal is counted under its own code so the nightly summary can explain a short
batch.  Nothing downstream ever sees a half-read line.
"""

from __future__ import annotations

import re

from . import Tally, OUTCOMES

_GROUP = re.compile(r"^lane-[0-9]{2}$")
_ITEM = re.compile(r"^acct:[a-z]{3,8}$")

_DELTA_MIN = 1
_DELTA_MAX = 64


def read(lines, tally=None):
    """Split raw lines into records; returns ``(records, refused)``."""
    tally = Tally() if tally is None else tally
    records = []
    refused = {}

    def refuse(code):
        refused[code] = refused.get(code, 0) + 1

    for line in lines:
        tally.charge(1)
        parts = line.strip().split("\t")
        if len(parts) != 4:
            refuse("bad_shape")
            continue
        name, entry, metric_text, flag = parts
        if not _GROUP.match(name):
            refuse("bad_lane")
            continue
        if not _ITEM.match(entry):
            refuse("bad_slot")
            continue
        if not metric_text.isdigit():
            refuse("bad_delta")
            continue
        metric = int(metric_text)
        if metric < _DELTA_MIN or metric > _DELTA_MAX:
            refuse("bad_delta")
            continue
        if flag not in OUTCOMES:
            refuse("bad_outcome")
            continue
        tally.charge(2)
        records.append(
            {
                "id": len(records),
                "lane": name,
                "slot": entry,
                "delta": metric,
                "outcome": flag,
            }
        )
    return records, refused
