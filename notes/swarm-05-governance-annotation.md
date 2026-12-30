# Swarm-05：API 资产发现之后的归类、标注、文档化实践调研

> 场景：内网站点挖出几十上百个隐藏端点后，需要**去重、按业务域归类、补语义备注、固化成文档供 agent 使用**。本笔记核查企业级 API discovery/governance 产品的"归类标注"思路、开源面板的目录模块、schema 推断库、spec 差分合并工具、LLM 自动文档/分类项目、以及"端点→工具描述"的中间格式标准。
> 调研日期：2026-12-30。星数/维护状态均来自 GitHub API 或搜索快照（当日核验）。

---

## 1. 企业 API discovery 商业产品格局

共同套路：多源采集（网关流量镜像 / eBPF / 代码仓库扫描 / 运行时 agent）→ 建 inventory → 按"业务域/数据敏感度/风险"自动分类 → 打分治理。可借鉴的核心思想：**"发现的端点必须落到一个可持续维护的 catalog（单一事实源）里，且有 owner、有业务归属、有变更追踪"**——这正好对应内网隐藏 API 整理环节的去重+归类+备注问题。

| 产品 | 一两句话概括 | 归类/标注怎么做 | 开源可借用的思路 |
|---|---|---|---|
| **Postman API Platform（API Catalog + Private API Network）** | Enterprise 计划的中心化 API 目录：聚合 Git 仓库、云连接器（AWS/Azure）、K8s runtime discovery、Code Discovery 四类信号，按"服务"归组，展示 owner、spec 质量、CI 状态、生产健康度；2026-03 起主推 "agentic era" 定位，postman-cli 可作为 agent 插件让 Claude Code 等 agent 检索/复用已发布 API（`api-discovery` 命令）。链接：https://www.postman.com/solutions/api-governance/ 、https://learning.postman.com/docs/api-catalog/overview | catalog 以"服务"为聚合单位，用 Cloud Connectors + Code Discovery 自动填充；Governance Rules + Scorecards（spec 质量/测试质量/运行健康三维评分）驱动标注达标；Private API Network 提供面向 agent 的"已审核 API"分发 | ①"服务→端点列表"两级聚合结构；②用评分卡（scorecard）量化"这个端点文档够不够好"（Jentic JAIRF 是开源对应物，见 §5）；③"为 agent 准备的可信 API 清单"概念 |
| **Salt Security** | 独立纯 API 安全厂商（三家巨头中唯一未被收购的），Salt Connect（代码/仓库侧）+ Salt Collect（流量侧）持续发现内/外/第三方 API 及调用它们的 MCP server 和 agent，突出 shadow/zombie API 发现。链接：https://salt.security/use-cases/discover-all-apis | 多源（外部扫描、云内、代码、实时流量）合成"一个活的 inventory"，按 shadow/zombie/third-party 分型、按数据敏感度和风险打分 | "zombie/shadow" 的端点生命周期分类法可直接用于内网整理（活接口/废弃接口/未注册接口三分）；流量+代码双源交叉验证去重 |
| **Traceable AI（已并入 Harness，2025-03）** | eBPF + 流量行为分析出身，deep tracing 看到服务间调用，重心在运行时保护和测试，inventory 是副产品。 | 端点按"行为/身份上下文"聚类，风险优先级标注 | "从流量聚类端点"而非仅静态路径匹配——对无源码的内网站点尤其适用 |
| **42Crunch** | shift-left 派：以 OpenAPI 契约为中心，Audit（spec 静态安全审计打分）/ Scan（运行时契约符合度测试）/ Protect。发布《Building a Future-Proof API Inventory》白皮书：强调"活的可治理 inventory"，主张 API 定义用 OAS 落在仓库里避免厂商锁定。链接：https://docs.42crunch.com/latest/content/concepts/about_platform.htm 、https://42crunch.com/datasheets/api-inventory-guide.pdf | 分类围绕 spec 质量分（audit score）而非业务域；inventory 条目 = 一份可审计的 OAS 文档 | "一切端点最终物化成一份 OAS spec + 质量分"——对内网整理是可直接落地的路线：发现的端点 → 生成 spec → 打分 → 达标才入资产库 |
| **Noname（现 Akamai API Security，2024-06 $450M 收购）** | 多源 inventory（网关、WAF、公有云、网络流量、API 文档），强调"自动化分类与 inventory"；3.27 版加入按端点的 API risk scoring。链接：https://www.akamai.com/site/fr/documents/brief/2024/akamai-api-security-for-api-asset-management.pdf | 自动分类 + inventory 库（"API library"），追踪 spec 变更与最新版本 | "inventory 条目要追踪变更（diff 前后版本）"——对应整理环节的 spec 差分（见 §4） |
| **Akana（Perforce）** | 老牌 API 全生命周期平台，portal+marketplace+catalog+directory 一体，强调 API 产品化（business capability 对齐、依赖关系管理）。链接：https://www.perforce.com/products/akana/api-platform/lifecycle-management | 以"API 产品/业务能力"为目录单位，生命周期状态（planned/built/deprecated）驱动归类 | 把端点提升为"业务能力"级资产（business capability mapping），而不是平铺 URL 列表——对应"按业务域归类" |

