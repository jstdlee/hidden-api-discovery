# 调研笔记：通过捕获 HTTP 流量自动反推 REST API（生成 OpenAPI/Swagger 规范）

- 调研日期：2026-12-30
- 场景：内网网站只有 HTML 页面、无公开 REST API 文档，但前端实际在调用隐藏的后台 XHR/fetch 接口。目标：自动挖出这些接口 → 整理成 OpenAPI 规范 → 供后续生成 agent 可调用的工具（REST/CLI/MCP）。
- 数据来源：GitHub API（star / pushed_at / license / archived）+ magpie web_search 正文摘录 + 官方 README / 文档页。
- star / 提交时间均为 2026-12-30 快照，可能有小幅漂移。

## 总览结论（先给答案）

| 工具 | star | 状态 | 内网 HTML 网站适配度 | 建议 |
|---|---|---|---|---|
| alufers/mitmproxy2swagger | 9,779 | 活跃（2026-12-21 push） | ★★★★☆ | 值得用，主力候选 |
| mitmproxy（采集端） | 48,201 | 非常活跃 | ★★★★★ | 必用（采集层） |
| Redocly CLI `generate-spec` | 1,570（redocly-cli） | 非常活跃，实验性命令 | ★★★★★ | 值得用，质量最好，含 LLM 精修 |
| jonluca/har-to-openapi | 140 | 活跃（2026-12-17 发版） | ★★★★☆ | 值得用（库/CLI 双形态） |
| AndrewWalsh/openapi-devtools | ~4,300 | 维护模式，继任者 Demystify | ★★★★☆ | 值得用（浏览器扩展，最省事） |
| AndrewWalsh/demystify | ~130 | 活跃 | ★★★★☆ | 可试用（全家电：扩展/桌面代理/CLI/库） |
| Adawg4/openapi-autospec | 661 | 停滞（2024-05 后无提交） | ★★★☆☆ | 谨慎（思路好但弃更） |
| openclarity/apiclarity | 573 | **已归档（archived）** | ★☆☆☆☆ | 跳过 |
| Mersbyte/har2sdk | 10 | 活跃（2026-12-23） | ★★★☆☆ | 可关注（直接产出 TS client + MCP） |
| vivekbhange/api-reverse-skill | 1 | 新（2026-11） | ★★★☆☆ | 玩具，但思路可抄 |
| wolverdude/genson | 743 | 活跃（v1.4.0, 2026-07） | 库层组件 | 自建管道时用 |
| glideapps/quicktype | 13,924 | 活跃 | 库层组件 | 自建管道时用 |

推荐组合（内网场景）：
1. **采集**：优先浏览器 DevTools 导出 HAR（前端页面场景零成本）；无人值守/全覆盖时用 `mitmdump --set hardump=xxx.har` 代理采集。
2. **转换**：`redocly generate-spec`（基线确定性生成，可选 `--with-ai` 逐端点精修）或 `mitmproxy2swagger`（老牌、社区验证多，需两遍法人工清理）。
3. **交互式补充**：openapi-devtools / Demystify 浏览器扩展，边点页面边看 spec 增长，适合"归类备注"环节。
4. 采集到的 spec 喂 openapi-generator / quicktype 生成 agent 工具（不在本次范围，但通路已验证可行）。

---

## 1. alufers/mitmproxy2swagger（主力候选）

- GitHub：https://github.com/alufers/mitmproxy2swagger
- star：9,779（2026-12-30 快照；近 67 天净增约 120，仍在涨）
- 最近提交：2026-12-21
- license：**仓库无 LICENSE 文件，GitHub API 识别为无 license**；但 PyPI 包（v0.15.0）元数据标注 MIT。商用/内网部署前建议跟作者确认或按 PyPI 的 MIT 处理，注意合规风险。
- 一句话定位：把 mitmproxy 捕捉文件或浏览器 HAR 自动转成 OpenAPI 3.0 规范，"跑一遍应用就反推出 REST API"。
- 语言/形态：Python，pip 安装（`pip install mitmproxy2swagger`），也有 Docker 镜像；进了 Arch Linux 官方仓库。

### 用法（两种输入源）

