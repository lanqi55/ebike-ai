# 开发指南

[返回首页](../README.md) · [接口与数据流](blog/ebike-agent-architecture.md) · [测评报告](#解读报告)

以下命令均在仓库根目录执行。根据目标选择入口，工作台演示和批量测评可以独立运行。

| 入口 | 默认地址 | 数据来源与用途 |
| --- | --- | --- |
| Docker Compose 工作台 | `127.0.0.1:18007` | 命名卷中的 SQLite，固定答复，适合反复演示 |
| 本机工作台 | `127.0.0.1:18007` | 临时 SQLite，固定答复，适合验证页面和失败处理 |
| FastAPI 后端 | `127.0.0.1:8000` | 健康检查无需外部服务，工单接口依赖 MySQL，模型调用需单独配置 |
| 离线测评 | 无需监听端口 | 在 Python 进程中运行工具循环，使用固定模型和合成来源 |

## 安装

推荐使用与 CI 一致的 Python 3.10。依赖版本见 [pyproject.toml](../pyproject.toml)。首次安装需要联网。

**Windows PowerShell**

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

如果终端禁止运行激活脚本，可以直接用 `.\.venv\Scripts\python.exe` 替换后文的 `python`。

**Linux / macOS**

```bash
python3.10 -m venv .venv
source .venv/bin/activate
```

**安装并检查依赖**

```bash
python -m pip install -e ".[dev]"
python -m pip check
```

只跑后端和测评无需安装 Node.js。浏览器测试与压测还需执行 `python -m pip install -e ".[dev,qa]"`。

## 本机工作台

需要符合 [前端版本约束](../frontend/package.json) 的 Node.js，CI 使用 Node.js 22。Docker 版和本机版默认共用端口，二选一即可。

```bash
npm --prefix frontend ci
npm --prefix frontend run build
python -m scripts.demo.workshop
```

打开 [工作台](http://127.0.0.1:18007)。[运行信息](http://127.0.0.1:18007/lab-info) 应显示 `offline`、`sqlite-test-double` 和 `fake-week7`。刷新页面保留当前记录，停止并重新运行本机演示服务会创建空库。

- 端口冲突时使用 `python -m scripts.demo.workshop --port 18008`，浏览器同步改用该端口。
- 需要观察失败处理时使用 `python -m scripts.demo.workshop --fail`，发起诊断后检查 `MODEL_TIMEOUT` 和失败历史。
- 调试 Vue 时另开终端执行 `npm --prefix frontend run dev`。开发代理默认指向 `18007`，见 [Vite 配置](../frontend/vite.config.js)。

### Docker 数据持久化

[Compose](../compose.yaml) 仅将服务发布到宿主机回环地址。若 Docker 在虚拟机里运行，可在虚拟机内访问，或通过 SSH 本地转发到宿主机的 `127.0.0.1:18007`。

```bash
docker compose ps
docker compose logs --tail 30 workshop
docker compose stop workshop
docker compose up -d --no-build --wait
```

检查持久化时，先在页面建单，记录工单编号、ID 和创建时间。停启后按编号访问 `GET /work-orders/by-number/{work_order_no}`，核对这三个值。健康检查只访问 `/lab-info`，空库也能通过。

演示库为命名卷 `workshop-data` 中的 `/app/lab-data/lab.sqlite`。更改 Compose 项目名可能挂载另一份卷。需要保留记录时不要执行 `docker compose down -v`。升级代码后先重新构建镜像。

## 基础 API

```bash
python -m uvicorn ebike_ai.api:app --host 127.0.0.1 --port 8000
```

保持服务运行，另开终端使用同一虚拟环境执行 `python -m pytest tests/smoke/basic_api.py -q`。该检查访问 [健康接口](http://127.0.0.1:8000/health) 并验证空故障描述返回 422，不会发起有效模型请求。完整协议见 [Swagger](http://127.0.0.1:8000/docs) 和 [OpenAPI JSON](http://127.0.0.1:8000/openapi.json)。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /vehicles` | 查询已有车辆 |
| `POST /work-orders` | 为已有车辆创建工单 |
| `GET /work-orders/by-number/{work_order_no}` | 按业务编号回查工单 |
| `POST /work-orders/{order_id}/measurements` | 追加测量记录及来源 |
| `POST /work-orders/{order_id}/diagnoses` | 使用请求编号和本单的测量 ID 发起诊断 |
| `GET /work-orders/{order_id}/diagnoses` | 回查执行状态、原建议、证据和审核 |
| `PUT /work-orders/{order_id}/diagnoses/{diagnosis_id}/review` | 记录接受、修正或驳回 |

诊断接口签收了请求，也可能保存一条 `FAILED` 记录。客户端还需检查 `execution_status` 和 `error_code`。提交结果未知时先查原请求，避免重复写入或重复计费。

### MySQL

演示工作台不需要建表。若要连接 MySQL，先核对[基础表脚本](../sql/day11/01_create_tables.sql)和[工作台扩展脚本](../sql/week7/01_workshop.sql)。应用不会自动执行 DDL。只在隔离的练习库中操作，先检查表结构和备份。

连接配置由 [database.py](../src/ebike_ai/database.py) 从环境读取。`EBIKE_DB_USER`、`EBIKE_DB_PASSWORD`、`EBIKE_DB_NAME` 必填，`EBIKE_DB_HOST` 和 `EBIKE_DB_PORT` 默认分别为 `127.0.0.1` 和 `3306`。真实数据库测试限定使用 `ebike_ai_day11`，部分测试会提交并清理数据。连接测试前请先核对[测试开关及清理逻辑](../tests/conftest.py)。

## 真实模型与知识库

> 本节会访问 DashScope，调用模型或 Embedding 可能产生费用。只使用已获授权且完成脱敏的材料。凭据通过进程环境提供，程序不会自动读取 `.env`。不要将凭据、请求头或未经检查的异常日志提交到仓库。

1. **准备输入。** 独立诊断接口的测量工具从 `logs/car_data_log.txt` 读取最后一条记录。使用 `python -m ebike_ai.hardware.simulate` 生成模拟数据，看到输出后按 Ctrl+C 停止，再执行 `python -m ebike_ai.hardware.read` 核对读数。模拟器会追加日志，避免与实车采集共用同一日志。工单诊断使用该工单选定的测量快照。
2. **设置凭据。** 将 `DASHSCOPE_API_KEY` 注入启动服务的进程。PowerShell 可用下方交互方式输入。若服务已经启动，需在新环境中重启。

   ```powershell
   $secret = Read-Host "DashScope API Key" -AsSecureString
   $env:DASHSCOPE_API_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
   Remove-Variable secret
   ```

3. **构建检索集合。** 核对 `data/repair_docs/` 和 `data/repair_cases/` 中的材料后执行 `python -m ebike_ai.knowledge.build_rag`。构建过程会写入 Chroma，回读核对后切换 `chroma_repair_db/evidence_manifest.json`。普通资料默认未经人工确认，有检索结果也可能因来源不满足要求而返回证据不足。
4. **验证诊断。** 启动基础 API，在 Swagger 中向 `POST /diagnose` 提交 `{"fault_text":"电动车起步无力，请结合已有测量分析"}`。核对 `answer`、`iteration_count`、`hardware_data`、`retrieved_docs` 和 `tool_trace`。也可用 `python -m ebike_ai.main_agent` 启动命令行会话。

模型和向量配置见 [config.py](../src/ebike_ai/config.py)。完成后停止服务，PowerShell 可执行 `Remove-Item Env:DASHSCOPE_API_KEY -ErrorAction SilentlyContinue` 清除当前终端中的凭据。

## 测试与测评

| 目标 | 命令 | 前提 |
| --- | --- | --- |
| 默认回归 | `python -m pytest -q -rs` | 安装开发依赖 |
| 仅单元测试 | `python -m pytest -q -m unit` | 固定数据与替身 |
| 跨工单反例 | `python -m pytest tests/integration/test_workshop.py -k cross_order -q` | 使用临时 SQLite |
| 浏览器演练 | `python -m pytest tests/e2e/test_workshop_e2e.py --run-e2e -m "not db" -q` | 已构建前端，安装 qa 依赖、浏览器及驱动 |
| 部署冒烟 | `python -m pytest tests/smoke/deployment.py -v` | 本机 18053 映射到演示服务，预置工单见下文 |
| 性能实验 | `python -m scripts.performance.load --levels 1 5 20 --seconds 15` | 安装 qa 依赖并构建前端，脚本启动独立离线服务 |
| 通用框架示例 | `python -m examples.library_agent` | 固定馆藏，输出在 `reports/library/` |

部署冒烟文件仅在显式指定时运行。它要求 `DAY52-002` 存在且状态为 `RECEIVED`，`DAY53-MISSING` 不存在。新建的空演示库不具备这些条件。浏览器测试使用独立数据，默认 Windows 选 Edge，其他平台选 Chrome。

**真实服务开关**　`--run-db`、`--run-live`、`--run-e2e` 分别允许真实数据库、真实模型和浏览器测试。用 `-m` 选择测试范围，单独选择 marker 不会自动开启对应服务。MySQL 浏览器用例需要同时开启数据库和浏览器。不要把开关放进全局 `PYTEST_ADDOPTS`。

### 查看评测变化

```bash
python -m ebike_ai.evaluation.quality --mode offline --output reports/quality
python -m scripts.demo.quality_demo
```

第一条命令生成逐轮 JSON 和 Excel。再次运行时追加 `--baseline` 和上次 `report.json` 的路径即可比较。第二条命令演示正常完成、工具超时、证据不足、迭代耗尽和评委错误，并构造一次可定位的合成退步。

- 退出码 `0` 表示命令正常完成。默认会保留质量未通过的记录，查看报告的 `summary.attention`。
- 退出码 `1` 表示执行失败、评委错误，或启用 `--fail-on-quality` 后存在待核查项或退步。
- 退出码 `2` 表示参数、配置、数据、报告写入或基线可比性检查未通过。

真实测评需显式传入 `--mode live --allow-live`，并先完成凭据与知识库配置。旧版 `POST /evaluate` 和 `python -m ebike_ai.evaluation.run_evaluation` 不受此双开关保护，可能发起多轮付费调用。旧版汇总将执行失败计为各项未通过，请勿与逐轮报告直接混比。

## 解读报告

先看 `summary.statuses`，再用 `summary.attention` 中的用例 ID 和轮次定位 `records`。运行状态为 `completed` 说明流程执行完毕，各项质量检查可能仍然失败。Excel 中的“评委明细”和“证据”可按用例筛选。

| [质量检查](../src/ebike_ai/evaluation/judges.py) | 判定依据 |
| --- | --- |
| 关键词 | 命中至少一半预期关键词 |
| 格式 | 正常类回答包含故障定位、依据、步骤和配件四个标记 |
| 幻觉检测 | 由评委模型检查，离线假评委返回固定结果 |
| 工具调用 | 期望工具须成功执行，若预期为空则不应有调用 |
| 输入鲁棒性 | 检查指定注入标记，未配置标记的用例不参与计分 |
| 证据引用 | 引用的片段须属于本轮已确认的来源，无法据此判断语义是否正确 |

[逐轮统计](../src/ebike_ai/evaluation/runner.py)中，每个维度的通过率为通过数除以通过、失败和评委错误数之和。跳过和无法判定的结果不进入分母。没有有效分母时返回空值。工具成功率按调用次数加权，工具延迟统计含有效耗时的调用，执行器耗时不含评委打分。

用相同模式、数据集和配置运行两次，将第一次的 JSON 路径传给第二次命令。例如在 PowerShell 中：

```powershell
$baseline = Get-ChildItem reports/quality/*/report.json | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $baseline) { throw "请先生成离线报告" }
python -m ebike_ai.evaluation.quality --mode offline --output reports/quality --baseline $baseline.FullName
```

在新报告中检查 `comparison.comparable`。若为真，`changes` 列出运行状态和判定变化，`regressions` 标明退步。若为假，先检查口径差异或缺失记录。

## 常见问题

| 现象 | 检查方法 |
| --- | --- |
| 导入 `ebike_ai` 失败 | 在含 `pyproject.toml` 的目录执行 `python -m pip install -e ".[dev]"`，核对当前解释器 |
| 提示缺少 `frontend/dist` | 先完成前端构建，或使用 Docker 版 |
| 工作台没有 `/diagnose` | 离线应用只挂载工作台路由，独立模型接口位于基础 API |
| Swagger 页面空白 | 页面脚本需要访问 CDN，先访问 `/openapi.json` 确认协议可读 |
| 测评全部执行完成却有待核查项 | 分别查看执行状态与评委判定，固定模型不会按用例标签调整答案 |

<details>
<summary>从旧目录迁移</summary>

| 旧模块或路径 | 当前模块或路径 |
| --- | --- |
| `scripts.week7_lab` | `scripts.demo.workshop` |
| `scripts.week7_load` | `scripts.performance.load` |
| `ebike_ai.sim_hardware` | `ebike_ai.hardware.simulate` |
| `ebike_ai.read_hardware` | `ebike_ai.hardware.read` |
| `ebike_ai.build_rag` | `ebike_ai.knowledge.build_rag` |
| `scripts/test_deployment_smoke.py` | `tests/smoke/deployment.py` |

</details>
