from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from tracewise.cli import app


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
