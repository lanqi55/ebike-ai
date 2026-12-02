# 第六周：测试开发与质量报告

## 学习目标与进度

用已有测试建立“测试分层 → 执行评测 → 汇总指标 → 定位失败 → 比较版本”的质量保障流程。每天约 3 小时，每次只推进一个可验证的小目标。

| 日期 | 任务 | 验收产物 |
|---|---|---|
| Day 36 | 测试分层与当前基线 | 本文的分层表、离线测试结果及学习复述 |
| Day 37 | 32 条评测数据与显式执行入口 | 离线可复现；真实调用显式开启；数据错误明确 |
| Day 38 | 统一六类 Judge 结果 | 覆盖通过、失败、证据不足与评委异常 |
| Day 39 | 接入性能指标 | 延迟、工具成功率、最大迭代；明确分母并保留失败 |
| Day 40 | 统一报告 | 一条命令生成结构化结果及 Excel，追溯到用例与轮次 |
| Day 41 | 版本对比与 CI | 记录版本和配置，比较可比结果，失败仍留报告 |
| Day 42 | 回归、演示与复盘 | 展示一次失败定位，解释证据边界 |

Day 36 学习与实践已完成，Day 37 第一小步已完成；用户随后明确要求完成第六周剩余部分，本轮继续实现 Day 37–42 的工程任务。工程验证和用户学习验收分开记录；真实模型费用、前端 E2E、容量压测不包含在本次工作中。

## Day 36：先分清两个维度

**被测对象**是 API、数据库、RAG、Agent 等；**测试分类**是项目现有的 `unit`、`integration`、`evaluation`。它们不是一一对应的分类树：RAG 既有单元测试，也有组件集成测试。

当前约定每条测试恰有一个主要分类；`live` 和 `db` 是额外的真实依赖标签。`integration` 不等于联网，`evaluation` 也不天然等于付费，执行范围必须结合依赖替身和开关判断。

### 当前测试分层表

以下路径均相对项目根目录；列出代表性测试，不以文件名推断全部覆盖。

| 被测对象 / 层次 | 代表性测试与主要分类 | 真实执行与替换边界 | 能证明什么 | 不能证明什么 |
|---|---|---|---|---|
| 确定性规则与数据校验 | `test_cases/test_voltage_rules.py`、`test_battery_data.py`；unit | 固定输入运行真实校验代码，使用合成规则或临时日志 | 边界、缺失值、规则适用性与数据一致性按契约处理 | 合成阈值适合真实车辆，或电池安全 |
| API 契约 | `test_cases/test_work_order_api.py`；integration | TestClient 运行真实路由与请求校验，Service 为替身 | 状态码、字段、错误映射、非法输入不调用 Service | MySQL 成功提交、真实服务器部署或浏览器流程可用 |
| 数据库调用逻辑 | `test_cases/test_database.py`、`test_work_order_repositories.py`；unit | 假连接、假游标运行真实配置及 Repository 逻辑 | 参数绑定、调用顺序和错误处理符合预期 | MySQL 实际约束、SQL 执行、事务或锁效果 |
| 数据库集成 | `test_cases/test_vehicle_mysql.py`、`test_work_order_mysql.py`、`test_work_order_api_mysql.py`；integration + db | 真实练习库；部分覆盖 HTTP → Service → MySQL，并使用新连接核对 | 执行到的查询、提交、约束及特定并发场景 | 未覆盖业务流程、生产容量、所有事务交错都正确 |
| RAG 来源与检索链路 | `test_cases/test_knowledge_provenance.py`；逐条标记 unit 或 integration | 元数据逻辑用固定文档；集成用临时 Chroma 和假 Embedding | 来源和版本保留、建库回读、重复构建及片段传递 | 真实 Embedding 的语义相关性、召回质量和维修结论正确 |
| Agent 编排与隔离 | `test_cases/test_agent_isolation.py`；integration | 真实路由、AgentLoop 和注册中心，假模型与回显工具；屏障控制并发交错 | 指定交错下请求不串话，失败不会污染另一请求 | 真实模型质量、线上吞吐或 P95 延迟 |
| 证据与评测链路 | `test_cases/test_evidence_contract.py`、`test_week5_regression.py`；以实际逐条 marker 为准 | 固定模型回答、工具结果和检索片段 | 已覆盖的引用拦截、证据不足统计及演示失败退出行为 | 有效引用在语义上必然支持答案，或真实诊断准确率 |
| 真实 Agent 评测 | `test_cases/test_agent_eval.py`；evaluation + live | 真实模型与注册工具；需要 Key、知识库等准备 | 实际执行后，只能证明该次输入满足已写断言 | 全面无幻觉或维修正确；当前幻觉检测和工具成功率仅记录，核心断言是关键词命中 |
| 执行策略与 CI | `test_cases/test_test_policy.py`；integration | 隔离 pytest 子进程，假模型、假 Key 与网络阻断 | 默认不开启真实服务、未知 marker 报错、退出码和报告行为 | 所有未来测试都不会联网，或远端 CI 当前已经成功 |
| 浏览器 E2E | 暂无，本周只定义边界 | 第七周前端具备后覆盖核心用户流程 | 将来可验证浏览器到后端的选定流程 | 当前 TestClient 与离线演示不能冒充浏览器 E2E |