**A. mitmproxy 捕捉**
1. `mitmweb` 起代理（默认 9999 端口），客户端配好代理后正常使用网站/应用；
2. mitmweb 里 File → Save 存成 flow 文件（`.mitm`）；
3. 第一遍：`mitmproxy2swagger -i flows.mitm -o spec.yaml -p https://api.example.com/v1`（`-p` 是 API 前缀，需从流量里观察得出）；
4. 工具在 spec 里生成 `x-path-templates:` 段，所有候选路径都带 `ignore:` 前缀；
5. 人工编辑 spec，去掉要保留路径的 `ignore:`，并把具体 ID 改成 `{id}` 形式的路径参数；
6. 第二遍跑同样命令（可加 `--examples` 带上请求/响应示例、`--headers` 带上 header），工具读取编辑结果并生成正式 endpoint 描述。

**B. 浏览器 HAR 导入**
- DevTools → Network → "Export HAR" 导出 `.har`，然后 `mitmproxy2swagger -i app.har -o spec.yaml -p <前缀>`，其余流程同上。文件格式自动探测（HAR 启发式 vs mitmproxy dump 启发式，可用环境变量 `MITMPROXY2SWAGGER_DEBUG` 看打分）。

### 生成质量 / schema 推断能力
- `swagger_util.py` 的 `value_to_schema` 递归把 JSON 值转成 OpenAPI schema（string/number/bool/object/array 基本类型推断）；
- `url_to_params` 从 URL 与路径模板提取 query/path 参数及其类型和 required；
- `path_template_to_endpoint_name` 用动词词表（add/create/delete/get/attach/...）启发式给 endpoint 起名（如 `POST /things/{id}/create` → "POST create thing by id"）；
- 支持 header 处理；`--examples` 会把真实请求/响应数据塞进 spec（**注意泄露**：token、密码、个人信息——README 明确警告）。

### 局限（内网使用要注意）
- **两遍法 + 人工清理是设计内的一环**：第一遍只列路径（全 ignore），必须手编 spec 才出正式文档。对端点多的站点，清理工作量不小；路径参数化（`/users/123` → `/users/{id}`）也基本靠手。
- **merge 机制**：可对同一 spec 反复跑多次捕捉，新数据"安全合并"进来；但**不会覆盖已存在的 endpoint 描述**——想更新某端点需先手动删掉再跑第二遍。增量迭代略别扭但可接受。
- 只能看见"实际被调用过"的端点：前端没触达的接口不会出现；分支/错误路径（非 2xx 响应样本）覆盖取决于操作覆盖度。
- 输出 OpenAPI **3.0**（不是 3.1）；参数枚举、字段含义、description 基本没有——这些正是后续 LLM 清洗可以补的。
- 不做敏感信息脱敏（`--examples`/`--headers` 原样带入）。

### 成熟度：**可用（成熟）**。2022 年 HN 首发（691 分），4 年持续维护，社区验证充分（大量教程、安全公司用它做移动 App API 逆向）。
### 内网适配度：**高**。本质就是"捕获流量→spec"，对内网 HTML 站点的 XHR 完全适用；HTTPS 需处理代理证书（见 mitmproxy 节）。

---

## 2. mitmproxy（采集层基座）

- GitHub：https://github.com/mitmproxy/mitmproxy
- star：48,201；最近提交：2026-12-29（几乎天天有提交）
- license：MIT；形态：Python，pip/brew/二进制安装。
- 一句话定位：TLS 可解密的交互式 HTTP(S) 拦截代理，是整个"流量反推 API"生态的采集标准件。

### 无人值守采集内网页面流量的几种方式
- **mitmdump（headless 模式）**：命令行非交互运行，适合无人值守。配 `--set hardump=capture.har` 即可边捕边写 HAR（内置 `savehar` addon，2023 年 PR #6252/#6368 合入主线，`mitmproxy/addons/savehar.py`）。
  - 采集中持续写入：`mitmdump --set hardump=capture.har`
  - 事后转换已存的 flow：`mitmdump -n -r flows.mitm --set hardump=capture.har`（`-n` 不起服务器，纯离线回放转换）
  - 交互式控制台里也有 `:save.har @all flows.har` 命令
  - 文件名以 `.zhar` 结尾会自动 gzip 压缩