**小结（开源界可借用）**：商业产品在"归类标注"上真正可迁移的做法就四条——(a) 端点→服务→业务域 的两级/三级聚合；(b) 生命周期与风险标签（shadow/zombie/sensitive）；(c) spec 质量评分卡驱动"文档达标"；(d) 多源采集交叉去重 + 变更 diff。全部不需要买产品即可在开源栈上复刻。

---

## 2. 开源 API 管理面板的"自动发现后端并生成目录"能力

| 项目 | star/license/维护 | 有没有 discovery→catalog 模块 | 对内网整理的可借鉴度 |
|---|---|---|---|
| **Gravitee APIM** | gravitee-io/gravitee-api-management，483★，Apache-2.0，活跃（2026-12 仍有 push）。https://github.com/gravitee-io/gravitee-api-management | **有，且是三者中最完整的**：Federation/Discovery 集成可连接第三方管理 API（Kong、AWS API Gateway、Azure、Apigee 等）自动发现 REST 代理与 Kafka/Solace topic，提取其 OAS/AsyncAPI 定义，"federate"进 Gravitee 目录；还有 API Score（spec 质量评分）和 AI Agent Management / MCP Server 支持（可把 APIM 自身暴露为 MCP server）。文档：https://documentation.gravitee.io/apim/4.11/govern-apis/federation/discovery | ★★★★ 适合当"目录壳"：federation 机制就是"从别处发现的资产收编进统一目录"的开源实现；但它的 discovery 面向"已有管理 API 的网关"，不是从原始流量发现——流量→spec 这步仍要靠 mitmproxy2swagger/APIClarity 类工具先做 |
| **Kong Konnect（Service Catalog + Dev Portal）** | 网关本体 Kong/kong 开源（~40k★ 级别，Apache-2.0，活跃），但 **Service Catalog/Dev Portal/API discovery 全在 Konnect 云产品里，不开源**。https://konghq.com/blog/product-releases/api-discovery | Konnect Service Catalog GA（2025）：聚合网关路由 + 可观测性 + Git 中的 spec 形成目录，含 scorecards；开源网关本体只有路由/插件，无 catalog 模块 | ★★ 思路可参考（见 §1 Postman 类似），本体不可白嫖 |
| **Apache APISIX** | apache/apisix，Apache-2.0，活跃（~15k★ 级别）。https://apisix.apache.org/docs/apisix/discovery/ | **没有 API catalog**。它的 "discovery" 是**服务发现**（从 Consul/etcd/DNS/K8s registry 拉上游节点列表做负载均衡），是网络层概念，不是 API 资产目录 | ★ 只是拿流量过网关时可以顺手在日志里采集 API 调用，无现成目录能力 |
| **APIClarity（OpenClarity）** | openclarity/apiclarity，573★，Apache-2.0，**已 ARCHIVED（停止维护）**。https://github.com/openclarity/apiclarity | 最贴近需求的开源项目：基于 Service Mesh（Istio/Envoy）镜像流量，**从实时流量重建 OpenAPI spec**，与已批准 spec 对比发现 shadow/zombie API。但已归档 | ★★★ 思路和代码可 fork 参考（Cisco 出品）；K8s/服务网格环境外不适用，且无归类标注能力 |
| **Backstage Software Catalog** | backstage/backstage，34996★，Apache-2.0，CNCF，活跃。https://backstage.io | 不是 API 发现工具，但是**最成熟的"资产目录"开源标准**：Kind=API 的 Entity 模型（spec.type、spec.lifecycle、spec.system/business domain、owner、tags），可挂 spec URL，插件生态丰富 | ★★★★ 目录建模可直接抄：`system`（业务域）/`owner`/`lifecycle`/`type` 字段就是企业级归类标注的实体化；对"几十上百端点入目录供 agent 检索"是现成骨架，只是录入仍需自己做 |

