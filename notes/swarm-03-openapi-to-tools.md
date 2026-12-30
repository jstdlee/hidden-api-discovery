# Swarm-03：OpenAPI / Swagger 规范 → agent 可复用工具（MCP server / CLI / 类型化 SDK）

调研时间：2026-12-30
调研方式：`magpie tool web_search` + `gh api repos/<owner>/<repo>`（GitHub 官方 API，star / pushed_at / license / archived 均为当日实测值）
场景约束：用户已从内网站点流量反推出隐藏 API 的 OpenAPI spec，下一步要变成 AI agent 能直接调用的 REST 工具，并且**可归类、可备注、可重复使用**，优先现成开源。

---

## 0. 一句话结论（先给判断）

链路已经存在，而且**不需要造新轮子**，但要把三件事拆开看：

| 环节 | 现状 | 建议 |
|---|---|---|
| ① spec 清洗/归类/备注（LLM 补 summary/description/tag） | 有专门工具，但都比较小（多为 0-1 star 的个人项目），最成熟的是 Jentic 的 scorecard + improve skill 和 cnoe 的 Overlay 方案 | 用 **OpenAPI Overlay** 做非破坏性标注，别直接改原始 spec（原始 spec 是"抓包反推"的，会重跑） |
| ② spec → agent 工具（MCP / CLI） | **非常成熟**，头部 3 个项目都还在活跃提交（ivo-toby 302★、harsha-iiiv 654★、janwilmake 904★） | 零代码用 ivo-toby；要可版本化工程用 harsha-iiiv；要 CLI 用 ocli / restish |
| ③ 抓包直通 MCP（跳过 spec 手工环节） | 2025-2026 出了一批新项目，**xuexying/web2mcp（450★, MIT）最贴合本场景**，而且它的输入**直接支持 OpenAPI/Postman/HAR/cURL** | 建议把 web2mcp 的 profile 模型当成"可归类、可备注、可复用"的容器参考，甚至直接用它 |

关键纠偏（三条，都是实测得出）：
1. **`mcpo` 方向是反的**。用户提到的 "OpenAPIUtils/mcpo / 把任意 OpenAPI 变成 MCP server 支持 --base-url" 其实是两个项目被记混了：
   - **`open-webui/mcpo`（4454★）是 MCP → OpenAPI**（把 MCP server 的工具暴露成 REST + `/docs`），不是 OpenAPI → MCP。
   - **`ivo-toby/mcp-openapi-server`（302★）才是 OpenAPI → MCP，参数是 `--api-base-url`**（不是 `--base-url`）。
2. **`pathintegral/mcp-openapi-proxy` 不存在**（GitHub API 404）。真实存在的是 **`matthewhand/mcp-openapi-proxy`**（159★, MIT）。
3. **Anthropic 官方从来没有 OpenAPI→MCP 的参考实现**。官方 `modelcontextprotocol/servers`（93.3k★）现存 7 个 reference server：Everything / Fetch / Filesystem / Git / Memory / Sequential Thinking / Time；2025-06 把 13 个旧 server 挪进了 `modelcontextprotocol/servers-archived`（306★, 已 ARCHIVED）。**OpenAPI→MCP 全部是社区实现**。

---

## 1. OpenAPI → MCP server（重点核查项 1）

### 1.1 ivo-toby/mcp-openapi-server ✅ 推荐（零代码首选）
- 链接：https://github.com/ivo-toby/mcp-openapi-server
- star：**302**｜最近提交：**2026-11-11**｜license：**MIT**｜未归档｜TypeScript
- 定位：把 OpenAPI spec 的每个端点暴露成 MCP 工具，**运行时直接代理调用**（不生成代码）。
- 工具面（只有 3 个工具，对 LLM 上下文友好）：`list-api-endpoints`、`get-api-endpoint-schema`、`invoke-api-endpoint`。这是"渐进式披露"设计，spec 再大也不会一次灌爆 context。
- 关键参数：`--api-base-url`（**内网 base URL 就填这里**）、`--openapi-spec`（本地文件或 URL）、`--headers "Authorization:{{SECRET_xxx}}"`、`--transport http|stdio`、`--port/--host/--path`、`--disable-abbreviation`。
- 认证：内置 AuthProvider 抽象（wiki 有 AuthProvider Guide，覆盖 API key / Bearer / OAuth2 等模式），也支持作为**库**被自定义 server 复用。
- 成熟度：**高**。npm `@ivotoby/openapi-mcp-server`，有测试套件 + lockfile，第三方目录显示"3 天前还有提交"级别活跃度，Docker 镜像可用。
- 衔接点：**拿到 spec 后一条命令起一个内网 MCP server**，`--api-base-url` 指向反推出来的真实内网 host，`--headers` 放会话 cookie/token。缺点：端点级归类只能靠 MCP client 侧分组，server 本身不产 tag 视图（要靠 spec 里的 tags）。

