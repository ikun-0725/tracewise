"""CLI 端到端行为：离线文件输入、环境未知与用法错误。"""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from tracewise.cli import app

# 仅含异常文本，不依赖本机是否安装 Pillow
PIL_MISSING_TRACEBACK = (
    "Traceback (most recent call last):\n"
    '  File "thumbnail.py", line 1, in <module>\n'
    "    import PIL\n"
    "ModuleNotFoundError: No module named 'PIL'\n"
)


def test_demo_runs_graph_and_reports_tool_loop():
    result = CliRunner().invoke(app, ["demo"])
    assert result.exit_code == 0, result.output
    assert "DEMO REPLAY" in result.output
    assert "inspect_project_manifests" in result.output
    assert "validate_candidate_version" in result.output
    assert "DEMO REPLAY · 离线规则，非自主推理" in result.output
    assert "合成案例，未安装依赖或运行示例程序。" in result.output


def test_live_mode_requires_key_before_network(tmp_path: Path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    trace = tmp_path / "trace.txt"
    trace.write_text("ModuleNotFoundError: No module named 'demo'", encoding="utf-8")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = CliRunner().invoke(
        app, ["diagnose", "--project", str(project), "--traceback-file", str(trace)]
    )
    assert result.exit_code == 2
    assert "No API key configured" in result.output


def test_check_offline_file_without_interpreter_keeps_environment_unknown(tmp_path: Path):
    """不指定解释器时，check 应产出完整报告，但环境保持未知且不做未安装断言。"""
    project = tmp_path / "project"
    project.mkdir()
    trace = tmp_path / "trace.txt"
    trace.write_text(PIL_MISSING_TRACEBACK, encoding="utf-8")

    result = CliRunner().invoke(app, ["check", "-p", str(project), "-t", str(trace), "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["status"] == "complete"

    # E3：未选择解释器，安装元数据不可用，不能推断依赖缺失
    env = next(e for e in data["events"] if e["tool"] == "inspect_python_environment")
    assert env["data"]["available"] is False
    assert env["data"]["python"] is None
    assert env["data"]["packages"] == []
    assert env["data"]["conflicts"] == []

    assert "环境未知" in data["report"]["unknown"]
    assert "not_found" not in result.stdout


def test_check_multiple_collection_errors_only_uses_last_block(tmp_path: Path):
    """多段 pytest 收集错误只分析最后一段，并在报告中说明。"""
    trace = tmp_path / "failure.txt"
    trace.write_text(
        "_____ ERROR collecting tests/test_first.py _____\n"
        "tests/test_first.py:7: in <module>\n"
        "E   ModuleNotFoundError: No module named 'typer'\n"
        "_____ ERROR collecting tests/test_second.py _____\n"
        "tests/test_second.py:2: in <module>\n"
        "E   ModuleNotFoundError: No module named 'rank_bm25'\n",
        encoding="utf-8",
    )
    args = ["check", "-p", str(tmp_path), "-t", str(trace), "--json"]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)
    detail = next(e["data"] for e in body["events"] if e["tool"] == "analyze_traceback")
    assert detail["collection_blocks"] == 2
    assert [f["path"] for f in detail["frames"]] == ["tests/test_second.py"]
    assert "rank_bm25" in body["report"]["hypothesis"]
    assert "其余报错请分开检查" in body["report"]["unknown"]


def test_large_trace_keeps_exception_and_reports_omissions(tmp_path: Path):
    """60,000 字符内保留异常与省略标记，超限则按用法错误拒绝。"""
    path = tmp_path / "trace.txt"
    args = ["check", "-p", str(tmp_path), "-t", str(path), "--json"]
    frames = ["x" * 1800] * 29 + ["tail"]
    raw = "".join(f'  File "{name}.py", line 9, in test\n' for name in frames)
    raw += "ValueError: " + "a" * (60000 - len(raw) - len("ValueError: "))
    path.write_bytes(raw.encode())
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output[:180]
    run = json.loads(result.stdout)
    assert run["status"] == "complete"
    trace = run["events"][0]["data"]
    assert trace["exception_type"] == "ValueError" and trace["message_truncated"]
    assert trace["frames"][-1]["path"] == "tail.py"
    assert len(trace["frames"]) + trace["omitted_frames"] == len(frames)
    path.write_bytes((raw + "!").encode())
    assert CliRunner().invoke(app, args).exit_code == 2


def test_check_rejects_empty_and_invalid_utf8_traceback(tmp_path: Path):
    """空白文件与非法 UTF-8 文本都应返回用法错误（退出码 2）。"""
    project = tmp_path / "project"
    project.mkdir()

    empty = tmp_path / "empty.txt"
    empty.write_text("   \n", encoding="utf-8")
    result = CliRunner().invoke(app, ["check", "-p", str(project), "-t", str(empty), "--json"])
    assert result.exit_code == 2

    broken = tmp_path / "broken.txt"
    broken.write_bytes(b"\xff\xfe\x00invalid utf8")
    result = CliRunner().invoke(app, ["check", "-p", str(project), "-t", str(broken), "--json"])
    assert result.exit_code == 2
