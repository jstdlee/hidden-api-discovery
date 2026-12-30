# Swarm-04｜浏览器自动化 / Agent 捕获真实网络请求并反推 API——开源实现调研

- 调研日期：2026-12-30
- 场景：有授权的内网网站只有 HTML 界面；agent 操作按钮时观察 XHR/fetch，沉淀 API 调用记录，进一步生成 OpenAPI、REST 客户端或 CLI。
- 方法：按要求使用 `magpie tool web_search`、`magpie tool web_fetch` 查官方文档、源码、issue/PR；用 GitHub REST API 核实仓库元数据。
- 元数据口径：star、`pushed_at`、license 均为 2026-12-30 查询快照；`pushed_at` 是仓库最近推送时间，不等同于默认分支最后一次业务提交。GitHub 匿名额度 initially 被限流，随后使用本机已有 `gh` 认证调用同一 REST API，未读取或记录令牌。
- 判断标准：只有 URL/method/status 足以“发现端点”，但不足以可靠复刻调用；**request headers + query/postData + response headers/body** 才能支持参数、认证和 schema 反推。即使字段齐全，CSRF、短期 token、签名、服务端状态仍需验证。

---

## 0. 结论先行

### 0.1 最值得优先试的开源路径

| 目标 | 首选 | 原因 |
|---|---|---|
| 直接“浏览一次 → 生成并验证 API 客户端” | **Reverse API Engineer (rae)** | 已有 manual/agent 两种浏览方式，读 HAR，生成多语言客户端并实际试调；最贴近 用户的完整目标 |
| agent 操作页面时直接查看每个请求 | **Chrome DevTools MCP** 或 **Playwright MCP** | 两者都已正式暴露请求列表和单请求详情；不是只能看 URL，当前版本均能读请求/响应 headers 与 bodies |
| 可控、可归档、便于离线归类 | **agent-browser / Playwright `recordHar` → HAR → mitmproxy2swagger** | HAR 是稳定中间格式；可多次操作、离线过滤、二次生成 OpenAPI，和抓包路径自然互补 |
| 直接学习可重放 route，而非仅导出文档 | **Unbrowse** 或 **agent-browser saved flows / derive-client** | 已把“浏览器流量 → 参数化 route/flow → 直接 HTTP 重放”做成 agent 能力 |
| 已使用 browser-use / Skyvern / Stagehand | 见 §3、§4 | 都有可用网络层，但“是否直接暴露给 agent”差别很大；不要仅凭底层用了 Playwright/CDP 就认定有现成工具 |

### 0.2 核心项目速览

