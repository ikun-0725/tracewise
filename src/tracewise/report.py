"""校验报告结构和证据编号，不把引用存在误当成结论正确。"""

from __future__ import annotations

import json
import re

from langchain_core.messages import ToolMessage
from packaging.utils import canonicalize_name
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .safety import redact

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
