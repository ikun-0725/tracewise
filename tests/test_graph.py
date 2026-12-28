import json

import pytest
from langchain_core.messages import AIMessage

from tracewise import FIXTURE
from tracewise.agent import run_diagnosis
from tracewise.cli import load_case
from tracewise.demo_model import LocalPolicy
from tracewise.report import CHECK, DECLARED, ENV, SEARCH, SOURCE, TRACE
from tracewise.safety import Project


class Script:
    def __init__(self, *messages):
        self.messages = iter(messages)

    def bind_tools(self, tools):
        self.names = {t.name for t in tools}
        return self

    def invoke(self, messages):
        return next(self.messages)


def batch(offset, *pairs):
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "args": args, "id": str(i)}
            for i, (name, args) in enumerate(pairs, offset)
        ],
    )


def answer(*ids):
    return AIMessage(
        content=json.dumps(
            dict(hypothesis="仍需排查", evidence=ids, verify="单独复现", unknown="没有执行")
        )
    )


def initial():
    return batch(1, (TRACE, {}), (DECLARED, {}), (ENV, {"packages": "tracewise-core"}))


def play(*messages):
    return run_diagnosis(*load_case("conflict"), Script(*messages))


def test_same_failure_different_metadata_changes_plan_and_conclusion():
    a, ta = load_case("conflict")
    b, tb = load_case("compatible")
    assert ta == tb and a.root == b.root
    conflict = run_diagnosis(a, ta, LocalPolicy(demo=True))
    compatible = run_diagnosis(b, tb, LocalPolicy(demo=True))
    assert conflict["status"] == compatible["status"] == "complete"
    assert conflict["events"][-1]["tool"] == CHECK
    assert conflict["events"][-1]["data"]["valid"] is True
    assert "1.9.8" in conflict["report"]["hypothesis"]
    assert CHECK not in [e["tool"] for e in compatible["events"]]
    assert "1.9.8" not in compatible["report"]["hypothesis"]
    assert "不足" in compatible["report"]["hypothesis"]


def test_unknown_is_not_empty_environment(tmp_path):
    p, trace = load_case("missing")
    unknown = run_diagnosis(Project.open(tmp_path), trace, LocalPolicy())
    empty = run_diagnosis(p, trace, LocalPolicy())
    assert "环境未知" in unknown["report"]["unknown"]
    assert "未发现 Pillow" not in unknown["report"]["hypothesis"]
    assert "未发现 Pillow" in empty["report"]["hypothesis"]


def test_repair_once_and_keep_prior_events():
    result = play(initial(), answer("E1", "E2", "E99"), answer("E1", "E2", "E3"))
    assert result["status"] == "complete" and result["repairs"] == 1
    assert [e["id"] for e in result["events"]] == ["E1", "E2", "E3"]


@pytest.mark.parametrize(
    "bad",
    [
        answer("E1"),
        answer("E1", "E2", "E3", "E4"),
        AIMessage(content="not a report"),
        answer("E1", "E2", "E2", "E3"),
    ],
)
def test_unverified_claims_suppressed(bad):
    result = play(initial(), bad, bad)
    assert result["status"] == "invalid_report" and result["report"] is None
    assert result["repairs"] == 1 and result["tool_count"] == 3


def test_failed_tool_result_is_not_evidence():
    denied = batch(4, (SOURCE, {"path": "other.py", "line": 1}))
    bad = answer("E1", "E2", "E3", "E4")
    result = play(initial(), denied, bad, bad)
    assert "error" in result["events"][-1]["data"]
    assert result["status"] == "invalid_report"


def test_duplicate_request_stops_before_second_execution():
    result = play(initial(), batch(4, (TRACE, {})))
    assert (result["status"], result["tool_count"]) == ("repeated", 3)


def test_unknown_tool_rejects_entire_batch():
    result = play(batch(1, (TRACE, {}), ("not_a_tool", {})))
    assert (result["status"], result["tool_count"]) == ("invalid_call", 0)


