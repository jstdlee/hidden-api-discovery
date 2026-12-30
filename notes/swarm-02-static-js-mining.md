# Swarm-02｜静态分析网页前端资源（JS bundle / source map / HTML）自动提取隐藏 API 端点 —— 开源工具调研

- 调研日期：2026-12-30
- 数据来源：`magpie tool web_search` / `magpie tool web_fetch` / GitHub REST API（star、pushed_at、license 为查询时快照；GitHub 匿名 API 60 次/小时后限流，少量仓库元数据取自搜索结果里的 GitHub 快照）
- 目标场景（用户 D）：**内网网站**，没有公开 REST 文档，前端 JS 里硬编码大量后台 API 路径（XHR/fetch、API base URL、甚至内嵌 swagger/openapi JSON）。要 **静态挖掘 → 归类备注 → 变成 REST/CLI 给 agent 复用**，优先现成开源。
- 重要前提：内网场景 = **有授权、只读、不能靠公网数据源**。这一点直接砍掉一半"攻防圈"工具的价值（见 §1.3）。

---

## 0. 结论先行（TL;DR）

| 需求 | 首选 | 备选 | 理由 |
|---|---|---|---|
| 抓取 + 从 JS 里挖端点 | **katana**（`-jc -jsl -headless`） | 自写 crawler + jsluice | 唯一"爬虫+JS 解析+OpenAPI 解析"一体化，18k star、日更、MIT |
| 纯 JS 静态分析（AST） | **jsluice** | GoLinkFinder（正则，快但浅） | 唯一基于 tree-sitter 的"按用法提取"工具，输出 JSONL 带 method/headers/queryParams/bodyParams/source |
| 输出结构化（REST 参数、调用点上下文、OpenAPI） | **js-recon**（唯一能输出 OpenAPI v3 + Postman 的） | katana JSONL + 自写后处理 | 把"裸 URL 列表"变成可被 agent 直接调用的 OpenAPI/Postman，正是 用户的终点需求 |
| source map 还原源码 | **denandz/sourcemapper** | olofmagn/sourcemapper（还原+扫描一体） | 1.5k star，2026-07 仍在维护，支持 URL/dir/内联 data: map |
| swagger/openapi 泄漏路径探测 | **nuclei 模板 `http/exposures/apis/swagger-api.yaml`** | autoswagger / swagger-hack / afrog poc | 59 条路径一条命令跑完；katana 本身也会解析发现的 OpenAPI spec |
| LLM 辅助（2025-2026） | **js-recon**（内置 MCP / 规则+AST，可选 LLM 侧接） | maverick0o0/E2R（Burp 插件 + AI 重建请求） | 真正成熟的基本没有；LLM 目前是"锦上添花"，不是主力 |

**一句话选型**：`katana(-jc -jsl) 抓取` → `jsluice urls -S` 精细提取 → `js-recon --openapi` 结构化 → `nuclei swagger 模板` 补漏。全部离线可跑、MIT/BSD、内网可用。**不需要** gau/waybackurls（公网历史存档，内网无数据）。

---

## 1. 核查点 1：katana 与 ProjectDiscovery 生态在内网场景的适配

### 1.1 projectdiscovery/katana
- GitHub：https://github.com/projectdiscovery/katana
- star：**18,072**（forks 1,291）｜license：**MIT**｜语言 Go
- 创建 2021-01-02，最近提交 **2026-12-29**（pushed_at，几乎日更），open issues 23 → **高度活跃，生产可用**
- 最新版本：**v1.9.0**（2026-12-02 发布）；中间 v1.6.0（2026-05-04）
- 定位：下一代爬虫/蜘蛛框架，标准模式 + headless 模式（Chrome）
- 与本次场景相关的关键能力（来自 README + v1.6/v1.9 release notes）：
  - `-jc / -js-crawl`：解析 JS 文件里的 endpoint（XHR/fetch 路径）
  - `-jsl / -jsluice`：用 jsluice 做 JS 解析（内存占用高）。**注意：v1.6.0 起 jsluice 已改为 cgo-free（PR #1570），PR #1587 更是把 go-tree-sitter/jsluice 换成纯 Go 的 dop251/goja 解析器**，抽取字符串字面量、fetch、window.open、location 赋值、jQuery ajax、XHR，并有正则兜底。→ 好处是免 CGO 好部署；**代价是 jsluice 原生那套 method/headers/bodyParams 富字段可能不再完整**，需要富上下文时仍应用原版 jsluice 单跑（见 §5）
  - **OpenAPI / Swagger spec 解析**：爬取中发现的 spec 会被解析出 GET endpoints（新增能力，正对用户的口味）
  - WSDL 解析、WebSocket endpoint 发现（`ws://`/`wss://`）
  - `-headless`：SPA 渲染后再抽；`-no-sandbox` 容器内用；`-hl` / headless traffic export（v1.9.0）、`-max-scroll-steps` 处理懒加载
  - `-fx / -form-extraction`：输出 form/input/textarea/select
  - `-kf / -known-files`：robots.txt / sitemap.xml
  - 输出：STDOUT / FILE / `-jsonl`（每条一个 JSON 记录，便于 jq 后处理）；`-f`/`-fs` 自定义字段提取
  - scope 控制：`-fs`（field scope，如 `rdn` 域名）、`-cs`（crawl scope）、`-cos`（crawl out scope）、`-ns`（no scope）
  - 限速：`-rl`、`-c`、`-p`、`-d` 深度（默认 3）、per-domain page budget、per-host 自适应退避（v1.6.0）
  - 自动表单填充（`-aff`，实验性）、v1.9.0 按语义字段类型填充
  - v1.9.0 还加了 **AI decider**（"typed crawl questions"）—— 内网离线场景基本用不上，可忽略
