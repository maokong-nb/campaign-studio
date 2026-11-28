# 场序 · Campaign Studio (LangGraph RSI + HITL Governance)

运营工作台、手机活动页、领券服务和浏览器验收共用一套活动配置。可以用中文修改活动，点选某个组件限制改动范围，发布一个版本，再从请求和领取记录中复盘一次真实的界面故障。

## LangGraph 5 节点 RSI 治理工作台（`/rsi`）

将原本隐式的策略进化闭环（`evolve_strategy`）重构为显式 **5 节点 LangGraph StateGraph**（`server/langgraph_evolve.py`），挂接 `SqliteSaver` 持久化检查点与 `interrupt()` 人工审批门（HITL），在保持原有 27 项测试逐字节一致的前提下实现断点恢复、批准晋升与拒绝回退。

![Campaign Studio LangGraph RSI Workbench](docs/screenshots/campaign-rsi.png)

*图 1：`/rsi` 商业级治理工作台——5 节点 LangGraph 状态图、隐藏测试集对比（9/12 → 12/12）与实时 Prompt 评测。*

![LangGraph HITL Interrupt Gate](docs/screenshots/campaign-rsi-hitl.png)

*图 2：在 `hitl_approval_gate` 节点挂起，展示 Laplace 权重变化与 A/B 分叉收益，等待人工 Approve / Reject（`Command(resume=...)`）。*

| 工作台视图 | 移动端消费者核销页 |
| :---: | :---: |
| ![Campaign Editor](docs/screenshots/campaign-editor.png) | ![Mobile Storefront](docs/screenshots/campaign-mobile.png) |

### 新增 LangGraph API & 测试
- `POST /api/agent/evolve/propose`：执行 `replay_failures → learn_weights → ab_fork_trials` 并在 `hitl_approval_gate` 挂起。
- `POST /api/agent/evolve/decide`：携带 `thread_id` 与 `approved` 恢复执行 `promote_and_verify` 或安全回退。
- `python -m pytest -q server/test_api.py server/agent_test.py server/test_langgraph_evolve.py`：**32 passed, 7 subtests passed**。

## 快速启动

解压 ZIP，进入含有 `start.py` 的 `campaign-studio` 目录。在 macOS 或 Linux 使用 Python 3.11 至 3.13，例如：

```bash
cd campaign-studio
python3 start.py
```

Windows PowerShell 可用 `py -3.11 start.py`。启动器会在项目目录创建 `.venv`、安装锁定的后端依赖和 Playwright，并启动仅监听本机的服务。首次安装需要联网。自带已编译的前端，运行发行包无需安装 Node.js、数据库服务器或模型密钥。浏览器验收优先使用系统 Chrome，否则下载 Playwright Chromium。在缺少系统库的 Debian/Ubuntu 上，可以用虚拟环境的 Python 执行 `python -m playwright install --with-deps chromium` 安装 Chromium 系统依赖。

