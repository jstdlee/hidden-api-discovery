# hidden-api-discovery

**内网隐藏 API 的自动发掘与工具化：开源方案调研 + 实测记录。**

适用场景：内部系统只给 HTML 页面、不公开 REST API，但前端实际在调用后台 XHR/fetch 接口。目标是把这些接口自动挖出来、归类备注、去重，再固化成 MCP server / CLI 给 AI agent 反复调用——并且尽量不造新轮子。

调研日期 2026-12-30。方法：5 路并行调研（流量反推 / JS 静态挖掘 / spec 转工具 / 浏览器捕获 / 治理归类），工具均经搜索与 GitHub 元数据核实，关键项目做了真机实测。

## 结论速览

整条链路分五环，每环都有维护中的开源件。**唯一空白是没有单一工具从头包到尾**，但拼装成本很低。

| 环节 | 首选 | 备选 |
|---|---|---|
| ① 流量采集 | 浏览器 DevTools 导出 HAR / Playwright `recordHar` | mitmproxy `savehar` |
| ② 流量→OpenAPI | Redocly CLI `generate-spec` | mitmproxy2swagger、js-recon |
| ③ 静态补充挖掘 | jsluice（AST 级提取）+ nuclei 泄漏模板 | katana、sourcemapper |
| ④ 归类备注 | LLM 补 summary/tags → OpenAPI Overlay | GenSON、openapi-merge、oasdiff |
| ⑤ 变成 agent 工具 | web2mcp（一体化）或 mcp-openapi-server | openapi-mcp-generator、restish/ocli |

- 报告全文：[docs/research-report.md](docs/research-report.md)
- 五路原始笔记：[notes/](notes/)

### 最值得先试的三个项目

- [xuexying/web2mcp](https://github.com/xuexying/web2mcp) —— 浏览器录一次 HAR，直接产出 MCP server + CLI + SKILL.md + Python client；默认只读、写操作需审批 + 回读验证。最贴合本场景的一体化项目（2026-11 新项目，MIT）。
- [Redocly CLI `generate-spec`](https://redocly.com/docs/cli/commands/generate-spec) —— 2026-09 新命令，HAR 确定性生成 OpenAPI 3.1/3.2，`--with-ai` 逐端点精修。
- [alufers/mitmproxy2swagger](https://github.com/alufers/mitmproxy2swagger) —— 流量→OpenAPI 老牌工具（9.8k★），两遍式人工确认路径参数。

### 几个纠偏

- `open-webui/mcpo` 方向是反的（MCP→OpenAPI），不是 OpenAPI→MCP。
- Anthropic 官方 MCP 生态没有 OpenAPI reference server，全是社区实现。
- APIClarity（CNCF）已归档，且绑定 k8s/service mesh，不适用内网 HTML 站点。
- gau / waybackurls / waymore 依赖公网历史存档，内网 100% 无效。
- autoswagger / swagger-hack / afrog 等带"自动发包测试"的工具，只读内网必须关掉主动探测。

## 实测：web2mcp 跑通一条完整链

用公开站点（CNA 首页）验证，全程无人工干预：

```bash
# 1. 装环境
uv venv work/web2mcp-venv
uv pip install --python work/web2mcp-venv/bin/python "git+https://github.com/xuexying/web2mcp" playwright

# 2. Playwright 录 HAR（scripts/record_har.py，用系统 chrome 或 playwright 缓存的 chromium）
work/web2mcp-venv/bin/python scripts/record_har.py "https://www.channelnewsasia.com/" work/cna.har

# 3. 看采集概况
work/web2mcp-venv/bin/web2mcp inspect work/cna.har

# 4. 一条命令出 profile（只读模式）
work/web2mcp-venv/bin/web2mcp quick work/cna.har --out work/cna-profile \
  --origin https://www.channelnewsasia.com

# 5. 直接调接口（不需要浏览器）
work/web2mcp-venv/bin/web2mcp call work/cna-profile get_visual_stories_list --args '{}'

# 6. MCP server
work/web2mcp-venv/bin/web2mcp serve work/cna-profile
```

实测结果：

| 步骤 | 结果 |
|---|---|
| `inspect` | 同源 49 个请求：46 读 / 1 写 / 5 个 JSON 接口，检出登录态 |
| `quick` | 6 个操作（5 只读），生成 `openapi.json`(351K) + `SKILL.md` + `client.py` + `server.py` + `mcp.json` |
| `call` | HTTP 200，返回实时 JSON 数据 |
| `serve` | stdio MCP `tools/list` 返回 5 个工具 |

实测发现的坑：

- **候选 ≠ 可用**：它把 `/_Incapsula_Resource`（WAF 反爬资源）和 `/static/mixpanel.json` 也当操作收进来了。需要走它自带的 `draft-read-cases → trial-read → auto-publish` 试调筛选，或人工审核——这一步就是"归类备注"。
- **录一次不够**：首页以 HTML 为主，只抓到 5 个 JSON 接口；要录完整点击流程才抓得全。它另有 `explore-survey`（自动只读爬站）和 `source-map / synth-profile`（静态挖 JS）补充路径。
- **凭据敏感**：profile 里的 `credentials.json` 存了 cookie/token（权限 600），只能本地保存，别进 git、别外发。

## 仓库结构

```
docs/research-report.md   # 合成报告：五环管道、每环推荐、避坑清单
notes/                    # 五路并行调研的原始笔记（工具盘点 + star/维护状态核实）
  swarm-01-traffic-to-openapi.md   # 流量→OpenAPI 工具全盘点
  swarm-02-static-js-mining.md     # JS 静态挖掘 27 工具总表
  swarm-03-openapi-to-tools.md     # OpenAPI→MCP/CLI 全链路
  swarm-04-browser-capture.md      # 浏览器/agent 捕获路径
  swarm-05-governance-annotation.md # 归类标注与治理实践
scripts/record_har.py     # Playwright 录 HAR 小脚本（实测用）
```

## License

MIT