- 成熟度：**可用（生产级）**
- 内网适配度：**高**。标准模式走纯 Go http，无需 Chrome；`-headless` 需要本地 Chrome（内网离线容器要预装 chromium + `-no-sandbox`）。不需要任何外网数据源。唯一注意：默认行为是"主动发包爬取"，内网只读场景建议 `-rl 20 -c 10 -d 3 -timeout 10`，并明确 scope（`-fs rdn`），避免爬到无关内网主机。
- 典型命令（内网）：
  ```bash
  katana -u http://intranet.corp/ -jc -jsl -jsonl -d 3 -kf all -rl 20 -c 10 -fs rdn -o katana.jsonl
  katana -u http://intranet.corp/ -headless -no-sandbox -jc -jsonl -o katana-hl.jsonl   # SPA
  ```

### 1.2 nuclei（模板化的泄漏/暴露探测）
- GitHub：https://github.com/projectdiscovery/nuclei
- star：**34,131**（forks 4,127）｜license：**MIT**｜最近提交 **2026-12-29** → **活跃，生产级**
- 定位：模板驱动的扫描器（YAML DSL）。在本次场景里**只做"路径探针"**（swagger/openapi/api-docs/actuator 等固定路径），不做漏洞利用。
- 内网适配度：**中高**。模板库默认面向公网，跑全量模板对内网只读场景是"杀鸡用牛刀 + 噪声大"。**正确用法是只跑 exposures/apis 这几个 info 级模板**：
  ```bash
  nuclei -u http://intranet.corp/ -t http/exposures/apis/ -severity info -rl 20 -c 10
  ```
- 相关模板（已核实存在）：`http/exposures/apis/swagger-api.yaml`（`severity: info`，`max-request: 59`，tags: exposure,api,swagger,discovery）；社区 2025-10 曾提 PR 想加 Swagger/OpenAPI/GraphQL inventory 模板（#13442），被官方以"已有 swagger-api.yaml / openapi 模板"驳回 → 说明现有覆盖已够。

### 1.3 其他 PD / 公网工具：内网场景基本无用
| 工具 | star | license | 最近提交 | 内网适配 | 结论 |
|---|---|---|---|---|---|
| **projectdiscovery/httpx** | 10,804 | MIT | 2026-12-29 | 高（探活、`-path /swagger.json` 批量探路径、`-mc 200`） | **有用**：`cat hosts | httpx -path /swagger.json,/openapi.json,/api-docs -mc 200` |
| **lc/gau** | 5,230 | MIT | 2026-10-12 | **低**：只查 AlienVault OTX / Wayback / Common Crawl 的**公网历史 URL** | 内网无历史存档 → **弃** |
| **tomnomnom/waybackurls** | 4,631 | **无 license**（注意合规） | 2024-05-01 | **低**：同上，纯 Wayback | 内网**弃** |
| **xnl-h4ck3r/waymore** | 2,840 | MIT | 2026-06/12 | **低**：Wayback+CommonCrawl+OTX+URLScan+VT | 内网**弃**（但它的"下载历史响应再搜"思路可借鉴） |
| **projectdiscovery/notify** | 1,634 | MIT | 2026-12-29 | 无关（结果推送） | 与本次无关 |
| **assetnote/kiterunner** | 3,335 | **AGPL-3.0** | 2026-07-10 | 中：按 Swagger 语料库生成的 API 路由字典做 bruteforce，带 context 输出（method/param） | **可选备选**：字典来自公网 Swagger 语料，对内网命名习惯不一定命中；AGPL 需注意 |

> 结论：**gau / waybackurls / waymore 这一整类"历史存档被动收集"工具在内网场景 100% 无效**，这是选型时最容易被"攻防流程模板"误导的坑。内网只能"主动爬 + 静态分析 + 固定路径探测"。

---

## 2. 核查点 2：JS 端点提取类四件套

### 2.1 BishopFox/jsluice（重点，用户的"归类备注"关键工具）
- GitHub：https://github.com/BishopFox/jsluice
- star：**2,015**（forks 163）｜license：**MIT**｜语言 Go
- 创建 2023-03-14，**最近提交 2024-05-22**（pushed_at）→ **约 1.5 年未更新**，但 issues 仅 9 个、无 archived。**成熟度：可用但维护停滞（"能用，别指望新特性"）**。Go module 生态里仍有 19 个 module 依赖它（pkg.go.dev 快照）。
- 定位：**专为 JS 里的 URL / 路径 / secret 提取而设计**，用 `go-tree-sitter` 解析 AST，**按"用法"而不是"长相"提取**（这也是它跟 LinkFinder 的本质区别）
- 能识别的位置（README 明确列出）：
  - 赋值给 `document.location` / `val.href` / `val.src`
  - 调用 `location.replace`、`window.open`、`fetch`
  - `XMLHttpRequest` 的使用
  - jQuery `$.get` / `$.post` / `$.ajax`
  - 任何"看起来像 URL"的字符串字面量（可用 `-I/--ignore-strings` 关掉）
- 5 个模式：`urls` / `secrets` / `tree` / `query`（跑自定义 tree-sitter 查询）/ `format`
- 输出：**JSONL**（一行一个 JSON 对象）
- CLI 关键 flag：`-I` 忽略字符串字面量；`-R/--resolve-paths <baseURL>` 解析相对路径；`-S/--include-source` 附带命中处的**原始 JS 源码片段**（= 调用点上下文！）；`-P/--placeholder` 替换动态表达式的占位符（默认 `EXPR`）；`-p/--patterns` 自定义 secret 正则；支持 stdin（一行一个文件）、支持直接给 http(s) URL 抓远端文件、**支持 WARC 文件**（离线归档分析很有用）
- **输出结构（详见 §5.1）** —— 这是本次调研里最贴合"归类备注"的结构化输出
- 内网适配度：**高**。单二进制、纯离线、可指向内网 http URL 或本地文件。**杀鸡用牛刀？不，这正是刀**。
- 局限：不做爬取（要自己喂 JS 文件列表）、不解析 source map、不输出 OpenAPI、1.5 年没提交（tree-sitter 语法覆盖可能落后于 2026 年的新语法如 decorators/using）。

