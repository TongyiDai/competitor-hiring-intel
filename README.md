> "If you know the enemy and know yourself, you need not fear the result of a hundred battles." — Sun Tzu, *The Art of War*

# 竞对人才情报 · Competitor Hiring Intel

<p align="center">
  <img src="https://img.shields.io/badge/type-agent%20skill-2F6BFF" alt="Agent Skill">
  <img src="https://img.shields.io/badge/license-MIT-3fb950" alt="License MIT">
  <img src="https://img.shields.io/badge/python-3.8%2B-blue" alt="Python 3.8+">
  <img src="https://img.shields.io/badge/sources-13%20adapters-2F6BFF" alt="13 source adapters">
  <img src="https://img.shields.io/badge/catalog-24%E8%A1%8C%E4%B8%9A%20240%2B-8fb0ff" alt="240+ company catalog">
</p>

用 AI 定期从**竞争对手的公开招聘官网**抓取在招岗位，通过跨期快照对比识别「上新岗位」，反推竞对近期的人才招聘趋势与策略；再叠加一个独立的「互联网最新人才情报新闻」模块，最终沉淀进一个结构统一的**飞书多维表格仪表盘**（顶部文字洞察 + 岗位增量趋势图表 + 独立新闻区块）。

<p align="center">
  <img src="assets/boards/dashboard-example.svg" alt="竞对人才情报仪表盘示例：顶部近期洞察，下方职能/城市分布、技能 Top、新闻分类与信号标签占比" width="900" />
</p>

这是一个 Agent Skill：agent 读 `SKILL.md` 编排流程，`scripts/` 做确定性抓取与分析，`references/` 提供抓取与交付契约，`assets/` 内置候选竞对目录。飞书 Base 读写交给 `lark-base` skill，不硬编码 CLI 语法。

> 只处理**公开在招岗位与公开报道**，不涉及候选人隐私、登录态数据；不伪造签名/令牌绕过风控。

## 它能做什么

- **岗位线**：抓竞对公开官网在招岗位 → 跨期 diff 算「上新 / 下架 / 变更」→ 按部门/职能/城市/类型/技能聚合，反推扩张收缩、能力押注、地域布局、社招校招结构。
- **新闻线**（独立模块）：从公开报道采集竞对人才动态（融资 / 组织调整 / 裁员 / 高管变动 / 扩招收缩表态），自动分类打标签，作为领先信号与岗位增量交叉印证。
- **交付**：一个统一结构的飞书 Base 仪表盘 —— 顶部「近期洞察」文字块 + 岗位分布/趋势/技能图表 + 独立的新闻区块。

<p align="center">
  <img src="assets/boards/two-lines-one-board.svg" alt="两条情报线汇入一个看板：岗位线看在招什么，新闻线看为什么这么招，交叉印证" width="900" />
</p>

## 兼容的抓取来源

| 来源 | 说明 |
|---|---|
| 国际标准 ATS | Greenhouse / Lever / Ashby / SmartRecruiters，只需 token，直连 |
| 大厂自建官网（已内置适配） | 腾讯 / 京东 / 美团 / 网易 / 携程 / 字节，公开接口直连，可加 keyword |
| 国内 ATS | Moka / 北森 / 飞书招聘租户站，首次用浏览器「一次性发现」前端接口后落 `generic_json` 复用 |
| 自建站兜底 | `static_html` 抓岗位链接 / `jsonld_urls` 解析 JobPosting 结构化数据 |

内置 `assets/competitor_catalog.json`：中国 24 行业 240+ 明星公司候选目录，用户没给名单时默认推荐三家最相关竞对让其确认。

## 两个必须先讲清的预期

启动时 agent 会主动告知用户，这里也写明：

1. **抓数据本身可能不成功**。招聘官网技术栈各异，很多是 SPA + 反爬（登录态、客户端签名令牌、按需加载接口）。国际 ATS 和部分大厂抓取顺畅；但 Moka/北森/飞书招聘租户站、B站/快手这类站点，首次往往需要浏览器抓包「一次性发现」接口，个别站可能这轮就是抓不到 —— 这是正常现象，不是 bug。抓不到会如实标注并保留新闻线。
2. **首次搭建链路可能较慢**。第一次要做竞对发现、逐家定位官网与识别来源、对反爬站做一次性接口发现、建飞书 Base 四表 + 仪表盘，耗时长、可能需要你中途配合确认或提供浏览器抓包结果。**一旦 source config 固化，之后定期复跑会快很多。**

<p align="center">
  <img src="assets/boards/source-tiers.svg" alt="来源按难度分层：直连即抓、一次性发现、人工接力/待发现；反爬站不伪造令牌绕风控" width="900" />
</p>

## 工作流

```
① 发现建档 → ② 抓取归一化 → ③ 跨期 diff → ④ 聚合指标 ┐
                                          ⑤ 采集新闻 ┼→ ⑥ 飞书 Base 仪表盘
   (首次做全)                                        ┘   (定期复跑迭代)
```