def searches(first, count):
    return batch(
        first, *[(SEARCH, {"query": f"pip check {i}"}) for i in range(first, first + count)]
    )


@pytest.mark.parametrize(
    ("batches", "expected"),
    [
        ([searches(1, 5)], 0),
        ([searches(i, 4) for i in (1, 5, 9, 13)], 12),
        ([searches(i, 1) for i in range(1, 7)], 5),
    ],
)
def test_batch_total_and_turn_limits(batches, expected):
    result = play(*batches)
    assert (result["status"], result["tool_count"]) == ("budget", expected)
    assert result["report"] is None


def test_transport_error_preserves_evidence():
    result = play(initial())
    assert result["status"] == "model_error" and result["tool_count"] == 3


def test_no_source_tool_without_permission(tmp_path):
    model = Script(batch(1, (SOURCE, {"path": "service.py", "line": 1})))
    result = run_diagnosis(Project.open(tmp_path, allow_source=False), "ImportError: bad", model)
    assert SOURCE not in model.names
    assert result["status"] == "invalid_call"


def test_all_offline_cases_have_real_source_and_retrieval():
    for case in ("conflict", "compatible", "missing"):
        result = run_diagnosis(*load_case(case), LocalPolicy(demo=True))
        tools = {e["tool"]: e["data"] for e in result["events"]}
        assert result["status"] == "complete"
        assert not any("error" in v for v in tools.values())
        assert "import " in tools[SOURCE]["window"][0]["text"]
        assert tools[SEARCH]["hits"][0]["citation"].startswith("knowledge/python-imports.md:")


def test_unrelated_conflict_keeps_full_path_and_skips_check():
    """异常指向 yaml.nodes 时，保留完整模块路径，附带冲突只作证据，不发无关候选核对。"""
    project, _ = load_case("conflict")
    text = "ModuleNotFoundError: No module named 'yaml.nodes'"
    result = run_diagnosis(project, text, LocalPolicy(demo=True))
    assert result["status"] == "complete"
    assert CHECK not in [e["tool"] for e in result["events"]]
    assert "yaml.nodes" in result["report"]["hypothesis"]
    assert "PyYAML" in result["report"]["hypothesis"]
    assert "另有依赖冲突" in result["report"]["unknown"]
    env = next(e["data"] for e in result["events"] if e["tool"] == ENV)
    assert "pyyaml" in env["requested"]


@pytest.mark.parametrize(
    ("message", "failed"),
    [
        ("module 'numpy' has no attribute 'complex'", "complex"),
        ("module 'numpy' has no attribute 'aray'. Did you mean: 'array'?", "aray"),
    ],
)
def test_attribute_error_requests_module_and_keeps_failed_name(tmp_path, message, failed):
    """属性异常应把所属模块加入查询，并在异常消息中保留原失败属性名。"""
    text = "AttributeError: " + message
    result = run_diagnosis(Project.open(tmp_path), text, LocalPolicy())
    env = next(e["data"] for e in result["events"] if e["tool"] == ENV)
    assert "numpy" in env["requested"]
    trace = next(e["data"] for e in result["events"] if e["tool"] == TRACE)
    assert failed in trace["message"]


def test_broken_installed_version_does_not_produce_conflict_or_candidate():
    """已安装版本不可解析时，不产生确定冲突，也不触发示例候选核对。"""
    env = json.loads((FIXTURE / "lab_environment.json").read_text(encoding="utf-8"))
    env["packages"][0]["version"] = "broken"
    project, trace = load_case("conflict")
    broken = Project.open(project.root, demo_environment={**env, "available": True})
    result = run_diagnosis(broken, trace, LocalPolicy(demo=True))
    data = {e["tool"]: e["data"] for e in result["events"]}
    assert data[ENV]["invalid_versions"] == ["tracewise-core"]
    assert data[ENV]["conflicts"] == []
    assert CHECK not in data
    assert "存在版本冲突" not in result["report"]["hypothesis"]
    assert "1.9.8" not in result["report"]["hypothesis"]