- **模式**：regular（显式代理）、upstream（串联上游代理，适合内网已有出口代理的环境）、reverse（反向代理，可直接指到内网站点后端）、transparent（透明网关）。
- **脚本化**：`mitmdump -s script.py` 加载 addon，可以写过滤/自动点击触发逻辑（配合 Playwright 之类驱动浏览器，即可全自动遍历内网站点）。
- **HTTPS**：内网站点是 HTTPS 时需在采集机/浏览器信任 mitmproxy 的 CA 证书（`~/.mitmproxy/mitmproxy-ca-cert.pem`）。内网自签证书站点还要处理上游证书校验（`--ssl-insecure` 类选项）。
- 另有 `import_har` 能力（HAR 也能导回 mitmproxy 生态）。

### 成熟度：**非常成熟**（mitmproxy 是安全测试行业标准工具，10+ 年历史）。
### 内网适配度：**极高**——但注意它只是采集层，本身不产 OpenAPI；产 spec 靠 mitmproxy2swagger 等下游。纯前端页面场景下，"DevTools 导出 HAR" 往往比搭代理更省事，两者输出格式互通。

---

## 3. HAR → OpenAPI 工具横向盘点

### 3.1 jonluca/har-to-openapi（库/CLI 双形态，最工程化的活跃库）

- GitHub：https://github.com/jonluca/har-to-openapi
- star：140；最近提交：2026-12-17（v3.0.2 发版）；license：MIT；语言 TypeScript。
- 一句话定位：把 HAR 对象转成 OpenAPI spec 的 npm 库（`generateSpec()`）+ CLI，OpenAPI 3.0/3.1 双支持。
- 细节：
  - npm 周下载 ~28,600，被 openapi-autospec 等下游依赖；
  - 232 个测试通过，v3.0.1 修了大量数据保真问题（URL 过滤、重复路径斜杠、无效状态码、form body 解析、敏感信息 redaction 回调）——**有 redaction 机制**，比 mitmproxy2swagger 注重脱敏；
  - schema 推断用 **quicktype-core**（见第 6 节），v3.0.0 起支持 OpenAPI 3.1；
  - 库形态意味着可以嵌入自己的管道（Node 侧）。
- 成熟度：**可用**（小 star 但工程质量高、发版勤、下载量大）。
- 内网适配度：**高**——内网站点在浏览器里点一遍导出 HAR，`npx` 即可用；也是自建"发现→归类→成文"管道时最合适的底层库。

### 3.2 Adawg4/openapi-autospec（"边浏览边生成"代理）

- GitHub：https://github.com/Adawg4/openapi-autospec
- star：661；最近提交：**2024-05-04（已停滞约 20 个月）**；license：**未标注**（GitHub API license 为空，使用需注意）；语言 JavaScript。
- 一句话定位：本地代理服务器，浏览器流量经过它就自动生成该站点的 API spec（内部用 har-to-openapi 库做转换）。
- 成熟度：**弃更/半弃坑**——思路优秀（零操作、被动发现），但无人维护且无 license。
- 内网适配度：中。思路值得抄；直接部署有 license 与停滞风险。

### 3.3 dcarr178/har2openapi（老牌始祖）

- GitHub：https://github.com/dcarr178/har2openapi
- star：160；创建 2020-05；license：**未标注**；JS/TS；9 个 open issues。
- 一句话定位：最早的一批"多个 HAR 文件 → OpenAPI 文档"工具，需要复制 config.json.template 配置，node index.js 运行。
- 成熟度：**老化/弃坑**（jonluca 的项目 README 自述是"loosely based on har2openapi, but cleaned up"——被后来者取代）。
- 内网适配度：低，直接用 jonluca/har-to-openapi 即可。

### 3.4 其他小工具（均为玩具量级，列出备查）

