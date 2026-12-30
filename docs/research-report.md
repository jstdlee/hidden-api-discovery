# 内网隐藏 API 自动发掘与工具化：开源实现调研

> 场景：内部网站只提供 HTML 页面，不公开 REST API，但前端实际在调用后台 XHR/fetch 接口。目标：自动发掘这些接口 → 归类、备注、去重 → 固化成 REST 工具或 CLI 供 AI agent 反复调用。原则：只用现成开源实现，不造新轮子。
>
> 调研日期：2026-12-30。方法：5 路并行调研（流量反推 / JS 静态挖掘 / spec 转工具 / 浏览器捕获 / 治理归类），全部工具经 magpie 搜索 + GitHub 元数据核实，关键项目二次抽查。原始笔记在 `work/swarm-01..05-*.md`。

## 结论先行

**有现成轮子，链路完整可拼装，唯一空白是没有单一工具从头包到尾。**

整条链路分五环，每一环都有维护中的开源件：

| 环节 | 首选 | 备选 |
|---|---|---|
| ① 流量采集 | DevTools 导出 HAR / Playwright `recordHar` | mitmproxy `savehar` |
| ② 流量→OpenAPI | Redocly CLI `generate-spec` | mitmproxy2swagger、js-recon |
| ③ 静态补充挖掘 | jsluice（AST 级提取）+ nuclei 泄漏模板 | katana、sourcemapper |
| ④ 归类备注 | LLM 补 summary/tags → OpenAPI Overlay | GenSON、openapi-merge、oasdiff |
| ⑤ 变成 agent 工具 | web2mcp（一体化）或 mcp-openapi-server | openapi-mcp-generator、restish/ocli |

一体化程度最高的是两个项目：**web2mcp**（HAR/cURL/OpenAPI/Postman 直接产出 MCP + CLI + SKILL.md，专为"无公开 API 的网站"设计）和 **Redocly generate-spec**（HAR 确定性生成 OpenAPI 3.2，可选 AI 逐端点精修）。先试这两个，不够再拼完整管道。

## ① 采集层：把前端的真实请求录下来

三条路，按省事程度排：

**A. 浏览器 DevTools 手动导出 HAR**（最简单，人肉过一遍页面）
Network 面板 → 录制 → 导出 HAR。天然解密 HTTPS，无需证书操作。适合页面不多的内网系统。下游工具（Redocly、mitmproxy2swagger、web2mcp）都直接吃 HAR。

**B. Playwright 无人值守录制**（适合站点大、要定期重采）
Playwright 的 `context` 带 `recordHar: { path: 'site.har' }`，agent 驱动浏览器遍历导航/菜单即可全量录制。`page.on('request')` 事件可做实时过滤。Microsoft 官方 **playwright-mcp** 已暴露网络请求读取能力（`list_network_requests` / 单请求详情含 headers/body/response），agent 在浏览器里操作时可以直接"看到"每个按钮触发的接口。
Google 官方 **chrome-devtools-mcp** 同样有 `list_network_requests` / `get_network_request`，单请求完整 headers/body 可取。

**C. mitmproxy 中间人采集**（适合 SPA、手机端、非浏览器客户端）
mitmproxy（48.2k★，MIT）内置 `savehar` addon：`mitmdump -w site.flows` 或直接 `--set hardump=site.har`。HTTPS 需要在采集机上装 mitmproxy CA 证书——内网 HTTPS 站点这是唯一额外成本，而 A/B 两条路不需要。

> 攻防类工具里"自动发包探测"的功能（fuzz、爆破）在只读内网必须关闭；gau/waybackurls/waymore 这类靠公网历史存档的工具在内网 100% 无效，直接排除。

## ② 反推层：流量 → OpenAPI 规范

**首选：Redocly CLI `generate-spec`**（redocly-cli，MIT，活跃维护）
- 2026-09 新命令，输入 HAR / Kong / Nginx/Apache JSON / NDJSON，一条命令出 OpenAPI 3.1/3.2。
- 基线是**确定性**生成：路径段推断成命名参数、跨样本合并 schema、重复对象抽成 `components/schemas`、字符串值给出 `format`/`enum` 提示——不是让 LLM 瞎猜。
- `--with-ai` 时逐端点送 AI 精修，每步 grounding 在真实观测请求上。
- 定位很对口：官方说法就是"OpenAPI 是 AI agents 读的契约，流量是不会说谎的唯一来源"。