### 2.2 GerbenJavado/LinkFinder
- GitHub：https://github.com/GerbenJavado/LinkFinder
- star：**4,492**（forks 667）｜license：**MIT**｜语言 Python
- 创建 2017-06-09，**最近提交 2024-04-13**，open issues 53 → **成熟度：可用但老化（7 年历史脚本，issue 积压）**
- 定位：Python 脚本，正则 + jsbeautifier 从 JS 里找 endpoint（`-d` 去重、`-r` 正则、`--domain` 过滤、输出 txt 列表）
- 输出：**纯文本 URL 列表**（无 method/参数/上下文）→ 需要自己再结构化
- 内网适配度：**中**。能跑，但相比 jsluice 是"正则瞎猜"，误报高、无上下文；只在"想快速拿个 URL 清单"时有价值。

### 2.3 m4ll0k/SecretFinder
- GitHub：https://github.com/m4ll0k/SecretFinder
- star：**2,586**（forks 441）｜license：**GPL-3.0**（注意：GPL 传染性，若把它的代码并入内部工具需评估）
- 创建 2020-06-08，**最近提交 2024-05-26**，open issues 49 → **成熟度：可用但老化**
- 定位：**找敏感数据**（apikey / token / JWT / AWS key），不是找 endpoint；支持 `-e` 输入、`-g` 直接抓 URL、`-r` 正则、`-o` 输出
- 输出：带颜色的终端文本 / 文件（非结构化）
- 内网适配度：**中**。本次主目标是"端点"，SecretFinder 只是**附带**（内网里如果 JS 里硬编码了内部 token/baseURL 也值得记一笔）。jsluice 的 `secrets` 模式可替代，且输出是 JSON。

### 2.4 0xsha/GoLinkFinder
- GitHub：https://github.com/0xsha/GoLinkFinder
- star：**389**（forks 56）｜license：**MIT**｜语言 Go
- 创建 2020-01-30，**最近提交 2024-11-10**，open issues 1 → **成熟度：可用（小工具，够用即止）**
- 定位："fast and minimal JS endpoint extractor"：给一个 URL，抓 HTML → 抓其中的 JS → 正则提取 endpoint。支持 `-u`、`-o json/txt`、`-c`（cookie/header）、`-depth`
- 输出：txt 或 **JSON**（但只有 URL 字段，无 method/参数）
- 内网适配度：**中高**。单二进制、能直接吃内网 URL（含自定义 header/cookie，内网常要带登录态）。功能 = "katana -jc 的极简版"，价值在于**极简、无依赖、可嵌进脚本**。

### 2.5 补充候选（同样值得放进候选池）
| 工具 | star | license | 最近提交 | 定位 | 内网适配 |
|---|---|---|---|---|---|
| **xnl-h4ck3r/xnLinkFinder** | 1,608 | **无 license**（注意） | 2026-03-08 | Python，抓 JS→找 endpoint+参数+secret，还能**为特定目标生成专属字典**，支持 `-d` 域名范围、`-sf` 过滤、输出 txt | 中高（活跃，但无 license，合规上别二次分发） |
| **xnl-h4ck3r/GAP-Burp-Extension** | 1,541 | — | — | Burp 插件版同能力（浏览器手动看页面时顺手抓） | 低（需要 Burp 代理内网流量） |
| **js-recon/js-recon** | 31–34 | MIT | 2026-12-28 | **见 §5.2，结构化能力最强** | 高 |

---

## 3. 核查点 3：source map 泄漏利用（`.map` 还原源码 → 再提 API）

### 3.1 为什么关键
现代 SPA（webpack/vite/Next.js）的 minified bundle 里，**动态拼接的 URL 会被混淆到难以静态还原**；但一旦 `.js.map` 泄漏，`sourcesContent` 里存着**原始未压缩 TypeScript/JS 源码**（含注释、完整 API client、base URL 常量、甚至内网域名/环境变量），提取 API 的准确率从"猜"变成"读源码"。
- `.map` 特征：后缀 `.js.map`；JS 末尾有 `//# sourceMappingURL=xxx.js.map`；或响应头 `SourceMap:` / `X-SourceMap:`
- 常见泄漏路径：`/static/js/main.<hash>.js.map`、`/assets/index-<hash>.js.map`、`/_next/static/chunks/*.js.map`、`/js/app.js.map`

### 3.2 denandz/sourcemapper（首选）
- GitHub：https://github.com/denandz/sourcemapper
- star：**1,478**（forks 146）｜license：**BSD-3-Clause**｜语言 Go
- 创建 2018-09-07，**最近提交 2026-07-24**（2026 年还加了 `-dir` 批量模式）→ **成熟度：可用（老牌但仍在维护，零第三方依赖）**
- 能力：解析 source map（v3），按 map 里的路径**重建原始源码目录树**；支持
  - `-url`（远端 .map URL）/ `-jsurl`（给 .js 自动跟 sourceMappingURL）/ `-dir`（递归本地目录）/ stdin
  - 内联 `data:` 映射
  - `-header`（可多次，带 Cookie/Authorization —— **内网要登录态时必需**）、`-insecure`、`-proxy`、`-output`
  - 安全加固：拒绝读取远端 map 指向的本地路径
- 定位：只做"还原源码"，不做端点提取 → **还原后把目录喂给 jsluice / js-recon / semgrep**
- 内网适配度：**高**（单二进制、`-insecure` 处理内网自签证书、`-header` 处理登录态）

### 3.3 其他 sourcemap 工具
| 工具 | star | license | 最近提交 | 说明 | 成熟度/适配 |
|---|---|---|---|---|---|
| **olofmagn/sourcemapper** | 2 | MIT | 2026-08-16 | Python：**还原源码树 + 用 80 条规则扫描 endpoints/URLs/routes/env/secrets**（一步到位，正是 用户的流程） | **玩具级**（个人项目、2 star），但**思路值得抄**：`python3 sourcemapper.py <map-url> -o app_src` |
| **SunHuawei/SourceDetector** | 660 | MIT | 2026-09-10 | Chrome 扩展：访问页面时自动发现 sourcemap，一键 Download All 还原源码（中文社区常用） | 可用；**手动交互型**，不适合自动化，适合"先人工确认内网站点有没有 map" |
| **rarecoil/unwebpack-sourcemap** | 543 | MIT | **已 ARCHIVED（2022-04-15 作者声明弃坑）** | 老牌 Python webpack sourcemap 还原 | **弃坑**，别用 |
| **insightglacier/SourceMapX** | 65 | MIT | 2021-02-28 | 由 unwebpack-sourcemap 改的批量版（`-m R -d urls.txt`） | 玩具/老化 |
| **anhnmt/sourcemapper** | 5 | BSD-3 | 2026-03-29 | denandz 的 fork：加 worker pool、并发、优先级选源、stdin pipeline | 玩具但思路好（性能向） |
| **restaadiputra/sourcemap-extractor** | 9 | — | 2019 | unwebpack 的简化版 | 弃坑 |