| 工具 | star | 状态/license | 备注 |
|---|---|---|---|
| VTX-Labs/har2api | 2 | MIT，2026-06 创建 | 离线零依赖 HAR → OpenAPI 3.1 + Postman + curl；太新太小 |
| nloadholtes/har-to-openapi（Python 版） | 2 | MIT | README 自述"ChatGPT 生成的骨架+手改"，玩具 |
| tsilvs/har2oapi | 1 | Other，2025-08 | jonluca 库的 CLI 包装，未完成 |
| Mersbyte/har2sdk | 10 | MIT，pushed 2026-12-23 | 见第 5 节（含 LLM 步骤） |
| GSK-F/har-mcp | 0 | MIT，2026-07 | HAR 分析 MCP server：端点提取/GraphQL 检测/秘钥狩猎/OpenAPI 导出；玩具但方向对路（agent 直接吃 HAR） |

---

## 4. CNCF APIClarity（openclarity/apiclarity）

- GitHub：https://github.com/openclarity/apiclarity
- star：573；license：Apache-2.0；**状态：ARCHIVED（已归档）**；创建 2021-09，Cisco/Outshift 出品，OpenClarity 平台的 API 安全模块。
- 一句话定位："API 界的 Wireshark"——在 Kubernetes 环境里通过 Service Mesh / 网关插件 / eBPF tap 捕获全量 API 流量，重建 OpenAPI 规范，并检测 Shadow（未文档化）/ Zombie（已废弃）API。
- 架构事实（来自其文档/DeepWiki）：
  - 流量来源 7 种，三类：**API 网关插件（Kong、Tyk）、Service Mesh 集成（Istio、Kuma）、其他（tap/eBPF、OpenTelemetry、外部源）**；
  - 后端 `handleHTTPTrace` 管道：telemetry 归一化 → API 发现 → spec 学习 → 事件持久化 → 安全模块；
  - 核心卖点是 API 安全（shadow/zombie API、spec 漂移），spec 重建是副产品。
- **是否适合本场景：不适合。**
  1. 部署前提是 k8s + Istio/Kuma service mesh 或 Kong/Tyk 网关——内网一个普通 HTML 网站不在这个形态里，得为此改造基础设施，本末倒置；
  2. eBPF tap 也面向集群内东西向流量，不是"浏览器→内网站点"的南北向客户端视角；
  3. **项目已归档，停止维护**——即使场景匹配也不该新采用。
- 成熟度：**弃坑（archived）**。跳过。
- 唯一可借鉴点：它的"多观测样本合并学习 spec + shadow API 概念"（实际调用了但文档没有的接口=shadow），和我们的目标语义一致，术语可复用。

---

## 5. LLM 增强版（用 LLM 从流量生成/清洗 spec）

### 5.1 Redocly CLI `generate-spec`（最成熟的"流量+AI"方案）

- GitHub：https://github.com/Redocly/redocly-cli（`generate-spec` 是其中一个命令）
- star：1,570；最近提交：2026-12-10（30 天 179 commits）；license：MIT；2026-09-14 官方博客发布该功能。
- 一句话定位：`redocly generate-spec` 读录制的 HTTP 流量（**HAR / Kong 日志 / Nginx/Apache JSON 日志 / NDJSON**，单文件或整目录），确定性推断 OpenAPI 3.2（可 `--openapi-version 3.1`），可选 `--with-ai` 逐端点 LLM 精修。
- 工作原理（官方文档）：
  - **基线纯确定性、无模型参与**，亚秒级输出：标识符样式的路径段自动变成命名路径参数；请求/响应 schema 跨所有观测合并；重复出现的对象结构抽取为 `components/schemas`；格式一致的字符串值给出 `format`/`enum` 提示——这正是 mitmproxy2swagger 缺的"合并去重"能力；
  - `--with-ai`：**一次只送一个 operation 给模型，所有改动 grounded 在真实观测数据上并验证输出**——避免"从源码猜 API"式幻觉；
  - 官方明确定位："OpenAPI 描述就是 AI agent 学会调用 API 的合同"——与本项目"给 agent 生成可调用工具"的目标完全同频。
- 注意：`--with-ai` 需配置 AI provider（可能外呼云端 API；内网/合规敏感时只用确定性基线即可，脱敏后拿基线 spec 给本地 LLM 清洗也行）。命令标注 **experimental**，flag 可能变化。
- 成熟度：**可用**（实验性命令 + 成熟 CLI 主体 + 商业公司全职维护）。
- 内网适配度：**极高**——是目前质量上限最高的方案：HAR 直吃、schema 合并、可 LLM 精修、还能用同一 CLI lint/bundle 生成的 spec。