**备选：alufers/mitmproxy2swagger**（9.8k★，MIT 协议声明、但仓库缺 LICENSE 文件）
2022 年起持续维护的流量→OpenAPI 老牌，支持 mitmproxy flows 和浏览器 HAR 双输入。两遍式用法：第一遍生成候选 spec，人工把 `/posts/1` 改成 `/posts/{id}`，第二遍重跑自动合并。输出 OpenAPI 3.0（比 Redocly 旧一代），需要人工清理的量更大。

**交互式清理：OpenAPI DevTools Chrome 扩展**（4K 用户，MIT）
DevTools 里多一个 OpenAPI 标签页，边点页面边实时生成 spec；点一下路径段就把 `/posts/1`、`/posts/2` 合并成 `/posts/:param1`。适合做人工精修的那一环。

**JS 静态直出：js-recon**（js-recon/js-recon，31★，MIT，2025 新但极活跃）
静态分析 JS bundle 后能直接输出 OpenAPI spec + Postman collection，还自带 MCP server（`js-recon mcp --server`）。star 少但更新频率高，值得一并小样本验证。

**跳过的**：APIClarity（CNCF，**已归档**，且绑定 k8s/service mesh 场景）；dcarr178/har2openapi（老化、无 license）；openapi-autospec（停更 20 个月）；swagger-infer（仓库 404）。

## ③ 静态补充：从 JS bundle 里挖"没被点到的"接口

流量捕获只能录到"你操作过的页面"调用的接口；JS 里硬编码但当前流程没触发的接口要靠静态挖掘补齐。

- **BishopFox/jsluice**（约 2k★，MIT；注意 2024-05 后基本停滞）：按 AST 提取 API URL，JSONL 输出带 method、headers、queryParams、bodyParams、**调用点源码上下文**，`EXPR` 占位符天然标出路径参数——这个上下文正是后续 LLM 归类备注的输入。
- **projectdiscovery/katana**（18k★，MIT，日更）：`katana -u <url> -jc -jsl` 一体化爬取 + JS 解析，撞到的内嵌 OpenAPI spec 也会解析出来。
- **nuclei 模板 `swagger-api.yaml`**：59 条常见路径（`/swagger.json`、`/openapi.json`、`/api-docs` 等）一条命令探测。很多内网后台其实是 Spring/ASP.NET，swagger 只是没挂出来——先跑这个，可能整条链都省了。
- **denandz/sourcemapper**（1.5k★，BSD-3）：有 `.map` 泄漏时还原源码后再跑 jsluice，信息量大增。
- License 注意：SecretFinder 是 GPL，多个小工具无 license——只做工具用没事，**别把代码抄进对外产品**。

## ④ 归类备注层（最费人力的一环，也有现成做法）

挖出几十上百个端点后要做的四件事和对应工具：

1. **去重合并**：mitmproxy2swagger 对同一份 spec 重复运行会安全增量合并（多次采集不互相覆盖）；**GenSON**（wolverdude，743★，MIT）在 schema 层融合多次采样的响应；**openapi-merge**（178★）把多份 spec 合一；**oasdiff**（1.5k★）做出入库变更日志。
2. **按业务域归类**：OpenAPI `tags` 就是原生载体，用 Spectral 规则强制规范；LLM 打业务标签在学术验证里"小规模 + 人审"可用，没有明星开源工具，用本地 LLM + 少量胶水即可（jsluice 的调用点上下文、流量样本的请求/响应都喂给它）。
3. **语义备注**：**jentic/jentic-api-scorecard + api-improve skill**（Apache-2.0，2026）是目前最完整的：LLM 补 summary/description/tags，增量存成 **OpenAPI Overlay**（OAI 开放标准，标注层和原 spec 分离，不污染源文件）；cnoe-io/openapi-mcp-codegen 也内置了 Overlay + LLM 增强（PR #72 已合入）。
4. **表达"页面操作→调用序列"**：**Arazzo**（OpenAPI 姊妹标准）描述多步 API 工作流，登录→查询→提交这类流程可以固化成 workflow spec，agent 照着演。

> 空白点确认：串联①~⑤的全流程整合器目前不存在，所有企业产品（Postman Discovery、Traceable、42Crunch、Salt）做这事但闭源且走云端。可从商业产品借的思路：端点→服务→业务域的三层聚合、"shadow/zombie API"生命周期标签、spec 质量评分卡。

## ⑤ 工具化层：spec → agent 能直接调的东西

**一体化首选：xuexying/web2mcp**（449★，MIT，2026-11 新项目，有中文文档）
就是为这个场景 born 的："Record a web app once in your browser. Call it forever without one." 输入 HAR / cURL / OpenAPI / Postman，输出 MCP server + CLI + SKILL.md + Python client。亮点设计：默认只读，写操作需审批 + 预览 + 回读验证 + 防重复提交锁；"捕获 ≠ 验证"，试调带断言通过后才发布工具。
诚实状态（作者 ROADMAP 自述）：框架层经 CI 验证，但**尚无真实模型端到端驱动真实网站**的完整案例；浏览器采集依赖 ego-browser（macOS/Windows），HAR 导入路径不需要浏览器。读操作可用性较高，写操作保守。star 增长快，值得押注但要自己跑通验证。

