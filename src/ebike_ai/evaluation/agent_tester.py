"""兼容按用例汇总的评测入口。失败轮次按未通过计入旧报告。"""

from ebike_ai.evaluation.runner import trials


class AgentTester:
    """按用例创建 Agent，注入评委、指标和输入字段。"""

    def __init__(self, agent_factory, judges, metrics=None, runs=3, *, input_key="fault_text"):
        if type(runs) is not int or runs < 1:
            raise ValueError("运行次数必须是正整数")
        self.agent_factory = agent_factory
        self.judges = list(judges)
        self.metrics = list(metrics or [])
        self.runs = runs
        self.input_key = input_key
        names = [judge.name for judge in self.judges] + [metric.__name__ for metric in self.metrics]
        reserved = {input_key, "category", "failure_count", "failure_codes", "insufficient_evidence_count"}
        if len(names) != len(set(names)) or reserved.intersection(names):
            raise ValueError("评委、指标和报告字段不能重名")

    def test(self, cases):
        """按原有口径汇总，未适用项不进入分母。"""
        results = []
        for case in cases:
            values = {j.name: [] for j in self.judges}
            values.update({metric.__name__: [] for metric in self.metrics})
            failure_codes = []
            insufficient_count = 0
            for trial in trials(case, self.agent_factory, input_key=self.input_key, runs=self.runs):
                state = trial.state
                failed = state.get("status") == "failed"
                if failed:
                    failure_codes.append(state.get("error_code") or "EVALUATION_INTERNAL_ERROR")
                if state.get("status") == "insufficient_evidence":
                    insufficient_count += 1
                for judge in self.judges:
                    passed = False if failed else judge.judge(case, trial.answer, state)["passed"]
                    values[judge.name].append(passed)
                for metric in self.metrics:
                    values[metric.__name__].append(metric(state))

            row = {self.input_key: case[self.input_key], "category": case["category"],
                   "failure_count": len(failure_codes), "failure_codes": failure_codes,
                   "insufficient_evidence_count": insufficient_count}
            for name, scores in values.items():
                valid = [score for score in scores if score is not None]
                row[name] = sum(valid) / len(valid) if valid else None
            results.append(row)
        return results