## 走查示例：假设你是「爱奇艺」

下面是一次真实端到端走查，包含成功与没抓到的诚实记录（示例数据均来自公开岗位/公开报道，脱敏，不含任何内部链接）。

**① 发现建档**：爱奇艺属长视频/内容娱乐，从内置目录挑出三家最直接竞对，列表交用户确认：

| 竞对 | 为什么相关 | 来源类型 | 结果 |
|---|---|---|---|
| 腾讯视频 | 长视频头号对手 | `tencent`（内置） | ✅ 直连成功 |
| 哔哩哔哩 | 中长视频 + 内容社区 | `static_html` → discover | ❌ 反爬未取到 |
| 快手 | 短视频挤压时长 + 发力微短剧 | `static_html` → discover | ❌ 反爬未取到 |

**② 抓取（成败并存，如实报告）**：
- ✅ **腾讯视频**：内置适配器按「视频」关键词过滤，抓到 **84 个真实在招岗位**。
- ❌ **B站**：定位到真实接口 `/api/srs/position/positionList`，但需客户端生成的 `ajSessionId` 令牌；**快手**接口藏在按需加载 chunk 里。两者都需浏览器抓包发现，本轮环境浏览器不可用，如实标注「待发现」，只保留新闻线 —— **没有伪造令牌硬绕**。

**③④ diff + 聚合**（腾讯视频 84 岗，首期全部记为新增）：
- 职能：技术 40（算法 17 / 推荐 9 / 大模型 8 / 多模态 7）、产品 25、内容 10。
- 城市：北京 30 / 深圳 26 / 广州 25。
- Top 技能：AI 18、算法 17、推荐 9、大模型 8、多模态 7、Agent 3。

**⑤ 新闻模块**：WebSearch 采集 → 归一化出 7 条，自动分类打标（含一篇直接对标的「爱优腾哔招聘解读」）。示例：
- 腾讯视频「AI 创作小队」替代数百人工业化制作 → 扩招/团队组建 · AI/大模型
- B站成立 AI 原生社区事业部、AI 视频生成负责人空降 → 组织/人事变动 · AI/大模型
- 快手 AI 短剧半年增 5 倍 → AI/大模型 · 扩张信号

**⑥ 飞书 Base 仪表盘**：4 张表（岗位快照 84 / 上新增量 84 / 趋势指标 35 / 人才情报新闻 7）+ 仪表盘（顶部近期洞察文字块 + 职能/城市分布、技能 Top、新闻分类、信号标签占比 5 张图），图表均确认能算出真实数据。仪表盘形态如本页顶部示意图（数据即本轮公开来源，不含任何内部链接）。

**情报结论（示例）**：三家人才投入高度一致压向 AI×视频生成/内容工业化，且岗位增量与新闻信号交叉印证一致。对爱奇艺的启示：行业报道显示其差异化是把 AI 做成可售卖的出海/商业化工具，与对手的生成/社区路线分化，人才卡位需据此取舍。

**这轮暴露的两个真实经验**（已固化进 skill）：
- 大厂内置适配器返回的是**全公司**岗位，子业务线（如腾讯视频）需用 keyword/BG 二次过滤。
- SPA + 反爬是常态不是意外，抓不到就走一次性发现 / 标注待发现 + 保留新闻线，绝不绕风控。

## 目录结构

```
competitor-hiring-intel/
├── SKILL.md                      # agent 编排入口
├── scripts/
│   ├── fetch_jobs.py             # 抓取 + 归一化（13 种来源类型，支持 --stdin-json 离线归一化）
│   ├── diff_snapshots.py         # 两期快照 diff → added/removed/changed
│   ├── analyze_trends.py         # trend/diff/compare 三种聚合
│   └── normalize_news.py         # 新闻去重/分类/打标签
├── references/
│   ├── competitor_discovery.md   # 竞对发现、默认推荐三家、用户确认清单
│   ├── ats_platforms.md          # 各来源抓取方式、一次性发现流程、source config 字段
│   ├── news_module.md            # 新闻模块：采集/归一化/呈现/合规
│   └── base_dashboard.md         # Base 四表 + 仪表盘交付契约
└── assets/
    └── competitor_catalog.json   # 中国 24 行业 240+ 公司候选目录
```

## 合规边界

- 只抓公开在招岗位与公开报道，不抓登录态、简历、候选人隐私数据。
- 内置 SSRF 防护（拒绝本地/内网），抓取频率放低、分页间自然停顿、不并发轰炸，尊重 robots 与站点条款。
- 遇签名/风控用浏览器取原始 JSON 走 `--stdin-json`，不在脚本里伪造签名绕过风控。
- 强登录平台（Boss/猎聘/拉勾等）不绕过登录反爬，走一次性发现或人工粘贴。
- 飞书招聘 OpenAPI 仅用于用户自己有租户授权的官网，不用于无授权的第三方竞对。
- 新闻只汇总公开报道并标注来源链接，敏感信息措辞克制、不做人身评价。
