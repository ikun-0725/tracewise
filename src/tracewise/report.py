"""校验报告结构和证据编号，不把引用存在误当成结论正确。"""

from __future__ import annotations

import json
import re
from typing import Literal

from langchain_core.messages import ToolMessage
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .safety import redact
from .traceback_parser import distribution_candidate

TRACE = "analyze_traceback"
DECLARED = "inspect_project_manifests"
ENV = "inspect_python_environment"
SOURCE = "read_traceback_frame"
SEARCH = "search_python_knowledge"
CHECK = "validate_candidate_version"
REQUIRED = {TRACE, DECLARED, ENV}


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    hypothesis: str = Field(min_length=2, max_length=900)
    evidence: list[str] = Field(min_length=1, max_length=12)
    verify: str = Field(min_length=2, max_length=900)
    unknown: str = Field(min_length=2, max_length=900)


class Fact(BaseModel):
    """由本轮已引用的成功环境记录生成的可核对事实。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    evidence: str
    kind: Literal["unknown", "available", "installed", "not_found", "ambiguous"]
    package: str | None = None
    version: str | None = None


def environment_facts(events, refs):
    """只从引用的成功快照生成事实；部分列表不能证明某个包没有安装。"""
    result = []
    for event in events:
        ref, data = event["id"], event["data"]
        if event["tool"] != ENV or ref not in refs or "error" in data:
            continue
        if not data.get("available"):
            result.append(Fact(evidence=ref, kind="unknown"))
            continue
        result.append(Fact(evidence=ref, kind="available"))
        ambiguous = set(data.get("ambiguous_versions", {}))
        seen = set(ambiguous)
        for name in sorted(ambiguous):
            result.append(Fact(evidence=ref, kind="ambiguous", package=name))
        for row in data["packages"]:
            name = canonicalize_name(row["name"])
            if name in ambiguous:
                continue
            seen.add(name)
            result.append(
                Fact(evidence=ref, kind="installed", package=name, version=row["version"])
            )
        if not data.get("truncated"):
            for name in sorted(set(data["requested"]) - seen):
                result.append(Fact(evidence=ref, kind="not_found", package=name))
    return list(dict.fromkeys(result))


class ConstraintCheck(BaseModel):
    """程序直接比较清单约束与环境记录，不代表运行时兼容。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    relation: Literal["project_declaration", "reverse_dependency"]
    manifest_evidence: str | None = None
    environment_evidence: str
    package: str
    dependent: str | None = None
    declared: str
    installed: str | None
    status: Literal["satisfied", "violated", "not_found", "unknown"]
    reason: (
        Literal[
            "environment_unavailable",
            "snapshot_truncated",
            "not_queried",
            "ambiguous_versions",
            "incomplete_metadata",
        ]
        | None
    ) = None


