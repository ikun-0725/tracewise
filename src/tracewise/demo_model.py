"""离线策略根据已收集的观察结果决策，不调用模型服务。"""

from __future__ import annotations

import json

from langchain_core.messages import AIMessage
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from .report import CHECK, DECLARED, ENV, SEARCH, SOURCE, TRACE, Report, observations
from .tools import MAX_ARGUMENT_CHARS, MAX_PACKAGE_COUNT
from .traceback_parser import (
    DISTRIBUTIONS,
    MAX_PACKAGE_CHARS,
    distribution_candidate,
    import_path,
)


def _batch(offset, requests):
    calls = [
        {"name": name, "args": args, "id": f"local-{i}"}
        for i, (name, args) in enumerate(requests, offset + 1)
    ]
    return AIMessage(content="", tool_calls=calls)


def _declared(manifest):
    return [
        r for r in manifest.get("requirements", []) if r["scope"] == "runtime" and not r["marker"]
    ]


def _names(trace, manifest):
    """异常候选排在清单之前，按 PEP 规范化稳定去重并跳过超长声明。"""
    names = []
    if package := distribution_candidate(trace):
        names.append(package)
    names.extend(r["name"] for r in _declared(manifest))
    unique = dict.fromkeys(canonicalize_name(name) for name in names)
    eligible = [name for name in unique if len(name) <= MAX_PACKAGE_CHARS]
    return ",".join(eligible[:MAX_PACKAGE_COUNT])


def _direct_mismatch(manifest, env, key):
    """只对照与异常候选包相关的声明，避免无关包的差异盖过本次问题。"""
    installed = {canonicalize_name(d["name"]): d["version"] for d in env.get("packages", [])}
    for req in _declared(manifest):
        if not key or canonicalize_name(req["name"]) != key:
            continue
        raw = installed.get(key)
        try:
            version = Version(raw) if raw else None
            if version and not SpecifierSet(req["specifier"]).contains(version, prereleases=True):
                return f"{req['raw']} 与所选环境的 {raw} 不一致。"
        except (InvalidVersion, InvalidSpecifier):
            continue
    return ""