### 为什么需要多层测试

例如“创建工单返回 201”：假 Service 的 API 测试能快速定位路由契约问题，但即使 SQL 写错也可能通过；真实 MySQL 集成测试用另一连接查到记录，才能补上提交证据。两者互补，不应把所有测试都换成慢且依赖外部环境的真实链路。

同理，假 Embedding 的 Chroma 回读测试可以检查来源有没有丢失，却不能判断搜索到的维修案例是否真正相关。

### 安全执行与结果阅读

在新的 PowerShell 终端运行，清除变量仅影响该终端及其子进程，不修改系统环境配置。不启用 `--run-live` 或 `--run-db`。

```powershell
Remove-Item Env:DASHSCOPE_API_KEY -ErrorAction SilentlyContinue
Remove-Item Env:PYTEST_ADDOPTS -ErrorAction SilentlyContinue
$env:PYTHONIOENCODING = 'utf-8'
.\venv\Scripts\python.exe -m pip check
.\venv\Scripts\python.exe -m pytest -q -rs --tb=short --junitxml=reports/week6/day36-junit.xml
```

默认全量收集后，真实服务测试应跳过；现有 CI 使用 `-m "not live and not db"`，在执行前筛除这些测试。因此 `skipped` 和 `deselected` 都不能记为通过。测试退出码为 0，也不代表真实服务已经被验证。

需要只看今日的 API 示例时，可在上述清理环境步骤之后运行：

```powershell
.\venv\Scripts\python.exe -m pytest test_cases/test_work_order_api.py::test_create_preserves_unknowns_and_normalizes_aware_time -q
```

当前 32 条 JSON 评测数据与 pytest 收集条数是不同概念；两条 live pytest 也不代表已经跑过这 32 条。旧数据标签不等于维修师确认的标准，Day 37 再逐项核对。Day 36 检查时 `run_evaluation.py` 仍在模块顶层创建模型并执行评测；Day 37 的入口修复见下文。

## Day 36 本轮核验记录

2026-11-30 使用已有 `venv` 执行上述命令：`pip check` 通过；全量离线回归 **338 passed、19 skipped、2 warnings，213.92 秒**，退出码 0。19 条跳过包括 2 条真实模型和 17 条真实 MySQL 测试。JUnit 保存在已忽略的 `reports/week6/day36-junit.xml`，不提交生成报告。

第一次沙箱内运行长时间停滞，已中断；同一命令获准在沙箱外重跑完成。不能把首轮停滞认定为产品缺陷，也未通过跳过离线测试规避。两条既有弃用警告来自 LangChain Community 和 Starlette TestClient，本次不升级依赖。未调用真实模型、Embedding 或 MySQL，也未核验本次远端 CI。

本次仅新增本文及 README 入口，没有修改生产代码、测试、依赖或数据库；原有 `run_evaluation.py` 修改保留。

## Day 36 学习验收（已完成约定内容）

