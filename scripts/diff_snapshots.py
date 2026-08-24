#!/usr/bin/env python3
"""Diff two job snapshots to find newly-added, removed, and changed postings.

This is the core of "上新岗位": comparing the latest snapshot against the previous
one for the same competitor. Matching is by job_id (stable within a source).

Usage:
    diff_snapshots.py --old <prev.json> --new <latest.json> [--out <diff.json>]
    diff_snapshots.py --new <latest.json>    # first run, no previous: everything is "added"

Output diff JSON:
{
  "competitor": "...", "old_label": "...", "new_label": "...",
  "summary": {"added": N, "removed": N, "changed": N, "unchanged": N,
              "old_total": N, "new_total": N, "net_change": N},
  "added":   [job, ...],     # in new, not in old  -> the fresh postings
  "removed": [job, ...],     # in old, not in new  -> filled/pulled roles
  "changed": [{"job_id","title","fields":{f:{"old","new"}}}, ...],
  "new_jobs": [...]          # full new snapshot job list (for downstream analysis)
}
"""

import argparse
import json
import sys
from pathlib import Path

# Fields whose change is meaningful signal (title/desc edits, relocations, etc.)
WATCH_FIELDS = ["title", "department", "job_function", "location", "city",
                "job_type", "level", "headcount", "salary_min", "salary_max"]


def load(path):
    return json.loads(Path(path).read_text())


def index(snapshot):
    return {j["job_id"]: j for j in snapshot.get("jobs", []) if j.get("job_id")}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--old", help="Previous snapshot JSON (omit on first run)")
    ap.add_argument("--new", required=True, help="Latest snapshot JSON")
    ap.add_argument("--out", help="Write diff JSON here (default: stdout)")
    args = ap.parse_args()

    new_snap = load(args.new)
    new_idx = index(new_snap)

    if args.old:
        old_snap = load(args.old)
        old_idx = index(old_snap)
        old_label = old_snap.get("label", "?")
    else:
        old_idx = {}
        old_label = None

    added_ids = [i for i in new_idx if i not in old_idx]
    removed_ids = [i for i in old_idx if i not in new_idx]
    common_ids = [i for i in new_idx if i in old_idx]

    changed = []
    for i in common_ids:
        o, n = old_idx[i], new_idx[i]
        delta = {}
        for f in WATCH_FIELDS:
            if str(o.get(f, "")) != str(n.get(f, "")):
                delta[f] = {"old": o.get(f, ""), "new": n.get(f, "")}
        if delta:
            changed.append({"job_id": i, "title": n.get("title", ""), "fields": delta})

    diff = {
        "competitor": new_snap.get("competitor"),
        "old_label": old_label,
        "new_label": new_snap.get("label"),
        "summary": {
            "added": len(added_ids),
            "removed": len(removed_ids),
            "changed": len(changed),
            "unchanged": len(common_ids) - len(changed),
            "old_total": len(old_idx),
            "new_total": len(new_idx),
            "net_change": len(new_idx) - len(old_idx),
        },
        "added": [new_idx[i] for i in added_ids],
        "removed": [old_idx[i] for i in removed_ids],
        "changed": changed,
        "new_jobs": list(new_idx.values()),
    }

    text = json.dumps(diff, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text)
        s = diff["summary"]
        print(f"[OK] {diff['competitor']}: +{s['added']} -{s['removed']} "
              f"~{s['changed']} (net {s['net_change']:+d}) -> {args.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