### 3.4 有 sourcemap 时的提取方法（推荐流水线）
1. `katana -u http://intranet/ -jc -jsonl` 拿到所有 JS URL，或直接 `curl` HTML 提取 `<script src>`
2. 对每个 JS：取尾部 `sourceMappingURL` 或试 `URL + ".map"`；存在则 `sourcemapper -jsurl http://intranet/static/js/main.abc.js -output ./src -insecure -header "Cookie: ..."`
3. 对还原出来的 `./src` 目录：`find ./src -name '*.ts' -o -name '*.js' | jsluice urls -S -I -R http://intranet/ | jq` （**`-I` 在源码场景可以保留字符串字面量匹配，因为源码里 `'/api/v1/user/:id'` 这种常量很多**）
4. 同时 `jsluice secrets`（源码里常直接留 baseURL/token）
5. 还原后的源码还能看到 **axios 实例的 `baseURL` 常量** 和拦截器里的统一前缀 → 这是把"裸路径"拼成"完整 REST 调用"的关键信息（正则类工具抓不到）
6. 再喂 `js-recon` 或 `nuclei swagger 模板` 补漏

---

## 4. 核查点 4：swagger.json / openapi.json / api-docs 泄漏路径探测

### 4.1 nuclei 模板（首选，零成本）
`http/exposures/apis/swagger-api.yaml`（已核实内容）—— 一次 59 个路径，`severity: info`：
```
/v2/api-docs  /v1/api-docs  /api-docs  /swagger-ui/swagger-ui.js  /swagger/swagger-ui.js
/swagger-ui.js  /swagger/ui/swagger-ui.js  /swagger/ui/index  /swagger/index.html
/swagger-ui.html  /swagger/swagger-ui.html  /api/swagger-ui.html  /api-docs/swagger.json
/api-docs/swagger.yaml  /api_docs  /swagger.json  /swagger.yaml  /swagger/v1/swagger.json
/swagger/v1/swagger.yaml  /api/index.html  /api/doc  /api/docs/  /api/swagger.json
/api/swagger.yaml  /api/swagger.yml  /api/swagger/index.html  /api/swagger/swagger-ui.html
/api/api-docs/swagger.json  /api/api-docs/swagger.yaml  /api/swagger-ui/swagger.json
/api/swagger-ui/swagger.yaml  /api/apidocs/swagger.json  /api/apidocs/swagger.yaml
/api/swagger-ui/api-docs  /api/doc.json  ...
```
另加社区/文档里高频的补充路径（内网 Java/Spring 生态尤其常见）：
```
/openapi.json  /openapi.yaml  /v3/api-docs  /v3/api-docs/swagger-config
/jeecg-boot/v2/api-docs  /jeecg-boot/v3/api-docs      # 内网 jeecg 常见
/webjars/swagger-ui/index.html
/swagger-resources  /swagger-resources/configuration/ui
/actuator  /actuator/mappings  /actuator/swagger-ui   # Spring Boot actuator 也可能直接吐路由表
/graphql  /graphiql  /graphql/schema                  # 若有 GraphQL
/postman_collection.json  /.well-known/openapi.json
```
- 也可以不用 nuclei，直接：`cat hosts | httpx -path /swagger.json,/openapi.json,/v3/api-docs,/api-docs -mc 200 -json`

### 4.2 专用工具
| 工具 | star | license | 最近提交 | 定位 | 内网适配 |
|---|---|---|---|---|---|
| **intruder-io/autoswagger** | 1,958 | BSD-3-Clause | 2025-08-08 | 发现 OpenAPI/Swagger spec → 提取所有端点 → **测试未认证访问/PII/secret 泄露**，输出报告与统计 | **中**：后半段（自动打未授权）对"只读内网"是越权动作，**只用它的"发现 spec + 解析端点"前半段**。2025 年新工具，1.9k star，可用 |
| **jayus0821/swagger-hack** | 1,188 | — | 2021（老化） | 中文圈老工具：爬取 swagger 所有接口并自动发包测试（多进程、适配多版本 swagger、日志） | **中低**：同上，自动发包部分内网慎用；路径适配思路可参考 |
| **zan8in/afrog** | 4,510 | MIT | 2026-12-11 | 国产漏洞扫描器，poc 里含 `swagger-api-disclosure.yaml`（**分两轮**：r0 探 `/swagger-ui.html` 等 UI 页，r1 探 `/v2/api-docs`、`/v3/api-docs`、`/jeecg-boot/v2/api-docs` 等，并带 `;/v2/api-docs;.css` 这类**路径绕过变形**） | 中：poc 里的路径清单值得直接抄（比 nuclei 更偏国内框架） |
| **c0brabaghdad1/SDE** | 25 | — | 2021 | Perl 写的 Swagger 目录枚举（字典来自 Google dork 的真实泄露） | 玩具 |
| **shyam-chauhan/swagger_finder** | 4 | — | 2026-05 | Python，100+ 路径、多线程、**支持自签证书（内网 HTTPS 友好）**、重定向检测 | 玩具（但"支持自签证书"这点说明内网场景有人踩过坑） |
| **assetnote/kiterunner** | 3,335 | AGPL-3.0 | 2026-07-10 | 用 Swagger 语料生成的 API 路由字典做 bruteforce，输出带 method/params | 中（见 §1.3） |

