from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

MAX_TRACEBACK_CHARS = 60_000
MAX_SOURCE_BYTES = 160_000
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    "site-packages",
    "dist-packages",
    "build",
    "dist",
    "target",
    "coverage",
    "htmlcov",
}
SENSITIVE_NAMES = {"credentials", "secrets", "id_rsa", "id_ed25519", "credentials.py", "secrets.py"}
_SECRET_PATTERNS = (
    re.compile(
        r"""(?i)\b(?:\w*api[_-]?key|\w*token|password|passwd|\w*secret)\b["']?\s*[:=]\s*(?:"[^"\n]*"|'[^'\n]*'|[^\s,;]+)"""
    ),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"(?i)\b(?:bearer|basic)\s+[^\s,;]+"),
    re.compile(r"(?i)\b[\w+.-]+://[^/@\s]+@"),
)


@dataclass(frozen=True)
class Project:
    """保存一次诊断获准访问的项目目录、解释器和示例数据。"""

    root: Path
    python: Path | None
    demo_environment: dict | None = None
    allow_source: bool = True

    @classmethod
    def open(cls, root: str | Path, python=None, demo_environment=None, *, allow_source=True):
        base = Path(root).expanduser().resolve(strict=True)
        if not base.is_dir():
            raise ValueError("项目路径必须是一个目录")
        # 不自动执行项目自带的虚拟环境；解释器必须由调用方明确指定。
        interpreter = Path(python).expanduser().absolute() if python else None
        if interpreter and not interpreter.is_file():
            raise ValueError("指定的 Python 解释器不存在")
        return cls(base, interpreter, demo_environment, allow_source)


def sensitive(path: Path) -> bool:
    return path.name.lower() in SENSITIVE_NAMES or path.name.lower().startswith(".env")


def safe_relative(project: Project, raw: str | Path) -> Path:
    candidate = Path(raw)
    if str(raw).replace("\\", "/").startswith("//") or ".." in PureWindowsPath(raw).parts:
        raise ValueError("不允许网络路径或父级跳转")
    absolute = candidate if candidate.is_absolute() else project.root / candidate
    parts = absolute.relative_to(project.root).parts
    cursor = project.root
    for part in parts:
        cursor /= part
        if (
            part.lower() in SKIP_DIRS
            or sensitive(cursor)
            or ":" in part
            or cursor.is_symlink()
            or getattr(cursor, "is_junction", lambda: False)()
        ):
            raise ValueError("拒绝读取受限目录、凭据或链接")
    resolved = absolute.resolve(strict=True)
    resolved.relative_to(project.root)
    if not resolved.is_file() or resolved.stat().st_size > MAX_SOURCE_BYTES:
        raise ValueError("只读取大小受限的普通文件")
    return resolved


def redact(text: str) -> str:
    result = text[:MAX_TRACEBACK_CHARS]
    for pattern in _SECRET_PATTERNS:
        result = pattern.sub("[REDACTED]", result)
    return "".join(ch if ch in "\n\t" or ch.isprintable() else " " for ch in result)