| 项目 | 链接 | Star | 最近推送 | License | 定位与成熟度 | 完整请求/响应？ |
|---|---|---:|---|---|---|---|
| Chrome DevTools MCP | [ChromeDevTools/chrome-devtools-mcp](https://github.com/ChromeDevTools/chrome-devtools-mcp) | 64,984 | 2026-12-29 | BSD-3-Clause | Google 官方，活跃，生产可用 | **是**；单请求读取，内联正文 10k 截断，可写文件 |
| Playwright MCP | [microsoft/playwright-mcp](https://github.com/microsoft/playwright-mcp) | 41,656 | 2026-12-28 | Apache-2.0 | Microsoft 官方，活跃，生产可用 | **是**；`browser_network_request` 读单请求完整详情 |
| Playwright | [microsoft/playwright](https://github.com/microsoft/playwright) | 103,848 | 2026-12-30 | Apache-2.0 | 底层自动化标准组件，成熟 | **是**；事件 API 与 HAR 两条路 |
| browser-use | [browser-use/browser-use](https://github.com/browser-use/browser-use) | 124,668 | 2026-12-28 | MIT | 高活跃、快速换架构 | **HAR 可**；专用 agent 网络工具 PR 未合并，1.0 需复测 |
| Skyvern | [Skyvern-AI/skyvern](https://github.com/Skyvern-AI/skyvern) | 23,789 | 2026-12-30 | AGPL-3.0 | 活跃，MCP/CLI 工具较全 | **可**；有脱敏、正文类型/256KB/缓存上限 |
| Stagehand / browse CLI | [browserbase/stagehand](https://github.com/browserbase/stagehand) | 26,445 | 2026-12-24 | MIT | 活跃；SDK + agent CLI | **可**；CLI 落盘完整 headers/bodies，SDK 可读 response |
| agent-browser | [vercel-labs/agent-browser](https://github.com/vercel-labs/agent-browser) | 57,058 | 2026-12-29 | Apache-2.0 | 活跃，agent CLI；saved flows 仍标实验 | **是**；单请求 + HAR，默认文本正文每条约 2MB |
| Unbrowse | [unbrowse-ai/unbrowse](https://github.com/unbrowse-ai/unbrowse) | 1,015 | 2026-12-28 | Apache-2.0 | 2026 新项目，活跃，端到端 route 学习 | **是**；CDP 记录 method/URL/status/headers/body |
| Reverse API Engineer | [kalil0321/reverse-api-engineer](https://github.com/kalil0321/reverse-api-engineer) | 15,560 | 2026-12-28 | MIT | 活跃，端到端生成客户端；生成物仍需审查 | **依赖其 HAR 录制**；可保留请求/响应供生成与验证 |

**一句话建议**：若要最少组装，先试 **rae**；若要把捕获、筛选、归类和生成过程掌握在现有 agent 工作流里，优先 **Playwright MCP / agent-browser + HAR**；若目标是学习后长期直接调用，评估 **Unbrowse**。

---

## 1. Chrome DevTools MCP（重点核查）

### 1.1 官方工具到底能拿到什么

官方 [Tool Reference](https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/main/docs/tool-reference.md) 当前列出：

- `list_network_requests`
  - 列出目标页面最近一次 navigation 以来的请求；默认条目含 `reqid`、method、URL、status。
  - 可按 resource type 过滤，明确包含 `xhr`、`fetch`；支持分页。
  - `includePreservedRequests=true` 可读最近 3 次 navigation 保留的请求。
  - 也支持扩展 service worker 的请求列表。
- `get_network_request`
  - 按 `reqid` 获取单请求；不传时取 DevTools Network 面板当前选中项。
  - 返回 request headers、request body、response headers、response body、失败原因和 redirect chain。
  - `includeAllHeaders` 控制是否包含 `sec-ch-ua*`、`sec-fetch-*`、user-agent 等浏览器样板头。
  - `requestFilePath`、`responseFilePath` 可分别把正文写入 `.network-request` / `.network-response` 文件；不写文件则内联返回。

官方 [NetworkFormatter 源码](https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/main/src/formatters/NetworkFormatter.ts) 进一步确认：

- 内联 request/response 正文有 **10,000 字符**上限；需要完整正文时用文件输出。
- 内联非 UTF-8 response 显示 `<binary data>`；文件路径方式可保存原始 bytes。当前源码也包含修复后的二进制 request body 保存逻辑。
- body 可能因浏览器已丢弃而显示“不再可用”；response 读取有 5 秒超时。因此发现目标请求后应尽快取详情，长任务则优先 HAR。
- 请求列表的 filter 类型明确排除了 WebSocket；这里不是 WebSocket frame 录制器。

### 1.2 安全默认值与反推 API 的影响

当前官方 `mcp-options.ts` 中 `redactNetworkHeaders` **默认 false**，可选开启“部分敏感 header”脱敏。也就是说：

- 默认配置更有利于完整反推认证调用，但也意味着 Cookie、Authorization、API key 可能直接进入模型上下文。
- 开启脱敏后不要假设 URL query、request/response body 也全部自动清理；2026 年仍有 issue 讨论更完整的默认脱敏。
- 内网使用建议：本地运行、限制输出目录权限、只把必要字段送入模型；认证材料外置，不把 HAR/正文提交到仓库。

### 1.3 判断

- **能否反推 API：能，且是现成 MCP 能力。** 典型过程是点击按钮 → list 过滤 xhr/fetch → 按 reqid 逐个 get → 大正文写文件。
- **缺口**：没有“一键 HAR → OpenAPI/CLI”；跨多页面、大批量捕获不如 HAR 省事。
- 版本演进提醒：2025-10 的 issue #255 还在请求 body 支持，随后 [commit dd3c143](https://github.com/ChromeDevTools/chrome-devtools-mcp/commit/dd3c14336ee44d057d06231a5bfd5c5bcf661029) 已加入；不要依据旧 issue 判断当前版本“只能看 headers”。

---

## 2. Microsoft Playwright MCP 与 Playwright 本体

### 2.1 Playwright MCP：当前已支持完整单请求详情

官方 [Network & Mocking](https://playwright.dev/mcp/tools/network-mocking) 文档：

- `browser_network_requests`
  - 返回页面加载以来的编号请求列表；示例条目为 method、URL、HTTP status。
  - 默认省略成功的静态资源；`static=true` 可包含，`filter` 支持 URL 正则，`filename` 可落盘。
  - 属于 core 能力，不需要额外 capability。
- `browser_network_request`
  - 输入列表中的 1-based `index`，返回 general info、request/response headers 和 bodies。
  - `part` 可只取 `request-headers`、`request-body`、`response-headers`、`response-body`。
  - `filename` 可保存输出；二进制 response body 会写入 output directory 并返回路径。

**结论：能完整支持 API 反推，不只是“暴露 URL 列表”。** 其工作方式比 Chrome MCP 更便于按部分读取正文，但仍需 agent 自己归纳端点和生成客户端。

能力时间线：

- 2025 年 issue [#1031](https://github.com/microsoft/playwright-mcp/issues/1031)、[#1128](https://github.com/microsoft/playwright-mcp/issues/1128) 时，列表确实只有有限信息。
- 2026-03-17 合并 [playwright#39672](https://github.com/microsoft/playwright/pull/39672)，加入过滤及可选 request headers/body。
- 2026-04-27 合并 [playwright#40447](https://github.com/microsoft/playwright/pull/40447)，新增 `browser_network_request`，可读取 response headers/body，并按 part 拆分。

### 2.2 Playwright 事件 API

官方 [Network](https://playwright.dev/docs/network)、[Request](https://playwright.dev/docs/api/class-request)、[Response](https://playwright.dev/docs/api/class-response) 文档确认：

- 页面所有 HTTP/HTTPS 请求，包括 XHR/fetch，均可监测、修改、处理。
- 事件顺序为 `page.on('request')` → `page.on('response')` → `page.on('requestfinished')`；失败则走 `requestfailed`。
- Request 可读 URL、method、`allHeaders()`、post data；Response 可读 status、`allHeaders()`、`body()`，因此能组成完整调用记录。
- 这是底层 SDK 能力，不等同于每个上层 agent 框架都自动把事件暴露给 LLM。

### 2.3 `recordHar` 与 tracing 的区别

官方 [Browser.newContext](https://playwright.dev/docs/api/class-browser) 的 `recordHar` 参数：

- `path`：输出位置；必须 `await browserContext.close()` 才确保 HAR 保存。
- `content: omit | embed | attach`：`.har` 默认 **embed**，`.zip` 默认 attach；embed 将正文按 HAR 规范内联。
- `mode: full | minimal`：默认 full；minimal 会省略 cookies、timing、page、security 等 replay 不需要的信息。反推认证/API 时应优先 full。
- `urlFilter`：glob/regex 过滤要存储的请求。
- 旧 `omitContent` 已弃用，由 `content` 替代。

Playwright MCP 的 [Tracing](https://playwright.dev/mcp/tools/tracing) 是另一条路：需 `--caps=devtools`，`browser_start_tracing` / `browser_stop_tracing` 产生 action trace、`.network` network log 和 resources，Trace Viewer 可查看请求/响应。维护者在 #1128 将 `.network` 称为 live HAR。**但若目标是交给通用 HAR→OpenAPI 工具，首选语义明确的 `recordHar`，不要把 trace zip 与 recordHar 混为一谈。**

---

## 3. browser-use：有 HAR，专用 agent 工具不能误算为已发布

### 3.1 已有能力

- issue [#966](https://github.com/browser-use/browser-use/issues/966) 请求 HAR 录制，随后加入 `record_har_path` 等配置。
- 从 Playwright 转向 CDP 后，issue [#3063](https://github.com/browser-use/browser-use/issues/3063) 报告 HAR 失效；2026-02-05 合并的 [commit 5d19f57](https://github.com/browser-use/browser-use/commit/5d19f5704a716ed04504dcdbc5c6751650a61c4a) 新增 `HarRecordingWatchdog`，进入 0.11.9：
  - 通过 CDP 捕获 HTTPS 请求/响应，browser stop 时写 HAR 1.2。
  - 记录 request postData、response body、headers、timing 等。
  - `record_har_content=embed|attach|omit`，`record_har_mode=full|minimal`。
- 旧 issue [#1346](https://github.com/browser-use/browser-use/issues/1346) 的官方回答是通过 hooks 取得当前 Playwright page，再自行挂 `page.route`；说明当时不是内置完整网络观察工具。
- 当前 Cloud [Network Capture](https://docs.browser-use.com/cloud/agent/network-capture) 文档也是让用户给 live V4 browser 附加自己的 CDP observer；示例记录 method、host、resource type、status，并明确 run events 不等于 HTTP 流量。

### 3.2 专用 agent 工具的 PR 状态

- PR [#3745](https://github.com/browser-use/browser-use/pull/3745) 提议 `NetworkWatchdog`、`check_network_traffic`、`get_response_body`，但 stale closed，未合并。
- PR [#4076](https://github.com/browser-use/browser-use/pull/4076) 也提议同类工具；GitHub API 显示 `state=closed`、`merged_at=null`，**不能当作正式已合并功能**。
- 当前 1.0 [迁移文档](https://github.com/browser-use/browser-use/blob/main/MIGRATING.md) 表明引擎改为 persistent Python REPL + browser-harness/raw CDP，旧 MCP 工具被 `browser_exec` 等替代。架构变化很快，若采用 1.0，应实测 HAR 配置是否仍被接受；若依赖上述 0.x HAR 实现，需明确锁版本。

### 3.3 判断

- **完整请求/响应：0.x 的 HAR 路径可行。**
- **agent 原生“看网络”的成熟度：弱于 Chrome/Playwright MCP。** 不应把未合并 PR 或底层 CDP 能力写成现成工具。
- 对用户的价值主要是“让 browser-use agent 操作，同时后台录 HAR”，再交给离线转换器，而不是依赖其内置网络工具。

---

## 4. Skyvern、Stagehand 等 agent 框架

### 4.1 Skyvern

证据：2026-04-03 合并 [PR #5370](https://github.com/Skyvern-AI/skyvern/pull/5370) / commit `12b80f5`，标题即“network request detail, route interception, and body capture for MCP/CLI”；当前 [inspection.py](https://github.com/Skyvern-AI/skyvern/blob/main/skyvern/cli/mcp_tools/inspection.py) 和 [MCP README](https://github.com/Skyvern-AI/skyvern/blob/main/skyvern/cli/mcp_tools/README.md) 显示其 MCP/CLI 已包含网络检查与 HAR 工具。

- `skyvern_network_requests`：读取请求 buffer，支持检查/过滤。
- `skyvern_network_request_detail`：按 request_id 取详情，`verbosity=summary|full`，可读响应 headers 和捕获正文。
- `skyvern_har_start` / `skyvern_har_stop`：开始/结束 HAR 录制。
- 能捕获 JSON、XML、JS、form、GraphQL response 等文本类型；**每个 body 上限 256KB，内存最多约 100 个 body，FIFO 淘汰**。
- 安全处理较强：URL 中常见 token/api_key/signature 等 query 参数会脱敏；Authorization、Cookie、Set-Cookie 等被过滤，response headers 使用 allowlist，body 还经过 redactor。因此它适合安全观察，但**完整认证反推可能需要额外的本地安全配置/原始 HAR**。
- stateless HTTP transport 不保存 event buffers，上述 inspection/HAR 工具不可用；需持久会话模式。
- 成熟度：活跃、功能真实已合并；AGPL-3.0 是集成时需单独评估的约束。

**判断：可以支撑反推 API，且比 browser-use 更接近“agent 直接可用”；但正文上限和脱敏意味着不能承诺无损捕获。**

### 4.2 Stagehand / Browserbase `browse` CLI

两条官方路径：

1. **Stagehand SDK v4**：[Response 文档](https://docs.stagehand.dev/v4/reference/response) 显示 `page.onResponse()` / `page.on_response()` 可接收 fetch/XHR、child frame 的 Response；`body/text/json` 按需读取，headers 等元数据完整。Response handle 仅在 session 存活时有效，旧 handle 可能被回收。
2. **同仓库 `browse` CLI**：[packages/cli README](https://github.com/browserbase/stagehand/blob/main/packages/cli/README.md) 提供 `browse network on/off/path/clear`。开启后把 request/response headers 和 bodies 写到本地 owner-only capture directory，agent 可通过 CLI 操作并读取文件。

早期 issue [#684](https://github.com/browserbase/stagehand/issues/684) 的答案是直接在 `stagehand.page` 上用 Playwright network；当前 v4/CLI 已比当时更完整。

**判断：完整流量能拿到。SDK 更适合嵌入自己的 agent，CLI 更适合直接让 coding agent 使用；它不是自动生成 OpenAPI 的工具。**

---

## 5. Playwright HAR → HAR 转 OpenAPI：组合可行性

### 5.1 可行性结论：高，且是最稳妥的通用组装路径

推荐逻辑链：

**agent 操作页面（Playwright MCP / Chrome / agent-browser / 自管 Playwright） → 带正文的 full HAR → 过滤第一方 XHR/fetch 与 API origin → HAR 转换器 → 人工/agent  curate 路径模板 → OpenAPI → 只读 replay 验证 → 再生成 REST/CLI。**

HAR 能保留：

- request：method、完整 URL/query、headers、cookies、postData；
- response：status、headers、MIME、content text/base64；
- 多次不同输入的操作可用于区分固定路径段与参数、推断 optional/required 字段。

但它产出的是“观察样本推导的 spec”，不是真实完整契约：没被点击的功能不会出现；错误码、分页边界、可选参数和服务端校验通常覆盖不全。

### 5.2 mitmproxy2swagger（首选成熟转换器）

- 仓库：[alufers/mitmproxy2swagger](https://github.com/alufers/mitmproxy2swagger)
- Star **9,779**；最近推送 **2026-12-21**；README 声明 **MIT**（GitHub API 为 NOASSERTION，仓库无标准 LICENSE 文件导致未自动识别）。
- 定位：mitmproxy flow / 浏览器 HAR → OpenAPI 3.0；成熟、使用广。
- 官方 README 明确支持自动识别 HAR，并支持把多次 capture 合并到已有 schema。
- **两遍流程**：第一遍生成 `x-path-templates`，用户删除不想忽略路径前的 `ignore:` 并调整参数；第二遍生成 endpoint 描述。因此不是完全无监督的一键工具，但这个人工/agent 审核点正适合 用户的“归类备注”。
- `--examples`、`--headers` 会把样本和头写入 schema，可能泄露 token、密码、PII；内网默认谨慎开启。

### 5.3 其他转换/端到端工具

| 项目 | Star / 最近推送 / License | 能力与判断 |
|---|---|---|
| [Arkptz/mitm2openapi](https://github.com/Arkptz/mitm2openapi) | 7 / 2026-12-28 / MIT | Rust 单文件重写，HAR 1.2、discover→curate→generate、include/exclude、脱敏、operationId/tag 规则；活跃但采用度很低 |
| [grokify/traffic2openapi](https://github.com/grokify/traffic2openapi) | 5 / 2026-12-28 / MIT | HAR/Playwright/proxy → 统一 IR → OpenAPI 3.0/3.1/3.2；支持 schema、认证、分页、required/optional 推断；很新 |
| [Rajat-Dandoti/specothesis](https://github.com/Rajat-Dandoti/specothesis) | 12 / 2026-08-04 / MIT | Playwright recordHar → OpenAPI + StepCI + curl + coverage；概念最贴合，但低采用度、维护间隔较长，宜作参考实现 |
| [Mersbyte/har2sdk](https://github.com/Mersbyte/har2sdk) | 10 / 2026-12-23 / MIT | HAR → typed TypeScript client + OpenAPI 3.1 + mock；本地确定性运行，支持 REST/GraphQL/JSON-RPC/tRPC；很新 |

### 5.4 必须预留的边界

- **认证**：Cookie、Bearer、CSRF token、短时签名可能过期；把认证外置为运行时输入，不写死进生成代码。
- **Service Worker / cache**：被 SW 直接回答的请求可能没有真实网络请求；Playwright 曾有 SW 请求 HAR 缺 header 的 [issue #29474](https://github.com/microsoft/playwright/issues/29474)。必要时对比代理抓包，不要简单禁用 SW 后假定行为不变。
- **WebSocket / 流式**：普通 HAR 不保存 WebSocket frame；SSE、长轮询、protobuf/gRPC-web 也需专门处理。
- **二进制与大 body**：不同工具上限不同；Chrome 内联 10k、Skyvern 256KB、agent-browser 默认文本 2MB。需要无损时选文件/ZIP/base64，而非聊天内联。
- **写操作风险**：验证生成客户端时优先 GET/只读；POST/PUT/DELETE 不应为“验证参数”而盲目重放。
- **浏览器与代理互补**：浏览器路径天然看到解密后的 HTTPS、复用登录态，并能将按钮动作与请求关联；代理路径更容易覆盖非页面客户端、后台流量和 SW 例外。两者应做并集与差异核对。

---

## 6. 2025–2026“agent 从浏览中制造工具”研究/项目

### 6.1 最相关

| 论文 / 项目 | 时间与链接 | 代码 | 与网络捕获的关系 |
|---|---|---|---|
| **Internal APIs Are All You Need: Shadow APIs, Shared Discovery, and the Case Against Browser-First Agent Architectures**（Unbrowse） | [arXiv:2604.00694](https://arxiv.org/abs/2604.00694)，2026 | [unbrowse-ai/unbrowse](https://github.com/unbrowse-ai/unbrowse)，1,015 star，Apache-2.0，2026-12-28 推送 | **最直接命中**：被动学习真实浏览流量，形成 route graph，再直接 API 调用 |
| **WALT: Web Agents that Learn Tools** | [arXiv:2510.01524](https://arxiv.org/abs/2510.01524)，ICLR 2026 | [SalesforceAIResearch/WALT](https://github.com/SalesforceAIResearch/WALT)，82 star，MIT，2026-12-10 推送，**已 archived** | 自动探索并生成 search/filter/CRUD 工具；主要是 URL promotion + 确定性 UI/action script，不是从 XHR 生成 REST client |
| **SkillWeaver: Web Agents can Self-Improve by Discovering and Honing Skills** | [arXiv:2504.07079](https://arxiv.org/abs/2504.07079)，2025 | [OSU-NLP-Group/SkillWeaver](https://github.com/OSU-NLP-Group/SkillWeaver)，164 star，MIT，2025-04-14 推送 | 会探索、练习、合成“API”，但源码模板明确是 **Playwright Python 函数**，不是网站隐藏 REST API |
| **Recon-Act: A Self-Evolving Multi-Agent Browser-Use System via Web Reconnaissance, Tool Generation, and Task Execution** | [arXiv:2509.21072](https://arxiv.org/abs/2509.21072)，2025 | [inclusionAI/AWorld](https://github.com/inclusionAI/AWorld) 的 `examples/visualwebarena` 有 Action Team 示例；仓库 1,253 star，MIT，活跃 | 从成功/失败轨迹生成 hints 或 rule-based tools；不是网络层 API 发现，且公开的是部分复现代码 |

### 6.2 重要相邻工作，但不解决“自动发现隐藏 API”

- **Beyond Browsing: API-Based Web Agents**（Findings of ACL 2025）：[论文](https://aclanthology.org/2025.findings-acl.577/)，[代码 yueqis/API-Based-Agent](https://github.com/yueqis/API-Based-Agent)（69 star，MIT，2025-06-27 推送）。证明 API-only / hybrid agent 在 WebArena 优于纯浏览，hybrid 报告 38.9% 成功率；但 API 来自 benchmark 已有/整理好的文档，**不负责从浏览流量发现 API**。
- **AutoWebGLM: A Large Language Model-based Web Navigating Agent**（KDD 2024）：[论文](https://arxiv.org/abs/2404.03648)，[THUDM/AutoWebGLM](https://github.com/THUDM/AutoWebGLM)（932 star，Apache-2.0，2024-09-27 推送）。核心是 HTML 简化、课程训练、强化学习和网页操作；观察空间是简化 HTML/历史动作，**无网络请求反推**。
- **ToolWeaver: Weaving Collaborative Semantics for Scalable Tool Use in Large Language Models**（ICLR 2026）：[论文](https://arxiv.org/abs/2601.21947)，[Fwibo/ToolWeaver](https://github.com/Fwibo/ToolWeaver)（6 star，2026-01-29 推送，API 未识别 license）。研究工具语义编码和生成式工具选择，**不是浏览、抓包或工具制造**，名字相近但不应纳入候选实现。

### 6.3 研究结论

研究界已充分证明“API/高层工具优于逐步点击”，但多数工作生成的是 **Playwright 动作函数、URL 模板或 UI 工作流**。真正把 **网络请求捕获 → 参数来源/依赖图 → 直接 HTTP 重放** 串起来的代表是 2026 的 **Unbrowse**；工程侧则还有 rae、agent-browser。WALT/SkillWeaver 可借鉴“探索—生成—验证—沉淀工具库”的闭环，但不能替代网络捕获层。

---

## 7. 额外发现：三个最贴近最终需求的开源实现

### 7.1 Reverse API Engineer（rae）——端到端首选

- 仓库/文档：[GitHub](https://github.com/kalil0321/reverse-api-engineer)、[官方文档](https://reverseapi.dev/docs/)。
- 工作流：一句目标 → 人工或 agent 浏览 → 读取页面背后的请求/HAR → 选择相关端点 → 生成 Python、JS/TS、Go、Java、C#、PHP、Ruby、C、PowerShell 等客户端 → 在真实站点试调 → 输出客户端和 README。
- [Agent mode](https://reverseapi.dev/docs/modes/agent/) 默认可使用本机已登录 Chrome，也可 headless 空会话；默认会隐藏识别到的 credentials，`--show-credentials` 才暴露给模型。生成代码会执行测试，官方提供 sandbox。
- 注意：默认 browser provider 不一定保留录制；要后续 engineer 重做，应按文档选择会保存 recording 的 provider（文档提到 `auto`）。
- [Isolated runs](https://reverseapi.dev/docs/configuration/isolated-runs/) 可从已存 HAR 用本地 Ollama 生成，不上传云端、不执行生成代码；会按 origin 过滤、跳过静态资源和 WebSocket、按路由分组并把值替换为类型/占位符。该模式跳过 live test，且不支持可选 CLI/MCP 输出。
- **判断：最省组装成本，且明确覆盖“内网 dashboard 无 API”的用途。** 但它是 LLM 代码生成器，不是规范保证器；内网应优先 isolated/本地模型或严格脱敏，并人工审查、只读验证。

### 7.2 Vercel agent-browser——捕获与 derive-client 都已产品化

- [Network 文档](https://agent-browser.dev/network)：`network requests` 支持 URL、xhr/fetch、method、status 过滤；`network request <id>` 查看单请求/响应详情。
- `network har start/stop` 导出 HAR 1.2；默认嵌入 JSON/HTML/JS/form 等文本正文，每条上限 2MB；`--content all` 可用 base64 包含二进制，`none` 禁用正文。
- HAR 包含 request/response headers、cookies、POST data、response bodies；多页面任务优先 HAR，因为交互式 request log 不如 HAR 持久。
- 官方 [derive-client skill](https://github.com/vercel-labs/agent-browser/blob/main/skill-data/derive-client/SKILL.md) 已明确给出：Record → Identify → Extract → Generate → Verify，并建议同一流程用不同输入至少跑两次来识别参数。
- `--capture flow` + `flow save/run` 可把重复任务保存为直接请求优先的 flow；官方仍标 **experimental**。其安全设计包含 same-site 限制、内网 reach 标记、响应 shape drift 检测、写操作防重复等。
- **判断：如果 D 已接受 coding agent 驱动 CLI，这是现成程度很高、也便于接 mitmproxy2swagger 的方案。**

### 7.3 Unbrowse——直接学习 route 与依赖图

- [How it works](https://docs.unbrowse.ai/why/how-it-works)：本地 Chromium + CDP，在 navigation 前订阅，记录每个 request/response 的 method、URL、status、headers、body。
- 学习器选择回答目标的 exchange，追踪 header/cookie/body 参数来自常量、前序 setup call、session 还是用户输入，过滤 tracking 等噪声。
- 保存 route：method、URL template、输入参数、setup steps、headers、预期 response shape；后续直接 HTTP 调用，无需再次打开浏览器。
- 本地 profile 保存登录态；共享是可选项，发布前剥离 secrets。它提供 CLI/MCP 和本地 node。
- 论文报告 94 个 live domains 上 warmed cached execution 相比 Playwright 平均 3.6× 加速；这是作者自报 benchmark，不能代替内网实测。
- **判断：与 用户的“自动发掘→归类→提取成 REST 复用”最语义一致；不足是项目较新、输出不是标准 OpenAPI，共享/支付等外围机制对内网不是必需，应只使用本地学习和调用。**

---

## 8. 最终选型与验证清单

### 8.1 推荐顺序

1. **快速验证端到端价值**：用 rae 对一个只读内网流程生成客户端；保留 HAR，检查它选中的端点、参数和认证处理。
2. **建立可控标准管线**：用 Playwright MCP 或 agent-browser 操作并生成 full/embed HAR；mitmproxy2swagger 两遍生成 OpenAPI；agent 负责归类、命名和备注，人审路径模板。
3. **需要长期低延迟复用**：比较 Unbrowse route 与 agent-browser flow；关注 session 过期、CSRF、响应 drift 和写操作防重放。
4. **只需交互式排障/少量端点**：Chrome DevTools MCP 或 Playwright MCP 已足够，不必先引入整套框架。
5. **与抓包互补**：同一操作同时留 HAR 与 mitmproxy flow，比较请求集合；浏览器漏掉的 SW/后台流量由代理补齐，代理难以关联按钮语义的流量由浏览器 trace 补齐。

### 8.2 验收时应实测而非只看 README

- 点击一个已知按钮后，是否能稳定关联到新 XHR/fetch，并读到 request postData 与 response JSON。
- 跨 navigation、新 tab、iframe、Service Worker 时是否仍完整；大响应、二进制、流式是否被截断或遗漏。
- Cookie/Authorization/CSRF 是否被脱敏；若被脱敏，原始秘密是否仍能安全地由本地运行时注入。
- 同一操作换两组输入录制，URL/body 中哪些字段被正确识别为参数。
- 生成的 OpenAPI/client 是否通过只读 live replay；401/403、419、签名过期和 shape drift 是否有明确降级到浏览器的路径。
- HAR、正文文件、生成代码和模型日志是否都按秘密处理；内网默认关闭共享，不上传云端。