---

## 3. Schema 推断库（从样本响应推断 schema）

| 工具 | star/license/维护 | 定位 | 可借鉴度 |
|---|---|---|---|
| **GenSON** | wolverdude/GenSON，743★，MIT，v1.4.0（2026-07 发布，PyPI 月下载 2000 万+）。https://github.com/wolverdude/genson | Python JSON Schema 生成器，**核心卖点就是 incremental merge**：`SchemaBuilder.add_object()` 喂多个样本会自动合并，多次出现的字段→required，偶现→optional，类型自动取并集 | ★★★★★ 内网整理首选：对同一端点多次采样的响应喂给同一个 builder 即得融合 schema，天然解决"多次采集互相覆盖"问题；缺点是无语义（字段含义仍要 LLM/人补） |
| **quicktype** | glideapps/quicktype，13924★，Apache-2.0，活跃。https://github.com/glideapps/quicktype | JSON/JSON Schema/GraphQL → 强类型模型（TS/Go/Rust/Python 等十余种语言），也能从样本 JSON 反推 JSON Schema；有 CLI 和浏览器版 | ★★★★ 适合"端点→类型定义→给 agent 当返回值说明"的环节；schema 粒度比 GenSON 粗（可选字段识别弱一些），但输出物直接是代码/类型，对 agent 消费友好 |
| **python-inference / swagger-infer** | 未找到同名活跃仓库（本次搜索无匹配结果；同需求下能找到的是 jessejenks/infer-json（0★，GPL-3.0，2026 新项目，JSON→TS/Go/Python 类型）等零星小项目） | — | ★ 基本可放弃，功能被 GenSON + quicktype 覆盖 |
| **ApiMesh** | qodex-ai/apimesh，324★，MIT，2026 活跃。https://github.com/qodex-ai/apimesh | 代码仓库→OpenAPI 3.0 spec：静态分析抽路由，**LLM 只写 schema 描述、不编造路由**，输出 spec + 自包含 HTML 端点目录 + 覆盖率报告 | ★★★ "静态结构 + LLM 语义"的分工模式值得抄（防幻觉）；但它从源码出发，对无源码内网站点不适用 |

> 另见学术侧：Dobrosav/json2openapi-llm（0★，实验性）对比了 LLM 提示工程 vs 微调 CodeT5 从 JSON 生成 OpenAPI Schema——证明 LLM 能干这活，但成熟度低。

---

## 4. Spec 差分 / 合并（多次采集合成一个 spec）

