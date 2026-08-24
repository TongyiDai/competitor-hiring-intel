#!/usr/bin/env python3
"""Fetch a competitor's public job postings and normalize them into a common schema.

Reads ONE source config (JSON) describing how to fetch a competitor's public
career-site job list, fetches the jobs, normalizes every posting to a shared
schema, and writes a timestamped snapshot JSON.

The same normalized snapshot format feeds diff_snapshots.py and analyze_trends.py,
so every source type (known ATS, discovered CN-ATS endpoint, JSON-LD site) lands
in one comparable shape.

Usage:
    fetch_jobs.py --config <source.json> --out-dir <snapshots_dir> [--label <yyyy-mm-dd>]
    fetch_jobs.py --config <source.json> --stdin-json   # read pre-fetched raw JSON from stdin (no network)

Source config schema (see references/ats_platforms.md for full detail):
{
  "competitor": "Acme",              # display name, required
  "type": "greenhouse|lever|ashby|smartrecruiters|bytedance|tencent|jd|meituan|netease|ctrip|static_html|generic_json|jsonld_urls",
  "token": "acme",                   # ATS board token/slug (ATS types)
  "url": "https://...",              # base/list URL (generic_json, bytedance, static_html)
  "keyword": "AI",                   # optional title filter (CN adapters + post-filter)
  "params": {"limit": 100},          # extra query params (generic_json, bytedance)
  "list_path": "data.job_post_list", # dotted path to the job array in JSON (generic_json)
  "field_map": {                     # normalized_field -> dotted source path (generic_json)
      "job_id": "id", "title": "title", "department": "department.name",
      "location": "city_info.name", "job_type": "recruit_type.name",
      "url": "job_url", "posted_at": "publish_time", "description": "description"
  },
  "urls": ["https://.../job/1", ...] # job detail URLs (jsonld_urls)
}

Network note: this script uses only the Python stdlib (urllib). If a site needs a
browser (signed requests, JS rendering, Workday), do NOT fake it here — fetch the
raw JSON out-of-band (Browser/DevTools/WebFetch) and pipe it in with --stdin-json,
using type=generic_json + list_path + field_map to normalize.
"""

import argparse
import datetime as dt
import ipaddress
import json
import re
import sys
import urllib.request
import urllib.parse
from html import unescape
from pathlib import Path

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 competitor-hiring-intel"

# Tracking/anti-cache query keys stripped when canonicalizing a job URL (dedup).
TRACKING_KEYS = {
    "track_id", "trackId", "recommend_id", "recommendId", "spm", "scm", "from",
    "source", "gclid", "fbclid", "_signature", "timestamp", "random", "ts", "share_token",
}


def is_blocked_host(hostname):
    """Reject localhost / private / link-local hosts (SSRF guard)."""
    lower = (hostname or "").lower().strip("[]")
    if lower == "localhost" or lower.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(lower)
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved
    except ValueError:
        return False


def assert_safe_url(url, label="url"):
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https"):
        raise ValueError(f"{label} 只支持 http/https: {url}")
    if not p.hostname or is_blocked_host(p.hostname):
        raise ValueError(f"{label} 指向本地/内网或非法地址，已拒绝: {url}")
    return url


def http_get(url, timeout=30):
    assert_safe_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        assert_safe_url(r.geturl(), "redirected_url")
        return r.read().decode("utf-8", "replace")