def _report(events, by_name):
    trace, manifest, env = (by_name.get(k, {}) for k in (TRACE, DECLARED, ENV))
    exc = trace.get("exception_type")
    path = import_path(trace)
    module = path.partition(".")[0] if path else ""
    package = distribution_candidate(trace)
    key = canonicalize_name(package) if package else ""
    conflicts = env.get("conflicts", [])
    related = [
        row for row in conflicts if key in (row["package"], canonicalize_name(row["dependent"]))
    ]
    cause = "现有证据不足以确定根因。"
    verify = "比对实际启动解释器、入口与项目目录，保留完整的最后一段异常，在独立环境做最小复现。"
    unknown = "未执行目标代码，运行时行为尚未验证。"
    if related and exc == "ImportError":
        row = related[0]
        cause = (
            f"{row['dependent']} 要求 {row['package']}{row['requires']}，"
            f"但当前是 {row['installed']}。存在版本冲突；是否导致本次导入错误仍需复现确认。"
        )
        if CHECK in by_name:
            check = by_name[CHECK]
            if check.get("valid") is True:
                cause += (
                    f"按示例假设将直接依赖改为 {check['candidate_version']}，"
                    "该版本满足已核对的反向约束。"
                )
            elif check.get("valid") is False:
                cause += "示例候选版本未通过约束核对。"
        verify = (
            "先查插件支持范围和符号变更记录。在一次性环境对齐依赖，重新解析后做 pip check，"
            "再复现原导入；若仍失败，转查同名模块遮蔽或循环导入。"
        )
        unknown = (
            "候选版本是否已发布、可安装并导出所需符号尚未验证；"
            "版本冲突也不能单独证明导入失败由此导致。"
        )
    elif exc == "ModuleNotFoundError":
        cause = f"当前导入路径无法解析模块 {path or '（名称未知）'}。"
        if module in DISTRIBUTIONS:
            cause += f"{module} 通常由 {package} 提供。"
        installed = {canonicalize_name(d["name"]) for d in env.get("packages", [])}
        verify = (
            "核对启动器、工作目录和导入名对应的分发包。若实际环境已包含该包，转查路径和包布局。"
        )
        unknown = "导入名不一定等于分发名，不能据此直接安装同名包。"
        if key and key in installed:
            cause += f"已找到 {package} 的分发记录，仍需核对导入路径。"
            unknown += "探针独立启动，不能还原原进程的模块搜索路径。"
        elif key and env.get("available") and not env.get("truncated") and key in env["requested"]:
            cause += f"当前环境未发现 {package} 的分发记录。"
    elif mismatch := _direct_mismatch(manifest, env, key):
        cause = mismatch + "环境可能与项目声明不同步，尚不能据此判断异常根因。"
        verify = "在独立环境按原项目声明重新解析并复现；若报错不变，排除这项版本差异。"
    elif exc == "ImportError":
        cause = "优先排查导出符号变化、同名模块遮蔽或循环导入。已收集的元数据不足以认定版本冲突。"
        verify = (
            "核对实际加载路径、公开 API 和导入顺序；即使 pip check 通过，也要单独复现失败导入。"
        )
        unknown = "未验证加载的文件、符号是否存在或模块是否初始化完成。"
    # 让附带冲突留在证据里，但不把另一个包的版本当成本次异常的根因。
    if len(conflicts) > (1 if related and exc == "ImportError" else 0):
        unknown += "环境中另有依赖冲突，是否与本次异常相关仍需核实。"
    if not env.get("available"):
        unknown = "环境未知，未采集到安装元数据；" + unknown
    if trace.get("collection_blocks"):
        unknown += "本次只分析最后一段收集错误，其余报错请分开检查。"
    if trace.get("group_type") and trace["group_type"] != exc:
        unknown += "只分析异常组最后一个显示的分支，其他分支需单独核对。"
    ids = [e["id"] for e in events if "error" not in e["data"]]
    return Report(hypothesis=cause[:890], evidence=ids, verify=verify, unknown=unknown)


class LocalPolicy:
    def __init__(self, *, demo=False):
        self.demo = demo
        self.candidate = None

    def configure_case(self, project):
        """候选版本只从当前示例配置读取，普通诊断不使用。"""
        if self.demo:
            self.candidate = (project.demo_environment or {}).get("candidate")

    def bind_tools(self, tools):
        self.tools = {t.name for t in tools}
        return self

    def invoke(self, messages):
        events = observations(messages)
        if not events:
            return _batch(0, [(TRACE, {}), (DECLARED, {})])
        facts = {e["tool"]: e["data"] for e in events}
        trace = facts[TRACE]
        if ENV not in facts:
            names = _names(trace, facts[DECLARED])
            steps = [(ENV, {"packages": names})]
            if SOURCE in self.tools and trace.get("frames"):
                frame = trace["frames"][-1]
                args = {"path": frame["path"], "line": frame["line"]}
                if len(json.dumps(args)) <= MAX_ARGUMENT_CHARS:
                    steps.append((SOURCE, args))
            exc = trace.get("exception_type", "")
            if exc in ("ImportError", "ModuleNotFoundError"):
                steps.append((SEARCH, {"query": exc + " " + trace.get("message", "")[:120]}))
            return _batch(len(events), steps)
        # 仅当导入异常候选与观测到的冲突相关时，才核对示例候选版本。
        candidate = self.candidate
        if (
            self.demo
            and candidate
            and CHECK not in facts
            and trace.get("exception_type") == "ImportError"
            and canonicalize_name(distribution_candidate(trace))
            == canonicalize_name(candidate["package"])
            and any(
                c["package"] == canonicalize_name(candidate["package"])
                for c in facts[ENV].get("conflicts", [])
            )
        ):
            return _batch(len(events), [(CHECK, candidate)])
        return AIMessage(content=_report(events, facts).model_dump_json())