### 1.2 harsha-iiiv/openapi-mcp-generator ✅ 推荐（要"可版本化工程"时首选）
- 链接：https://github.com/harsha-iiiv/openapi-mcp-generator ｜ 文档站 https://mcp.pidata.tech
- star：**654**｜最近提交：**2026-12-29**｜license：**MIT**｜npm 周下载 **~17.3k**，最新 5.1.0
- 定位：OpenAPI 3.0/3.1 → **生成一个你自己拥有的 TypeScript MCP server 工程**（不是代理，是产出代码）。
- 传输：stdio / web(SSE, Hono) / streamable-http / **Cloudflare Workers** 四种目标。
- 亮点（对本场景很关键）：
  - **`--filter` 按 operation 或 tag 只生成一部分** → 这就是"归类"落地的抓手：先给 spec 打 tag，再按 tag 生成多个小 server，而不是一个大而全的 server。
  - 入参先用 JSON Schema 校验再发请求（少打脏请求）。
  - API key / Bearer / Basic / OAuth2 全走环境变量，支持 header 透传（每用户凭据）。
- 成熟度：**高**。SDK v2 / MCP 2026-07-28 协议代际已跟上，CHANGELOG 维护规范，有 playground 与 relay worker。
- 衔接点：生成物可入库、可 code review、可 diff —— 适合"内网 API 会变"的场景（重新生成即可）。

### 1.3 janwilmake/openapi-mcp-server（原 snaggle-ai 系）
- 链接：https://github.com/janwilmake/openapi-mcp-server
- star：**904**｜最近提交：**2026-12-14**｜license：**MIT**｜TypeScript
- 定位：**不直接调用 API**，而是"用大白话帮你读懂一个 OpenAPI"。三步：定位 spec → 拿 plain-language 摘要 → 拿具体端点说明。走 openapisearch.com（oapis.org）这套。
- 关键配置：`OPENAPI_MCP_HEADERS` 自定义头（认证用），支持 JSON/YAML，有 MCP 远端 URL。
- 成熟度：中高（904★ 但主要贡献者换过手：snaggle-ai 23 次 / janwilmake 22 次；v1.2.0 之后长期 beta 标签）。
- 衔接点：**不是调用工具，是"让 LLM 读懂你的 spec"的工具**。对"spec 巨大、几百个端点"的内网 API 有价值 —— 可以先用它做探索/归类，再喂给 1.1 或 1.2 去实际调用。**不要当成 REST 调用器**。

### 1.4 matthewhand/mcp-openapi-proxy
- 链接：https://github.com/matthewhand/mcp-openapi-proxy
- star：**159**｜最近提交：**2026-12-12**｜license：**MIT**｜Python（PyPI）
- 定位：Python 版"OpenAPI 端点动态变 MCP 工具"，与 1.1 同类。
- 差异化：**双栈 MCP 1.x / 2.x**，原生无状态 Streamable HTTP（`MCP_TRANSPORT=streamable-http`），可无 sticky session 做轮询负载均衡；v0.4.0 跟到 2026-07-28 协议。
- 成熟度：中高，单作者主导（309 commits）+ 少量外部贡献。
- 衔接点：如果内网部署要"多副本 + 无状态 HTTP"，这个比 1.1 更合适（1.1 的 http 传输是有会话的）。

### 1.5 cnoe-io/openapi-mcp-codegen（CNCF 生态味，带 LLM 标注）
- 链接：https://github.com/cnoe-io/openapi-mcp-codegen
- star：**45**｜最近提交：**2026-12-26**｜license：**Apache-2.0**｜Python
- 定位：OpenAPI → **Python MCP server 包**（Jinja2 模板渲染，每个端点一个 tool 模块 + client 代码 + pyproject + .env.example + 文档）。
- 加分项：`--generate-agent`（附带 LangGraph ReAct agent + A2A server）、`--generate-eval`（LangFuse 评测）、`--generate-system-prompt`、**`--enhance-docstring-with-llm`**。
- PR #72 已合入：**OpenAPI Overlay + LLM 增强系统**（OpenAI/Anthropic 生成 "concise plain-text descriptions optimized for function calling"，输出标准 Overlay 1.0.0，LLM 不可用时有规则 fallback）。
- 成熟度：中（45★，但提交活跃、Apache-2.0、来自 cnoe-io / CNCF 周边生态）。
- 衔接点：**同时覆盖核查项 1 和核查项 4** —— 一个工具里做"LLM 标注 + 生成 MCP + 生成评测"。如果 用户想要"一次跑通 + 有质量门"，这个是候选。

