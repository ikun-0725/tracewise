"""运行带明确标签的离线检查，不调用模型或启动目标项目解释器。"""

from __future__ import annotations

import json
from pathlib import Path

from benchmark import evaluate

from tracewise import KNOWLEDGE_DIR
from tracewise.agent import run_diagnosis
from tracewise.cli import load_case
from tracewise.demo_model import LocalPolicy
from tracewise.environment import validate_candidate
from tracewise.report import CHECK, ENV, SOURCE, TRACE
from tracewise.retrieval import LocalKnowledge

LABELS = Path(__file__).with_name("retrieval_cases.json")


def main():
    runs = {}
    for case in ("conflict", "compatible", "missing"):
        project, trace = load_case(case)
        result = run_diagnosis(project, trace, LocalPolicy(demo=True))
        facts = {e["tool"]: e["data"] for e in result["events"]}
        runs[case] = facts
        print(
            f"{case:12} {result['status']:16} turns={result['rounds']} calls={result['tool_count']}"
        )
        if result["status"] != "complete" or any("error" in d for d in facts.values()):
            raise SystemExit(f"Incomplete evidence for {case}")
    a, b, c = runs.values()
    project, _ = load_case("conflict")
    incompatible = validate_candidate(
        project, "tracewise-core", "2.2.0", ">=2,<3", project.demo_environment
    )
    checks = {
        "same traceback / source": a[TRACE] == b[TRACE] and a[SOURCE] == b[SOURCE],
        "conflict dependency direction": any(
            d["dependent"] == "tracewise-plugin" and d["installed"] == "2.2.0"
            for d in a[ENV]["conflicts"]
        ),
        "candidate 1.9.8 conditional pass": a[CHECK]["valid"] is True
        and bool(a[CHECK]["replaces_current_declarations"]),
        "candidate 2.2.0 blocked": incompatible["valid"] is False
        and bool(incompatible["reverse_dependency_conflicts"]),
        "compatible skips candidate": not b[ENV]["conflicts"] and CHECK not in b,
        "PIL -> Pillow": c[ENV]["available"]
        and "pillow" in c[ENV]["requested"]
        and not c[ENV]["packages"]
        and c[TRACE]["exception_type"] == "ModuleNotFoundError",
    }
    for label, passed in checks.items():
        print("PASS" if passed else "FAIL", label)
    kb = LocalKnowledge(KNOWLEDGE_DIR)
    cases = json.loads(LABELS.read_text(encoding="utf8"))
    cases.extend(json.loads(LABELS.with_name("retrieval_extra.json").read_text(encoding="utf8")))
    ranks = []
    for query, expected in cases:
        hits = [d["citation"] for d in kb.search(query, limit=3)]
        rank = hits.index(expected) + 1 if expected in hits else 0
        ranks.append(rank)
        print(f"rank={rank or '-'}  {query}  ->  {expected}")
    print(
        f"Offline checks: {sum(checks.values())}/{len(checks)} | "
        f"BM25 Hit@1: {ranks.count(1)}/{len(cases)} | "
        f"Hit@3: {sum(bool(i) for i in ranks)}/{len(cases)}"
    )
    print("Curated fixtures and queries only. Not model accuracy.")
    # 独立记录新问法，保留漏检结果，不用这组问法调参。
    holdout = json.loads(LABELS.with_name("retrieval_holdout.json").read_text(encoding="utf8"))
    unseen = []
    for query, expected in holdout:
        hits = [d["citation"] for d in kb.search(query, limit=3)]
        rank = hits.index(expected) + 1 if expected in hits else 0
        unseen.append(rank)
        print("holdout", rank or "-", query)
    print(
        f"Holdout Hit@1 {unseen.count(1)}/{len(holdout)} | "
        f"Hit@3 {sum(map(bool, unseen))}/{len(holdout)}"
    )
    passed = evaluate()
    # 开发集只限制明显退步，个别排名变化仍需人工检查。
    retrieval_ok = len(ranks) >= 20 and ranks.count(1) >= 17 and sum(map(bool, ranks)) >= 19
    if not retrieval_ok:
        print("FAIL retrieval regression")
    return 0 if all(checks.values()) and passed and retrieval_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
