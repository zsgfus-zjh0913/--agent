# 零售访店数据 Agent

用自然语言问业务数据，自动生成 SQL、取数并渲染成可交互看板。面向公司内部提效场景：把 Excel / CSV 丢进来，直接用中文提问，拿到指标卡、图表、明细与结论，并支持导出与分享。

> 技术栈：FastAPI · LangChain · DeepSeek · SQLite · ECharts（原生 JS，无前端构建）

---

## 功能特性

- **对话式取数**：提问即出看板，左侧保留历史对话，可随时切换、新建、删除
- **先澄清再执行**：问题缺关键信息（时间范围、口径、指标）时会先反问并给出可点选选项，确认后才查库，避免瞎猜
- **按数据形态排版**：不是一套模板套所有问题，而是由模型判断版式（`kpi` / `trend` / `comparison` / `composition` / `detail` / `mixed`）
- **上传即用**：页面内上传 `.xlsx / .xlsm / .csv`，多 sheet 自动拆表、自动识别编码与分隔符、数字列自动转数值类型，上传后立即切换为当前数据集
- **只读查数**：业务库以 `?mode=ro` + `PRAGMA query_only` 打开，SQL 只允许单条 SELECT/WITH
- **多形态输出**：页面内交互看板、可下载的独立 HTML 看板、Markdown 复制（便于贴进周报 / 飞书）
- **账号体系**：手机号注册 + 密码登录，密码只存 PBKDF2 哈希，会话走 HttpOnly 签名 Cookie

---

## 工作原理

```mermaid
flowchart LR
    Q["用户提问"] --> C{"信息是否完整"}
    C -- 否 --> A["反问澄清<br/>给出候选选项"]
    A --> Q
    C -- 是 --> S["DeepSeek 生成 SQL"]
    S --> G["只读安全校验<br/>单条 SELECT + 关键字黑名单"]
    G --> E["SQLite 执行<br/>行数上限 / 失败回灌重试"]
    E --> N["DeepSeek 结构化分析<br/>结论 + KPI + 图表规格"]
    N --> V["代码生成 ECharts option"]
    V --> U["前端渲染交互看板"]
```

两个关键设计：

1. **模型只输出结构化 JSON**（标题、版式、KPI、图表 spec、结论），ECharts 的 `option` 由代码生成，避免模型直接吐 JS。
2. **SQL 失败会带着报错回灌重试**（默认 3 次），字段不存在、语法错误能自愈；仍失败才向用户报错。

---

## 目录结构

```
.
├── app/
│   ├── main.py              # FastAPI 入口与启动初始化
│   ├── config.py            # .env 配置
│   ├── api/routes.py        # 全部路由：页面、鉴权、问答、上传、历史
│   ├── agent/
│   │   ├── reporter.py      # 主流程：澄清 → SQL → 取数 → 分析 → 版式
│   │   ├── prompts.py       # SQL / 分析提示词
│   │   ├── viz.py           # 图表 spec → ECharts option
│   │   └── llm.py           # DeepSeek 客户端
│   ├── db.py                # Schema 反射、只读执行、SQL 安全校验
│   ├── datasets.py          # Excel/CSV → SQLite 数据集
│   ├── conversations.py     # 历史对话持久化
│   ├── users.py             # 用户表与登录
│   ├── passwords.py         # PBKDF2 哈希
│   ├── auth.py              # 会话 Cookie 签发与校验
│   ├── render.py            # JSON / Markdown / HTML 输出
│   ├── templates/           # 登录、注册、对话页、独立看板
│   └── static/              # 样式、脚本、头像
├── scripts/
│   ├── seed_data.py         # 生成演示数据库
│   └── import_data.py       # 批量导入 Excel/CSV → data/business.db
├── tests/smoke_test.py      # 端到端回归测试（50 项）
├── data/                    # 演示库、用户库、上传的数据集
├── requirements.txt
├── .env.example
└── 启动报表Agent.bat        # Windows 一键启动
```

---

## 快速开始

### 前置要求

- Python **3.10+**
- 一个 DeepSeek API Key（https://platform.deepseek.com）

### 方式一：Windows 双击启动（推荐）

```text
双击「启动报表Agent.bat」
```

脚本会自动完成：创建虚拟环境 → 安装依赖 → 生成 `.env` → 生成演示数据库 → 启动服务 → 打开浏览器。
首次启动较慢（依赖安装 + 冷启动），窗口会停在 `[2/4] 检查依赖`，属正常现象。

### 方式二：命令行

```bash
git clone https://github.com/zsgfus-zjh0913/--agent.git
cd --agent

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env        # 然后填入 DEEPSEEK_API_KEY
python scripts/seed_data.py # 生成演示数据库（可选）
uvicorn app.main:app --reload --port 8000
```

