"""用真实解释器区分缺包、启动参数差异和同名模块遮蔽。

本阶段只断言进程退出码、原异常文本与环境请求，不访问尚未实现的验证字段。
"""

import json
import os
import subprocess
import sys
import venv

from typer.testing import CliRunner

from tracewise.cli import app
from tracewise.report import ENV


def _run(python, *args):
    return subprocess.run(
        [str(python), *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )


def _diagnose(root, python, failure_text):
    """把真实故障送入离线 check，返回各工具事件的数据。"""
    trace = root / "failure.txt"
    trace.write_text(failure_text, encoding="utf-8")
    result = CliRunner().invoke(
        app, ["check", "-p", str(root), "-t", str(trace), "--python", str(python), "--json"]
    )
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)
    assert body["status"] == "complete"
    return {event["tool"]: event["data"] for event in body["events"]}


def test_isolated_interpreter_vs_missing_package(tmp_path):
    """空环境确实缺包；-S 跳过 site 时探针仍能读到已安装的包。"""
    (tmp_path / "requirements.txt").write_text("PyYAML>=6,<7\n", encoding="utf-8")
    empty = tmp_path / "empty"
    venv.EnvBuilder(with_pip=False).create(empty)
    python = empty / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    missing = _run(python, "-I", "-B", "-c", "import yaml")
    assert missing.returncode != 0
    assert "ModuleNotFoundError: No module named 'yaml'" in missing.stderr.splitlines()[-1]
    events = _diagnose(tmp_path, python, missing.stderr)
    assert events[ENV]["source"] == "importlib.metadata"
    assert events[ENV]["requested"] == ["pyyaml"]
    assert events[ENV]["packages"] == []

    # 探针以独立进程启动，不继承故障进程的 -S 参数。
    hidden = _run(sys.executable, "-I", "-B", "-S", "-c", "import yaml")
    assert hidden.returncode != 0
    assert "ModuleNotFoundError: No module named 'yaml'" in hidden.stderr.splitlines()[-1]
    events = _diagnose(tmp_path, sys.executable, hidden.stderr)
    assert events[ENV]["requested"] == ["pyyaml"]
    assert any(row["name"].lower() == "pyyaml" for row in events[ENV]["packages"])

    # 只撤掉 -S，不安装或升级任何包，再执行同一条导入。
    restored = _run(sys.executable, "-I", "-B", "-c", "import yaml")
    assert restored.returncode == 0, restored.stderr


def test_local_module_shadows_pypackage(tmp_path):
    """本地同名文件遮蔽时，已安装的发行包仍会被 ENV 请求。"""
    (tmp_path / "requirements.txt").write_text("PyYAML>=6,<7\n", encoding="utf-8")
    (tmp_path / "yaml.py").write_text("# 本地同名模块\n", encoding="utf-8")
    failure = _run(
        sys.executable,
        "-I",
        "-B",
        "-c",
        "import sys; sys.path.insert(0, sys.argv[1]); import yaml.loader",
        str(tmp_path),
    )
    assert failure.returncode != 0
    assert "'yaml' is not a package" in failure.stderr
    events = _diagnose(tmp_path, sys.executable, failure.stderr)
    assert events[ENV]["requested"] == ["pyyaml"]
    assert any(row["name"].lower() == "pyyaml" for row in events[ENV]["packages"])


def test_numpy_attribute_control(tmp_path):
    """只复现属性访问，不导入第三方案例代码，也不声称还原了原帖环境。"""
    original = _run(
        sys.executable, "-I", "-B", "-c", "import numpy as np; print(np.dtype(np.complex))"
    )
    assert original.returncode != 0
    assert "AttributeError: module 'numpy' has no attribute 'complex'" in original.stderr
    control = _run(sys.executable, "-I", "-B", "-c", "import numpy as np; print(np.dtype(complex))")
    assert control.returncode == 0, control.stderr
    assert control.stdout.strip() == "complex128"
    events = _diagnose(tmp_path, sys.executable, original.stderr)
    assert events[ENV]["requested"] == ["numpy"]
    assert any(row["name"].lower() == "numpy" for row in events[ENV]["packages"])