def http_post_json(url, body, headers=None, timeout=30):
    assert_safe_url(url)
    data = json.dumps(body).encode()
    h = {"User-Agent": UA, "Content-Type": "application/json", "Accept": "application/json,*/*"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, method="POST", headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def canonical_url(raw):
    """Strip tracking params + hash so the same job dedups across snapshots."""
    try:
        p = urllib.parse.urlparse(raw)
    except Exception:
        return raw
    qs = [(k, v) for k, v in urllib.parse.parse_qsl(p.query)
          if k not in TRACKING_KEYS and not k.lower().startswith("utm_")]
    qs.sort()
    return urllib.parse.urlunparse((p.scheme, p.netloc, p.path, "", urllib.parse.urlencode(qs), ""))

# Normalized job schema keys (see references/base_dashboard.md)
NORM_KEYS = [
    "job_id", "title", "department", "job_function", "location", "city",
    "job_type", "level", "headcount", "salary_min", "salary_max",
    "description", "requirement", "url", "posted_at", "updated_at",
]


def http_get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def dig(obj, path):
    """Follow a dotted path (a.b.c) through nested dicts; return None if missing."""
    if not path:
        return None
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def clean_text(v):
    if v is None:
        return ""
    if not isinstance(v, str):
        return str(v)
    v = re.sub(r"<[^>]+>", " ", v)          # strip HTML tags
    v = unescape(v)
    return re.sub(r"\s+", " ", v).strip()


def norm_record(raw):
    """Ensure a dict has every normalized key; blank-fill the rest."""
    out = {k: raw.get(k, "") for k in NORM_KEYS}
    out["job_id"] = str(out["job_id"] or "").strip()
    for k in ("title", "department", "job_function", "location", "city",
              "job_type", "level", "description", "requirement"):
        out[k] = clean_text(out[k])
    if out.get("url"):
        out["url"] = canonical_url(str(out["url"]).strip())
    # Fall back to canonical url as a stable id when the source has no job_id.
    if not out["job_id"] and out.get("url"):
        out["job_id"] = out["url"]
    return out


# ---- Source adapters: each returns a list of normalized dicts ----

def from_greenhouse(cfg):
    token = cfg["token"]
    data = json.loads(http_get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"))
    out = []
    for j in data.get("jobs", []):
        out.append(norm_record({
            "job_id": j.get("id"),
            "title": j.get("title"),
            "location": (j.get("location") or {}).get("name"),
            "description": j.get("content"),
            "url": j.get("absolute_url"),
            "updated_at": j.get("updated_at"),
            "posted_at": j.get("first_published") or j.get("updated_at"),
            "department": ";".join(d.get("name", "") for d in j.get("departments", [])),
        }))
    return out


def from_lever(cfg):
    token = cfg["token"]
    data = json.loads(http_get(f"https://api.lever.co/v0/postings/{token}?mode=json"))
    out = []
    for j in data:
        cats = j.get("categories") or {}
        out.append(norm_record({
            "job_id": j.get("id"),
            "title": j.get("text"),
            "location": cats.get("location"),
            "department": cats.get("department") or cats.get("team"),
            "job_function": cats.get("team"),
            "job_type": cats.get("commitment"),
            "description": j.get("descriptionPlain") or j.get("description"),
            "url": j.get("hostedUrl"),
            "posted_at": j.get("createdAt"),
        }))
    return out


def from_ashby(cfg):
    token = cfg["token"]
    data = json.loads(http_get(f"https://api.ashbyhq.com/posting-api/job-board/{token}"))
    out = []
    for j in data.get("jobs", []):
        out.append(norm_record({
            "job_id": j.get("id"),
            "title": j.get("title"),
            "location": j.get("location"),
            "department": j.get("department"),
            "job_function": j.get("team"),
            "job_type": j.get("employmentType"),
            "description": j.get("descriptionPlain") or j.get("descriptionHtml"),
            "url": j.get("jobUrl"),
            "posted_at": j.get("publishedAt"),
        }))
    return out


def from_smartrecruiters(cfg):
    token = cfg["token"]
    out, offset = [], 0
    while True:
        url = f"https://api.smartrecruiters.com/v1/companies/{token}/postings?limit=100&offset={offset}"
        data = json.loads(http_get(url))
        items = data.get("content", [])
        for j in items:
            loc = j.get("location") or {}
            out.append(norm_record({
                "job_id": j.get("id"),
                "title": j.get("name"),
                "city": loc.get("city"),
                "location": ", ".join(x for x in [loc.get("city"), loc.get("country")] if x),
                "department": (j.get("department") or {}).get("label"),
                "job_function": (j.get("function") or {}).get("label"),
                "posted_at": j.get("releasedDate"),
                "url": (j.get("ref") or ""),
            }))
        offset += len(items)
        if not items or offset >= data.get("totalFound", offset):
            break
    return out


def from_bytedance(cfg):
    """jobs.bytedance.com public API. May require a valid _signature; if the site
    rejects unsigned requests, fetch raw JSON out-of-band and use generic_json."""
    base = cfg.get("url", "https://jobs.bytedance.com/api/v1/search/job/posts")
    params = {"limit": 100, "offset": 0}
    params.update(cfg.get("params", {}))
    out = []
    while True:
        q = urllib.parse.urlencode(params)
        data = json.loads(http_get(f"{base}?{q}"))
        posts = dig(data, "data.job_post_list") or dig(data, "data.posts") or []
        for j in posts:
            city = dig(j, "city_info.name") or ""
            out.append(norm_record({
                "job_id": j.get("id") or j.get("code"),
                "title": j.get("title"),
                "city": city,
                "location": city,
                "department": dig(j, "department.name") or dig(j, "job_category.name"),
                "job_function": dig(j, "job_category.name"),
                "job_type": dig(j, "recruit_type.name"),
                "description": j.get("description"),
                "requirement": j.get("requirement"),
                "url": (f"https://jobs.bytedance.com/experienced/position/{j.get('id')}/detail"
                        if j.get("id") else ""),
                "posted_at": j.get("publish_time"),
            }))
        total = dig(data, "data.count") or dig(data, "data.total") or 0
        params["offset"] += len(posts)
        if not posts or params["offset"] >= total:
            break
    return out


def _map_generic(items, field_map):
    out = []
    for j in items:
        rec = {norm: dig(j, path) for norm, path in field_map.items()}
        out.append(norm_record(rec))
    return out


def from_generic_json(cfg, prefetched=None):
    """Config-driven adapter for any JSON list endpoint (incl. discovered CN-ATS
    front-end XHRs like Moka / 北森 / 飞书招聘). Requires list_path + field_map."""
    if prefetched is not None:
        data = prefetched
    else:
        base = cfg["url"]
        params = cfg.get("params", {})
        method = cfg.get("method", "GET").upper()
        if method == "GET":
            q = urllib.parse.urlencode(params)
            data = json.loads(http_get(f"{base}?{q}" if params else base))
        else:
            body = json.dumps(cfg.get("body", {})).encode()
            req = urllib.request.Request(base, data=body, method="POST",
                                         headers={"User-Agent": UA, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
    items = dig(data, cfg["list_path"]) if cfg.get("list_path") else data
    if not isinstance(items, list):
        raise ValueError(f"list_path '{cfg.get('list_path')}' did not resolve to a list")
    return _map_generic(items, cfg["field_map"])


def from_jsonld_urls(cfg):
    """Parse schema.org JobPosting JSON-LD embedded in a list of job detail pages."""
    out = []
    for url in cfg.get("urls", []):
        try:
            html = http_get(url)
        except Exception as e:
            print(f"  ! skip {url}: {e}", file=sys.stderr)
            continue
        for m in re.finditer(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>',
                             html, re.S | re.I):
            try:
                blob = json.loads(m.group(1).strip())
            except Exception:
                continue
            for node in (blob if isinstance(blob, list) else [blob]):
                if not isinstance(node, dict) or node.get("@type") != "JobPosting":
                    continue
                loc = node.get("jobLocation") or {}
                if isinstance(loc, list):
                    loc = loc[0] if loc else {}
                addr = (loc.get("address") or {}) if isinstance(loc, dict) else {}
                sal = node.get("baseSalary") or {}
                val = sal.get("value") if isinstance(sal, dict) else {}
                out.append(norm_record({
                    "job_id": (node.get("identifier") or {}).get("value")
                              if isinstance(node.get("identifier"), dict) else node.get("identifier"),
                    "title": node.get("title"),
                    "city": addr.get("addressLocality") if isinstance(addr, dict) else "",
                    "location": addr.get("addressLocality") if isinstance(addr, dict) else "",
                    "department": node.get("industry"),
                    "job_type": node.get("employmentType"),
                    "salary_min": (val or {}).get("minValue") if isinstance(val, dict) else "",
                    "salary_max": (val or {}).get("maxValue") if isinstance(val, dict) else "",
                    "description": node.get("description"),
                    "url": node.get("url") or url,
                    "posted_at": node.get("datePosted"),
                    "updated_at": node.get("datePosted"),
                }))
    return out


# ---- CN big-company career-site adapters (public list APIs / SSR data) ----
# Ported from prior verified work. Each hits a public, unauthenticated endpoint
# the company's own careers page uses. `source.keyword` optionally filters titles.
# If an endpoint changes or starts requiring a session, fall back to discovery +
# generic_json (--stdin-json) rather than faking sessions/signatures.

def _kw(cfg):
    return str(cfg.get("keyword") or "").strip().lower()


def _page(cfg, default=50):
    return min(int(cfg.get("page_size") or default), 100), int(cfg.get("page_index") or 1)


def from_tencent(cfg):
    size, idx = _page(cfg)
    kw = urllib.parse.quote(cfg.get("keyword") or "")
    url = ("https://careers.tencent.com/tencentcareer/api/post/Query?"
           f"timestamp={int(dt.datetime.now().timestamp()*1000)}&keyword={kw}"
           f"&pageIndex={idx}&pageSize={size}&language=zh-cn&area=cn")
    data = json.loads(http_get(url))
    posts = dig(data, "Data.Posts") or []
    return [norm_record({
        "job_id": p.get("PostId"), "title": p.get("RecruitPostName"),
        "location": p.get("LocationName"), "city": p.get("LocationName"),
        "department": p.get("BGName"), "job_function": p.get("CategoryName"),
        "posted_at": p.get("LastUpdateTime"),
        "url": p.get("PostURL") or f"https://careers.tencent.com/jobdesc.html?postId={p.get('PostId')}",
    }) for p in posts]


def from_jd(cfg):
    size, idx = _page(cfg)
    raw = http_post_json("https://zhaopin.jd.com/web/job/job_list",
                         {"page": idx, "pageSize": size, "keyword": cfg.get("keyword") or ""},
                         headers={"referer": "https://zhaopin.jd.com/web/job/job_list"})
    arr = json.loads(raw)
    if not isinstance(arr, list):
        raise ValueError("京东招聘接口未返回岗位数组")
    return [norm_record({
        "job_id": p.get("positionId") or p.get("id"),
        "title": p.get("positionNameOpen") or p.get("positionName"),
        "location": p.get("workCity"), "city": p.get("workCity"),
        "department": p.get("positionDeptName"),
        "url": f"https://zhaopin.jd.com/web/job/job_detail?positionId={p.get('positionId') or p.get('id')}",
    }) for p in arr]


def from_meituan(cfg):
    size, idx = _page(cfg)
    raw = http_post_json("https://zhaopin.meituan.com/api/official/job/getVolunteerJobList",
                         {"keyword": cfg.get("keyword") or "", "pageNo": idx, "pageSize": size,
                          "workCityCodeList": [], "jobTypeCodeList": [], "aspirationDirectionCodeList": []},
                         headers={"referer": "https://zhaopin.meituan.com/web/social"})
    data = json.loads(raw)
    if data.get("status") != 1:
        raise ValueError(f"美团招聘接口失败: {data.get('message')}")
    posts = dig(data, "data.list") or []
    return [norm_record({
        "job_id": p.get("jobUnionId") or p.get("id"), "title": p.get("name") or p.get("jobName"),
        "location": p.get("workCityName") or p.get("cityName"), "city": p.get("workCityName") or p.get("cityName"),
        "url": f"https://zhaopin.meituan.com/web/social/detail?jobUnionId={p.get('jobUnionId') or p.get('id')}",
    }) for p in posts]


def from_netease(cfg):
    size, idx = _page(cfg)
    raw = http_post_json("https://hr.163.com/api/hr163/position/queryPage",
                         {"currentPage": idx, "pageSize": size, "keyword": cfg.get("keyword") or ""},
                         headers={"referer": "https://hr.163.com/job-list.html"})
    data = json.loads(raw)
    if data.get("code") != 200:
        raise ValueError(f"网易招聘接口失败: {data.get('msg') or data.get('code')}")
    posts = dig(data, "data.list") or []
    def loc(p):
        wl = p.get("workPlaceNameList")
        return "/".join(wl) if isinstance(wl, list) else (p.get("workPlaceName") or "")
    return [norm_record({
        "job_id": p.get("id"), "title": p.get("name"),
        "location": loc(p), "city": loc(p), "department": p.get("productName"),
        "url": f"https://hr.163.com/job-detail.html?id={p.get('id')}",
    }) for p in posts]


def from_ctrip(cfg):
    size, idx = _page(cfg)
    cond = {"jobName": cfg["keyword"]} if cfg.get("keyword") else {}
    raw = http_post_json("https://careers.ctrip.com/api/hrrecruit/getJobAd",
                         {"condition": cond, "pageIndex": idx, "pageSize": size},
                         headers={"referer": "https://careers.ctrip.com/experienced/jobList"})
    data = json.loads(raw)
    if data.get("retCode") != "201":
        raise ValueError(f"携程招聘接口失败: {data.get('retMessage') or data.get('retCode')}")
    posts = dig(data, "retValue.recruitJobAdList") or []
    return [norm_record({
        "job_id": p.get("jobId") or p.get("id"), "title": p.get("jobTitle"),
        "location": p.get("cityName"), "city": p.get("cityName"), "department": p.get("buName"),
        "url": f"https://careers.ctrip.com/experienced/job-detail?jobId={p.get('jobId') or p.get('id')}",
    }) for p in posts]


def from_static_html(cfg):
    """Generic anchor scrape for self-built career pages with no JSON API.
    Extracts job-like <a> links. Lightweight, no JS rendering — for SPA use the
    one-time discovery + generic_json path (see references/ats_platforms.md)."""
    base = assert_safe_url(cfg["url"], "url")
    html = http_get(base)
    include = [s.lower() for s in (cfg.get("link_include") or
               ["job", "career", "position", "recruit", "招聘", "职位", "岗位"])]
    exclude = [s.lower() for s in (cfg.get("link_exclude") or
               ["privacy", "login", "signin", "help", "隐私", "登录"])]
    out, seen = [], set()
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>([\s\S]*?)</a>', html, re.I):
        href = m.group(1).strip()
        title = clean_text(m.group(2))
        if not title or len(title) > 80:
            continue
        try:
            full = canonical_url(urllib.parse.urljoin(base, href))
            assert_safe_url(full, "job url")
        except Exception:
            continue
        hay = f"{full} {title}".lower()
        if not any(k in hay for k in include) or any(k in hay for k in exclude):
            continue
        if full in seen:
            continue
        seen.add(full)
        out.append(norm_record({"title": title, "url": full,
                                "city": cfg.get("location", ""), "location": cfg.get("location", "")}))
    return out


def _apply_keyword(jobs, cfg):
    kw = _kw(cfg)
    if not kw:
        return jobs
    return [j for j in jobs if kw in f"{j['title']} {j['location']} {j['job_function']}".lower()]


ADAPTERS = {
    "greenhouse": from_greenhouse,
    "lever": from_lever,
    "ashby": from_ashby,
    "smartrecruiters": from_smartrecruiters,
    "bytedance": from_bytedance,
    "tencent": from_tencent,
    "jd": from_jd,
    "meituan": from_meituan,
    "netease": from_netease,
    "ctrip": from_ctrip,
    "static_html": from_static_html,
    "generic_json": from_generic_json,
    "jsonld_urls": from_jsonld_urls,
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True, help="Source config JSON path")
    ap.add_argument("--out-dir", help="Directory to write the snapshot JSON")
    ap.add_argument("--label", help="Snapshot label (default: today's date YYYY-MM-DD)")
    ap.add_argument("--stdin-json", action="store_true",
                    help="Read pre-fetched raw JSON from stdin (generic_json only, no network)")
    args = ap.parse_args()

    cfg = json.loads(Path(args.config).read_text())
    stype = cfg["type"]
    if stype not in ADAPTERS:
        sys.exit(f"Unknown source type: {stype}. Known: {', '.join(ADAPTERS)}")

    if args.stdin_json:
        if stype != "generic_json":
            sys.exit("--stdin-json only supported with type=generic_json")
        prefetched = json.load(sys.stdin)
        jobs = from_generic_json(cfg, prefetched=prefetched)
    else:
        jobs = ADAPTERS[stype](cfg)

    jobs = _apply_keyword(jobs, cfg)

    # Drop rows with no id or title (unusable for diffing) and de-dupe by job_id.
    seen, clean = set(), []
    for j in jobs:
        if not j["job_id"] or not j["title"]:
            continue
        if j["job_id"] in seen:
            continue
        seen.add(j["job_id"])
        clean.append(j)

    label = args.label or dt.date.today().isoformat()
    snapshot = {
        "competitor": cfg["competitor"],
        "source_type": stype,
        "label": label,
        "fetched_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "count": len(clean),
        "jobs": clean,
    }

    if args.out_dir:
        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        # Keep CJK and alphanumerics; collapse other chars to hyphen. Falls back
        # to "competitor" if the name has no usable chars.
        slug = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "-", cfg["competitor"].lower()).strip("-") or "competitor"
        out_path = out_dir / f"{slug}_{label}.json"
        out_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2))
        print(f"[OK] {cfg['competitor']}: {len(clean)} jobs -> {out_path}")
    else:
        json.dump(snapshot, sys.stdout, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
