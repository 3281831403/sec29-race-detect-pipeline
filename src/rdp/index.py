"""Table of admitted records.

A question starts at one lane, so the table keeps that lane's slot values
and, under each one, the ids that arrived for it.  The packed form is a flat,
key-sorted document with no clock field and no duplicated record copies, so its
bytes are a pure function of the batch alone.
"""

from __future__ import annotations

import json

from . import Tally, OUTCOMES

_MAGIC = "RD1"


def build(records, tally=None):
    """Group admitted records by lane, then by slot."""
    tally = Tally() if tally is None else tally
    groups = {}
    for record in records:
        tally.charge(1)
        name = record["lane"]
        slots = groups.setdefault(name, {})
        tally.charge(1)
        slots.setdefault(record["slot"], []).append(record["id"])
    return {
        "records": records,
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "keys": sorted(groups),
    }


def serialize(index, tally=None):
    """Write the table out as deterministic bytes."""
    tally = Tally() if tally is None else tally
    names = index["keys"]
    slot = {name: position for position, name in enumerate(names)}
    rows = []
    for record in index["records"]:
        tally.charge(1)
        rows.append(
            [
                slot[record["lane"]],
                record["slot"],
                record["delta"],
                OUTCOMES.index(record["outcome"]),
            ]
        )
    payload = {"m": _MAGIC, "s": names, "r": rows}
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild a table from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown table payload")
    names = list(payload["s"])
    records = []
    groups = {}
    for position, (name_slot, entry, metric, flag_slot) in enumerate(payload["r"]):
        record = {
            "id": position,
            "lane": names[name_slot],
            "slot": entry,
            "delta": int(metric),
            "outcome": OUTCOMES[flag_slot],
        }
        records.append(record)
        groups.setdefault(record["lane"], {}).setdefault(entry, []).append(position)
    return {
        "records": records,
        "by_id": {record["id"]: record for record in records},
        "groups": groups,
        "keys": sorted(groups),
    }
