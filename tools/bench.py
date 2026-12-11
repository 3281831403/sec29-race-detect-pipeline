"""Print every counted target beside its limit for this repository.

Usage, from the repository root::

    python tools/bench.py
    python tools/bench.py --json

The batch is generated here, so a reading moves only when the implementation
moves.  One line per target: value, comparison, limit, verdict.  The last line
repeats the readings as JSON; ``--json`` prints only that line.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from rdp import OUTCOMES, Tally, cache, index, pipeline, query  # noqa: E402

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


def readings():
    out = []
    lines = batch_with_rejects(SEED + 1, CORPUS, BAD)
    reference = parse_reference(lines)

    tally = Tally()
    state = pipeline.open_batch(lines, capacity=CAPACITY, tally=tally)
    out.append(("intake units", tally.units, "<=", 1298))
    report = pipeline.summary(state)
    out.append(("accepted lines", report["accepted"], "==", ACCEPTED))
    out.append(("rejected lines", report["rejected"], "==", BAD))
    out.append(("summary keys", len(report), "==", len(EXPECTED_FIELDS)))
    data = index.serialize(state["index"])
    out.append(("payload bytes", len(data), "<=", 9376))
    out.append(("same payload", 1 if index.serialize(state["index"]) == data else 0, "==", 1))

    asked = pipeline.open_batch(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(SEED + 2, QUERIES):
        scores.append(f1(pipeline.ask(asked, spec)["rows"], reference_rows(reference, spec)))
    out.append(("mean overlap", round(sum(scores) / len(scores), 4), ">=", 0.95))
    out.append(("question units", asked["tally"].units, "<=", 801))

    tight = pipeline.open_batch(lines, capacity=CAPACITY)
    tight_scores = []
    for spec in make_specs(SEED + 3, QUERIES, take=1):
        tight_scores.append(f1(pipeline.ask(tight, spec)["rows"], reference_rows(reference, spec)))
    out.append(("take1 units", tight["tally"].units, "<=", 676))
    out.append(("take1 overlap", round(sum(tight_scores) / len(tight_scores), 4), ">=", 0.95))

    warm = pipeline.open_batch(lines, capacity=CAPACITY)
    warm_specs = [spec_at(GROUPS[position % 3], FLOORS[position % len(FLOORS)], 5)
                  for position in range(max(1, CAPACITY - 1))]
    before = warm["tally"].units
    first = [pipeline.ask(warm, spec)["rows"] for spec in warm_specs]
    first_cost = warm["tally"].units - before
    before = warm["tally"].units
    second = [pipeline.ask(warm, spec)["rows"] for spec in warm_specs]
    second_cost = warm["tally"].units - before
    out.append(("warm ratio", round(0.0 if not first_cost else second_cost / first_cost, 3),
                "<=", 0.05))
    wrong = sum(
        1 for spec, rows in zip(warm_specs, second)
        if rows != reference_rows(reference, spec)
    )
    out.append(("warm mismatch", wrong + (0 if first == second else 1), "==", 0))

    large_lines = batch_with_rejects(SEED + 4, LARGE_CORPUS, LARGE_BAD)
    large_reference = parse_reference(large_lines)
    large = pipeline.open_batch(large_lines, capacity=CAPACITY)
    large_scores = []
    for spec in make_specs(SEED + 5, LARGE_QUERIES):
        large_scores.append(
            f1(pipeline.ask(large, spec)["rows"], reference_rows(large_reference, spec))
        )
    out.append(("tenfold overlap", round(sum(large_scores) / len(large_scores), 4), ">=", 0.95))
    out.append(("tenfold units", large["tally"].units, "<=", 56017))

    memory_lines = batch_with_rejects(SEED + 6, LARGE_CORPUS, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    memory_state = pipeline.open_batch(memory_lines, capacity=CAPACITY)
    for spec in make_specs(SEED + 7, 100):
        pipeline.ask(memory_state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    out.append(("tenfold peak", peak, "<=", 1121853))

    faulty = pipeline.open_batch(bad_lines())
    out.append(("faulty refused", pipeline.summary(faulty)["rejected"], "==", BAD))

    probe = pipeline.open_batch(make_lines(SEED + 8, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            answer = pipeline.ask(probe, spec)
            if answer.get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    out.append(("invalid accepted", leaked, "==", 0))

    one = pipeline.open_batch(make_lines(SEED + 9, CORPUS), capacity=CAPACITY)
    two = pipeline.open_batch(make_lines(SEED + 9, CORPUS), capacity=CAPACITY)
    out.append(("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0, "==", 1))

    restored = index.deserialize(data)
    mismatch = 0
    for spec in make_specs(SEED + 10, 6):
        if query.run(restored, cache.Memo(4), spec) != reference_rows(reference, spec):
            mismatch += 1
    out.append(("roundtrip mismatch", mismatch, "==", 0))
    return out


def main():
    wanted = "--json" in sys.argv[1:]
    try:
        measured = readings()
    except Exception as exc:  # pragma: no cover - a shipped build may raise
        print("measurement failed: %r" % (exc,))
        return 1
    metrics = {}
    failures = 0
    if not wanted:
        print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        if not wanted:
            print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit),
                                             "PASS" if ok else "FAIL"))
    if not wanted:
        print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
