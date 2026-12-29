"""提供受限工具；项目目录、解释器、源码权限和知识库位置不由模型决定。"""

from __future__ import annotations

import json

from langchain_core.tools import tool
from packaging.utils import InvalidName, canonicalize_name

from .environment import Environment, filtered, validate_candidate
from .manifests import inspect_manifests
from .retrieval import LocalKnowledge
from .safety import Project, redact, safe_relative
from .traceback_parser import MAX_PACKAGE_CHARS, parse_traceback

# 单次环境查询的包名数量上限，与解析器的包名长度常量分开维护。
MAX_PACKAGE_COUNT = 12
MAX_ARGUMENT_CHARS = 2_000
MAX_RESULT_CHARS = 12_000


def _clean(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items()}
    return value


def encode(value):
    text = json.dumps(_clean(value), ensure_ascii=False)
    if len(text) > MAX_RESULT_CHARS:
        return json.dumps({"error": "result too large; narrow the request"})
    return text


def build_tools(project: Project, traceback_text: str, knowledge: LocalKnowledge):
    parsed = parse_traceback(traceback_text)
    env = Environment(project)
    frames = {(frame.path, frame.line) for frame in parsed.frames}

    @tool
    def analyze_traceback() -> str:
        """Get the final exception, message and ordered traceback frames (last 30)."""
        data = parsed.as_dict()
        data.pop("excerpt")
        # 按实际 JSON 长度收缩，保留最靠近异常的完整帧，不拼造可读路径。
        data = _clean(data)
        while data["frames"]:
            text = json.dumps(data, ensure_ascii=False)
            if len(text) <= MAX_RESULT_CHARS:
                return text
            data["frames"].pop(0)
            data["omitted_frames"] = data.get("omitted_frames", 0) + 1
        return encode(data)

    @tool
    def inspect_project_manifests() -> str:
        """Inspect project requirements. Optional/dev declarations are not runtime requirements."""
        data = inspect_manifests(project)
        while len(json.dumps(data, ensure_ascii=False)) > 10500 and data["requirements"]:
            data["truncated"] = True
            data["requirements"].pop()
        return encode(data)

    @tool
    def inspect_python_environment(packages: str) -> str:
        """Comma-separated distribution names (max 12). Return versions and reverse requirements.

        available=false means the environment is unknown, NOT that a package is missing.
        """
        names = [name.strip() for name in packages.split(",") if name.strip()]
        if len(names) > MAX_PACKAGE_COUNT or any(len(name) > MAX_PACKAGE_CHARS for name in names):
            return encode({"error": "request up to 12 short distribution names"})
        return encode(filtered(env.snapshot(), names))

    @tool
    def read_traceback_frame(path: str, line: int) -> str:
        """Read up to 3 lines on either side of an exact project frame from analyze_traceback."""
        if not project.allow_source or (path, line) not in frames or line < 1:
            return encode({"error": "source disabled or not a traceback frame"})
        try:
            source = safe_relative(project, path)
            if source.suffix.lower() not in {".py", ".pyi"}:
                raise ValueError
            rows = source.read_text(encoding="utf-8-sig", errors="replace").splitlines()
            if line > len(rows):
                raise ValueError
            window = [
                {"line": n, "text": redact(rows[n - 1])[:320]}
                for n in range(max(1, line - 3), min(len(rows), line + 3) + 1)
            ]
            return encode(
                {
                    "citation": f"{source.relative_to(project.root).as_posix()}:{line}",
                    "window": window,
                }
            )
        except (OSError, ValueError, RuntimeError):
            return encode({"error": "frame refused or unavailable"})

    @tool
    def search_python_knowledge(query: str) -> str:
        """BM25 over bundled notes. Use English exception or packaging terms. Not project facts."""
        return encode({"hits": knowledge.search(query, 3)})

    @tool
    def validate_candidate_version(package: str, version: str, proposed_constraint: str) -> str:
        """Check a hypothetical replacement against observed reverse metadata, not a resolver.

        Supply a distribution, an exact version and a PEP 440 range. null means inconclusive.
        """
        try:
            canonicalize_name(package, validate=True)
        except InvalidName:
            return encode({"error": "invalid distribution name"})
        return encode(
            validate_candidate(project, package, version, proposed_constraint, env.snapshot())
        )

    tools = [
        analyze_traceback,
        inspect_project_manifests,
        inspect_python_environment,
        search_python_knowledge,
        validate_candidate_version,
    ]
    if project.allow_source:
        tools.append(read_traceback_frame)
    return tools