| 工具 | star/license/维护 | 差分 or 合并 | 关键机制 | 可借鉴度 |
|---|---|---|---|---|
| **mitmproxy2swagger** | alufers/mitmproxy2swagger，9780★，MIT（pyproject 声明），v0.15.0。https://github.com/alufers/mitmproxy2swagger | **合并（同 spec 迭代）** | 两遍式工作流：第一遍生成 `x-path-templates` 候选路径列表（带 `ignore:` 前缀，人工去掉前缀确认哪些是真端点、并修正路径参数），第二遍基于确认后的模板生成端点与 schema；**对已有 spec 文件重复运行会"safely merged"增量合并，不会覆盖已有端点描述**（想覆盖需手动删除）；支持 mitmproxy flow + 浏览器 DevTools 导出的 HAR；`--examples` 附样本值（注意敏感数据）。最近提交间隔约 9 个月，维护偏慢但功能稳定 | ★★★★★ 与本场景（抓包挖隐藏端点→固化 spec）几乎一一对应；"x-path-templates 人工确认 + 二次生成"正好是去重/确认环节的现成交互范式 |
| **oasdiff** | oasdiff/oasdiff，1533★，Apache-2.0，活跃。https://github.com/oasdiff/oasdiff | **差分** | Go CLI：两份 OpenAPI spec 的 changelog / breaking-changes 检测，支持 `--composed` glob 模式一次 diff 整组微服务 spec，GitHub Action / PR review 集成，浏览器 side-by-side 对比 | ★★★★ 用途在"入库后的版本治理"：两次采集的 spec 用 oasdiff 出变更日志，发现新增端点/参数变化；不做合并 |
| **OpenAPITools/openapi-diff** | 1105★，Apache-2.0，活跃（2026-12 仍有 push）。https://github.com/OpenAPITools/openapi-diff | **差分** | Java CLI/库，渲染 HTML 差分报告，区分 breaking/non-breaking | ★★★ 同 oasdiff，二选一即可（Go 栈选 oasdiff，JVM 栈选这个） |
| **openapi-merge / openapi-merge-cli** | robertmassaioli/openapi-merge，178★，MIT，活跃。https://robertmassaioli.github.io/openapi-merge/ | **合并（多文件→一份）** | 确定性合并多个 OpenAPI 3.0/3.1/3.2 文档：paths/components/tags 并集，info/servers/security 冲突时**第一个输入优先**，CLI+TS 庥；支持 webhooks 等 3.1+ 构件 | ★★★★ "多次采集各出一份 spec → openapi-merge 合成一份总目录"的正解工具；确定性（无 AI 参与合并决策）适合固化 |
| **GenSON（复用其合并）** | 见 §3 | 合并（schema 层） | schema-level 并集合并 | ★★★★ 与 mitmproxy2swagger 互补：前者管端点层合并，GenSON 管响应 schema 层合并 |

**推荐管线（纯现成件拼装）**：多次抓包 → mitmproxy2swagger 增量跑进同一份 spec（去重+端点层合并）→ 响应样本喂 GenSON 融合 schema →（如分站点采集）openapi-merge 合成总 spec → 每次更新用 oasdiff 出 changelog。

---

## 5. LLM 自动给 API 写文档 / 分类的项目