### 4.3 关键提醒
- **别把"发现 spec"变成"扫漏洞"**：nuclei 只跑 `-severity info` 的 exposures 模板即可，autoswagger/swagger-hack/afrog 的"自动发包测试"部分在内网只读场景**应当关闭**。
- **katana 也能顺带解析发现的 OpenAPI spec**（README 明确列为 feature："OpenAPI / Swagger spec parsing (GET endpoints of discovered specs)"）→ 爬取时如果撞到 `/swagger.json`，端点会自动进结果。
- **内嵌在 JS 里的 swagger JSON**：如果 spec 被打包进 bundle（如 `const spec = {...}`），路径探测无效，需要 `jsluice query` 跑自定义 tree-sitter 查询或直接正则搜 `"openapi":` / `"swagger":`。

---

## 5. 核查点 5：把裸 URL 列表"结构化"的能力（**对用户的归类备注最关键**）

### 5.1 jsluice 输出结构（最详细，逐字段核实）

`jsluice urls` 输出 JSONL，每条记录：

| 字段 | 含义 | 示例 |
|---|---|---|
| `url` | 提取到的 URL/路径；**动态表达式被替换为占位符 `EXPR`**（可用 `-P` 改） | `"/api/users?id=EXPR&format=json"` |
| `queryParams` | **query 参数名数组**（自动从 URL 拆出） | `["id","format"]` |
| `bodyParams` | **请求体参数名数组**（从 `data:{...}`/`JSON.stringify({...})` 里抽） | `["postId"]` |
| `method` | HTTP 方法（能从 `fetch(...,{method})`、`$.ajax({method})` 等上下文里读到才给） | `"PUT"` / `"GET"` |
| `headers` | 请求头对象（同上，从调用点上下文抽） | `{"Content-Type":"application/json","x-backend":"prod"}` |
| `type` | **调用点类型**（= 上下文来源！） | `"fetch"` / `"$.ajax"` / `"locationAssignment"` / `"xhr"` / `"window.open"` / `"stringLiteral"` |
| `source` | 命中处的**原始 JS 源码片段**（需 `-S/--include-source`） | `"document.location = '../../guestbook.html'"` |
| `filename` | 来源文件 | `"jquery.js"` |

`jsluice secrets` 的 `Secret` 结构（源码 secret-matchers.go 核实）：
```go
type Secret struct {
    Kind     string   `json:"kind"`     // "aws" / "gcp" / "github" / "firebase" ...
    Data     any      `json:"data"`
    Filename string   `json:"filename,omitempty"`
    Severity Severity `json:"severity"` // info/low/medium/high
    Context  any      `json:"context"`
}
```
- **这对"归类备注"意味着什么**：
  - `type` + `method` + `source` 三件套 = **可以直接给每条端点打"这是什么类型的调用、带什么方法、在 JS 哪一行"的标签**，不用猜
  - `queryParams`/`bodyParams` 直接给出"这个 API 要传什么字段" → 可以生成 CLI 参数
  - `EXPR` 占位符天然标出 **REST 路径参数位置**（如 `/api/users/EXPR/profile` → 推断为 `/api/users/{id}/profile`）
  - 局限：**`EXPR` 不知道变量名**（静态分析的固有限制），所以"`EXPR` 到底叫什么"需要靠 `source` 里的上下文（`'/api/users/' + userId`）人工/LLM 补
- 实操示例：
  ```bash
  find ./js -name '*.js' | jsluice urls -S -R http://intranet.corp/ | jq -r '[.method, .type, .url, (.queryParams|join(",")), (.bodyParams|join(","))] | @tsv' | sort -u
  ```

### 5.2 js-recon —— 唯一能"直出 OpenAPI/Postman"的工具（**最贴合 用户的终点**）
- GitHub：https://github.com/js-recon/js-recon ｜官网 https://js-recon.io
- star：**31–34**（2026-12-28 快照）｜license：**MIT**｜语言 TypeScript/Node
- 创建 **2025-06-01**（作者实习期项目，Black Hills InfoSec），**最近提交 2026-12-28** → **非常活跃但 star 少（新项目）**。成熟度：**可用（新，需评估）**
- 能力（官网 + DeepWiki 核实）：
  - `lazyload`：按框架（Next.js / Nuxt / Svelte / Angular / Vue / React）**爬取并下载懒加载的 chunk**（比只抓首屏 JS 覆盖率高得多）
  - `strings`：对 JS 里所有字符串做 URL/path 模式匹配 → 生成 `extracted_urls-openapi.json`（**误报较多但框架无关**）
  - `map`：**框架感知的 AST 静态分析** —— 解析 React/Vue/Angular/Svelte 的 chunk 关系、`fetch`/`XMLHttpRequest`/`axios` 调用、**跨文件模块解析、闭包内 taint 追踪、请求 body 重建**，输出 **OpenAPI v3 规范 + Postman Collection v2.1**
  - `run`：端到端编排（lazyload→strings→map→analyze→报告）
  - `analyze`：AST/请求规则，找硬编码 secret、危险 sink、可被 URL 参数触达的 `eval()`
  - 有**交互式 AST 浏览模式**（`esqueryGen`/keybindings，可在终端里翻 AST 节点）
  - 有 **MCP server**、GitHub Action、Docker 镜像 → **可被 agent 直接接入**
- **对用户的价值**：这是唯一把"裸 URL"变成 **OpenAPI v3（agent 可直接当工具调用的 REST 契约）** 的开源工具，且能重建 HTTP 请求（method/headers/body）。**建议作为第二阶段主力，但先小样本验证输出质量**（star 少、项目新、issue 11 个）。
- 命令：`js-recon run -u http://intranet.corp/`；`js-recon strings -d output/<domain> -e --openapi`；`js-recon map ...`

### 5.3 结构化能力横向对比

