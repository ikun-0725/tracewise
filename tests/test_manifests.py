from pathlib import Path

from tracewise.manifests import grouped_requirements, inspect_manifests
from tracewise.safety import Project


def test_fixture_manifest_reports_exact_ranges():
    root = Path(__file__).parents[1] / "fixtures" / "broken_app"
    project = Project.open(root)
    groups = grouped_requirements(project)
    assert groups["tracewise-core"][0]["specifier"] == "<3,>=2"
    assert groups["tracewise-plugin"][0]["specifier"] == "==1.4.0"
    result = inspect_manifests(project)
    assert result["manifests"][0]["path"] == "requirements.txt"


def test_requirements_include_is_bounded_and_stays_inside_project(tmp_path):
    (tmp_path / "requirements.txt").write_text("-r more.txt\n", encoding="utf-8")
    (tmp_path / "more.txt").write_text("rich>=14\n", encoding="utf-8")
    project = Project.open(tmp_path)
    result = inspect_manifests(project)
    assert [x["name"] for x in result["requirements"]] == ["rich"]
    (tmp_path / "requirements.txt").write_text("-r ../escape.txt\n", encoding="utf-8")
    assert inspect_manifests(project)["requirements"] == []