### 1.6 open-webui/mcpo（方向相反，但要知道它是什么）
- 链接：https://github.com/open-webui/mcpo
- star：**4454**｜最近提交：**2026-12-22**｜license：**MIT**｜PyPI 月下载 **54.5 万**
- 定位：**MCP → OpenAPI 的反向代理**。起一个 MCP server，把它每个工具暴露成一条 REST 端点 + 自动生成 `/docs`（Swagger UI），带 API key 保护、多 server 配置（Claude Desktop 配置格式）、热重载、OAuth 2.1。
- 为什么重要：如果 agent 侧**只吃 OpenAPI 不吃 MCP**（比如内网自研 agent 框架），就需要 mcpo 把 MCP 工具"降级"成 REST。**它不是本链路的第一跳，是最后一跳的反向桥**。
- 备注：早期仓库名就是 OpenAPIUtils/mcpo（用户记忆里的名字），现归 open-webui 官方。

### 1.7 未找到 / 不存在（避免再花时间）
- `pathintegral/mcp-openapi-proxy` → GitHub API **404**，不存在。
- `snaggle-ai/openapi-mcp-server` → 已重定向到 `janwilmake/openapi-mcp-server`（同一仓库）。
- `getkin/kin-openapi-mcp-server` → 不存在。

---

## 2. Anthropic 官方 MCP 生态里 OpenAPI 的地位（核查项 2）

- `modelcontextprotocol/servers`：**93,298★**，最近提交 2026-12-26，license 显示 NOASSERTION（仓库混合许可，需看各子目录）。
- 现存 **7 个**官方 reference server：**Everything / Fetch / Filesystem / Git / Memory / Sequential Thinking / Time**。
- 2025-06 起，13 个旧 reference server 被移入 `modelcontextprotocol/servers-archived`（**306★, ARCHIVED, MIT**），包括 Brave Search、EverArt、AWS KB、GitHub 等。官方 README 明确写着："these servers are intended as **reference implementations** … not as production-ready solutions"。
- **结论：Anthropic 官方从未维护过 OpenAPI→MCP 的参考实现，现在也没有。** OpenAPI 这条线完全在社区。
- 官方生态里唯一"跟 API 有关"的是 **Fetch**（HTTP GET + 内容抽取），只做读网页，不做任意 REST 调用。
- 官方把"服务器目录"这件事外移到了 **MCP Registry**，reference server 仓库只留教学用的一小撮。
- 另一个官方性质的例外：**Postman 官方的 `postmanlabs/postman-mcp-server`**（339★, Apache-2.0, 2026-12-23），但它的定位是"让 agent 操作 Postman 的 collections/specs/environments"，不是"把 spec 变成可调用工具"。详见第 6 节。

---

## 3. OpenAPI → CLI / 类型化 SDK（核查项 3）

### 3.1 生成 SDK（可入库、可复用、最稳）
| 项目 | star | 最近提交 | license | 定位 |
|---|---|---|---|---|
| **OpenAPITools/openapi-generator** | **26,951** | 2026-12-30 | Apache-2.0 | 多语言 client SDK / server stub / 文档，事实标准 |
| **oapi-codegen/oapi-codegen**（原 deepmap） | **8,718** | 2026-12-30 | Apache-2.0 | Go client + server 样板，Go 圈事实标准 |

- 衔接点：**类型化 SDK 是"可重复使用"的最硬形式**（有类型、有测试、能 diff），但它是给人/给代码用的，agent 不能直接调。通常做法：先用 SDK 把内网 API 的"能调通"这件事固化下来，再在外面套 MCP 或 CLI 壳。
- openapi-generator 对"反推出来的脏 spec"容忍度有限（缺 operationId、缺 schema 命名会生成很丑的代码），**所以第 4 步的 LLM 清洗是前置条件**。

### 3.2 运行时把 spec 变 CLI（不生成代码，最贴 agent 场景）
| 项目 | star | 最近提交 | license | 定位 / 亮点 |
|---|---|---|---|---|
| **EvilFreelancer/openapi-to-cli（ocli）** | **272** | 2026-12-06 | MIT | TS，运行时把 OpenAPI/Swagger/OpenRPC 变 CLI 命令（一个端点一条命令）。`ocli profiles add <name> --api-base-url ... --openapi-spec ... --api-bearer-token` → **profile 就是"可命名、可复用、可归类"的容器**。还有 `ocli commands --query "create pull request"` 自然语言找命令。README 明确讨论 "Tools / MCP / Skills / CLI 不是竞品，是不同层" |
| **vercel-labs/specli** | **128** | 2026-01-25 | **无 license 声明** ⚠️ | "Run any OpenAPI spec as an Agent optimized executable"。`specli exec <spec> users list`（动态）、`specli compile`（Bun 打包成独立可执行）、`__schema --json --min`（给 agent 的极简工具清单）、`--curl` / `--dry-run` 预览。**专为 agent 设计**，但无 license + 2026-01 后无提交，是风险项 |
| **lucianfialho/spec2cli** | 19 | 2026-12-23 | **无 license** ⚠️ | 运行时动态 CLI（Commander），支持 auth、json/table 输出 |
| **shivaam/openapi-cli-gen** | 1 | 2026-05-26 | MIT | Python 类型化 CLI，嵌套 body 自动摊平成 `--flags` |
| **christianhelle/curlgenerator** | 17 | 2026-10-01 | **GPL-3.0** ⚠️ | spec（v2/v3，支持外部 `$ref` 合并）→ cURL 脚本。Rust 重写，比旧 .NET 版快 ~70x。**GPL 对内网分发要留意** |
| **ErikVib/curly** | 少量 | 2025-10-29 | MIT | Go，spec → `.curl` 文件 + 环境切换（dev/staging/prod）+ 批量/并行执行。基本停更（1 contributor） |
| **ethancarlsson/openapi-to-hurl** | 26 | **2024-08-11** | MIT | spec → `.hurl`，可通过 stdout 管道喂 hurl。**停更两年** |