| 能力 | jsluice | katana(-jsl) | js-recon | GoLinkFinder | LinkFinder | xnLinkFinder | nuclei | sourcemapper |
|---|---|---|---|---|---|---|---|---|
| 区分 URL 路径参数 | ✅ `EXPR` 占位符 | ⚠️ 原样保留 | ✅ AST/taint 推断 | ❌ | ❌ | ⚠️ 部分 | ❌ | —（还原源码） |
| query 参数名 | ✅ `queryParams` | ❌ | ✅ | ❌ | ❌ | ⚠️ | ❌ | ❌ |
| body 参数名 | ✅ `bodyParams` | ❌ | ✅ body 重建 | ❌ | ❌ | ❌ | ❌ | ❌ |
| HTTP method | ✅（上下文可得时） | ❌ | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| headers | ✅ | ❌ | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| 调用点上下文 | ✅ `source` + `type` | ⚠️ JSONL 里有限 | ✅ AST 节点 | ❌ | ❌ | ❌ | ❌ | — |
| 输出格式 | JSONL | JSONL / txt | **OpenAPI v3 + Postman + JSON 报告** | JSON / txt | txt | txt | JSONL | 源码目录树 |
| 需要 Chrome | ❌ | headless 模式需要 | ❌（纯静态） | ❌ | ❌ | ❌ | ❌ | ❌ |
| 处理 sourcemap | ❌ | ❌ | ⚠️（未核实原生支持） | ❌ | ❌ | ❌ | ❌ | ✅ |

> **结论**：**jsluice 拿字段，js-recon 出契约，katana 负责覆盖**。三者组合基本覆盖 用户的"发掘 → 归类备注 → REST/CLI"全链路。

---

## 6. 核查点 6：2025–2026 的 LLM 辅助 JS 静态分析新项目

搜 `"LLM javascript API endpoint discovery 2025 github"` 的结果（大部分是"给 LLM 服务找端点"的**不相关**项目，如 llm-baseurl-detector / llm-endpoint-doctor / code-atlas —— 这些是"探 LLM API 的 base URL"，与本次无关，已排除）。**真正相关且新出现的**：

| 项目 | star | license | 最近提交 | 定位 | 成熟度 | 内网适配 |
|---|---|---|---|---|---|---|
| **maverick0o0/E2R**（Endpoint To Request） | 87 | **无 license** | 2026-05-26 | **Burp Suite 扩展（Montoya API）**：被动/主动提取 JS 里的 endpoint、URL、高熵 secret、邮箱、参数、DOM source/sink；核心是 **"AI Workbench"：用本地或云端 LLM 解析端点周边的 JS 代码上下文，重建出可直接在 Repeater 里发的完整 raw HTTP 请求**（含参数、header、body） | 可用（新，2026-01 建） | **中**：需要 Burp 代理内网流量；但"**用 LLM 读上下文重建请求**"正是 用户想要的"归类备注"能力，**思路可直接抄**（把 jsluice 的 `source` 字段 + 上下文喂给本地 LLM 生成 REST 描述/CLI 参数） |
| **nickpending/jalapi** | 1 | 无 | 2025-03-28 | Python：regex + Claude API 多智能体（JS 分析 agent / regex agent）发现 endpoint、认证方式、潜在漏洞；规划中功能有 header 分析、GraphQL/WebSocket 发现、角色权限模式 | **玩具级**（1 star，单次提交） | 低（依赖 Anthropic API，内网出不去；但架构可参考） |
| **weeknessback-ben/discovery_X** | 0 | MIT | 2026-06-19 | Rust/TS：自主 recon agent，爬 HTML+分析 JS 找隐藏端点，AI 推断隐藏路径（可无 AI 运行），指纹+定向 dirbusting，soft-404 存活校验，headless SPA 渲染，多 provider AI（OpenAI 兼容） | **玩具级**（0 star） | 低-中（"AI 推断隐藏路径"思路可取） |
| **js-recon/js-recon** | 31–34 | MIT | 2026-12-28 | 见 §5.2。**本身不是 LLM 工具**，但提供 **MCP server**（可被 agent 调用）、`analyze` 规则引擎，是目前"agent 友好度"最高的 | 可用 | **高** |
| **katana v1.9.0 "AI decider"** | — | MIT | 2026-12 | 用 LLM 决定"这一页该不该继续爬/填表"（typed crawl questions） | 实验性 | 低（内网离线用不上） |

**总体判断（诚实结论）**：
- **2025–2026 没有出现"LLM 静态分析 JS 提 API"的成熟开源项目**。这个方向的成熟工具仍然是 2023–2024 的 jsluice / katana，2025 年新增的 js-recon 是**规则+AST** 路线（不是 LLM）。
- LLM 真正落地的方式是**后处理**：把 jsluice 输出的 `source`（调用点上下文）+ `url/method/queryParams` 交给本地 LLM（内网可跑 ollama/vllm），让它做「这条端点是干什么的 / 该归到哪个模块 / 参数该怎么命名 / 生成 CLI 签名」。E2R 就是这么干的，但它是 Burp 插件形态。
- **不建议**在内网用依赖云端 LLM API 的脚本（jalapi 等）：内网通常出不去。

---

## 7. 给 用户的推荐流水线（内网只读场景，全离线）

```bash
# ── 阶段 0：入口与探活（可选）
httpx -u http://intranet.corp/ -title -tech-detect -status-code -json -o host.json

# ── 阶段 1：覆盖（爬取 + JS 解析 + 已知文件）
katana -u http://intranet.corp/ -jc -jsl -jsonl -d 3 -kf all \
       -fs rdn -rl 20 -c 10 -timeout 10 -o katana.jsonl
katana -u http://intranet.corp/ -headless -no-sandbox -jc -jsonl -o katana-hl.jsonl   # SPA 需 Chrome

# ── 阶段 2：source map（若有）
#   从 katana.jsonl 抽出所有 .js，对每个试 .map；命中则：
sourcemapper -jsurl http://intranet.corp/static/js/main.abc.js -output ./src -insecure \
             -header "Cookie: <session>"

# ── 阶段 3：精细提取（字段最全）
find ./js ./src -name '*.js' -o -name '*.ts' | jsluice urls -S -I -R http://intranet.corp/ > urls.jsonl
find ./js ./src -name '*.js' -o -name '*.ts' | jsluice secrets > secrets.jsonl
jq -r '[.method//"-", .type, .url, (.queryParams|join(",")), (.bodyParams|join(",")), .filename] | @tsv' \
   urls.jsonl | sort -u > endpoints.tsv      # ← 归类备注的起点

# ── 阶段 4：泄漏的 OpenAPI/Swagger（补漏）
nuclei -u http://intranet.corp/ -t http/exposures/apis/ -severity info -rl 20 -c 10 -jsonl -o exposures.jsonl
#   或：httpx -u http://intranet.corp/ -path /swagger.json,/openapi.json,/v3/api-docs,/api-docs -mc 200
#   命中 spec 后：katana 会自动解析其中的 GET endpoints

# ── 阶段 5：结构化 → REST 契约
js-recon run -u http://intranet.corp/                 # 或 strings -e --openapi / map
#   → extracted_urls-openapi.json + Postman collection，可直接喂给 agent 当工具集
#   （先小样本验证质量，项目新、star 少）

# ── 阶段 6：人工/LLM 归类
#   用 endpoints.tsv + urls.jsonl 的 source 字段，本地 LLM 标注：模块归属 / 用途 / 参数命名 / 生成 CLI
```

