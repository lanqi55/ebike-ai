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

Day 36 学习与实践已完成，Day 37 正在小步推进。Day 38–42 尚未实现或验收；真实模型费用、前端 E2E、容量压测不包含在本次工作中。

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

导入模块不执行 `main()`；直接运行模块仍执行原有真实评测流程，可能产生费用。离线/真实模式开关、缺 Key 的入口预检、数据校验与统一报告尚未实现，练习只运行测试，不直接运行批量评测命令。

新增 `test_cases/test_evaluation_entrypoint.py`：独立子进程导入时拦截数据读取、模型构造、评测、Excel 写入及网络连接；另用假对象验证显式 `main()` 仍连接数据、两个模型、评测和报告输出。修复前导入测试在读取 `test_cases.json` 时失败，形成真实红灯证据；测试不触发付费调用。

用户原有“前两条改为全部用例”的修改保持在工作区；提交入口修复时单独分离，不把用户原有修改混入提交。本步骤不改变报告位置、模型参数或评测次数。

2026-12-01 定向验证命令（执行前清除当前终端 Key 和 `PYTEST_ADDOPTS`，不启用真实服务）：

```powershell
.\venv\Scripts\python.exe -m pytest test_cases/test_evaluation_entrypoint.py test_cases/test_evaluation_failures.py test_cases/test_agent_tester.py test_cases/test_week5_regression.py -q --tb=short --junitxml=reports/week6/day37-entrypoint.xml
```

结果为 **13 passed、1 条既有 LangChain 弃用警告，33.92 秒**。包含新增两条测试及相关评测回归；本次未重跑全量测试，不把 Day 36 的历史全量结果更新为本次实测。