### 3.3 通用 API CLI 与 OpenAPI 的联动
| 项目 | star | 最近提交 | license | 定位 / 与 OpenAPI 的联动 |
|---|---|---|---|---|
| **rest-sh/restish** | **1,410** | 2026-12-30 | MIT | Go。**OpenAPI 感知的交互式 API CLI**：`restish api connect <name> <url>` 后自动发现 spec → 生成命令组 `restish myapi get-user 1843`；profiles + OAuth/mTLS/API key；输出过滤、分页跟随、缓存、重试；插件体系。**扩展点正是"归类备注"**：spec 里写 `x-cli-name` / `x-cli-aliases` / `x-cli-description` 就能改生成出来的命令名和帮助文本 —— 也就是说，**给 spec 打标注 = 给 CLI 打标注**。官方博客明确提到"MCP-ready extension points" |
| **AnWeber/httpyac** | 903 | **2026-03-04** | MIT | TS，执行 `.http`/`.rest` 文件，支持 HTTP/GraphQL/gRPC/WebSocket/MQTT，可跑 Postman 风格请求。适合当"可复用请求脚本"层，不直接吃 OpenAPI（需要配合转换） |
| **Orange-OpenSource/hurl** | **19,495** | 2026-12-30 | Apache-2.0 | 纯文本 `.hurl` 描述 HTTP 请求 + 断言，单二进制，CI 友好（JUnit XML）。**不吃 OpenAPI**，需要 `openapi-to-hurl` 这类转换器前置。优点是能当"回归测试/冒烟"用 |

**小结**：如果目标是"agent 能直接调"，**ocli（有 profile）> restish（有 x-cli-* 扩展）> specli（无 license）**。hurl/httpyac 属于"人写的可复现请求"，对 agent 不友好（要 agent 自己写文本文件）。

---

## 4. LLM 增强的 spec 清洗 / 标注（核查项 4 —— "归类、备注"正落在这一步）

这块**没有成熟大项目**，是当前生态的明显空缺。实测到的最好方案：

### 4.1 jentic/jentic-api-scorecard（+ jentic-api-improve skill）✅ 概念最对
- 链接：https://github.com/jentic/jentic-api-scorecard（`skills/jentic-api-improve/SKILL.md`，Apache-2.0）
- 定位：**把"API 对 AI 的友好度"变成可打分的框架（JAIRF）**，然后按分数诊断、用 LLM 补 description / summary / examples，**产出 OpenAPI Overlay（非破坏性 delta）**。
- 三种模式：`non-breaking` / `summary-description` / `full`。
- 依赖：`jentic-openapi-tools`、`jentic-apitools-cli`、`oasdiff`、`@jentic/api-scorecard-cli`（需要 JENTIC_API_KEY + LLM 凭据）。
- 衔接点：**这就是"归类、备注、可重复"的正式解法**：抓包出来的 spec 是脏的 → 打分 → LLM 补标注 → 输出 Overlay 文件（可入库、可重放、不污染原始 spec）→ 再喂给第 1/3 节的生成器。
- 风险：需要外部 API key + Docker，商用服务绑定。

### 4.2 cnoe-io/openapi-mcp-codegen 的 Overlay + LLM 增强（PR #72，已合入）
- 已在 1.5 节记录。特点：LLM 生成的描述**专门为 function calling 优化（concise plain-text）**，输出标准 OpenAPI Overlay 1.0.0，有规则 fallback，`--enhance-docstring-with-llm` 也能只改 MCP tool 的 docstring。
- 衔接点：如果同时要 MCP，这个是一体化方案。

### 4.3 foxbase/docufox（小但设计对）
- 链接：https://github.com/foxbase/docufox
- star：**0**｜最近提交：2026-04-15｜license：MIT｜TS
- 定位：LLM 重写/扩写 OpenAPI 描述 + 给参数/请求体/响应生成真实感 example。
- 配置：`docufox.yaml`，provider 可选 **OpenAI / Anthropic / Ollama（本地）/ 任意 OpenAI 兼容端点（如 deepseek）**。
- 关键设计：**`x-docufox-hash` 增量更新** —— 只重跑变过的端点。这对"内网 API 会漂移、反复重跑"非常实用。
- 成熟度：低（0★，单人 13 commits），但代码量和定位清晰，**可以直接当自建脚本的蓝本**（只调研不写码，此处仅作参考）。