| 项目 | star/维护 | 做什么 | 可借鉴度 |
|---|---|---|---|
| **Jentic API Scorecard + api-improve（JAIRF）** | jentic/jentic-api-scorecard 23★，Apache-2.0，2026 活跃；配套 jentic/api-ai-readiness-framework 26★。https://github.com/jentic/jentic-api-scorecard | **本次最对口发现**：JAIRF = "API 对 agent 是否可用"的六维评分框架（语义清晰度、可发现性、安全性等）；scorecard CLI 打分出 HTML 报告 + OpenAPI Overlay；配套 api-improve agent skill 用 LLM 给 spec 补 summary/description/example/tags（默认只做非破坏性增量），每次跑完自动跑 oasdiff 确认无 breaking change | ★★★★★ "补语义备注"环节的现成开源答案：LLM 写 description + 机器验证不破坏结构 + 评分卡量化"备注质量" |
| **Spec Forge** | spencercjh/spec-forge（star 数低，2025-26 项目）。https://github.com/spencercjh/spec-forge | 从代码结构生成 spec，AI Enrichment 模块用 LLM（OpenAI/Anthropic/Ollama 本地）给 operation/字段/参数/response 批量加 description，分批 prompt 控制 token | ★★★★ "读代码结构保真 + LLM 只写人话"的分工；支持本地 Ollama 对内网环境重要 |
| **docufox** | foxbase/docufox，0★，MIT，2026 新项目。https://github.com/foxbase/docufox | LLM 改写/扩充 OpenAPI spec 的 descriptions，生成参数与请求/响应的示例值 | ★★★ 功能正好是"补备注+造示例"，但项目太小，宜抄思路自己封装 |
| **mcp-gen** | juanmaalt/mcp-gen，1★，2026。https://github.com/juanmaalt/mcp-gen | OpenAPI spec（找不到时从源码分析生成）→ **MCP tool 定义**：LLM 分块转换，tool description 基于 request/response model 生成 | ★★★ 端点→工具描述的直接参考实现 |
| **学术：LLM API 分类** | 论文 | ①《Enhancing API Labelling with BERT and GPT》（EDOC'24）：GPT-4 zero-shot 给 API 打业务标签，小数据集 F1=100%、923 条大数据集 39.1%；②《LLMs for API Classification》（EASE'25）：金融业三个案例，把 API 链接到业务功能（灾备恢复场景），评估了 14 种模型 | ★★★ 结论可借用：LLM 分类端点→业务域在**小规模人工校验下可用**（几十~百个端点正好是它的甜区），纯自动大规模分类准确率不够，需要人审回路 |

**定性结论**：LLM 做归类标注没有大 star 的"标准答案"项目——大家都是小工具 + 通用 agent skill 路线。**现成度最高的组合是 Jentic scorecard/api-improve（评分+LLM 补备注+Overlay 存档）+ 自写一个"端点批量喂 LLM 打业务域标签"的批处理脚本**（这不算造轮子，算管线胶水）。

---

## 6. API 目录标准 / "端点→工具描述"的中间格式