class PackageProbe(BaseModel):
    """候选分发包是否在本轮成功批次中被查询，以及对应的证据编号。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    package: str | None
    status: Literal["queried", "not_queried", "unmapped"]
    evidence: list[str]


def _probe(trace, events, refs):
    if trace.get("exception_type") not in ("ImportError", "ModuleNotFoundError", "AttributeError"):
        return None
    name = distribution_candidate(trace)
    if not name:
        return PackageProbe(package=None, status="unmapped", evidence=[])
    package = canonicalize_name(name)
    batches = [
        e["id"]
        for e in events
        if e["tool"] == ENV and e["id"] in refs and package in e["data"].get("requested", [])
    ]
    return PackageProbe(
        package=package, status="queried" if batches else "not_queried", evidence=batches
    )


def _compare_version(data, package, installed, specifier, *, reverse=False, known=True):
    """同一份快照对直接声明和反向约束使用相同的版本判据。"""
    if not data.get("available"):
        return "unknown", "environment_unavailable"
    if package in data.get("ambiguous_versions", {}):
        return "unknown", "ambiguous_versions"
    if not known:
        return "unknown", "incomplete_metadata"
    if installed is None:
        if package not in data.get("requested", []):
            return "unknown", "not_queried"
        if data.get("truncated"):
            return "unknown", "snapshot_truncated"
        # 反向要求本身不证明目标包应当存在，条件可能依赖激活的扩展。
        if reverse:
            return "unknown", "incomplete_metadata"
        return "not_found", None
    try:
        matches = specifier.contains(Version(installed), prereleases=True)
    except InvalidVersion:
        return "unknown", "incomplete_metadata"
    return ("satisfied" if matches else "violated"), None


def constraint_checks(events, refs):
    """比较无 marker 的运行时声明与同次采集到的安装元数据。"""
    manifests = [
        event
        for event in events
        if event["tool"] == DECLARED and event["id"] in refs and "error" not in event["data"]
    ]
    environments = [
        event
        for event in events
        if event["tool"] == ENV and event["id"] in refs and "error" not in event["data"]
    ]
    if not environments:
        return []

    queried = {name for e in environments for name in e["data"].get("requested", [])}
    result = []
    for manifest in manifests:
        for environment in environments:
            data = environment["data"]
            packages = {
                canonicalize_name(row["name"]): row["version"] for row in data.get("packages", [])
            }
            for requirement in manifest["data"].get("requirements", []):
                if requirement.get("scope") != "runtime" or requirement.get("marker"):
                    continue
                declared = requirement.get("specifier", "")
                if not declared:
                    continue
                try:
                    specifier = SpecifierSet(declared)
                except InvalidSpecifier:
                    continue
                package = canonicalize_name(requirement["name"])
                # 只和真正查过该包的批次比较。所有批次都没查时只留一条未查询提示。
                if package not in data.get("requested", []):
                    if package in queried or environment is not environments[0]:
                        continue
                installed = packages.get(package)
                if package not in queried:
                    status, reason = "unknown", "not_queried"
                else:
                    status, reason = _compare_version(data, package, installed, specifier)
                result.append(
                    ConstraintCheck(
                        relation="project_declaration",
                        manifest_evidence=manifest["id"],
                        environment_evidence=environment["id"],
                        package=package,
                        declared=declared,
                        installed=installed,
                        status=status,
                        reason=reason,
                    )
                )

    # 反向约束来自环境探针记录；未知 marker 仍显示 unknown，不推定冲突。
    for environment in environments:
        data = environment["data"]
        packages = {
            canonicalize_name(row["name"]): row["version"] for row in data.get("packages", [])
        }
        for relation in data.get("reverse", []):
            package = canonicalize_name(relation["package"])
            installed = packages.get(package)
            declared = relation.get("requires", "")
            try:
                specifier = SpecifierSet(declared)
            except InvalidSpecifier:
                status, reason = "unknown", "incomplete_metadata"
            else:
                status, reason = _compare_version(
                    data, package, installed, specifier, reverse=True, known=relation.get("known")
                )
            result.append(
                ConstraintCheck(
                    relation="reverse_dependency",
                    environment_evidence=environment["id"],
                    package=package,
                    dependent=canonicalize_name(relation["dependent"]),
                    declared=declared,
                    installed=installed,
                    status=status,
                    reason=reason,
                )
            )
    return list(dict.fromkeys(result))


def observations(messages):
    return [json.loads(m.content) for m in messages if isinstance(m, ToolMessage)]


def validate_report(text, events):
    try:
        report = Report.model_validate_json(text)
    except (ValidationError, ValueError, TypeError):
        return None
    ids = {e["id"]: e["tool"] for e in events if "error" not in e["data"]}
    refs = set(report.evidence)
    if len(refs) != len(report.evidence) or not refs <= ids.keys():
        return None
    if not REQUIRED.issubset({ids[k] for k in refs}):
        return None
    for field in ("hypothesis", "verify", "unknown"):
        value = getattr(report, field)
        if re.search(r"(?<![A-Za-z0-9_])E[0-9]+(?![A-Za-z0-9_])", value):
            return None
        setattr(report, field, redact(value))
    return report.model_dump()


def summary(event):
    name, data = event["tool"], event["data"]
    if "error" in data:
        return "未取到证据：" + data["error"]
    if name == TRACE:
        return f"{data['exception_type']}: {data['message']}"[:230]
    if name == DECLARED:
        facts = []
        for req in data["requirements"][:5]:
            loc = req["source"] + (f":{req['line']}" if req["line"] else "")
            facts.append(f"{loc}  {req['raw']} ({req['scope']})")
        if len(data["requirements"]) > 5 or data.get("truncated"):
            facts.append("仅展示前 5 条，更多见 JSON，结果有上限")
        if data["notices"]:
            facts.append("注意：" + "；".join(data["notices"][:2]))
        return "\n".join(facts) or "没有读到支持的依赖声明"
    if name == ENV:
        if not data["available"]:
            return "环境未知：" + data["source"]
        status = {0: "通过", 1: "发现问题", None: "不可用"}.get(data["pip_check_exit"], "未知")
        lines = [f"Python {data['python']} · pip check：{status}"]
        lines.extend(f"{d['name']} {d['version']}" for d in data["packages"])
        seen = {canonicalize_name(d["name"]) for d in data["packages"]}
        missing = [name for name in data["requested"] if name not in seen]
        if missing and not data["truncated"]:
            lines.append("未找到分发记录：" + ", ".join(missing))
        for r in data["conflicts"][:3]:
            lines.append(
                f"冲突：{r['dependent']} 要求 {r['package']}{r['requires']}，实际 {r['installed']}"
            )
        if not data["conflicts"]:
            for r in data["reverse"][:2]:
                if r["known"]:
                    lines.append(f"{r['dependent']} 要求 {r['package']}{r['requires']}")
        if data.get("truncated"):
            lines.append("部分结果已截断")
        return "\n".join(lines)
    if name == SOURCE:
        line = int(data["citation"].rsplit(":", 1)[1])
        return (
            data["citation"] + "  " + next(r["text"] for r in data["window"] if r["line"] == line)
        )
    if name == SEARCH:
        hits = data["hits"]
        return hits[0]["citation"] + "  " + hits[0]["heading"] if hits else "未检索到相关段落"
    if name == CHECK:
        label = {True: "满足已核对的范围", False: "不满足", None: "信息不足"}[data["valid"]]
        if "reason" in data:
            return label + "：" + data["reason"]
        replaced = "；".join(data["replaces_current_declarations"]) or "未发现无条件直接声明"
        return (
            f"{data['package']} {data['candidate_version']} · {label}（仅元数据）"
            f"\n假设替换：{replaced}"
        )
    return "未知工具"