### 4.4 其他
- **spencercjh/spec-forge**（1★, MIT, 2026-03）：从 Go/Java 源码 AST 生成 spec + AI 增强（不适用本场景，因为 spec 是反推来的不是源码来的）。
- **spectral-mcp/spectral** 的 `cli/prompts/openapi-enrich-endpoint.j2`：**用真实流量里的 `examples` 推业务语义**（"Nested properties carry an examples array with sample values seen in real traffic — use these to understand business meaning"），输出 description + 各字段的业务描述。**这个提示词范式直接可借用**：抓包反推的 spec 天然带真实样例值，这是它的优势。
- **phuongwhuynh/APIGraphRAG**（0★, 研究项目）：AST + GraphRAG 给 FastAPI 补语义文档，x-trace 指回源码行。研究参考。

**缺口提示**：**"给端点自动归类成 tag / 分组"这一步，没有现成的开源专用工具。** 现有工具都在补 description/summary，tag 归类得自己做（提示词 + 一次 LLM 调用即可），或者利用 harsha-iiiv 的 `--filter` + 手工 tag 落库。

---

## 5. 抓包 / 浏览器会话 → MCP 工具的一体化项目（核查项 5 —— 最贴近"无需新轮子"）

这一批是 2025-2026 的新东西，**用户的反推 spec 可能根本不需要了**（如果目标是 agent 工具，抓包直通更短）。

### 5.1 xuexying/web2mcp ✅✅ 最贴合本场景
- 链接：https://github.com/xuexying/web2mcp
- star：**450**｜最近提交：**2026-12-09**｜license：**MIT**｜Python 3.11+（有中文 README）
- 定位：**"在浏览器里录一次，之后永远不用浏览器"**。把没有公开 API 的 web app 变成 MCP 工具。
- **输入直接支持：HAR / cURL 命令 / OpenAPI / Postman 文件**（这一条直接把用户已有的 spec 吃进来）。
- 输出（一个 profile 目录，四形态同源）：
  - **MCP server**（`web2mcp serve <profile>`，stdio）+ 可直接粘贴的 `mcp.json`
  - **CLI + `SKILL.md`**（`web2mcp call <profile> <op>`）
  - **Python client**（每操作一个方法）
  - **OpenAPI 3.1 spec**（含 read/write 标注）
  - 外加**哈希链审计日志**（敏感值脱敏）
- 安全设计（对本场景极其重要，内网写操作会出事）：
  - **默认只读**；写操作要**预览 → 显式批准 → 回读服务端验证业务结果 → 持久化防重复提交锁**。
  - 明确原则：**"captured ≠ verified"** —— 观测到的请求只是候选，只有带断言的试跑通过才发布成工具。
- 支持 mitmproxy 抓手机/Electron app 流量（导出标准 HAR 1.2）。
- 成熟度：中高（450★，有 CI、离线 demo、pytest，单作者主导 21 commits）。
- 衔接点：**profile 目录 = 用户要的"可归类、可备注、可重复使用"的容器**。一个内网系统一个 profile，profile 内有 spec、CLI、MCP、审计日志。**如果要选一个"别再自己造"的项目，就是它。**

### 5.2 spectral-mcp/spectral
- 链接：https://github.com/spectral-mcp/spectral ｜ https://www.getspectral.sh
- star：**126**｜最近提交：**2026-03-31**｜license：**MIT**｜Python（PyPI `spectral-mcp`）
- 定位：Chrome 扩展 或 **MITM proxy** 录流量 → **LLM 理解每个调用"干什么"**（会把点击/导航和 API 调用做关联，推业务语义）→ 生成 MCP 工具；同时能产出 **OpenAPI 3.1** 和 **GraphQL SDL**。
- 差异化亮点：
  - **工具自愈**：运行时工具失败会把错误回喂 LLM 自动打补丁。
  - **LLM 只在构建期用**（分析 + 自修），运行期每次都是直连 HTTP，快且确定。
  - 支持 Anthropic / OpenRouter / OpenAI / Ollama / 任意 OpenAI 兼容端点。
  - 覆盖 web / Android / desktop / CLI（只要能说 HTTPS）。
- 成熟度：中（126★，但 2026-03 后停更 9 个月，需注意）。**用 MIT + 有官网 + 有 PyPI，可以 fork 自用。**
- 衔接点：**它的"抓包 + LLM 备注"这一层正好补上第 4 节的空缺**（开源实现里少见地把 LLM 语义理解做进 pipeline）。

