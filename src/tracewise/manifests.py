"""在不执行构建代码的前提下，解析有限范围的依赖声明。"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from .safety import Project, redact, safe_relative

MANIFEST_NAMES = (
    "pyproject.toml",
    "requirements.txt",
    "requirements.in",
    "requirements-dev.txt",
    "constraints.txt",
    "setup.cfg",
    "Pipfile",
    "Pipfile.lock",
    "poetry.lock",
    "uv.lock",
)
MAX_MANIFESTS = 12
MAX_ITEMS = 80
_INCLUDE = re.compile(r"^(-r|-c|--requirement|--constraint)(?:\s+|=)?(.+)$")


def inspect_manifests(project: Project):
    manifests, items, notices = [], [], []
    visited: set[tuple[Path, str]] = set()

    def add(raw, source, line, scope):
        if not isinstance(raw, str) or len(raw) > 300:
            notices.append(f"{source}: skipped invalid or long requirement")
            return
        if len(items) >= MAX_ITEMS:
            notices.append("requirement limit reached")
            return
        try:
            req = Requirement(raw)
        except InvalidRequirement:
            notices.append(f"{source}: skipped unsupported syntax")
            return
        if req.url:
            notices.append(f"{source}: skipped direct URL")
            return
        items.append(
            {
                "name": req.name,
                "specifier": str(req.specifier),
                "raw": redact(raw),
                "source": source,
                "line": line,
                "scope": scope,
                "marker": str(req.marker) if req.marker else None,
            }
        )

    def toml(content, source):
        try:
            data = tomllib.loads(content)
        except (tomllib.TOMLDecodeError, RecursionError):
            notices.append(f"{source}: invalid TOML")
            return
        config = data.get("project", {})
        if not isinstance(config, dict):
            notices.append("invalid project table")
            return
        sections = [("runtime", config.get("dependencies", []))]
        for key, mapping in [
            ("extra", config.get("optional-dependencies", {})),
            ("group", data.get("dependency-groups", {})),
        ]:
            if isinstance(mapping, dict):
                sections.extend((f"{key}:{k[:50]}", v) for k, v in mapping.items())
        for scope, values in sections:
            if not isinstance(values, list):
                notices.append("invalid dependency list")
                continue
            for raw in values:
                # tomllib 不提供源码位置，因此这里不虚构行号。
                add(raw, source, None, scope)

    def read(path, scope, depth=0):
        if depth > 3 or len(visited) >= MAX_MANIFESTS:
            notices.append("include limit reached")
            return
        try:
            safe = safe_relative(project, path)
            if (safe, scope) in visited:
                return
            visited.add((safe, scope))
            source = safe.relative_to(project.root).as_posix()
            manifests.append({"path": source, "bytes": safe.stat().st_size})
            if safe.suffix.lower() not in {".txt", ".in"} and source != "pyproject.toml":
                notices.append(f"{source}: detected only; not parsed")
                return
            content = safe.read_text(encoding="utf-8-sig", errors="replace")
        except (OSError, ValueError, RuntimeError):
            notices.append("file refused or unavailable")
            return
        if source == "pyproject.toml":
            toml(content, source)
            return
        for n, raw in enumerate(content.splitlines(), 1):
            line = raw.split(" #", 1)[0].strip()
            if not line or line.startswith("#"):
                continue
            match = _INCLUDE.match(line)
            if match:
                child = Path(match[2].strip())
                if child.suffix.lower() not in {".txt", ".in"} or child.anchor or ":" in str(child):
                    notices.append("unsupported include")
                    continue
                kind = "constraint" if match[1] in {"-c", "--constraint"} else scope
                read(safe.parent / child, kind, depth + 1)
            else:
                add(line, source, n, scope)

    for name in MANIFEST_NAMES:
        path = project.root / name
        if path.exists():
            scope = {"constraints.txt": "constraint", "requirements-dev.txt": "dev"}.get(
                name, "runtime"
            )
            read(path, scope)
    return {
        "manifests": manifests,
        "requirements": items,
        "notices": list(dict.fromkeys(notices))[:12],
    }


def grouped_requirements(project: Project):
    grouped: dict[str, list[dict]] = {}
    for req in inspect_manifests(project)["requirements"]:
        grouped.setdefault(canonicalize_name(req["name"]), []).append(req)
    return grouped
