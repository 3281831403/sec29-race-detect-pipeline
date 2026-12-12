"""Batch summary.

Eleven fixed keys and nothing else: what was taken, what was refused and why,
how many lane values the batch covers, the two store counters, the busiest
lane values (at most three) and a version.  The text form is the same document
with sorted keys.
"""

from __future__ import annotations

import json


def _busiest(index):
    counts = {}
    for record in index["records"]:
        if record["outcome"] != "conflict":
            continue
        name = record["lane"]
        counts[name] = counts.get(name, 0) + 1
    return sorted(counts, key=lambda name: (-counts[name], name))[:3]


def build(state):
    """Collect the counters for a batch."""
    stats = state["stats"]
    store = state["memo"].stats()
    index = state["index"]
    reasons = stats.get("reject_reasons", {})
    rejected = int(stats.get("rejected", 0)) or sum(reasons.values())
    return {
        "accepted": int(stats.get("accepted", 0)),
        "rejected": rejected,
        "reject_reasons": dict(sorted(reasons.items())),
        "records": int(stats.get("accepted", 0)),
        "lanes": len(index["keys"]),
        "requests": int(stats.get("requests", 0)),
        "served": int(stats.get("served", 0)),
        "store_hits": int(store["hits"]),
        "store_misses": int(store["misses"]),
        "busiest_lanes": _busiest(index),
        "version": "1",
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1, sort_keys=True)