**零代码 MCP：ivo-toby/mcp-openapi-server**（302★，MIT）
`--api-base-url` 指向内网地址，直接把 OpenAPI spec 变成 MCP server，不用写代码。

**工程化生成：harsha-iiiv/openapi-mcp-generator**（654★，MIT）
按 OpenAPI tag 分类生成 TypeScript MCP 工程，可版本化入库——"归类"在这一步直接变成工具的模块划分。

**CLI 路线**：
- **restish**（1.4k★）：通用 API CLI，认 OpenAPI，spec 里写 `x-cli-*` 扩展可定制命令体验。
- **ocli**（272★）：OpenAPI→CLI，profiles 机制复用 base-url/认证。
- **openapi-generator**：老牌，各语言 SDK/客户端生成，适合要入库的类型化 SDK。

**纠偏记录**（避免踩错门）：
- `open-webui/mcpo`（4.5k★）方向是反的——它是 **MCP→OpenAPI**（给 MCP server 自动生成 REST），不是我们要的 OpenAPI→MCP。
- Anthropic 官方 MCP 生态**没有** OpenAPI reference server，全是社区实现。
- `pathintegral/mcp-openapi-proxy` 不存在，实为 **matthewhand**/mcp-openapi-proxy（159★）。
- Postman 的转换器和 MCP server 开源，但平台能力闭源且走云端，内网慎用。

## 推荐落地路径（按投入从低到高）

**第 0 步（零成本）**：对目标站跑 nuclei `swagger-api.yaml` 模板 + 常见路径探测。很多内网后台的 API 文档只是没挂入口，中了就整条链免了。

**第 1 步（半小时）**：DevTools 录制 HAR → `web2mcp discover site.har --read-only-safe` 直接产出 MCP + CLI + SKILL.md。小站点这一步可能就完事了。

**第 2 步（标准管道）**：HAR → `redocly generate-spec -o openapi.yaml --with-ai` 出高质量基线 → 人工/LLM 补 tags 和中文备注（存 Overlay）→ `mcp-openapi-server` 或 `openapi-mcp-generator` 工具化。多轮采集靠 mitmproxy2swagger/GenSON 增量合并，oasdiff 出变更日志。

**第 3 步（补盲区）**：jsluice + katana 静态扫 JS bundle，把没被页面触发的接口补进 spec；有 sourcemap 就先 sourcemapper 还原。

**第 4 步（长期维护）**：spec 入库版本化；页面流程用 Arazzo 固化；站点改版后重录 HAR 增量合并，oasdiff 提示 agent 工具需要同步更新。

## 避坑清单

- **HTTPS**：mitmproxy 要装 CA 证书；DevTools HAR 和 Playwright recordHar 天然解密，内网优先走这两条。
- **推断 spec 是假设不是契约**：类型是粗的、enum 只有见过的值；写操作必须在测试环境带断言验证过才给 agent（web2mcp 的验证合同机制就是为此设计）。
- **认证与会话**：内网系统常用 cookie/CSRF token，HAR 里的凭据要脱敏（jonluca/har-to-openapi 自带脱敏）；登录态过期时 agent 工具会整体失效，web2mcp 的做法是回浏览器重新采集验证。
- **只读内网禁用主动探测**：autoswagger/swagger-hack/afrog 的自动发包功能必须关，只做被动提取。
- **license**：mitmproxy2swagger 仓库缺 LICENSE 文件（声明 MIT）；SecretFinder 是 GPL；若干小工具无 license——自己用没事，抄代码进对外产品不行。
- **别浪费时间的**：APIClarity（已归档）、gau/waybackurls（公网存档工具，内网无效）、browser-use 的网络捕获 PR（未合并，2026-12 时点不算已发布能力）。

## 附：原始笔记索引

- `notes/swarm-01-traffic-to-openapi.md` — 流量→OpenAPI 全工具盘点（253 行）
- `notes/swarm-02-static-js-mining.md` — JS 静态挖掘 27 工具总表（408 行）
- `notes/swarm-03-openapi-to-tools.md` — OpenAPI→MCP/CLI 全链路（313 行）
- `notes/swarm-04-browser-capture.md` — 浏览器/agent 捕获路径（298 行）
- `notes/swarm-05-governance-annotation.md` — 归类标注与治理实践（101 行）