### 5.2 vivekbhange/api-reverse-skill（Claude Code 技能包，玩具但思路完全对口）

- GitHub：https://github.com/vivekbhange/api-reverse-skill
- star：1；创建 2026-11-07；license：MIT；Python；7 个 Claude Code skills + 3 个 agents。
- 一句话定位：Claude Code 插件包——"把任何无文档 API 从 HAR 变成 OpenAPI 3.0.3 spec + 类型化 TS/Python SDK + mock server + 契约测试"，**先脱敏**（token/cookie/key/邮箱/手机号），再逐样本推断 spec，并输出报告标注每个端点由几个请求支撑、哪些推断不可靠。
- 成熟度：**玩具**（1 star、单人、极新）。但其"脱敏→推断→置信度报告→生成 SDK"的 agent 流水线设计，正是本项目想要的全链路形态，值得抄流程不抄代码。

### 5.3 Mersbyte/har2sdk（HAR → 类型化 client，含可选 Claude 命名步骤）

- GitHub：https://github.com/Mersbyte/har2sdk
- star：10；pushed 2026-12-23（活跃）；license：MIT；TS。
- 一句话定位：`npx har2sdk capture.har` 一条命令把 HAR 变成 typed TS client + OpenAPI 3.1 + mock server，支持 REST/GraphQL/JSON-RPC/tRPC；本地确定性运行、不上传捕捉数据；可选步骤用 Claude 给端点起名（敏感值先替换成 `<redacted>` 再给模型看）；带 MCP。
- 成熟度：**早期但可用**（新项目、单维护者、有 CI）。内网适配度：高——直接产出"agent 可调用的 client"，比裸 spec 更进一步；风险是太新。

### 5.4 其他 LLM 方向信号

- GSK-F/har-mcp（0★）：MCP server 让 agent 直接分析 HAR（"Generate OpenAPI from this capture"），方向对、量级太小。
- 独立搜索未发现其他有规模的"LLM 从流量生成 spec"开源项目——该方向目前就是 Redocly（大厂工程化）+ 一批 agent 技能包（小作坊）两条线。
- 实操建议：**确定性工具出基线 + 本地/可控 LLM 做清洗**（起 operationId、写 summary/description、标注认证方式、把 `ignore:` 清理自动化）是当前最优解，正好能被 Alma/agent 工作流承接。

---

## 6. Schema 推断库（从 JSON 样本推断 JSON Schema）

### 6.1 wolverdude/GenSON（Python）

- GitHub：https://github.com/wolverdude/GenSON
- star：743；最近提交：2026-07-06（v1.4.0）；license：MIT；2014 年创建，12 年历史。
- 一句话定位：Python JSON Schema 生成器，核心特长是**合并**——喂多个 JSON 对象，产出能同时验证它们全部的单一 schema（增量学习：多样本自动区分 required/optional 字段）。
- 数据：PyPI 月下载 ~2,050 万，事实上的 Python 标准。
- 用法：`SchemaBuilder().add_object(x)` 反复喂响应样本 → `to_schema()`。
- 成熟度：**非常成熟**。内网适配度：高——自建 Python 采集/推断管道时的 schema 层标准件（上面 byconn 等自研项目也是拿 genson 做 API 发现的 schema 层）。

### 6.2 glideapps/quicktype（TS，多语言输出）

- GitHub：https://github.com/glideapps/quicktype
- star：13,924；license：Apache-2.0；活跃。
- 一句话定位：从 JSON/JSON Schema/GraphQL 样本推断类型并生成 35+ 语言的模型+序列化代码；**jonluca/har-to-openapi 内部就用 quicktype-core 做 schema 推断**。
- 成熟度：**非常成熟**。内网适配度：高——从样本直接到 agent 工具的类型层（Python/Zod/TS 等），且有 MCP 接口可挂给 agent。

### 6.3 swagger-infer 及同类（结论：弃坑）

