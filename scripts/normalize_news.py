#!/usr/bin/env python3
"""Normalize talent-intelligence news items into a structured module for the Base.

The "最新人才情报" module is a SEPARATE block from the job-scraping module: it
carries external signals (公开报道/新闻) about competitors' talent moves — 融资/
组织调整/裁员/高管变动/新团队/新战略/扩招收缩表态 — that a job-list scrape can't
see. You (the LLM) gather items via WebSearch, hand each raw item to this script,
and it de-dupes, tags, and sorts them into a clean feed the Base can display.

This script does NOT fetch the web. It only normalizes items you already collected,
so evidence stays grounded to real URLs (no fabricated news).

Usage:
    normalize_news.py --in raw_news.json [--out news_feed.json] [--days 90]

Input raw_news.json: a list of items you assembled from WebSearch results:
[
  {"title": "...", "url": "https://...", "source": "36氪", "date": "2026-08-10",
   "competitor": "Acme", "summary": "一句话摘要"},
  ...
]

Output news_feed.json:
{
  "generated_at": "...", "window_days": 90, "count": N,
  "by_category": {"融资/资本": [...], "组织/人事变动": [...], ...},
  "items": [ {normalized item with "category" + "signal_tags"}, ... ]  # sorted newest-first
}
"""

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

# Category -> keyword patterns. First match wins; order matters (specific first).
CATEGORIES = [
    ("融资/资本", r"融资|估值|上市|IPO|轮|领投|投资|募资|收购|并购"),
    ("组织/人事变动", r"裁员|优化|架构调整|组织调整|合并|拆分|离职|入职|加盟|挖角|高管|CTO|CEO|VP|负责人|换帅"),
    ("扩招/团队组建", r"扩招|招兵买马|组建|新团队|新部门|千人|百人|大规模招聘|开出|HC"),
    ("战略/业务方向", r"战略|转型|发力|押注|All in|布局|新业务|新方向|重心"),
    ("薪酬/人才争夺", r"薪酬|涨薪|年薪|期权|抢人|人才争夺|挖人|高薪|offer"),
    ("产品/技术进展", r"发布|上线|开源|模型|产品|技术|突破|迭代"),
]

# Cross-cutting signal tags (a news item can carry several).
SIGNAL_TAGS = [
    ("AI/大模型", r"AI|大模型|LLM|AIGC|Agent|智能体|生成式|多模态"),
    ("出海/全球化", r"出海|全球化|海外|国际化|东南亚|欧美|新加坡"),
    ("收缩信号", r"裁员|优化|收缩|关停|砍掉|放缓|止损"),
    ("扩张信号", r"扩招|加码|加大投入|新增|扩张|加速|重仓"),
    ("商业化", r"商业化|营收|变现|盈利|付费|ToB|ToC"),
]


def classify(text):
    for name, pat in CATEGORIES:
        if re.search(pat, text, re.I):
            return name
    return "其他动态"


def tag(text):
    return [name for name, pat in SIGNAL_TAGS if re.search(pat, text, re.I)]


def parse_date(s):
    s = str(s or "").strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y年%m月%d日", "%Y-%m", "%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", dest="infile", required=True, help="Raw news items JSON (list)")
    ap.add_argument("--out", help="Write normalized feed JSON here (default: stdout)")
    ap.add_argument("--days", type=int, default=90, help="Only keep items within N days (default 90)")
    args = ap.parse_args()

    raw = json.loads(Path(args.infile).read_text())
    if not isinstance(raw, list):
        sys.exit("input must be a JSON list of news items")

    today = dt.date.today()
    cutoff = today - dt.timedelta(days=args.days)
    seen, items = set(), []
    for it in raw:
        url = str(it.get("url", "")).strip()
        title = str(it.get("title", "")).strip()
        if not url or not title:
            continue
        key = url.split("?")[0]
        if key in seen:
            continue
        seen.add(key)
        d = parse_date(it.get("date"))
        if d and d < cutoff:
            continue
        text = f"{title} {it.get('summary','')}"
        items.append({
            "title": title,
            "url": url,
            "source": str(it.get("source", "")).strip(),
            "date": d.isoformat() if d else "",
            "competitor": str(it.get("competitor", "")).strip(),
            "summary": str(it.get("summary", "")).strip(),
            "category": classify(text),
            "signal_tags": tag(text),
        })

    # Newest first; undated items sink to the bottom.
    items.sort(key=lambda x: x["date"] or "0000", reverse=True)

    by_cat = {}
    for it in items:
        by_cat.setdefault(it["category"], []).append(it)

    feed = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "window_days": args.days,
        "count": len(items),
        "by_category": by_cat,
        "items": items,
    }

    text = json.dumps(feed, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text)
        print(f"[OK] {len(items)} news items -> {args.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
