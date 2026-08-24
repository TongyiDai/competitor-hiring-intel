# ATS 平台与抓取适配参考

本文件说明每种招聘来源如何抓取、如何写 source config（喂给 `scripts/fetch_jobs.py`）。
所有目标都是**公开招聘官网数据**——任何求职者都能看到的在招岗位，不涉及登录态、简历、候选人隐私数据。

## 目录
- [核心原则](#核心原则)
- [来源类型总览](#来源类型总览)
- [国内 ATS：Moka / 北森 / 飞书招聘（需一次性发现）](#国内-ats)
- [字节跳动系招聘官网](#字节跳动系招聘官网)
- [国际标准 ATS（固定 API）](#国际标准-ats)
- [自建站点（JSON-LD / sitemap）](#自建站点)
- [source config 完整字段](#source-config-完整字段)
- [反爬与礼貌抓取](#反爬与礼貌抓取)

## 核心原则

来源识别顺序（对任意一个竞对官网 URL）：
1. 从任意岗位详情 URL 判断是不是**国际标准 ATS**（greenhouse/lever/ashby/smartrecruiters）→ 用固定 API。
2. 是不是**字节系**（jobs.bytedance.com）→ 用 bytedance 适配。
3. 是不是**国内 ATS**（Moka `app.mokahr.com`、北森 `*.zhiye.com`、飞书招聘 tenant 站）→ 走「一次性发现」流程，得到 front-end XHR，落成 `generic_json` config。
4. 否则尝试 **JSON-LD `JobPosting`** → 再退 **sitemap 枚举详情页** → 再退**浏览器渲染 + LLM 抽取**。

**只把公开在招岗位当数据源。** 抓取频率放低（见反爬小节），只取列表页公开字段。

## 来源类型总览

| type | 适用 | 网络方式 | 需要人工发现 |
|---|---|---|---|
| `greenhouse` | boards.greenhouse.io/{token} | 固定 API | 否，只需 token |
| `lever` | jobs.lever.co/{token} | 固定 API | 否，只需 token |
| `ashby` | jobs.ashbyhq.com/{token} | 固定 API | 否，只需 token |
| `smartrecruiters` | careers.smartrecruiters.com/{token} | 固定 API | 否，只需 token |
| `bytedance` | jobs.bytedance.com | 公开 API（可能需签名） | 否 |
| `tencent` | careers.tencent.com | 内置公开 API | 否，可加 keyword |
| `jd` | zhaopin.jd.com | 内置公开 API | 否，可加 keyword |
| `meituan` | zhaopin.meituan.com | 内置公开 API | 否，可加 keyword |
| `netease` | hr.163.com | 内置公开 API | 否，可加 keyword |
| `ctrip` | careers.ctrip.com | 内置公开 API | 否，可加 keyword |
| `static_html` | 自建站，岗位是普通 `<a>` 链接 | 抓 HTML 锚点 | 否 |
| `generic_json` | Moka/北森/飞书招聘 及任意 JSON 列表接口 | 发现后固定 | **是**（一次性） |
| `jsonld_urls` | 自建站点、有 JobPosting 结构化数据 | 逐页抓 | 否 |

> 大厂内置适配（tencent/jd/meituan/netease/ctrip/bytedance）：config 极简，如
> `{"competitor":"腾讯","type":"tencent","keyword":"AI","page_size":50}`。这些接口可能随站点改版失效，
> 失效时退回「一次性发现 + generic_json」。百度/小米/阿里等 SSR 或签名站建议直接走 discover→generic_json。

## 国内 ATS

Moka（`app.mokahr.com/m/apply/{company}/{orgId}`）、北森（`*.zhiye.com`）、飞书招聘 tenant 官网的**公开前端接口无法预先写死**，各租户参数不同、且带反爬。做法是**一次性发现**，之后固化成 `generic_json` config 复用。

### 一次性发现流程（每个竞对官网做一次）
1. 用 Browser 打开该竞对的公开招聘列表页（社招 tab）。
2. 打开 DevTools → Network → 筛 XHR/Fetch，翻页或滚动，找到返回岗位列表数组的那个请求。
3. 记录：请求 URL、method（GET/POST）、关键参数（`orgId`/`offset`/`limit`/`page`/`pageSize` 之类）、返回 JSON 里岗位数组的 dotted 路径（如 `data.list`、`data.jobList`）。
4. 对照返回体，把每个岗位字段映射到归一化字段（见下方 field_map）。
5. 写成 `generic_json` config。之后每次抓取直接 `fetch_jobs.py --config` 复用，无需再开浏览器。

> 若接口带签名/风控导致脚本直连被拒：用 Browser/WebFetch 抓到**原始 JSON**存文件，再
> `python3 fetch_jobs.py --config src.json --stdin-json < raw.json`，只借脚本做归一化。

### 飞书招聘（如已授权可走 OpenAPI）
若用户对该飞书招聘官网**有租户授权**，优先用 lark-cli / 飞书 OpenAPI 而非爬前端：
`POST /open-apis/hire/v1/websites/{website_id}/job_posts/search`（scope `hire:site_job_post:readonly`），
返回字段最全（`job_process_type` 1社招/2校招、`job_function`、`address_list`、`min/max_salary`(单位千)、`create_time`/`modify_time`、`requirement` 等）。
把返回体按 `generic_json` field_map 归一化即可。**仅限用户自己有权限的官网，不用于第三方竞对。**

## 字节跳动系招聘官网

`GET https://jobs.bytedance.com/api/v1/search/job/posts`
参数：`limit`、`offset`、`keyword`、`job_category_id_list`、`location_code_list`、`portal_type`、`_signature`（签名，可能必需）。
- 直连能通就用 `type: bytedance`（脚本内置分页）。
- 若因 `_signature` 被拒 → Browser 取原始 JSON → `generic_json` + `--stdin-json`。

## 国际标准 ATS

token = 岗位 URL 里 ATS 域名后的那段 slug。返回均为公开、无需鉴权。

| 平台 | 端点 | 岗位数组 |
|---|---|---|
| Greenhouse | `https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true` | `jobs[]` |
| Lever | `https://api.lever.co/v0/postings/{token}?mode=json` | 顶层数组 |
| Ashby | `https://api.ashbyhq.com/posting-api/job-board/{token}` | `jobs[]` |
| SmartRecruiters | `https://api.smartrecruiters.com/v1/companies/{token}/postings?limit=100&offset=0` | `content[]` |

config 只需 `{"competitor":"X","type":"greenhouse","token":"acme"}`。
注意 SmartRecruiters 对无效 token 会返回 200 + 0 岗位（假阳性）；核对 `totalFound`。
Workday / SuccessFactors 无干净公开 API，走浏览器渲染 + `jsonld_urls` 或 LLM 抽取。

## 自建站点

1. **JSON-LD（首选）**：多数官网为 Google for Jobs 内嵌 `<script type="application/ld+json">` 的 `JobPosting`。
   先拿到岗位详情页 URL 列表（可从 sitemap 或列表页链接），写成 `jsonld_urls` config，脚本自动解析
   `title`/`datePosted`/`jobLocation.address`/`employmentType`/`baseSalary`/`identifier`/`url`。
2. **sitemap 枚举**：抓 `/sitemap.xml`（含嵌套 sitemap index），筛出岗位详情 URL，再走 JSON-LD。
3. **兜底**：无结构化数据时，Browser 渲染 → 转 markdown → 让 LLM 按归一化字段抽取，手工存成 snapshot JSON。

## source config 完整字段

```jsonc
{
  "competitor": "竞对显示名",        // 必填，用于文件名/展示
  "type": "generic_json",           // 见来源类型总览
  // --- ATS 类 ---
  "token": "acme",
  // --- bytedance / generic_json ---
  "url": "https://.../api/jobs",
  "method": "GET",                  // 或 POST
  "params": {"offset": 0, "limit": 100},
  "body": {},                       // POST 时的请求体
  "list_path": "data.list",         // 岗位数组的 dotted 路径
  "field_map": {                    // 归一化字段 -> 源 JSON dotted 路径
    "job_id": "jobId", "title": "name", "department": "dept.name",
    "job_function": "category", "location": "city", "city": "city",
    "job_type": "recruitType", "level": "jobLevel", "headcount": "hc",
    "salary_min": "salaryMin", "salary_max": "salaryMax",
    "url": "detailUrl", "posted_at": "publishTime", "updated_at": "updateTime",
    "requirement": "requirement", "description": "desc"
  },
  // --- jsonld_urls ---
  "urls": ["https://.../job/1", "https://.../job/2"]
}
```

归一化字段全集（缺的留空即可）：`job_id, title, department, job_function, location, city, job_type, level, headcount, salary_min, salary_max, description, requirement, url, posted_at, updated_at`。
其中 `job_id`（来源内稳定）和 `title` 是必需——两者任缺的行会被丢弃，因为无法参与 diff。

## 反爬与礼貌抓取

- 抓取周期建议**每周/每两周一次**即可满足「近期趋势」，不需要高频。
- 单站单次只抓公开列表；分页之间自然停顿，不并发轰炸。
- 尊重 robots 与条款；只取公开在招信息，不抓需登录内容、不抓候选人数据。
- 遇到签名/风控，改用 Browser 取原始 JSON + `--stdin-json`，不要在脚本里伪造签名绕过风控。