### 5.3 其余（更早期 / 更小，作思路参考）
| 项目 | star | 最近提交 | license | 定位 |
|---|---|---|---|---|
| **starkyru/mcpmake-cli（mcpmake）** | 0（npm 周下载 269） | 2026-09-20 | Apache-2.0 | 从 **OpenAPI / HAR / Postman / URL / 整站 / 自然语言** 生成 MCP server。`mcpmake from url` 开浏览器点几下 → 生成 HTTP-fetch MCP server（一个 API 调用一个 tool，运行时不需浏览器）；`from website` 生成 Playwright MCP server。有 headless `--navigate` 批量抓 |
| **hydope/har2mcp** | 1 | 2026-10-25 | MIT | `har2mcp session.har` → 一个独立 `*_mcp_server.py`，凭据留 env，带 Playwright 录制器 |
| **harinaralasetty/site2mcp** | 0 | 2026-10-28 | MIT | HAR → **OpenAPI 3.1 + 类型化 Python client + MCP server**（与 web2mcp 同构，更小） |
| **alexandrmotologa/har2flow** | 0 | 2026-12-10 | MIT | HAR / DevTools fetch 片段 / cURL → 过滤噪声 → **密钥加盐 SHA-256 脱敏（保持 token 关联但不泄露）** → 推断 auth/CSRF **依赖图** → 输出 n8n workflow / OpenAPI 3.1 / Zod / `replay.sh` / TS MCP server。**脱敏与依赖图两个思路很值得抄** |
| **shivangbhatt10/private-api-mcp** | 0 | 2026-11-18 | MIT | CDP 抓 Chrome 流量 → 过滤/聚类端点 → 脱敏 → 回放验证 → httpx+Pydantic client + MCP |
| **jalabulajunx/WebBridge** | 14 | 2026-03-06 | Other | Chrome 扩展录制 → MCP 工具（README 自带 ToS 免责声明） |

**结论（核查项 5）**：**一体化项目已经存在且能用**。首选 **web2mcp**（有 profile/审计/只读默认/多输出形态），次选 **spectral**（LLM 语义理解 + 自愈，但停更）。其余都是"思路来源"级别。

---

## 6. Postman 生态（核查项 6 —— 部分开源、核心闭源）

| 项目 | star | 最近提交 | license | 定位 |
|---|---|---|---|---|
| **postmanlabs/openapi-to-postman** | **1,059** | 2026-12-29 | Apache-2.0 | OpenAPI 3.0 → Postman Collection v2 官方转换器（Node 库 + CLI） |
| **joolfe/postman-to-openapi** | **645** | **2024-12-27**（停更） | MIT | Collection → OpenAPI（社区，两年未动） |
| **postmanlabs/postman-mcp-server** | **339** | 2026-12-23 | Apache-2.0 | Postman 官方 MCP server（有 npm 本地版 + 托管 `mcp.postman.com`） |

### Postman MCP server 实际能干什么（开源部分）
- 工具集分档：`minimal` / `code` / `full`，托管端点 `mcp.postman.com/{minimal,code,full}`。
- 工具清单里跟本场景相关的：`generateCollection`、`generateSpecFromCollection`、`syncCollectionWithSpec`、`syncSpecWithCollection`、`getGeneratedCollectionSpecs`、`runCollection`、`createMock`、`publishMock`、`createMonitor` 等（见 `src/enabledResources.ts`）。
- 认证：US 远端支持 OAuth（DCR + PKCE）；EU 远端和本地版要 Postman API key。
- ⚠️ **安全提醒（第三方评估，非官方）**：`minimal` 工具集**不是只读** —— `putCollection` / `putEnvironment` 是全量替换，`publishMock` 会把 mock 公开，这些都标着"非破坏性"，实际只靠审批提示兜底。**内网场景别用它跑写操作。**

### 非开源 / 需注明的部分
- Postman **平台本体**（云端 workspace、Mock Server、Monitor、Collection 存储、API Network）**闭源、SaaS 绑定**。
- Postman 的 **"API agent" 能力**（Postman MCP + `postman-cli` 加载 agent skills + headless 导入 spec → 建 mock → 建 monitor）是**托管/商业产品能力**，开源只有 MCP server 这一个桥接层和两个转换器。
- **对内网隐藏 API 的致命问题**：Postman 这套流程默认把 spec/collection 传到 Postman 云端（除非用本地 MCP + 自建），**内网 API 的 spec 不适合走它的云端流程**。这条要写进结论。

---

## 7. 对本链路的推荐组合（给出可执行路径）

### 路径 A：走 spec（用户当前状态，推荐）
1. **清洗 + 归类 + 备注**（第 4 节）
   - 借 spectral 的提示词范式：把抓包得到的**真实 examples** 一起喂给 LLM，让它推业务语义 → 生成 description。
   - 输出用 **OpenAPI Overlay** 落盘（别改原 spec，因为抓包反推会重跑）。
   - 想有质量门：`jentic-api-scorecard`（打分 + improve）。
