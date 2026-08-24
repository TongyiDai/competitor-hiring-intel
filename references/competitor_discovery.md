# 竞对发现与建档（Onboarding）

技能启动时的第一阶段：搞清「用户的竞对是谁、招聘官网在哪」，并让用户确认后固化成
每个竞对一份 source config。这一步做扎实，后续定期抓取才稳定。

## 目录
- [两种进入方式](#两种进入方式)
- [研究竞对](#研究竞对)
- [定位招聘官网并识别来源类型](#定位招聘官网并识别来源类型)
- [用户确认清单](#用户确认清单)
- [产出：workspace 目录结构](#产出-workspace-目录结构)

## 两种进入方式

1. **用户已给竞对名单** → 直接为每家定位招聘官网、识别来源类型。
2. **用户没给名单** → 先问清 用户所在行业/公司定位/主要对标对象，再从
   `assets/competitor_catalog.json`（中国 24 行业 240+ 明星公司）挑**三家最相关**的竞对
   作为默认推荐；不足或需补充时用 WebSearch 拉候选。**列给用户确认**（不要自作主张锁定）。

无论哪种，最终都要**用户点头确认竞对清单 + 官网 URL** 才进入抓取。

## 默认推荐三家

`assets/competitor_catalog.json` 结构：`industries[].companies[] = {name, careers_url, type}`。
`type` 是建议抓取方式：`tencent/jd/meituan/netease/ctrip/bytedance` 已内置适配，
`static_html` 可直接试抓，`discover` 表示需一次性用 Browser 发现前端接口后落 `generic_json`。

选三家的逻辑：
1. 按用户行业/定位匹配到目录里最贴近的 industry（可跨行业挑，如「AI 大模型」+「企业服务」）。
2. 在候选里选**与用户最直接竞争、且官网可抓**的三家，优先 `type` 非 `discover` 的（上手快）。
3. 把这三家（公司名 / 官网 / 建议 type / 一句话为什么相关）列给用户确认，可增删换。

## 研究竞对

先问 1-2 个最关键的问题（不要一次问太多）：
- 你想盯的是哪几家？还是给我行业/赛道，我来先拉一批候选？
- 关注社招为主，还是也看校招/实习？（决定抓哪个 tab）

无名单时用 WebSearch 找「<行业> 头部公司 / <公司> 竞品 / <赛道> 主要玩家」，
整理成候选表（公司名 + 一句话定位 + 招聘官网线索），交用户勾选。

## 定位招聘官网并识别来源类型

对每个确认的竞对：
1. WebSearch「<公司> 招聘官网 / careers / 社会招聘」，拿到官网 URL。
2. 打开任一岗位详情页 URL，按 `references/ats_platforms.md` 的**来源识别顺序**判定：
   - 域名含 `greenhouse.io` / `lever.co` / `ashbyhq.com` / `smartrecruiters.com` → 对应 ATS，抽 token。
   - `jobs.bytedance.com` → bytedance。
   - `app.mokahr.com` / `*.zhiye.com`（北森）/ 飞书招聘 tenant 站 → 需**一次性发现** front-end XHR（用 Browser + DevTools），落 `generic_json`。
   - 其它自建站 → 试 JSON-LD / sitemap → 兜底浏览器渲染。
3. 把结果写成 source config（见 ats_platforms.md「source config 完整字段」）。

### 两个实战注意点

- **大厂内置适配器返回的是全公司岗位，不是某条业务线**。例如 `tencent` 抓的是整个腾讯（IEG 游戏、WXG 微信居多），若竞对其实是「腾讯视频」这类子业务，需用 `keyword` 过滤（如「视频」）或按部门/BG 二次筛，否则会混入无关业务线。给用户确认清单时说明这一点。
- **SPA + 反爬是常态，不是意外**。B站（`ajSessionId` 客户端令牌）、快手（按需 chunk 藏接口）、多数自建站首次都抓不动 `static_html`。遇到就走一次性发现，发现不了就如实标注「待发现」并保留新闻线；**绝不伪造签名/令牌绕过风控**。

## 用户确认清单

进入抓取前，把下面这张表给用户确认：

| 竞对 | 招聘官网 | 来源类型 | 抓取范围 | 状态 |
|---|---|---|---|---|
| A公司 | greenhouse token=acme | greenhouse | 社招 | 待确认 |
| B公司 | app.mokahr.com/.../123 | generic_json（需发现） | 社招 | 需一次性发现接口 |

确认要点：清单是否齐全、官网对不对、社招/校招范围、以及哪些站需要一次性开浏览器发现接口。
用户同意后再动手（对齐用户「先给列表、同意后再批量」的偏好）。

## 产出 workspace 目录结构

在项目 workspace（如 `work/competitor-hiring-intel/` 或用户指定处）建立：

```
competitor-hiring-intel/
├── sources/                 # 每个竞对一份 source config
│   ├── a-company.json
│   └── b-company.json
├── snapshots/               # fetch_jobs.py 产出的历次快照
│   ├── a-company_2026-08-24.json
│   └── ...
├── diffs/                   # diff_snapshots.py 产出
├── metrics/                 # analyze_trends.py 产出
└── base.md                  # 记录已建 Base 的 token/表 ID，便于复跑定位
```

`base.md` 记下 Base app_token 与三张表 ID，复跑时直接复用，不重复建库。