**只读护栏**：所有工具都别开"自动发包测试"分支（autoswagger/swagger-hack/afrog/nuclei 的漏洞模板、katana `-aff` 表单提交）。只做 GET 探测 + 静态分析。内网还要注意 `-fs rdn` 限定域名，避免爬到隔壁业务系统。

---

## 8. 工具总表（star/维护/license/定位/成熟度/内网适配）

> star 与 pushed_at 为 2026-12-30 查询快照（GitHub API，匿名限流 60/h）

| # | 名称 | GitHub | Star | 最近提交 | License | 定位 | 成熟度 | 内网适配度 |
|---|---|---|---|---|---|---|---|---|
| 1 | katana | https://github.com/projectdiscovery/katana | 18,072 | 2026-12-29 | MIT | 爬虫+JS解析+OpenAPI解析+headless | **可用（生产级）** | **高**（headless 需 Chrome；限速控 scope） |
| 2 | jsluice | https://github.com/BishopFox/jsluice | 2,015 | **2024-05-22** | MIT | JS AST 提取 URL/secret，JSONL 富字段 | **可用但停滞 1.5 年** | **高**（本次核心） |
| 3 | js-recon | https://github.com/js-recon/js-recon | 31–34 | 2026-12-28 | MIT | JS recon → **OpenAPI v3 + Postman + MCP** | **可用（新，需验证）** | **高** |
| 4 | LinkFinder | https://github.com/GerbenJavado/LinkFinder | 4,492 | 2024-04-13 | MIT | Python 正则找 endpoint，纯文本输出 | 可用但老化（53 issues） | 中 |
| 5 | SecretFinder | https://github.com/m4ll0k/SecretFinder | 2,586 | 2024-05-26 | **GPL-3.0** | 找 secret（非 endpoint） | 可用但老化 | 中（附带） |
| 6 | GoLinkFinder | https://github.com/0xsha/GoLinkFinder | 389 | 2024-11-10 | MIT | 极简 Go JS endpoint 提取，JSON/txt | 可用（小工具） | 中高 |
| 7 | xnLinkFinder | https://github.com/xnl-h4ck3r/xnLinkFinder | 1,608 | 2026-03-08 | **无** | 端点+参数+secret+目标专属字典 | 可用（活跃） | 中高（无 license 注意） |
| 8 | nuclei | https://github.com/projectdiscovery/nuclei | 34,131 | 2026-12-29 | MIT | 模板扫描（这里只用 exposures/apis） | 可用（生产级） | 中高（只跑 info 模板） |
| 9 | nuclei-templates | https://github.com/projectdiscovery/nuclei-templates | （同属 PD） | 活跃 | MIT | `http/exposures/apis/swagger-api.yaml` 等 | 可用 | 高 |
| 10 | httpx | https://github.com/projectdiscovery/httpx | 10,804 | 2026-12-29 | MIT | 探活 + `-path` 批量探路径 | 可用 | 高 |
| 11 | sourcemapper | https://github.com/denandz/sourcemapper | 1,478 | 2026-07-24 | BSD-3-Clause | .map → 还原源码树（URL/dir/内联） | 可用（仍在维护） | **高**（`-insecure`/`-header` 友好） |
| 12 | SourceDetector | https://github.com/SunHuawei/SourceDetector | 660 | 2026-09-10 | MIT | Chrome 扩展自动发现 sourcemap | 可用（手动交互） | 中（适合人工初筛） |
| 13 | olofmagn/sourcemapper | https://github.com/olofmagn/sourcemapper | 2 | 2026-08-16 | MIT | 还原源码 + 80 规则扫 endpoints/secrets | **玩具** | 思路可抄 |
| 14 | unwebpack-sourcemap | https://github.com/rarecoil/unwebpack-sourcemap | 543 | **ARCHIVED (2022)** | MIT | 老牌 webpack map 还原 | **弃坑** | 别用 |
| 15 | SourceMapX | https://github.com/insightglacier/SourceMapX | 65 | 2021-02-28 | MIT | 批量 sourcemap 扫描 | 玩具/老化 | 低 |
| 16 | autoswagger | https://github.com/intruder-io/autoswagger | 1,958 | 2025-08-08 | BSD-3-Clause | 发现 spec + 提端点 + 测未授权 | 可用（新，2025） | 中（**只用发现段**） |
| 17 | swagger-hack | https://github.com/jayus0821/swagger-hack | 1,188 | 2021（老化） | 无 | 中文圈：爬 swagger 自动发包 | 可用但老化 | 中低（自动发包慎用） |
| 18 | afrog | https://github.com/zan8in/afrog | 4,510 | 2026-12-11 | MIT | 国产扫描器，含 swagger disclosure poc（路径清单值得抄） | 可用 | 中（只取 poc 路径） |
| 19 | kiterunner | https://github.com/assetnote/kiterunner | 3,335 | 2026-07-10 | **AGPL-3.0** | Swagger 语料库 API 路由 bruteforce | 可用 | 中（AGPL；字典偏公网） |
| 20 | gau | https://github.com/lc/gau | 5,230 | 2026-10-12 | MIT | 公网历史 URL（OTX/Wayback/CC） | 可用 | **低（内网无用）** |
| 21 | waybackurls | https://github.com/tomnomnom/waybackurls | 4,631 | 2024-05-01 | **无** | 纯 Wayback | 可用 | **低（内网无用）** |
| 22 | waymore | https://github.com/xnl-h4ck3r/waymore | 2,840 | 2026-06/12 | MIT | Wayback+CC+OTX+URLScan+VT，可下响应 | 可用 | **低（内网无用）** |
| 23 | E2R | https://github.com/maverick0o0/E2R | 87 | 2026-05-26 | **无** | Burp 插件 + AI Workbench（LLM 重建 HTTP 请求） | 可用（新，2026-01） | 中（需 Burp；思路值钱） |
| 24 | jalapi | https://github.com/nickpending/jalapi | 1 | 2025-03-28 | 无 | regex + Claude 多 agent 找 endpoint | **玩具** | 低（依赖云 LLM） |
| 25 | discovery_X | https://github.com/weeknessback-ben/discovery_X | 0 | 2026-06-19 | MIT | 自主 recon agent + AI 推断隐藏端点 | **玩具** | 低-中 |
| 26 | swagger_finder | https://github.com/shyam-chauhan/swagger_finder | 4 | 2026-05-07 | 无 | 100+ swagger 路径枚举，**支持自签证书** | 玩具 | 玩具（自签证书这点值得抄） |
| 27 | GAP-Burp-Extension | https://github.com/xnl-h4ck3r/GAP-Burp-Extension | 1,541 | — | — | Burp 版 xnLinkFinder | 可用 | 低（需代理流量） |

