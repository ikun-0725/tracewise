import json

from tracewise import FIXTURE
from tracewise.environment import validate_candidate
from tracewise.safety import Project


def test_candidate_respects_reverse_dependency_and_discloses_replaced_pin():
    root = FIXTURE
    env = json.loads((root / "lab_environment.json").read_text(encoding="utf-8"))
    result = validate_candidate(
        Project.open(root, demo_environment=env), "tracewise-core", "1.9.8", ">=1.9,<2", env
    )
    assert result["valid"]
    assert "requirements.txt:1 tracewise-core>=2,<3" in result["replaces_current_declarations"]
    assert "does not resolve" in result["note"]


def test_candidate_that_keeps_incompatible_v2_is_rejected():
    root = FIXTURE
    env = json.loads((root / "lab_environment.json").read_text(encoding="utf-8"))
    result = validate_candidate(
        Project.open(root, demo_environment=env), "tracewise-core", "2.2.0", ">=2,<3", env
    )
    assert not result["valid"]
    assert result["reverse_dependency_conflicts"][0]["dependent"] == "tracewise-plugin"


def test_malformed_candidate_is_not_accepted(tmp_path):
    result = validate_candidate(
        Project.open(tmp_path), "demo", "not-a-version", ">=1", {"packages": []}
    )
    assert not result["valid"]