- 打开 [运营工作台](http://127.0.0.1:8000/)。
- 发布后打开 [消费者活动页](http://127.0.0.1:8000/live)。FastAPI 的 [交互接口文档](http://127.0.0.1:8000/docs) 可直接发送请求。
- 端口占用时运行 `python3 start.py --port 8100`，用终端打印的地址访问。按 Ctrl+C 停止。
- `python3 start.py --no-browser` 适合先运行编辑器、领券服务和离线评估。要补齐浏览器验收，停止服务并运行 `python3 start.py --with-browser`。
- 默认数据存入项目目录 `data/studio.db`，重启后保留。演示使用浏览器本地身份，有独立的草稿库存与正式库存。重置演示时可在服务关闭后备份并移走该文件。

## 五分钟演示

1. 在初始活动里输入“把优惠券改成满 300 减 50，库存 600 张”。点“生成修改”，确认预览券面和余量变化。
2. 在组件设置里修改标题或调整区块顺序。再用“点选组件”在预览中选取领券按钮，输入“把文案改成去逛会场”。检查其他区块和顺序。可以在作用范围下拉框分别选取领取前、领取后的按钮。
3. 切换普通用户、会员和未登录身份，查看不同按钮状态。切到“验收回放”，点“运行浏览器验收”。初始策略故意缺少提交超时后的回查分支；浏览器能观察到提交成功、页面显示超时。该场景需要活动已开始、有优惠券组件且有库存；默认草稿满足条件。
4. 点“改进策略”。执行器根据训练失败和验证集表现挑选规则，更新策略排序权重，并将通过筛选的超时回查策略写回草稿。同一草稿版本若存在浏览器失败记录，该记录也参与候选排序。再次运行浏览器验收，应看到客户端发起 GET 核查，界面与已落库的领取记录一致。
5. 发布活动，在消费者页领取，刷新检查状态。回到工作台编辑或恢复旧版，已发布页面继续展示最近一次发布的快照，直到再次发布。

可以单独输入以下完整需求测试生成能力。自然语言的“周五”按上海时区解析；设置未来的开始时间后，请用一份已开始的草稿演示领券。

> 做一个周五晚 8 点开始的会员日活动页。会员能领一张满 200 减 30 的券，每人限领一次。领完之后，按钮变成“去选商品”。

## 代码目录

```text
campaign-studio/
├── start.py                  # 跨平台启动器
├── README.md
├── .gitignore
├── scripts/setup_browser.py  # 选择本机 Chrome 或安装 Chromium
├── server/
│   ├── main.py               # FastAPI、发券事务、发布、静态文件服务
│   ├── database.py           # SQLAlchemy 表、事务和版本快照
│   ├── schemas.py            # API 数据契约、默认活动
│   ├── agent_engine.py       # 中文规划、局部修改、可选模型适配
│   ├── agent_eval.py         # 候选试验、排序器更新、独立评估
│   ├── browser_audit.py      # 真实浏览器验收、证据持久化
│   ├── test_api.py           # HTTP、并发、持久化回归
│   ├── agent_test.py         # 规划、模型适配、策略演进测试
│   └── requirements*        # 运行、锁定、开发和浏览器依赖
├── web/
│   ├── src/                  # React 编辑器、消费者页、回放、样式
│   ├── public/               # 本地品牌标记
│   ├── dist/                 # 可由 FastAPI 直接提供的编译产物
│   ├── package*.json         # npm 依赖与锁文件
│   ├── index.html
│   ├── tsconfig.json
│   └── vite.config.ts
└── tests/browser_flow.py     # 在隔离数据库上运行端到端演示
```

## 开发与测试

启动器创建虚拟环境后，macOS/Linux 运行 `source .venv/bin/activate`，Windows PowerShell 运行 `.\.venv\Scripts\Activate.ps1`。以下命令中的 `python` 指该虚拟环境。所有 Python 命令在项目根目录执行。

```bash
python -m pip install -r server/requirements-dev.txt -c server/requirements.lock
python -m pytest -q server/test_api.py server/agent_test.py
python -m server.agent_eval --rounds 3
python -m tests.browser_flow
```

浏览器测试需要运行依赖与 Playwright。它会启用新的本机端口和一次性数据库，覆盖局部修改、浏览器验收失败、策略改进、复验通过、发布、恢复历史版本、领取后刷新和移动端排版。可附加 `--screenshots qa-images` 保存渲染截图。独立安装时运行：

```bash
python -m pip install -r server/requirements.lock -r server/requirements-browser.txt
python -m scripts.setup_browser
python -m uvicorn server.main:app --host 127.0.0.1 --port 8000
```

前端开发建议 Node.js 20 或 22 及 npm。保持 API 在端口 8000 运行，在另一终端执行：

```bash
cd web
npm ci
npm run dev
```

打开 Vite 输出的本机地址。开发服务将 `/api` 转发给 FastAPI。`npm run build` 会进行 TypeScript 类型检查并重新生成 `web/dist`。浏览器自动验收默认访问 FastAPI 提供的编译版本；修改前端后要验收新代码，请先重建。也可将 `CAMPAIGN_ORIGIN` 显式指向本机 Vite 服务。通过 `start.py` 启动时，验收地址自动与后端端口一致。

### 可选 PostgreSQL

默认 SQLite 适合单机演示。已有 PostgreSQL 的情况下，给一个专用数据库的账户授予建表权限，在启动前设置环境变量。以下命令在本机创建数据库并通过本机用户连接，要求已安装 PostgreSQL 命令行且当前数据库用户有建库权限。

```bash
createdb campaign_studio
export DATABASE_URL='postgresql+psycopg2:///campaign_studio'
python3 start.py
```

其他连接方式可使用 SQLAlchemy 的 PostgreSQL URL，Windows PowerShell 可用 `$env:DATABASE_URL` 设置。服务启动时建表。每次领取在同一事务中读取库存并写入唯一领取记录，PostgreSQL 使用行锁，SQLite 使用立即写事务。正式活动按历史实际领取数计算剩余库存，重新发布不会恢复已领额度。修改草稿要携带所见版本号，旧写入返回 HTTP 409。

要在另一个专用测试数据库上跑相同的 API 回归，设置 `API_TEST_POSTGRES_URL` 后运行上面的 pytest 命令。测试会创建并清除自己的临时 schema，需要该测试账户具备相应权限。

### 可选模型与配置

默认 `CAMPAIGN_AGENT_BACKEND=rules`，按受支持的中文表达生成配置补丁。支持金额、数量、资格、开始时间、标题、按钮文案和区块变更。无法完整解释请求时会说明原因。底层模型模式调用兼容 Chat Completions 的服务，将请求、当前配置与允许修改的字段交给已选服务。输出在服务端接受字段范围和数据契约校验。

| 环境变量 | 用途 |
| --- | --- |
| `CAMPAIGN_AGENT_BACKEND` | `rules` 或 `openai` |
| `CAMPAIGN_OPENAI_BASE_URL` | 兼容服务的 API 根地址，默认使用 OpenAI 的 v1 地址 |
| `CAMPAIGN_OPENAI_MODEL` | 启用模型模式时填写服务实际可用的模型 ID |
| `CAMPAIGN_OPENAI_API_KEY` | 由环境传入密钥，也支持 `OPENAI_API_KEY` |
| `DATABASE_URL` | SQLAlchemy 数据库连接，默认本地 SQLite |
| `CAMPAIGN_ORIGIN` | 直接使用 Uvicorn 时的浏览器验收目标，仅接受本机 HTTP 地址 |
| `CAMPAIGN_CHROME` | 指定可执行 Chromium / Chrome 路径 |

### RSI 如何评估

策略和改进器都以可序列化的数据保存，基座模型权重固定。初始改进器按开发轨迹提出候选。校准过程依据“一个候选能修复多少独立验证案例”学习下一代的排序权重。随后从同一起点运行旧排序器和新排序器，两边各自最多试两个候选，最终在保留的 12 个案例上计分。JSON 报告同时列出失败轨迹、权重、各分支试验、校准费用和逐题结果。固定时钟令离线结果可重复，训练/验证/隐藏用例随源码公开供核查。

首轮结果分为两种。生成策略的期初与期末分数反映能力变化；同起点两个排序器的期末分数反映排序策略的影响。新排序器校准的额外试验单列。离线回执由可控环境模拟，工作台的“浏览器验收”独立运行真正的 Chromium，检查 UI、HTTP 提交和数据库可读状态。演进修改四种预定义能力及其选择权重，效果适用于本项目案例集。

### 使用范围

这是本机单活动工作室，商品目录内置三件演示商品，发布目标是本服务的 `/live`。演示身份由浏览器选择，适合个人面试展示。接入公共网络和真实商家前，需要实现运营鉴权、用户登录和商家商品/券服务。真实模型端点需要自行配置账户；自动化测试对兼容接口使用受控响应。

## 本机验证记录（2026-11-28，Windows 11 + Python 3.13）

- `python -m pytest -q server/test_api.py server/agent_test.py`：27 项测试 + 7 项子测试全部通过（含并发领券不超卖、版本冲突 409、草稿/正式发布隔离）。修复了一处 Windows 下测试写文件缺少 `encoding="utf-8"` 导致的编码失败。
- `python -m server.agent_eval --rounds 3`：确定性离线评估，隐藏集得分 4 → 9（共 12 项），排序权重随报告输出。
- `python -m tests.browser_flow --screenshots qa-images`：真实 Chrome 端到端验收通过。初始策略在“响应丢失”故障下复现 `unreconciled_commit`（服务端已发券、页面显示超时）；点“改进策略”后复验为 `reconciled_commit`（客户端自动回查领取记录并恢复状态）。同起点排序器比较：起始生成器 4、旧排序器 8、新排序器 9 / 12，全程无页面脚本错误。

| 运营工作台（桌面） | 消费者活动页（手机） | 工作台（手机） |
| --- | --- | --- |
| ![运营工作台](qa-images/editor.png) | ![消费者活动页](qa-images/consumer-mobile.png) | ![工作台移动端](qa-images/editor-mobile.png) |

浏览器验收优先使用系统 Chrome；也可用 `CAMPAIGN_CHROME` 指定浏览器路径，或运行 `python -m scripts.setup_browser` 下载 Playwright Chromium。