打开 http://127.0.0.1:8000 → 先注册（手机号 + 密码）→ 登录 → 提问。

### 配置项（`.env`）

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | DeepSeek Key，必填 | 空（未填时提问返回 503） |
| `DEEPSEEK_MODEL` | 模型名 | `deepseek-chat` |
| `DEEPSEEK_BASE_URL` | API 地址 | `https://api.deepseek.com/v1` |
| `DEEPSEEK_TEMPERATURE` | 采样温度 | `0.2` |
| `DEEPSEEK_TIMEOUT` | 单次调用超时（秒） | `60` |
| `DB_PATH` | 业务数据源（SQLite，只读） | `data/retail.db` |
| `MAX_ROWS` | 单次查询返回行数上限 | `500` |
| `MAX_SQL_ATTEMPTS` | SQL 失败重试次数 | `3` |
| `SQL_TIMEOUT_SECONDS` | 单条 SQL 执行超时（秒） | `5` |
| `APP_ENV` | 运行环境，`production` 下强制 Secure Cookie 并要求密钥 | `dev` |
| `DAILY_ASK_LIMIT` | 每用户每日提问上限，`0` 为不限 | `200` |
| `LOGIN_MAX_FAILURES` | 登录失败多少次后锁定 | `5` |
| `LOGIN_WINDOW_MINUTES` | 登录失败计数窗口（分钟） | `10` |
| `AUTH_DB_PATH` | 用户与历史会话库 | `data/app.db` |
| `SESSION_SECRET` | 会话签名密钥，留空则重启后需重新登录 | 空 |
| `SESSION_TTL_HOURS` | 会话有效期（小时） | `12` |
| `APP_TITLE` | 页面标题 | `零售访店数据 Agent` |

---

## 接入自己的数据

### 方式一：页面内上传（推荐）

点左上角数据集按钮 / 欢迎页的上传卡片 / 输入框左侧的 `＋`，选择文件即可。

- 支持 `.csv / .txt / .xlsx / .xlsm`，单文件 ≤ 25 MB，单表 ≤ 20 万行
- Excel 多 sheet 拆成多张表；合并标题行会被自动跳过
- 上传后写入 `data/uploads/ds_<时间戳>.db` 并切换为当前数据集，随时可「恢复演示数据」

### 方式二：脚本批量导入

```bash
# 把 .xlsx / .csv 放进 data/import/
python scripts/import_data.py
# 然后把 .env 里的 DB_PATH 改成 data/business.db
```

### 定制示例问题

上传真实数据后，欢迎页的示例问题会自动隐藏。想给同事固定几个入口，可以在 `data/examples.json` 里写一组问题：

```json
["按州省统计门店数量与周销总额", "累计跑店次数最少的督导是谁", "覆盖情况分布占比"]
```

---

## 使用示例

| 提问 | 预期结果 |
| --- | --- |
| 统计这个月各个区域的访店数量 | 区域维度柱状图 + 明细表 |
| 本月总营业额是多少 | 单指标卡（不强行画图） |
| 各督导覆盖门店数与累计跑店次数对比 | 双系列横向条形图 + 4 个 KPI |
| 最近访店情况 | 先反问时间范围，确认后执行 |

每次结果都带：版式徽标、KPI、图表（可切换柱/线）、结论、明细（点列头排序）、SQL（折叠）、追问建议、下载 / 复制。

---

## API

### 页面

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/login` `/register` | 登录 / 注册页 |
| GET | `/` | 对话页（未登录跳登录） |
| GET | `/api/health` | 健康检查（公开） |

### 鉴权

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/register` | `{phone, password, confirm_password}` |
| POST | `/api/login` | `{phone, password}`，下发 HttpOnly Cookie |
| POST | `/api/logout` | 退出登录 |
| GET | `/api/me` | 当前用户（手机号脱敏） |

### 问答与看板

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/ask` | 提问，`format=json / markdown / html`，可带 `clarifications`、`conversation_id` |
| GET | `/api/ask?question=...` | 同上，便于直接在浏览器打开 |
| GET | `/api/dashboard?question=...` | 直接返回可保存分享的独立 HTML 看板 |
| GET | `/api/schema` | 当前数据集的表结构与提示词文本 |
| GET | `/api/tables/{table}` | 表数据预览 |
| GET | `/api/examples` | 示例问题 |

### 数据集

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/dataset` | 当前数据集信息 |
| POST | `/api/upload` | `multipart/form-data`，字段名 `file` |
| POST | `/api/dataset/reset` | 恢复演示数据 |

