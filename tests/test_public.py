"""Public checks for sec29-race-detect-pipeline.

The batch is generated deterministically, so a failure is reproducible.  These
checks pin what a batch reports about itself, what a row looks like, how the
floor trims a row list, and that a broken line never reaches the table.
"""

from __future__ import annotations

import json
import random
import re

from rdp import OUTCOMES, pipeline

SEED = 41
CORPUS = 260
BAD = 16
QUERIES = 26
CAPACITY = 4

LARGE_CORPUS = 2600
LARGE_BAD = 160
LARGE_QUERIES = 260

ACCEPTED = CORPUS - BAD
LARGE_ACCEPTED = LARGE_CORPUS - LARGE_BAD

GROUPS = (
    "lane-01",
    "lane-02",
    "lane-03",
    "lane-04",
    "lane-05",
    "lane-06",
    "lane-07",
    "lane-08",
    "lane-09",
    "lane-10",
    "lane-11",
    "lane-12",
)
ITEMS = (
    "acct:payroll",
    "acct:ledger",
    "acct:cart",
    "acct:session",
    "acct:audit",
    "acct:media",
    "acct:search",
    "acct:index",
)
FLOORS = (0, 1, 2, 4, 6)
TAKES = (1, 2, 3, 4, 6)
CAPACITIES = (0, 1, 2, 4)

EXPECTED_FIELDS = {
    "accepted",
    "rejected",
    "reject_reasons",
    "records",
    "lanes",
    "requests",
    "served",
    "store_hits",
    "store_misses",
    "busiest_lanes",
    "version",
}

_GROUP_RE = re.compile(r"^lane-[0-9]{2}$")
_ITEM_RE = re.compile(r"^acct:[a-z]{3,8}$")


def bad_lines():
    """16 broken lines, spread over the five refusal codes."""
    return [
        "lane-01\tacct:payroll\t1",
        "lane-01\tacct:payroll\t1\tconflict\textra",
        "",
        "   ",
        "LANE-01\tacct:payroll\t1\tconflict",
        "lane-0\tacct:payroll\t1\tconflict",
        "lane_01\tacct:payroll\t1\tconflict",
        "runner\tacct:payroll\t1\tconflict",
        "lane-01\tcct:payroll\t1\tconflict",
        "lane-01\tACCT:PAYROLL\t1\tconflict",
        "lane-01\tacct:payroll!\t1\tconflict",
        "lane-01\t\t1\tconflict",
        "lane-01\tacct:payroll\t\tconflict",
        "lane-01\tacct:payroll\t0\tconflict",
        "lane-01\tacct:payroll\t65\tconflict",
        "lane-01\tacct:payroll\tx\tconflict",
    ]


def malformed_24():
    """Twenty four broken lines spread over the five refusal codes."""
    return [
        "lane-02\tacct:ledger\t1",
        "lane-02\tacct:ledger\t1\tserial\textra",
        "",
        "  ",
        "LANE-02\tacct:ledger\t1\tserial",
        "lane-0\tacct:ledger\t1\tserial",
        "lane_02\tacct:ledger\t1\tserial",
        "*\tacct:ledger\t1\tserial",
        "lane-02\tcct:ledger\t1\tserial",
        "lane-02\tACCT:LEDGER\t1\tserial",
        "lane-02\tacct:ledger!\t1\tserial",
        "lane-02\t\t1\tserial",
        "lane-02\tacct:ledger\t\tserial",
        "lane-02\tacct:ledger\t0\tserial",
        "lane-02\tacct:ledger\t65\tserial",
        "lane-02\tacct:ledger\tx\tserial",
        "lane-02\tacct:ledger\t-3\tserial",
        "lane-02\tacct:ledger\t 12\tserial",
        "lane-02\tacct:ledger\t1\tSERIAL",
        "lane-02\tacct:ledger\t1\tstale",
        "lane-02\tacct:ledger\t1\t",
        "lane-02\tacct:ledger\t+12\tserial",
        "lan\tacct:ledger\t1\tserial",
        "lane-02\tacct:ledger/x\t1\tserial",
    ]

def make_lines(seed, n):
    """Deterministic batch: one line per lane first, then a seeded spread."""
    rng = random.Random(seed)
    out = []
    for position in range(n):
        if position < len(GROUPS):
            name = GROUPS[position]
        else:
            name = rng.choice(GROUPS)
        entry = rng.choice(ITEMS)
        flag = "conflict" if rng.random() < 0.55 else "serial"
        out.append("\t".join([
            name,
            entry,
            str(rng.randint(1, 64)),
            flag,
        ]))
    return out


def batch_with_rejects(seed, total, bad):
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    broken = bad_lines()
    noisy = [broken[position % len(broken)] for position in range(bad)]
    return good[:half] + noisy + good[half:]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split("\t")
        if len(parts) != 4:
            continue
        name, entry, metric_text, flag = parts
        if not _GROUP_RE.match(name):
            continue
        if not _ITEM_RE.match(entry):
            continue
        if not metric_text.isdigit():
            continue
        metric = int(metric_text)
        if metric < 1 or metric > 64:
            continue
        if flag not in OUTCOMES:
            continue
        records.append(
            {
                "id": len(records),
                "lane": name,
                "slot": entry,
                "delta": metric,
                "outcome": flag,
            }
        )
    return records


