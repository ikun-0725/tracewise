import json
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from tracewise import KNOWLEDGE_DIR
from tracewise.environment import Environment, capture, filtered, validate_candidate
from tracewise.manifests import inspect_manifests
from tracewise.retrieval import LocalKnowledge
from tracewise.safety import Project, redact, safe_relative
from tracewise.tools import build_tools


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        "credentials.py",
        ".git/config",
        ".venv/lib.py",
        "../outside.py",
        "//server/share/source.py",
    ],
)
def test_blocked_paths(tmp_path, path):
    root = tmp_path / "project"
    root.mkdir()
    if not path.startswith("//"):
        f = root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("not for the agent")
    with pytest.raises(ValueError):
        safe_relative(Project.open(root), path)


def test_oversize_and_frame_boundary(tmp_path):
    (tmp_path / "large.py").write_bytes(b"x" * 160001)
    with pytest.raises(ValueError):
        safe_relative(Project.open(tmp_path), "large.py")
    (tmp_path / "test.py").write_text('password="not public"\n' * 10)
    trace = '  File "test.py", line 5, in f\nValueError: bad'
    tools = build_tools(Project.open(tmp_path), trace, LocalKnowledge(KNOWLEDGE_DIR))
    source = next(t for t in tools if t.name == "read_traceback_frame")
    data = source.invoke({"path": "test.py", "line": 5})
    assert "not public" not in data and len(json.loads(data)["window"]) == 7
    assert "error" in json.loads(source.invoke({"path": "test.py", "line": 6}))


def test_redact_and_no_remote_requirements(tmp_path):
    assert "example-value" not in redact('Bearer example-value\npassword="example-value"')
    (tmp_path / "requirements.txt").write_text("demo @ https://example.org/example-value\n")
    assert "example-value" not in str(inspect_manifests(Project.open(tmp_path)))


def test_optional_requirements_not_runtime_or_fake_line(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies=["main>=1"]\n[project.optional-dependencies]\ndev=["extra"]'
    )
    items = inspect_manifests(Project.open(tmp_path))["requirements"]
    assert [r["scope"] for r in items] == ["runtime", "extra:dev"]
    assert all(r["line"] is None for r in items)


def test_target_interpreter_is_opt_in(tmp_path, monkeypatch):
    def unexpected(*a, **kw):
        pytest.fail("unexpected execution")

    monkeypatch.setattr("tracewise.environment.subprocess.run", unexpected)
    env = capture(Project.open(tmp_path))
    assert env["available"] is False
    assert validate_candidate(Project.open(tmp_path), "demo", "2", ">=2", env)["valid"] is None


def test_explicit_trusted_python_and_filtered_metadata(tmp_path):
    env = capture(Project.open(tmp_path, sys.executable))
    assert env["available"] and env["python"] == sys.version.split()[0]
    assert [r["name"].lower() for r in filtered(env, ["packaging"])["packages"]] == ["packaging"]


def test_one_capture_for_concurrent_tools(tmp_path, monkeypatch):
    calls = []

    def record(p):
        calls.append(p)
        return {"available": False}

    monkeypatch.setattr("tracewise.environment.capture", record)
    env = Environment(Project.open(tmp_path))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: env.snapshot(), range(8)))
    assert len(calls) == 1


def test_target_marker_not_host_marker(tmp_path):
    env = {
        "packages": [{"name": "client", "requires_dist": ['demo<2; python_version < "3.10"']}],
        "markers": {"python_version": "3.9"},
    }
    p = Project.open(tmp_path)
    assert validate_candidate(p, "demo", "2", ">=2", env)["valid"] is False
    env["markers"] = {}
    assert validate_candidate(p, "demo", "2", ">=2", env)["valid"] is None


def test_include_cycle_is_finite(tmp_path):
    (tmp_path / "requirements.txt").write_text("-r more.txt\n")
    (tmp_path / "more.txt").write_text("-r requirements.txt\ntool>=1\n")
    assert len(inspect_manifests(Project.open(tmp_path))["requirements"]) == 1