### 历史对话

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/conversations` | 会话列表 |
| POST | `/api/conversations` | 新建会话 |
| GET | `/api/conversations/{id}` | 会话详情（含全部消息） |
| DELETE | `/api/conversations/{id}` | 删除会话 |

---

## 安全设计

- **SQL 三层防护**：语句白名单（单条 SELECT/WITH）+ 关键字黑名单（DML/DDL/PRAGMA 等）+ SQLite 只读连接
- **执行超时**：SQL 超过 `SQL_TIMEOUT_SECONDS`（默认 5 秒）被中断，避免大表笛卡尔积拖死请求
- **XSS 防护**：模型输出的 Markdown 经本地 DOMPurify 消毒后才渲染（不依赖 CDN 在线消毒）
- **安全响应头**：CSP、X-Frame-Options、nosniff、Referrer-Policy；`APP_ENV=production` 时额外下发 HSTS 并校验 `SESSION_SECRET`
- **登录限流**：同一 IP 与手机号连续失败超过阈值即锁定（默认 5 次 / 10 分钟）
- **每日配额**：每用户每日提问上限，防止接口被刷导致模型费用失控
- **审计留痕**：每次提问的用户、SQL、行数、耗时、状态写入 `query_log` 表
- **密码**：PBKDF2-HMAC-SHA256，26 万次迭代 + 随机盐，常数时间比较，库里不存明文
- **会话**：HMAC 签名 Cookie，`HttpOnly` + `SameSite=Lax`，默认 12 小时过期
- **数据隔离**：用户与历史存 `data/app.db`，业务库始终只读；上传文件解析成独立 SQLite 后也只读访问
- **前端输出**：模型输出经 HTML 转义与白名单渲染，图表 option 由代码生成

> ⚠️ 当前定位是内网 / 本机使用。若要公网部署，至少还需要：HTTPS、登录失败限流、按用户配额、审计日志与统一密钥管理。

---

## 部署（Docker + Nginx）

```bash
# 1. 生产配置（SESSION_SECRET 必填，否则应用拒绝启动）
cp .env.production.example .env.production
python -c "import secrets;print(secrets.token_hex(32))"   # 输出填到 SESSION_SECRET
# 再填入 DEEPSEEK_API_KEY

# 2. 证书：正式域名建议 certbot；本机验证可用自签
openssl req -x509 -nodes -newkey rsa:2048 -days 365 \
  -keyout deploy/certs/privkey.pem -out deploy/certs/fullchain.pem -subj "/CN=localhost"

# 3. 数据目录归属（容器内以 uid 10001 运行）
mkdir -p data && sudo chown -R 10001:10001 data

# 4. 启动（Nginx 等应用健康后才启动）
docker compose up -d --build
docker compose ps          # app 应为 healthy
curl -kI https://localhost # 应返回 200 与 HSTS 头
```

- 访问：https://你的域名（80 端口自动 301 到 443）
- 更新：`git pull && docker compose up -d --build`
- 日志：`docker compose logs -f app` / `docker compose logs -f nginx`
- 备份：整个 `data/` 目录（`app.db` 用户与历史、`query_log` 审计、`uploads/` 数据集、`retail.db` 演示库）
- Nginx 侧已加固：TLS 1.2/1.3、HSTS、`/api/login` 限流、`/docs` 与 `/redoc` 返回 404、`/api/ask` 仅允许 POST、上传体积 30 MB、代理读超时 300 秒（适配大模型慢响应）

> 提示：限流与登录失败计数都在应用进程内存里。`WEB_CONCURRENCY>1` 时每个 worker 各算各的，实际阈值会被放大；单实例部署保持 `WEB_CONCURRENCY=1` 即可。

## 测试

```bash
python tests/smoke_test.py
```

覆盖 50 项：SQL 注入拦截、注册登录与密码哈希、澄清流程、上传与数据集切换、历史会话、Markdown / HTML / JSON 三种输出。测试使用脚本化假模型，不需要真实 DeepSeek Key。

---

## 已知限制

- 一次提问会产生 1–2 次大模型调用，常规耗时 10–30 秒（无流式输出）
- Schema 全量注入提示词，表特别多的大库需要做相关表召回
- 复杂多轮分析（同比、漏斗、归因）仍建议拆成多个问题逐步追问

## Roadmap

- [ ] SSE 流式输出，先返回 SQL 与数据，再补结论
- [ ] 相关表召回，控制大库的提示词体积
- [ ] 查询结果缓存
- [ ] 审计日志查询页（数据已落库，缺展示界面）
- [ ] Docker Compose + Nginx（HTTPS）部署方案

---

## License

内部项目，未指定开源协议；如需对外开源请补充 LICENSE。
