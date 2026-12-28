import json

from tracewise import FIXTURE
from tracewise.environment import filtered, validate_candidate
from tracewise.safety import Project


def test_candidate_respects_reverse_dependency_and_discloses_replaced_pin():
    root = FIXTURE
    env = json.loads((root / "lab_environment.json").read_text(encoding="utf-8"))
    result = validate_candidate(
        Project.open(root, demo_environment=env), "tracewise-core", "1.9.8", ">=1.9,<2", env
    )
    assert result["valid"] is True
    assert "requirements.txt:1 tracewise-core>=2,<3" in result["replaces_current_declarations"]
    assert "does not resolve" in result["note"]


def test_candidate_that_keeps_incompatible_v2_is_rejected():
    root = FIXTURE
    env = json.loads((root / "lab_environment.json").read_text(encoding="utf-8"))
    result = validate_candidate(
        Project.open(root, demo_environment=env), "tracewise-core", "2.2.0", ">=2,<3", env
    )
    assert result["valid"] is False
    assert result["reverse_dependency_conflicts"][0]["dependent"] == "tracewise-plugin"


def test_malformed_candidate_is_not_accepted(tmp_path):
    result = validate_candidate(
        Project.open(tmp_path), "demo", "not-a-version", ">=1", {"packages": []}
    )
    assert result["valid"] is False


def test_broken_installed_version_is_inconclusive_not_a_conflict():
    """无法解析的已安装版本应记为无效版本，而不是产生确定冲突。"""
    root = FIXTURE
    env = json.loads((root / "lab_environment.json").read_text(encoding="utf-8"))
    env["packages"][0]["version"] = "broken"
    snapshot = {**env, "source": "synthetic", "available": True}
    data = filtered(snapshot, ["tracewise-core", "tracewise-plugin"])
    assert data["invalid_versions"] == ["tracewise-core"]
    assert data["conflicts"] == []
    result = validate_candidate(
        Project.open(root, demo_environment=snapshot),
        "tracewise-core",
        "1.9.8",
        ">=1.9,<2",
        snapshot,
    )
    assert result["valid"] is True


def test_candidate_without_metadata_is_none(tmp_path):
    """环境未知时，候选核对只能给出信息不足（None），不能说无效或有效。"""
    result = validate_candidate(
        Project.open(tmp_path), "demo", "1.0", ">=1", {"available": False, "packages": []}
    )
    assert result["valid"] is None
