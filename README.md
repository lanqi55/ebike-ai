<h1 align="center">Ebike AI</h1>

<p align="center"><strong>电动车维修工作台与 AI 诊断测评工具</strong></p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#离线测评">评测 Agent</a> ·
  <a href="#系统架构">系统架构</a> ·
  <a href="docs/development.md">开发指南</a> ·
  <a href="docs/blog/ebike-agent-architecture.md">设计详解</a>
</p>

**Ebike AI** 把故障描述、测量数据、AI 建议和人工审核保存在同一张维修工单上。即使多辆车同时送修，诊断也只使用当前工单选中的测量。维修师修正建议后，原文和依据仍可回查。

仓库还提供一套可独立运行的 **Agent 测评工具**。开发者可以批量回放用例，检查工具调用和知识引用，并在两次运行之间定位退步的用例。

![维修工作台，左侧按工单查看故障，右侧为当前车辆录入测点、读数和数据来源](docs/assets/workshop.png)

## 快速开始

**无需 API Key、MySQL 或实体车辆。** 准备好 Git 和支持 `--wait` 的 Docker Compose，首次构建需联网下载镜像和依赖。

```bash
git clone https://github.com/lanqi55/ebike-ai.git
cd ebike-ai
docker compose build workshop
docker compose up -d --no-build --wait
```

在 Docker 宿主机打开 [维修工作台](http://127.0.0.1:18007)，试着处理一张“灯不亮，仍可骑行”的工单。

1. **建单**　选择演练车辆 `DEMO-001`，填写未使用过的工单编号和故障现象。
2. **选择证据**　录入一条模拟测量，来源选“模拟数据”。保存后勾选该记录，点击“使用选定证据诊断”。
3. **人工审核**　选择“修正建议”，填写理由和判断。保存并刷新页面，核对原建议、修正结论和关联测量。

<details>
<summary>查看人工修正后的记录</summary>

![刷新后可同时看到维修师修正结论、AI 原始建议和审核理由](docs/assets/review.png)

</details>

演示使用 SQLite 和固定答复，数据保存在 Docker 命名卷中。运行 `docker compose stop` 可暂停服务。也可以[不用 Docker 在本机启动](docs/development.md#本机工作台)。

## 离线测评

离线测评直接运行 Agent 的工具调用循环，用固定模型和合成检索结果代替外部服务。它可以独立运行，无需启动工作台。

在仓库根目录[创建并激活 Python 3.10 虚拟环境](docs/development.md#安装)，然后运行以下命令。

```bash
python -m pip install -e ".[dev]"
python -m ebike_ai.evaluation.quality --mode offline --output reports/quality
```

默认运行 [32 条维修用例](src/ebike_ai/evaluation/test_cases.json)。每次运行会在 `reports/quality/` 下新建一个目录，包含逐轮记录 `report.json` 和可筛选的 `report.xlsx`。

| 想查什么 | 报告里看什么 |
| --- | --- |
| Agent 选对工具了吗？ | 对照预期工具与实际调用轨迹。工具执行成功，也可能选错了工具。 |
| 回答引用的资料从哪里来？ | 核对本轮返回的片段、文档版本、确认状态和引用编号。 |
| 哪些用例发生了退步？ | 用 `--baseline` 指定上一次的 `report.json`，按用例、轮次和评分维度查看差异。 |

首次运行时，32 条用例可能全部显示“待核查”。固定模型每轮都检索资料，而用例可能要求读取测量或不调用工具。报告会保留这些差异，离线得分不能代表真实维修准确率。

要看超时、证据不足和评委异常如何进入报告，可运行 `python -m scripts.demo.quality_demo`。

## 系统架构

```mermaid
flowchart LR
    UI["Vue 工作台"] --> API["FastAPI"]
    API --> S["工单服务"]
    S --> DB[("工单、测量与审核")]
    S -->|离线演示| Fake["固定答复"]
    S -->|本单测量快照| A["Agent 工具循环"]
    A -->|真实诊断| T["通义千问"]
    A -->|真实检索| K[("Chroma 知识库")]
    E["离线测评"] -->|注入固定模型和工具| A
    A -->|测评轨迹与回答| J["质量检查与性能统计"]
    J --> R["JSON / Excel"]
```

- **工单隔离**　[工单服务](src/ebike_ai/services/workshop.py)在调用模型前检查测量归属。跨工单请求会被拒绝，不会触发诊断或写入错误记录。
- **诊断可追溯**　[维修策略](src/ebike_ai/diagnosis/policy.py)检查本轮检索结果与引用。证据不足时提示复检，人工修正单独保存。
- **跨场景复用**　[工具循环](src/ebike_ai/core/loop.py)和[测评执行器](src/ebike_ai/evaluation/runner.py)可接入其他业务。[图书馆藏示例](examples/library_agent.py)用同一套代码区分“在架零本”和“未收录”。

## 测试与文档

```bash
python -m pytest -q
```

默认跳过真实模型、MySQL 和浏览器测试。[GitHub Actions](.github/workflows/ci.yml) 分别运行离线回归与 Vue 构建、Selenium 浏览器测试。

| 文档 | 内容 |
| --- | --- |
| [开发指南](docs/development.md) | 本机启动、API、模型配置、测试命令和常见问题 |
| [架构与设计取舍](docs/blog/ebike-agent-architecture.md) | 证据归属、事务边界、并发测试与压测结果 |
| [测评报告说明](docs/development.md#解读报告) | 六项质量检查、性能指标、版本比较和失败定位 |
| [工单接口](docs/development.md#基础-api) | 建单、追加测量、发起诊断和提交审核 |

> 当前版本供本地演示和测试使用，流程止于诊断审核。维修结论需由维修师结合实车检查确认。工作台尚未提供身份认证，请勿直接暴露到公网。