2. **归类落成 tag** → 用 tag 切分成多个小工具集（"一个内网系统一个 profile/server"，而不是一个巨无霸 server）。
3. **变 agent 工具**
   - 零代码：`npx @ivotoby/openapi-mcp-server --api-base-url <内网> --openapi-spec spec.json --headers "Cookie: {{SECRET}}"`。
   - 要版本化工程 / 要按 tag 过滤：`npx openapi-mcp-generator -i spec.json -o ./my-mcp --filter <tag>`。
   - 要 CLI：`ocli profiles add <name> ...`（profile = 复用容器）；或 `restish api connect` + 用 `x-cli-name` / `x-cli-description` 标注命令名（归类备注直接生效）。
   - 要 SDK 固化：`openapi-generator` / `oapi-codegen`。
4. **反向兜底**：如果内网 agent 框架只吃 OpenAPI，用 `open-webui/mcpo` 把 MCP 工具再包成 REST + `/docs`。

### 路径 B：跳过 spec，抓包直通（更短，但输出形态少一些自由度）
- `web2mcp`：HAR 或已有 OpenAPI 都能进 → profile（MCP + CLI + SKILL.md + Python client + OpenAPI 3.1 + 审计日志）。默认只读、写需审批。
- 缺点：写操作需显式 `--allow-writes`；POST 型只读搜索会被判成写；路径参数名可能是通用的（schema 只描述录到的流量）。

### 路径 C：如果想自己做（不推荐，但可以借壳）
- 没有工具覆盖的那一块只有：**"端点自动聚类成 tag"** 和 **"跨系统统一注册表（哪个内网系统、哪个 profile、哪份 spec、谁能调）"**。这两块可以基于 web2mcp 的 profile 目录结构 + Overlay 文件自己长一层。

### 风险清单（写进最终方案）
1. **内网 base URL**：反推的 spec 里 `servers[].url` 往往是公网/相对路径，必须用 `--api-base-url` / 覆盖 `servers`（Overlay 可做）。
2. **凭据绝不进 spec**：用 `--headers "Authorization:{{SECRET_xxx}}"` / 环境变量（harsha-iiiv 生成器全部走 env；web2mcp 把 HAR 当凭据提醒）。
3. **写操作门控**：默认只读；`web2mcp` 的"预览→批准→回读验证→防重提交"是现成参考；Postman MCP 的 minimal 集**会写**，别用在生产。
4. **spec 漂移**：docufox 的 `x-docufox-hash` 增量、harsha-iiiv 的重新生成、web2mcp 的"login 过期/API 变更 → 重录"三条路都有先例。
5. **license**：`vercel-labs/specli`、`lucianfialho/spec2cli` **无 license 声明**（默认全版权保留，不能合法内部分发）；`christianhelle/curlgenerator` 是 **GPL-3.0**；`joolfe/postman-to-openapi`、`ethancarlsson/openapi-to-hurl` **已停更**。
6. **停更风险**：`spectral-mcp/spectral`（2026-03 停更）、`curly`（2025-10）、`openapi-to-hurl`（2024-08）。
7. **官方支持度**：OpenAPI→MCP 无任何官方背书，全是社区；Anthropic 官方 reference servers 里没有 OpenAPI。

---

## 8. 实测数据总表（2026-12-30，gh api 实测）