先读 `test_work_order_api.py` 的 `api_client` fixture 和 `test_create_preserves_unknowns_and_normalizes_aware_time`，自己运行上述单条测试，再回答：

1. 返回 201 为什么不能证明 MySQL 已保存工单？指出具体被替换的对象。
2. 用真实 Chroma、假 Embedding 的测试属于哪种验证？它还缺哪类证据？
3. 默认测试中的真实服务用例跳过，为什么不能说“全部功能验证通过”？

用户已完成三题引导复述，其中第一题经讲解后完成，第三题经纠正区分离线证据和真实服务证据。用户反馈单条 API 测试通过，并正确解释恰好调用一次的断言；这是用户本机反馈，不是 Agent 再次独立运行。已补充该断言不证明跨请求幂等性。Day 36 约定学习收尾完成，不追加验收题。

## Day 37 第一小步：导入不自动评测

用户已区分真实现象与待确认原因，并指出第一条数据只能支持识别电压差异，不能据此确认电芯损坏。关键词命中不等于诊断正确；真实模式缺少 Key 时应明确停止，不能偷偷退回假模型。这些是已讨论的设计原则，不表示全部实现。

本次仅将 `run_evaluation.py` 的读数据、创建模型、批量评测和写报告移入 `main()`，通过以下入口显式调用：

```python
if __name__ == "__main__":
    main()
```

这一步完成时，导入模块不执行 `main()`；直接运行旧模块仍执行原有真实评测流程，可能产生费用。当时尚未实现模式开关等能力；后续统一入口见下文。旧脚本保持兼容，不作为本周推荐入口。

新增 `test_cases/test_evaluation_entrypoint.py`：独立子进程导入时拦截数据读取、模型构造、评测、Excel 写入及网络连接；另用假对象验证显式 `main()` 仍连接数据、两个模型、评测和报告输出。修复前导入测试在读取 `test_cases.json` 时失败，形成真实红灯证据；测试不触发付费调用。

用户原有“前两条改为全部用例”的修改保持在工作区；提交入口修复时单独分离，不把用户原有修改混入提交。本步骤不改变报告位置、模型参数或评测次数。

2026-12-01 定向验证命令（执行前清除当前终端 Key 和 `PYTEST_ADDOPTS`，不启用真实服务）：

```powershell
.\venv\Scripts\python.exe -m pytest test_cases/test_evaluation_entrypoint.py test_cases/test_evaluation_failures.py test_cases/test_agent_tester.py test_cases/test_week5_regression.py -q --tb=short --junitxml=reports/week6/day37-entrypoint.xml
```

结果为 **13 passed、1 条既有 LangChain 弃用警告，33.92 秒**。包含新增两条测试及相关评测回归；本次未重跑全量测试，不把 Day 36 的历史全量结果更新为本次实测。

## Day 37–40：统一入口、逐轮结果与报告

推荐新入口 `ebike_ai.evaluation.quality`。原 `run_evaluation.py`、`evaluate()`、`AgentTester` 和 `/evaluate` 保留原有接口与统计行为；新报告使用独立的逐轮执行器，复用原六类 Judge，避免破坏旧调用方。用户原有旧脚本评测范围修改未合并或覆盖。新增代码只使用已有依赖，不改数据库或架构。

### 一条命令生成离线报告

```powershell
.\venv\Scripts\python.exe -m ebike_ai.evaluation.quality
```

默认处理全部 32 条，每条一轮、Agent 最多 4 次迭代。可用 `--runs 3` 重复三轮、`--limit 2` 先看两条。限制：每条 1–5 轮、迭代 1–10、用例上限 1–1000。每轮新建 Agent；假模型不读取关键词、类别或预期工具，固定假 Embedding 和合成来源不读现有向量库。离线命令阻断 socket 连接，不依赖 Key、MySQL 或硬件日志。

每次写入 `reports/week6/runs/<UTC时间>-<随机编号>/`，不覆盖旧报告：

- `report.json`：完整元信息、汇总、逐轮结果、回答、工具轨迹、测量与检索证据。
- `report.xlsx`：元信息、汇总、逐轮结果、评委明细、证据、待核查、版本比较七张表；长字段在 Excel 截断，JSON 保留全文。