| 标准/实践 | 状态 | 内容 | 能否表达本场景需求 |
|---|---|---|---|
| **OpenAPI tags + summary/description 约定** | 官方规范内建。https://swagger.io/docs/specification/v3_0/grouping-operations-with-tags/ 、https://www.speakeasy.com/openapi/tags | tags 是文档渲染的分组层：顶层 `tags` 数组声明桶（name+description），每个 operation 挂 1~n 个 tag；社区最佳实践是**按业务域命名 tag（Customers/Orders/Billing）而非 HTTP 方法**，每个 operation 一主 tag；summary 一句话、description 详细语义——这就是"归类+备注"在 OpenAPI 里的原生表达 | ★★★★★ 直接采用即可，agent 和 Swagger UI/Redoc 都按此分组导航 |
| **Spectral（规则强制）** | Stoplight 开源（Apache-2.0，生态标准）。https://docs.stoplight.io/docs/spectral/ | JSONPath 规则 lint OpenAPI：如"所有 tag 必须有 description""所有 operation 必须有 summary"。Postman/Insomnia/Kong 生态都内置 | ★★★★ 把"归类标注"从约定变成 CI 可检查的硬规则（防止资产库退化） |
| **Arazzo Specification v1.1.0** | OAI 官方姊妹标准（2026-05 发布 1.1.0），OAI/Arazzo-Specification。https://spec.openapis.org/arazzo/latest.html 、https://learn.openapis.org/arazzo/ | 描述**多步 API 调用序列**：workflow（目标+输入输出）→ steps（引用 OpenAPI 的 operationId/operationPath）→ successCriteria/onSuccess/onFailure 分支 → step 间输出传递（runtime expression）→ workflow 可嵌套组合（dependsOn）。官方明确列出的用例包括"MCP/SDK/代码生成按功能用例驱动"、"交互式活文档" | ★★★★ **能表达"页面操作→接口调用序列"**：一次页面操作 = 一个 workflow，页面里的每个 XHR = 一个 step，登录态/分页参数传递用 expression 表达。这正是把"隐藏端点挖取时的上下文（哪个页面、什么操作触发的）"固化进资产库的标准载体；且是机器可读的，agent 可直接按 workflow 执行 |
| **OpenAPI Overlay Specification v1.2.0** | OAI 官方标准（2024-10 1.0，2026-09 1.2.0）。https://spec.openapis.org/overlay/v1.2.0.html | **独立于 spec 源文档的增强信息格式**：一份 overlay = 对目标 spec 的一组 JSONPath 操作（增/改/删），可叠加、可 review、可版本化。Jentic api-improve 就用它存"LLM 补的备注与原 spec 之间的 delta" | ★★★★★ 解决"机器生成的 spec 反复重跑 vs 人工/LLM 标注会被覆盖"的矛盾：**结构归结构（自动重生成），语义归语义（overlay 增量）**，两层分开维护，采集可随时重跑而不丢标注 |
| **Backstage catalog entity（Kind: API）** | CNCF 开源标准。https://backstage.io | API 资产的实体模型：owner、lifecycle、system（业务域）、type、tags、spec 定义文件链接 | ★★★★ 目录层元数据标准，如果资产库要长期运营可对齐 |
| **MCP tool 定义（端点→工具描述的最后一公里）** | agentfront/mcp-from-openapi 14★ Apache-2.0（2026）；harsha-iiiv/openapi-mcp-generator 654★ MIT（2025）。https://github.com/harsha-iiiv/openapi-mcp-generator | 把 OpenAPI spec 转成 MCP tool 定义（name/description/inputSchema），自动解决 path/query/body 同名参数冲突 | ★★★★ "整理完的 spec → agent 可用的工具"有现成转换器；配合 mcp-gen（LLM 写 tool description）即闭环 |

---

## 结论：内网隐藏 API 整理环节的"现成方案"拼图

最费人力的三步（去重合并、业务域归类、语义备注）各有成熟度不同的现成件：

1. **去重合并**：mitmproxy2swagger（同 spec 增量合并，9.7k★，MIT）+ GenSON（schema 层融合，743★，MIT）+ openapi-merge（多 spec 合一，178★，MIT）——**全开源、成熟，不需要造轮子**。
2. **业务域归类**：OpenAPI tags 按业务域命名是原生载体；LLM 打标签有学术验证（小规模+人审可用）但无明星开源工具，Jentic JAIRF 提供质量评分框架；**这一步最多需要写少量胶水脚本**。
3. **语义备注**：Jentic api-improve skill（LLM 补 summary/description/tags + oasdiff 防 breaking + Overlay 存 delta）是目前最完整的开源答案；Spec Forge / docufox 可参考。
4. **固化供 agent**：结构 spec + OpenAPI Overlay（标注层）+ Arazzo（页面操作→调用序列）+ MCP 转换器（openapi-mcp-generator 等）四层格式全是 OAI 开放标准，无锁定。
5. **目录运营**（可选）：Backstage（35k★）或 Gravitee APIM（federation discovery，483★）当目录壳。

**没有现成方案的空白点**：把"流量采集→spec→LLM 标注→Overlay→Arazzo→MCP"串成一条管线的整合器不存在——所有环节都是独立工具，需要自行编排（这属于管线胶水而非造轮子）。APIClarity（Cisco 出品，已归档）是最接近"流量→spec→目录"一体化的开源前作，可作参考实现。