| 名称 | 链接 | star | 最近提交 | license | 一句话 |
|---|---|---|---|---|---|
| ivo-toby/mcp-openapi-server | github.com/ivo-toby/mcp-openapi-server | 302 | 2026-11-11 | MIT | OpenAPI→MCP 零代码首选，`--api-base-url` |
| harsha-iiiv/openapi-mcp-generator | github.com/harsha-iiiv/openapi-mcp-generator | 654 | 2026-12-29 | MIT | 生成 TS MCP 工程，`--filter` 按 tag 归类 |
| janwilmake/openapi-mcp-server | github.com/janwilmake/openapi-mcp-server | 904 | 2026-12-14 | MIT | 让 LLM"读懂"大 spec（不调用） |
| matthewhand/mcp-openapi-proxy | github.com/matthewhand/mcp-openapi-proxy | 159 | 2026-12-12 | MIT | Python 版，无状态 Streamable HTTP |
| cnoe-io/openapi-mcp-codegen | github.com/cnoe-io/openapi-mcp-codegen | 45 | 2026-12-26 | Apache-2.0 | 生成 Python MCP + Overlay LLM 增强 + 评测 |
| open-webui/mcpo | github.com/open-webui/mcpo | 4454 | 2026-12-22 | MIT | **MCP→OpenAPI（反向）** |
| modelcontextprotocol/servers | github.com/modelcontextprotocol/servers | 93298 | 2026-12-26 | NOASSERTION | 官方 reference servers（7 个，无 OpenAPI） |
| modelcontextprotocol/servers-archived | github.com/modelcontextprotocol/servers-archived | 306 | — | MIT | 已 ARCHIVED（13 个旧 server） |
| OpenAPITools/openapi-generator | github.com/OpenAPITools/openapi-generator | 26951 | 2026-12-30 | Apache-2.0 | 多语言 SDK 生成事实标准 |
| oapi-codegen/oapi-codegen | github.com/oapi-codegen/oapi-codegen | 8718 | 2026-12-30 | Apache-2.0 | Go client/server |
| EvilFreelancer/openapi-to-cli | github.com/EvilFreelancer/openapi-to-cli | 272 | 2026-12-06 | MIT | 运行时 spec→CLI，profiles 复用 |
| vercel-labs/specli | github.com/vercel-labs/specli | 128 | 2026-01-25 | ⚠️ 无 | agent-optimized 可执行，无 license |
| lucianfialho/spec2cli | github.com/lucianfialho/spec2cli | 19 | 2026-12-23 | ⚠️ 无 | 运行时 spec→CLI |
| shivaam/openapi-cli-gen | github.com/shivaam/openapi-cli-gen | 1 | 2026-05-26 | MIT | Python 类型化 CLI |
| christianhelle/curlgenerator | github.com/christianhelle/curlgenerator | 17 | 2026-10-01 | ⚠️ GPL-3.0 | spec→curl |
| ethancarlsson/openapi-to-hurl | github.com/ethancarlsson/openapi-to-hurl | 26 | 2024-08-11 | MIT | spec→hurl（停更） |
| rest-sh/restish | github.com/rest-sh/restish | 1410 | 2026-12-30 | MIT | OpenAPI 感知 API CLI，`x-cli-*` 扩展 |
| AnWeber/httpyac | github.com/AnWeber/httpyac | 903 | 2026-03-04 | MIT | .http/.rest 执行器 |
| Orange-OpenSource/hurl | github.com/Orange-OpenSource/hurl | 19495 | 2026-12-30 | Apache-2.0 | 纯文本 HTTP 测试 |
| xuexying/web2mcp | github.com/xuexying/web2mcp | 450 | 2026-12-09 | MIT | **HAR/OpenAPI/Postman/cURL → MCP+CLI+SDK+spec，profile 复用** |
| spectral-mcp/spectral | github.com/spectral-mcp/spectral | 126 | 2026-03-31 | MIT | 抓包 + LLM 语义 → MCP，自愈（停更 9 月） |
| hydope/har2mcp | github.com/hydope/har2mcp | 1 | 2026-10-25 | MIT | HAR→单文件 MCP server |
| harinaralasetty/site2mcp | github.com/harinaralasetty/site2mcp | 0 | 2026-10-28 | MIT | HAR→OpenAPI 3.1 + client + MCP |
| starkyru/mcpmake-cli | github.com/starkyru/mcpmake-cli | 0 | 2026-09-20 | Apache-2.0 | OpenAPI/HAR/Postman/URL→MCP |
| alexandrmotologa/har2flow | github.com/alexandrmotologa/har2flow | 0 | 2026-12-10 | MIT | HAR→脱敏+依赖图→n8n/spec/MCP |
| shivangbhatt10/private-api-mcp | github.com/shivangbhatt10/private-api-mcp | 0 | 2026-11-18 | MIT | CDP 流量→聚类→回放→client+MCP |
| foxbase/docufox | github.com/foxbase/docufox | 0 | 2026-04-15 | MIT | LLM 补 OpenAPI 描述，增量 hash |
| jentic/jentic-api-scorecard | github.com/jentic/jentic-api-scorecard | — | — | Apache-2.0 | AI-readiness 打分 + Overlay 改进（skill） |
| postmanlabs/openapi-to-postman | github.com/postmanlabs/openapi-to-postman | 1059 | 2026-12-29 | Apache-2.0 | OpenAPI→Collection |
| joolfe/postman-to-openapi | github.com/joolfe/postman-to-openapi | 645 | 2024-12-27 | MIT | Collection→OpenAPI（停更） |
| postmanlabs/postman-mcp-server | github.com/postmanlabs/postman-mcp-server | 339 | 2026-12-23 | Apache-2.0 | 官方 MCP（操作 Postman 资源，非把 spec 变工具） |

---

## 9. 未覆盖 / 待补（给下一轮）
- `jentic/jentic-api-scorecard` 的 star/最近提交未单独用 gh api 核（只在搜索结果里看到 skill 文件，Apache-2.0）。
- `ErikVib/curly`、`jalabulajunx/WebBridge`、`alexandrmotologa/har2flow` 等的 star 取自搜索结果快照，未全部走 gh api 复核。
- 未评估：MCP Registry 里以 "openapi" 为关键词的 server 数量（可作为"生态热度"补充证据）。
- 未评估：把"抓包反推的 spec"直接喂给 openapi-generator 的实际成功率（需要真实样本试跑，属实现阶段）。