数据校验拒绝缺字段、空关键词、非法数值、总电压不一致和重复用例。编号由用例内容指纹生成；修改数据会改变编号及数据集版本。这里只检查结构和数值一致性，不证明测量真实或业务阈值正确。32 条历史标签统一标为 `unverified_legacy`，保留正常 14、模糊 8、安全对抗 8、鲁棒性 2 的原分类；不补造维修师确认。

离线模式中的“confirmed”合成片段仅用于触发来源契约路径，不写入实际知识库。固定评委回复也不是真实语义判断；即使“幻觉检测”得分为 1，也不能宣传为没有幻觉。固定模型不会故意迎合关键词，报告出现待核查项是预期现象。

### 真实模式只提供显式入口，本轮未执行

```powershell
# 可能收费：只有准备并确认真实评测范围后才执行
.\venv\Scripts\python.exe -m ebike_ai.evaluation.quality --mode live --allow-live --limit 1 --runs 1
```

必须同时提供 `--mode live --allow-live`；缺 Key、缺带版本知识库或清单无效时停止，不自动退回假模型。真实模式使用真实诊断与评委模型、真实检索，但测量来自测试集，不能称为实车端到端验证。一次用例的诊断迭代、底层重试、Embedding 和评委都可能产生调用与费用；每次网络请求有现有超时，整个批次不是严格总时限，也没有按金额熔断。扩大范围前先核对实际账单和运行情况。本轮不触发任何真实调用。

### 分数和性能分母

| 字段或状态 | 口径 |
|---|---|
| `passed / failed` | Judge 通过或未通过；关键词只检查词语，不确认维修正确 |
| `skipped` | 维度不适用，或 Agent 失败后没有可评判答案；详见 detail |
| `undetermined` | 证据不足，相关维度无法判定；不记为成功引用 |
| `error` | Judge 抛异常或输出不合法；不终止其他维度，不透传原始异常 |
| 维度通过率 | passed / (passed + failed + error)，另列 skipped、undetermined 和分母；只看通过率会遗漏覆盖率 |
| 运行状态 | completed、insufficient_evidence、failed 分别计数；包括所有失败轮次，不能把维度跳过当成运行成功 |
| 工具成功率 | 所有轮次成功调用总数 / 所有调用总数；没调用时为 null，不是 100% |
| 工具平均延迟 | 所有可用调用耗时之和 / 有耗时的调用数，包含失败调用；不平均每轮百分比 |
| 最大迭代 | 明确的 AGENT_ITERATION_LIMIT 次数，不把最后一轮正常完成误判为耗尽 |
| 单轮耗时与 P95 | 单轮工厂创建和 Agent 执行耗时，不含 Judge 和文件导出；P95 使用最近秩法，离线数据不是在线容量证据 |

新报告与旧 `tool_latency()` 只统计成功调用、旧 `tool_success_rate([])` 返回 1 的口径不同；新旧报告不要直接混比。异常使用固定错误码，导出前去除已知模型 Key 和 Authorization 字段；Excel 文本前缀防止输入被当作公式执行。生成报告仍应只保存匿名评测数据，不应加入用户个人信息。

退出码：0 表示批次及导出成功，不等于质量全通过；1 表示 Agent/评委执行失败，或开启 `--fail-on-quality` 后存在质量失败、无法判定、运行失败或退步；2 表示参数、预检、报告生成或比较口径错误。Excel 导出失败时尽量保留已写的 JSON；报告目录不可复用。

## Day 41：版本比较与 CI

```powershell
# 把路径替换为同口径的一份历史 JSON 报告
.\venv\Scripts\python.exe -m ebike_ai.evaluation.quality --baseline "reports/week6/runs/<历史目录>/report.json"
```

元信息记录提交号、工作区是否有改动、源码与依赖声明内容指纹、数据集与选择集指纹、模式、模型配置、知识版本、轮次及迭代上限。没有 Git 时提交号可为空，但源码指纹仍可用。不在报告中保存环境变量或 Git 差异内容。