---

## 9. 风险与注意事项

1. **jsluice 停滞**：2024-05 后无提交。tree-sitter 语法可能不覆盖 2026 年新语法；若遇解析失败，katana 的纯 Go(goja) 解析器 + 正则兜底可作为冗余路径。**但 jsluice 的富字段（method/headers/bodyParams/source）目前没有等价替代**，这是它仍不可替代的原因。
2. **katana -jsl 的字段损失**：v1.6.0 起 jsluice 被 cgo-free 化、PR #1587 换成 goja 纯 Go 实现 → 抽取能力还在，但**是否仍输出 method/headers/bodyParams 未在 release note 中确认**。要富字段请单独跑 jsluice（已实测 README 示例）。
3. **GPL / 无 license 的合规风险**：SecretFinder = GPL-3.0；waybackurls / xnLinkFinder / swagger-hack / E2R / jalapi = **无 license**（法律上默认"保留所有权利"，不能随意二次分发）。内部自用通常没问题，但**别把代码拷进要对外发布的工具**。
4. **AGPL**：kiterunner = AGPL-3.0，若把它作为服务对外提供需开源。
5. **别让"发现"变"攻击"**：autoswagger / swagger-hack / afrog / nuclei 漏洞模板都会主动发包测试未授权/漏洞。内网只读场景必须限制在"发现+解析"。
6. **内网 HTTPS 自签证书**：sourcemapper 有 `-insecure`，swagger_finder 明确支持自签证书，katana/httpx/nuclei 需 `-tls-impersonate`/`-insecure` 类参数（httpx 用 `-tls-grab`/`-insecure`，nuclei 用 `-ni`/`-insecure` 视版本）。
7. **认证态**：内网站点通常要登录。katana 支持 `-H`（可多次，或从文件读）、sourcemapper 支持 `-header`、GoLinkFinder 支持 `-c`。**建议先手工在浏览器里拿到 Cookie/Token，再喂给工具**（不要用 katana 的自动登录 `-aff` 在只读场景乱提交表单）。
8. **数据规模**：`jsluice -jsl`（katana）内存占用高；大 bundle（>10MB）建议单文件跑 jsluice 并配合 `-mrs` 限制 katana 最大响应体。
9. **star 快照时点**：GitHub 匿名 API 限流，部分仓库（nuclei-templates、waymore、xnLinkFinder、kiterunner 等）元数据来自搜索结果中的 GitHub 快照，star 数可能有 ±1% 误差。

---

## 10. 参考链接

- katana repo / docs：https://github.com/projectdiscovery/katana ｜ https://docs.projectdiscovery.io/opensource/katana/usage ｜ https://docs.projectdiscovery.io/opensource/katana/running
- katana v1.9.0 release：https://github.com/projectdiscovery/katana/releases ｜ v1.6.0：https://github.com/projectdiscovery/katana/releases/tag/v1.6.0
- katana 纯 Go 解析器 PR：https://github.com/projectdiscovery/katana/pull/1587 ｜ jsluice cgo-free PR #1570
- katana field extraction 博客：https://projectdiscovery.io/blog/a-deep-dive-on-katana-field-extraction
- jsluice CLI README：https://raw.githubusercontent.com/BishopFox/jsluice/main/cmd/jsluice/README.mkd
- jsluice 技术深潜：https://bishopfox.com/blog/jsluice-javascript-technical-deep-dive
- jsluice secret 结构：https://github.com/BishopFox/jsluice/blob/main/secret-matchers.go
- js-recon：https://github.com/js-recon/js-recon ｜ https://js-recon.io ｜ OpenAPI 生成文档 https://js-recon.io/docs/guides/next_js/generating_api_collection
- nuclei swagger 模板：https://github.com/projectdiscovery/nuclei-templates/blob/main/http/exposures/apis/swagger-api.yaml
- afrog swagger poc：https://github.com/zan8in/afrog/blob/main/pocs/afrog-pocs/fingerprinting/swagger-api-disclosure.yaml
- sourcemapper：https://github.com/denandz/sourcemapper/ ｜ 原理文章 https://pulsesecurity.co.nz/articles/javascript-from-sourcemaps
- E2R（AI JS recon）：https://github.com/maverick0o0/E2R
- js.map 泄漏与利用（中文）：https://cn-sec.com/archives/4456394.html
- API recon 路径清单：https://ammsec.github.io/web-application-recon/pages/api-recon.html
