"""单测从已引用环境记录提取的事实、约束对照与候选探测。"""

import json

from tracewise.report import (
    DECLARED,
    ENV,
    ConstraintCheck,
    Fact,
    _probe,
    constraint_checks,
    environment_facts,
)


def _env_event(ref, data):
    return {"tool": ENV, "id": ref, "data": data}


def test_fact_forbids_extra_fields_and_requires_strict_types():
    assert Fact(evidence="E3", kind="unknown")
    try:
        Fact(evidence="E3", kind="unknown", extra="not allowed")
    except Exception:
        pass
    else:
        raise AssertionError("Fact 应禁止额外字段")
    try:
        Fact(evidence="E3", kind="unknown", version=2)
    except Exception:
        pass
    else:
        raise AssertionError("Fact 应要求严格类型")


def test_environment_facts_only_uses_cited_successful_records():
    env = {
        "available": True,
        "requested": ["numpy", "pillow"],
        "packages": [{"name": "NumPy", "version": "2.0"}],
        "truncated": False,
    }
    events = [
        _env_event("E3", env),
        _env_event("E4", {"error": "tool failed"}),
        _env_event("E5", {**env, "requested": ["pandas"], "packages": []}),
    ]
    facts = environment_facts(events, {"E3"})
    assert facts == [
        Fact(evidence="E3", kind="available"),
        Fact(evidence="E3", kind="installed", package="numpy", version="2.0"),
        Fact(evidence="E3", kind="not_found", package="pillow"),
    ]
    assert environment_facts(events, {"E4"}) == []


def test_only_confirm_absence_when_complete_and_requested():
    absent = Fact(evidence="E3", kind="not_found", package="pillow")
    base = {"available": True, "requested": ["pillow"], "packages": [], "truncated": False}
    assert absent in environment_facts([_env_event("E3", base)], {"E3"})
    for change in (
        {"available": False},
        {"truncated": True},
        {"requested": []},
        {"packages": [{"name": "Pillow", "version": "10"}]},
    ):
        assert absent not in environment_facts([_env_event("E3", {**base, **change})], {"E3"})


def test_unknown_snapshot_yields_only_unknown_fact():
    env = {"available": False, "source": "no interpreter selected"}
    assert environment_facts([_env_event("E3", env)], {"E3"}) == [
        Fact(evidence="E3", kind="unknown")
    ]


def test_ambiguous_versions_are_not_installed_or_missing():
    env = {
        "available": True,
        "requested": ["pyyaml"],
        "packages": [{"name": "PyYAML", "version": "1.0"}],
        "ambiguous_versions": {"pyyaml": ["1.0", "2.0"]},
        "truncated": False,
    }
    facts = environment_facts([_env_event("E3", env)], {"E3"})
    assert Fact(evidence="E3", kind="ambiguous", package="pyyaml") in facts
    assert not any(f.kind == "installed" and f.package == "pyyaml" for f in facts)
    assert not any(f.kind == "not_found" and f.package == "pyyaml" for f in facts)


def test_constraint_checks_compare_only_requested_batches():
    requirements = [
        {"name": name, "scope": "runtime", "specifier": ">=2"}
        for name in ("NumPy", "pandas", "other")
    ]
    events = [
        {"tool": DECLARED, "id": "E2", "data": {"requirements": requirements}},
        _env_event(
            "E3",
            {
                "available": True,
                "requested": ["numpy"],
                "packages": [{"name": "numpy", "version": "2.5"}],
                "truncated": False,
            },
        ),
        _env_event(
            "E4",
            {
                "available": True,
                "requested": ["pandas"],
                "packages": [{"name": "pandas", "version": "1.0"}],
                "truncated": False,
            },
        ),
    ]
    checks = constraint_checks(events, {"E2", "E3", "E4"})
    assert all(isinstance(c, ConstraintCheck) for c in checks)
    assert [
        (c.package, c.environment_evidence, c.status) for c in checks if c.reason != "not_queried"
    ] == [("numpy", "E3", "satisfied"), ("pandas", "E4", "violated")]
    # 声明 other 在所有批次都没查，只提示一次未查询。
    assert [c.package for c in checks if c.reason == "not_queried"] == ["other"]


def test_constraint_checks_preserve_absence_and_partial_uncertainty():
    requirements = [{"name": "demo", "scope": "runtime", "specifier": ">=2"}]
    declared = {"tool": DECLARED, "id": "E2", "data": {"requirements": requirements}}
    empty = {
        "available": True,
        "requested": ["demo"],
        "packages": [],
        "truncated": False,
    }
    (check,) = constraint_checks([declared, _env_event("E3", empty)], {"E2", "E3"})
    assert (check.status, check.reason) == ("not_found", None)

    for change, expected, reason in (
        ({"truncated": True}, "unknown", "snapshot_truncated"),
        ({"available": False}, "unknown", "environment_unavailable"),
        ({"ambiguous_versions": {"demo": ["2.0", "3.0"]}}, "unknown", "ambiguous_versions"),
    ):
        (check,) = constraint_checks(
            [declared, _env_event("E3", {**empty, **change})], {"E2", "E3"}
        )
        assert (check.status, check.reason) == (expected, reason)


def test_package_probe_cites_only_batches_that_queried_the_package():
    trace = {"exception_type": "ModuleNotFoundError", "message": "No module named 'PIL'"}
    events = [
        _env_event("E3", {"available": True, "requested": ["numpy"], "packages": []}),
        _env_event("E4", {"available": True, "requested": ["pillow"], "packages": []}),
        _env_event("E5", {"available": True, "requested": ["pillow"], "packages": []}),
    ]
    probe = _probe(trace, events, {"E3", "E4", "E5"})
    assert probe.package == "pillow"
    assert probe.status == "queried"
    assert probe.evidence == ["E4", "E5"]
    assert _probe(trace, events, {"E3"}).status == "not_queried"
    plain = {"exception_type": "ValueError", "message": "bad value"}
    assert _probe(plain, events, {"E3", "E4"}) is None


def test_facts_json_round_trip_is_stable():
    fact = Fact(evidence="E3", kind="installed", package="demo", version="2.0")
    assert Fact.model_validate_json(json.dumps(fact.model_dump())) == fact