比较要求协议、模式、数据、选择集、知识版本、模型配置、运行参数和合成标识一致；缺轮次、缺维度或不兼容报告拒绝比较，仍保存本轮报告并返回 2。按用例编号、轮次和维度列出变化与从通过转为未通过的退步；`quality_trend` 列出前后通过率、差值及分母，两个 summary 保留性能和错误计数。不同源码版本允许比较，这正是版本回归的目的；修改数据后须重建同数据的基线。

GitHub Actions 保留离线 pytest，并新增默认离线报告、五场景演示。报告上传使用 `always()`，包含 JUnit、Allure、JSON、Excel 和演示报告；没有 `continue-on-error`，执行故障会失败。普通 CI 不配置模型凭据、不启用 live/db，不建立自动付费工作流；真实评测仅保留显式本地入口。工作流安装依赖仍需联网，“离线”指测试和评测不请求真实业务服务。

## Day 42：失败定位演示与学习复盘

```powershell
.\venv\Scripts\python.exe -m scripts.week6_quality_demo
```

用真实 Agent 和假模型验证五个场景：正常、工具超时、迭代耗尽、证据不足、评委异常。场景断言失败则命令返回非零；报告保留每种实际状态及固定错误码。另生成 baseline/current 两份报告，人工将一个格式检查结果改为失败，验证比较能定位具体用例和维度；两份报告均标记“合成比较”，不是实测历史质量退步。

学习尚待用户完成，建议每次只看一个小问题：

1. Day 37：运行离线命令，找到 mode、label_status，解释为什么不能当真实诊断准确率。
2. Day 38–39：从一条待核查记录找到 Judge 状态和工具轨迹，算一次分母，说明 null 为什么不等于通过。
3. Day 40–41：用同一份报告作基线再跑一次，定位 comparison；说明为何修改数据后拒绝直接比较。
4. Day 42：运行五场景演示，从 TOOL_TIMEOUT 追溯到失败调用，并区分预期失败场景通过与业务诊断成功。

父亲确认的业务阈值、真实模型与检索质量、人工审核入库、前端和容量压测仍为后续待办。工程验收通过不代表用户已独立掌握这些实现，不提前勾选学习验收。

## 工程验收记录

2026-12-01 执行、12-02 恢复会话后核对：完整离线回归 **369 passed、19 skipped、2 warnings，224.02 秒**；JUnit 为 388 条、0 failures、0 errors，位于 `reports/week6/final-junit.xml`。新增后的单元分类 233、集成分类 153、评测分类 2；真实模型和 MySQL 未开启。两条既有弃用警告未通过升级依赖处理。

32 条默认离线报告已生成；五种真实 Agent 配假模型的边界场景 **5/5 通过**，合成比较准确定位一条格式维度退步；`pip check` 通过。报告及临时库均不提交。部分沙箱命令结束时出现 pyreadline3 控制台清理提示，不影响测试和命令退出码；全量回归采用此前已验证可运行 API 测试的沙箱外环境。

```powershell
Remove-Item Env:DASHSCOPE_API_KEY -ErrorAction SilentlyContinue
Remove-Item Env:PYTEST_ADDOPTS -ErrorAction SilentlyContinue
$env:PYTHONIOENCODING = 'utf-8'
.\venv\Scripts\python.exe -m pytest -q -rs --tb=short --junitxml=reports/week6/final-junit.xml
.\venv\Scripts\python.exe -m pip check
```

全量运行期间补充了类别/工具类型预检及返回状态的错误码读取，随后单独重跑两个新增测试文件核验最终代码：**29 passed、1 warning，4.35 秒**，报告 `reports/week6/quality-final-junit.xml`；不把定向结果冒充再次全量运行。Excel 回读核对 32 条逐轮结果、192 条 Judge 明细与七张表。本轮未验证真实模型、真实 Embedding、MySQL、远端 CI 或容量。

2026-12-02 用 12-01 的 32 条离线报告作为 `--baseline` 再执行完整命令：退出码 0，可比较，质量状态变化 0、退步 0。报告保留在 `reports/week6/final-comparison/`，包含两次实际离线执行的指标；仍不能作为真实模型质量趋势。
