"""每次诊断只采集一份环境信息，且只运行调用方明确选择的解释器。"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from collections.abc import Iterable

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import InvalidName, canonicalize_name
from packaging.version import InvalidVersion, Version

from .manifests import grouped_requirements
from .safety import Project

# 探针内容固定，不依赖目标环境中的额外命令或 packaging 库。
_PROBE = r"""
import sys, os, platform, json
from importlib.metadata import distributions
v = platform.python_version()
i = sys.implementation.version
iv = '%s.%s.%s' % i[:3]
if i.releaselevel != 'final':
    iv += i.releaselevel[0] + str(i.serial)
markers = dict(python_version='.'.join(v.split('.')[:2]), python_full_version=v,
  implementation_name=sys.implementation.name, implementation_version=iv,
  os_name=os.name, sys_platform=sys.platform, platform_machine=platform.machine(),
  platform_release=platform.release(), platform_system=platform.system(),
  platform_version=platform.version(),
  platform_python_implementation=platform.python_implementation())
packages = [dict(name=d.metadata.get('Name') or '',version=d.version or '',
                 requires_dist=d.requires or []) for d in distributions()]
print(json.dumps(dict(python=v, packages=packages, markers=markers),ensure_ascii=True))
"""


def _run(project, *args):
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "SYSTEMDRIVE", "LANG"}
    }
    env.update(PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_INDEX="1", PIP_CONFIG_FILE=os.devnull)
    try:
        proc = subprocess.run(
            [str(project.python), "-I", "-B", *args],
            timeout=10,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            env=env,
            shell=False,
            cwd=project.python.parent,
        )
        return proc.returncode, proc.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 124, ""


def capture(project: Project):
    if project.demo_environment is not None:
        return {**project.demo_environment, "source": "synthetic", "available": True}
    missing = {"available": False, "packages": [], "python": None, "pip_check_exit": None}
    if not project.python:
        return {**missing, "source": "no interpreter selected"}
    code, output = _run(project, "-c", _PROBE)
    if code or len(output) > 16_000_000:
        return {**missing, "source": "metadata unavailable"}
    try:
        snapshot = json.loads(output)
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("packages"), list):
            raise ValueError
    except ValueError:
        return {**missing, "source": "invalid metadata"}
    code, check = _run(project, "-m", "pip", "check")
    # pip check 检查整个环境，输出可能包含与当前项目无关的私有包名。
    status = code if code in (0, 1) and check.strip() else None
    return {**snapshot, "source": "importlib.metadata", "available": True, "pip_check_exit": status}


def _relations(snapshot, names):
    for dist in snapshot["packages"]:
        for raw in dist.get("requires_dist", []):
            try:
                req = Requirement(raw)
            except InvalidRequirement:
                continue
            key = canonicalize_name(req.name)
            if key not in names:
                continue
            active = True
            if req.marker:
                if not snapshot.get("markers") or "extra" in str(req.marker):
                    active = None
                else:
                    try:
                        active = req.marker.evaluate(environment=snapshot["markers"])
                    except (ValueError, KeyError):
                        active = None
            if active is False:
                continue
            yield {
                "dependent": dist["name"],
                "package": key,
                "requires": str(req.specifier),
                "known": active is True and not req.url,
            }


def filtered(snapshot, names: Iterable[str]):
    keys = sorted({canonicalize_name(n, validate=True) for n in names if 0 < len(n) <= 100})[:12]
    rows = [
        {"name": d["name"], "version": d["version"]}
        for d in snapshot["packages"]
        if canonicalize_name(d["name"]) in keys
    ]
    versions = {canonicalize_name(row["name"]): row["version"] for row in rows}
    # 显式解析版本，记录无法比较的记录，避免把坏版本误判成确定冲突。
    invalid = []
    parsed_versions = {}
    for name, raw in versions.items():
        try:
            parsed_versions[name] = Version(raw)
        except InvalidVersion:
            invalid.append(name)
    relations = list(_relations(snapshot, keys))
    conflicts = []
    for rel in relations:
        v = parsed_versions.get(rel["package"])
        if rel["known"] and v and not SpecifierSet(rel["requires"]).contains(v, prereleases=True):
            conflicts.append({**rel, "installed": versions[rel["package"]]})
    return {
        "source": snapshot["source"],
        "python": snapshot.get("python"),
        "available": snapshot["available"],
        "pip_check_exit": snapshot.get("pip_check_exit"),
        "requested": keys,
        "invalid_versions": invalid,
        "packages": rows[:12],
        "reverse": relations[:15],
        "conflicts": conflicts[:8],
        "truncated": len(relations) > 15 or len(conflicts) > 8 or len(rows) > 12,
    }


def validate_candidate(
    project: Project,
    package: str,
    candidate_version: str,
    proposed_constraint: str,
    environment: dict,
):
    try:
        name = canonicalize_name(package, validate=True)
        version = Version(candidate_version)
        spec = SpecifierSet(proposed_constraint)
        if not spec or not spec.contains(version, prereleases=True):
            raise ValueError
    except (InvalidVersion, InvalidName, InvalidSpecifier, ValueError):
        return {"valid": False, "reason": "Invalid package, version or unsatisfied proposed range"}
    if not environment.get("available", "packages" in environment):
        return {"valid": None, "reason": "No installed metadata; cannot check reverse requirements"}
    conflicts = []
    unknown = []
    checks = 0
    for rel in _relations(environment, {name}):
        if not rel["known"]:
            unknown.append(rel["dependent"])
            continue
        checks += 1
        if not SpecifierSet(rel["requires"]).contains(version, prereleases=True):
            conflicts.append(rel)
    declared = grouped_requirements(project).get(name, [])
    replaced = []
    other = []
    for item in declared:
        loc = item["source"] + (f":{item['line']}" if item["line"] else "")
        label = f"{loc} {item['raw']}"
        if item["scope"] == "runtime" and not item["marker"]:
            replaced.append(label)
        else:
            other.append(label)
            if not SpecifierSet(item["specifier"]).contains(version, prereleases=True):
                unknown.append(label)
    return {
        "valid": False if conflicts else (None if unknown or not checks else True),
        "package": name,
        "candidate_version": str(version),
        "proposed_constraint": str(spec),
        "checks": checks,
        "replaces_current_declarations": replaced[:8],
        "other_declarations": other[:8],
        "reverse_dependency_conflicts": conflicts[:8],
        "uncertain": unknown[:8],
        "note": "Only compares observed metadata; does not resolve, install or run a candidate.",
    }


class Environment:
    """在并行读取和候选版本检查之间复用同一份延迟加载的环境快照。"""

    def __init__(self, project):
        self.project = project
        self._snapshot = None
        self._lock = threading.Lock()

    def snapshot(self):
        with self._lock:
            if self._snapshot is None:
                self._snapshot = capture(self.project)
            return self._snapshot
