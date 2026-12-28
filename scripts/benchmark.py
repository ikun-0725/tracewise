"""用固定合成输入跑离线规则，逐例核对主判断、禁止片段与未知状态。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from tracewise.agent import run_diagnosis
from tracewise.demo_model import LocalPolicy
from tracewise.safety import Project

CASES = Path(__file__).with_name("diagnosis_cases.json")


def simulate(row):
    """在独立临时目录中构造最小项目与合成环境快照。"""
    snapshot = None
    if row["packages"] is not None:
        packages = [
            {"name": name, "version": version, "requires_dist": requires[0] if requires else []}
            for name, version, *requires in row["packages"]
        ]
        snapshot = {"packages": packages, "python": "3.12.8"}
    with TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "requirements.txt").write_text(row["requirements"], encoding="utf-8")
        project = Project.open(root, demo_environment=snapshot)
        return run_diagnosis(project, row["error"], LocalPolicy())


def judge(row, result):
    """本阶段只核对完成状态、主判断、禁止片段和未知状态；结构化事实留到 D12。"""
    report = result.get("report") or {}
    text = report.get("hypothesis", "")
    checks = {
        "complete": result["status"] == "complete",
        "topic": row["include"] in text,
        "forbidden": row["exclude"] not in text,
        "uncertainty": row["kind"] != "unknown" or "环境未知" in report.get("unknown", ""),
    }
    return [name for name, passed in checks.items() if not passed]


def evaluate():
    rows = json.loads(CASES.read_text(encoding="utf-8"))
    if len(rows) < 12 or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("案例不足或编号重复")
    passed = 0
    for row in rows:
        result = simulate(row)
        failures = judge(row, result)
        passed += not failures
        print(row["id"], ",".join(failures) or "OK", "calls=", result["tool_count"])
    print(f"合成案例通过 {passed}/{len(rows)}")
    return passed == len(rows)


if __name__ == "__main__":
    raise SystemExit(0 if evaluate() else 1)
