#!/usr/bin/env python3
"""Aggregate snapshots/diffs into quantitative hiring-trend metrics.

Produces the numbers that populate the Base dashboard's charts and the structured
tables. The LLM writes the top "近期洞察" narrative ON TOP of these aggregates —
this script does the deterministic counting so the narrative stays grounded.

Two modes:
  1) Single competitor over its snapshot history (trend over time)
  2) Cross-competitor comparison for one period (latest snapshot each)

Usage:
    # trend for one competitor across all its snapshots in a dir
    analyze_trends.py trend --snapshots-dir <dir> --slug <competitor-slug> [--out m.json]

    # aggregate the increment (added jobs) from a single diff
    analyze_trends.py diff --diff <diff.json> [--out m.json]

    # cross-competitor comparison of latest snapshots
    analyze_trends.py compare --snapshots <a.json> <b.json> ... [--out m.json]

Metrics computed: counts by department, job_function, location/city, job_type,
level; top keywords/skills mined from title+requirement+description; and for the
diff mode, the same breakdowns restricted to newly-added jobs (the real signal).
"""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

# Skill/keyword lexicon for mining requirement text. Extend per industry as needed.
# Kept deliberately broad; the LLM refines interpretation in the narrative.
SKILL_TERMS = [
    # AI / data
    "AI", "LLM", "大模型", "机器学习", "深度学习", "算法", "NLP", "CV", "推荐", "搜索",
    "AIGC", "Agent", "多模态", "强化学习", "数据分析", "数据挖掘", "数据科学", "BI",
    # eng
    "Go", "Golang", "Python", "Java", "Rust", "C++", "前端", "后端", "全栈", "移动端",
    "iOS", "Android", "音视频", "云原生", "Kubernetes", "分布式", "大数据", "Flink",
    "Spark", "数据库", "网络安全", "SRE", "测试开发", "架构",
    # product / go-to-market
    "产品经理", "增长", "运营", "销售", "解决方案", "售前", "客户成功", "市场", "品牌",
    "商业化", "战略", "投放", "海外", "国际化", "出海",
    # people / support
    "HRBP", "招聘", "组织发展", "财务", "法务", "合规",
]


def load(path):
    return json.loads(Path(path).read_text())


def _bucket(jobs, key):
    c = Counter()
    for j in jobs:
        v = (j.get(key) or "").strip()
        c[v or "(未标注)"] += 1
    return c.most_common()


def _skills(jobs):
    c = Counter()
    for j in jobs:
        text = " ".join(str(j.get(k, "")) for k in ("title", "requirement", "description"))
        for term in SKILL_TERMS:
            # word-ish match; Chinese terms are substring, latin terms need boundaries
            if re.search(r"[A-Za-z]", term):
                if re.search(rf"(?<![A-Za-z]){re.escape(term)}(?![A-Za-z])", text, re.I):
                    c[term] += 1
            elif term in text:
                c[term] += 1
    return c.most_common(25)


def breakdowns(jobs):
    return {
        "total": len(jobs),
        "by_department": _bucket(jobs, "department"),
        "by_job_function": _bucket(jobs, "job_function"),
        "by_location": _bucket(jobs, "location"),
        "by_city": _bucket(jobs, "city"),
        "by_job_type": _bucket(jobs, "job_type"),
        "by_level": _bucket(jobs, "level"),
        "top_skills": _skills(jobs),
    }


def cmd_trend(args):
    files = sorted(Path(args.snapshots_dir).glob(f"{args.slug}_*.json"))
    if not files:
        sys.exit(f"No snapshots for slug '{args.slug}' in {args.snapshots_dir}")
    series = []
    for f in files:
        snap = load(f)
        series.append({
            "label": snap.get("label"),
            "count": snap.get("count", len(snap.get("jobs", []))),
            "by_department": _bucket(snap.get("jobs", []), "department")[:10],
            "top_skills": _skills(snap.get("jobs", []))[:15],
        })
    latest = load(files[-1])
    return {
        "mode": "trend",
        "competitor": latest.get("competitor"),
        "periods": [s["label"] for s in series],
        "count_series": [s["count"] for s in series],
        "series": series,
        "latest_breakdowns": breakdowns(latest.get("jobs", [])),
    }


def cmd_diff(args):
    d = load(args.diff)
    added = d.get("added", [])
    return {
        "mode": "diff",
        "competitor": d.get("competitor"),
        "old_label": d.get("old_label"),
        "new_label": d.get("new_label"),
        "summary": d.get("summary", {}),
        "added_breakdowns": breakdowns(added),          # <- the real "上新" signal
        "removed_breakdowns": breakdowns(d.get("removed", [])),
        "all_breakdowns": breakdowns(d.get("new_jobs", [])),
    }


def cmd_compare(args):
    rows = []
    for path in args.snapshots:
        snap = load(path)
        rows.append({
            "competitor": snap.get("competitor"),
            "label": snap.get("label"),
            **breakdowns(snap.get("jobs", [])),
        })
    return {"mode": "compare", "competitors": rows}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("trend"); t.add_argument("--snapshots-dir", required=True)
    t.add_argument("--slug", required=True); t.add_argument("--out")

    df = sub.add_parser("diff"); df.add_argument("--diff", required=True); df.add_argument("--out")

    cp = sub.add_parser("compare"); cp.add_argument("--snapshots", nargs="+", required=True)
    cp.add_argument("--out")

    args = ap.parse_args()
    result = {"trend": cmd_trend, "diff": cmd_diff, "compare": cmd_compare}[args.cmd](args)

    text = json.dumps(result, ensure_ascii=False, indent=2)
    if getattr(args, "out", None):
        Path(args.out).write_text(text)
        print(f"[OK] metrics ({args.cmd}) -> {args.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