- 任务清单里提到的 `swagger-infer`：GitHub 上 `aekasitt/swagger-infer` **已 404（仓库不存在/已删）**，视为弃坑。
- 搜到的同类替代均死亡：`json-to-swagger`（2020 年最后更新）、`json2swagger`（2017）、`venmo/swaggergenerator`（2016，月下载 25）。
- 结论：Python 侧用 **genson**，TS 侧用 **quicktype(-core)**，不必再找别的。

---

## 7. 隐藏彩蛋：AndrewWalsh 系（浏览器实时生成）

### 7.1 AndrewWalsh/openapi-devtools

- GitHub：https://github.com/AndrewWalsh/openapi-devtools
- star：~4,300（各快照 4,295–4,305）；license：MIT；Chrome Web Store 4k 用户；最后实质更新约 2026 年中（数据源有分歧），README 已宣布由继任者 **Demystify** 接棒（"rewritten from scratch"）。
- 一句话定位：Chrome/Firefox DevTools 扩展——开着 OpenAPI 标签页正常使用网站，**实时**把网络请求合并成 OpenAPI 3.1 spec；点一下路径段即可把 `/posts/1`、`/posts/2` 参数化合并成 `/posts/{param1}`；本地算法、不发任何请求。
- 成熟度：**可用（维护收尾中）**。内网适配度：**极高**——对"内网 HTML 网站 + 前端调隐藏 API"这是摩擦最小的入口：装个扩展、把内网站点各功能点一遍，spec 直接下载。还自带"点击合并路径参数"这种交互式清理，正好补 mitmproxy2swagger 的手工短板。

### 7.2 AndrewWalsh/demystify（继任者，全家桶）

- GitHub：https://github.com/AndrewWalsh/demystify
- star：~122–130；license：MIT；TS；2026 年仍有更新（增长数据到 2026-08）。
- 一句话定位：openapi-devtools 的重写版全家桶——桌面 app（内置代理，可抓浏览器外流量）、浏览器扩展（按 tab 自动记录）、CLI（直接吃 HAR 文件）、npm 库（可嵌中间件）。**自动识别路径参数**（无需手动合并）；spec 反映多状态码、多 mime type 下观测到的 headers/bodies/query/path params/cookies；支持 GraphQL；内置 API client 可生成 curl。
- 成熟度：**早期可用**（star 少但作者有 openapi-devtools 的成功履历，Firefox/Chrome 商店均已上架）。
- 内网适配度：高——一个项目覆盖"扩展实时看 + 桌面代理采集 + CLI 批量转 HAR"三种形态，值得试用。

---

## 8. 落地路径建议（针对内网 HTML 网站）

1. **第一步（半小时见效）**：Chrome DevTools → Network → 勾 Preserve log → Fetch/XHR 过滤 → 把内网站点所有功能点一遍 → Export HAR (sanitized)。
2. **第二步（出基线 spec）**：
   - 首选 `redocly generate-spec app.har -o openapi.yaml`（3.1/3.2、schema 合并、组件抽取）；
   - 或 `mitmproxy2swagger -i app.har -o spec.yaml -p <前缀>` 两遍法（3.0、社区教程多）。
3. **第三步（清理/归类备注）**：把基线 spec + 脱敏样本交给 LLM agent：删 ignore、参数化路径、起 operationId、写中文 description、标注认证头/cookie。api-reverse-skill 的"置信度报告"思路可抄（每端点标几个样本支撑）。
4. **第四步（无人值守补充采集）**：mitmdump 代理 + 浏览器自动化遍历，`--set hardump=` 滚动出新 HAR，重复 2-3 步增量合并（mitmproxy2swagger 支持反复 merge；redocly 支持整目录多文件）。
5. **第五步（生成 agent 工具）**：spec → openapi-generator / quicktype / har2sdk 产出 typed client，或直接挂 MCP。

风险与注意：
- spec 里的 `--examples`/`--headers` 可能带入 token/cookie/内网敏感数据，LLM 清洗前必须先脱敏（jonluca 库和 api-reverse-skill 有现成 redaction 思路）；
- 只能发现"前端实际调过"的接口，覆盖度取决于点页面的遍历广度；
- mitmproxy2swagger 仓库 license 缺失、openapi-autospec 无 license 且停更——这两者若要深度二次分发需谨慎；
- APIClarity 已归档，勿采用。