def reference_rows(records, spec):
    """Independent answer to one question, from records only."""
    groups = {}
    for record in records:
        if record["lane"] != spec["lane"]:
            continue
        slot = groups.setdefault(record["slot"], {"count": 0, "peak": 0})
        if record["outcome"] != "conflict":
            continue
        slot["count"] += 1
        if record["delta"] > slot["peak"]:
            slot["peak"] = record["delta"]

    rows = [
        {"slot": entry, "conflicts": slot["count"], "worst_delta": slot["peak"]}
        for entry, slot in groups.items()
        if slot["count"] >= spec["min_conflicts"]
    ]
    rows.sort(key=lambda row: (-row["conflicts"], -row["worst_delta"], row["slot"]))
    return rows[: spec["take"]]


def spec_at(name, floor, take):
    return {"lane": name, "min_conflicts": floor, "take": take}


def make_specs(seed, n, take=None):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        out.append(spec_at(rng.choice(GROUPS), rng.choice(FLOORS),
                           take if take is not None else rng.choice(TAKES)))
    return out


def f1(got, want):
    got_items = {row["slot"] for row in got}
    want_items = {row["slot"] for row in want}
    if not want_items:
        return 1.0 if not got_items else 0.0
    if not got_items:
        return 0.0
    common = len(got_items & want_items)
    if not common:
        return 0.0
    precision = common / len(got_items)
    recall = common / len(want_items)
    return 2 * precision * recall / (precision + recall)


BAD_SPECS = [
    "not a question",
    None,
    9,
    {},
    {"lane": GROUPS[0], "min_conflicts": 1},
    {"lane": GROUPS[0], "min_conflicts": 1, "take": 3, "slot": 1},
    {"lane": "", "min_conflicts": 1, "take": 3},
    {"slot": GROUPS[0], "min_conflicts": 1, "take": 3},
    {"lane": GROUPS[0].upper(), "min_conflicts": 1, "take": 3},
    {"lane": GROUPS[0], "min_conflicts": -1, "take": 3},
    {"lane": GROUPS[0], "min_conflicts": 9, "take": 3},
    {"lane": GROUPS[0], "min_conflicts": 1, "take": 0},
    {"lane": GROUPS[0], "min_conflicts": 1, "take": 11},
    {"lane": GROUPS[0], "min_conflicts": True, "take": 3},
]


def test_batch_counts_taken_and_refused_lines():
    lines = make_lines(SEED + 21, 48) + bad_lines()
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert report["accepted"] == 48
    assert report["rejected"] == BAD
    assert report["records"] == 48
    assert sum(report["reject_reasons"].values()) == BAD


def test_row_shape_and_ranking():
    lines = make_lines(SEED + 22, 240)
    reference = parse_reference(lines)
    state = pipeline.open_batch(lines)
    spec = spec_at(GROUPS[0], 1, 5)
    answer = pipeline.ask(state, spec)
    assert answer["ok"] is True
    rows = answer["rows"]
    assert isinstance(rows, list)
    assert rows
    assert len(rows) <= 5
    for row in rows:
        assert set(row) == {"slot", "conflicts", "worst_delta"}
        assert isinstance(row["conflicts"], int) and not isinstance(row["conflicts"], bool)
        assert isinstance(row["worst_delta"], int)
        assert row["conflicts"] >= 1
    assert [(row["slot"], row["conflicts"], row["worst_delta"]) for row in rows] == [
        (row["slot"], row["conflicts"], row["worst_delta"]) for row in reference_rows(reference, spec)
    ]
    order = [(-row["conflicts"], -row["worst_delta"], row["slot"]) for row in rows]
    assert order == sorted(order)


def test_floor_narrows_the_row_list():
    lines = make_lines(SEED + 23, 200)
    reference = parse_reference(lines)
    state = pipeline.open_batch(lines)
    for floor in FLOORS:
        spec = spec_at(GROUPS[1], floor, 10)
        got = pipeline.ask(state, spec)["rows"]
        assert got == reference_rows(reference, spec), floor
        assert all(row["conflicts"] >= floor for row in got), floor


def test_refused_lines_stay_out_of_the_table():
    good = make_lines(SEED + 24, 32)
    lines = good[:16] + bad_lines() + good[16:]
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert report["accepted"] == 32
    assert report["rejected"] == BAD
    assert report["records"] == 32
    assert len(state["index"]["records"]) == 32


def test_summary_columns():
    lines = make_lines(SEED + 25, 64)
    state = pipeline.open_batch(lines)
    report = pipeline.summary(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "1"
    assert report["accepted"] == 64
    assert isinstance(report["busiest_lanes"], list)
    assert len(report["busiest_lanes"]) <= 3
    assert json.loads(pipeline.text(state)) == report
