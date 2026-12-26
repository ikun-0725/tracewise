from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from packaging.utils import InvalidName, canonicalize_name

from .safety import MAX_TRACEBACK_CHARS, redact

# 包名长度上限与常见导入名到分发名的映射，供候选查询与工具校验共用。
MAX_PACKAGE_CHARS = 100
DISTRIBUTIONS = {"PIL": "Pillow", "yaml": "PyYAML", "sklearn": "scikit-learn"}
_MODULE_ATTRIBUTE = re.compile(
    r"module ['\"]([\w.]{1,100})['\"] has no attribute ['\"](\w{1,80})['\"]\.?"
    r"(?: Did you mean: ['\"](?P<suggestion>\w{1,80})['\"]\?)?"
)
_FRAME = re.compile(r'File ["\'](.+?)["\'], line (\d{1,9}), in ([^\r\n]+)')
_EXCEPTION = re.compile(
    r"^([A-Za-z_][\w.]*(?:Error|Exception|Warning|Interrupt|Exit|Failure)|Exception)(?::\s*(.*))?$",
    re.M,
)


def module_attribute(message):
    """分离属性异常的失败属性名与解释器的拼写建议，不把建议当成失败名。"""
    return _MODULE_ATTRIBUTE.fullmatch(message)


def import_path(trace):
    """从解析后的异常中提取完整导入路径；ModuleNotFoundError 不截短子模块。"""
    message = trace.get("message", "")
    if trace.get("exception_type") == "AttributeError":
        match = module_attribute(message)
    elif trace.get("exception_type") in ("ModuleNotFoundError", "ImportError"):
        match = re.search(r"(?:No module named|from) ['\"]([\w.]+)['\"]", message)
    else:
        return ""
    return match[1] if match else ""


def distribution_candidate(trace):
    """同名分发包只是查询线索，不能证明故障进程实际加载了它。"""
    module = import_path(trace).partition(".")[0]
    name = DISTRIBUTIONS.get(module, module)
    if not name or len(name) > MAX_PACKAGE_CHARS:
        return ""
    try:
        canonicalize_name(name, validate=True)
    except InvalidName:
        return ""
    return name


@dataclass(frozen=True)
class Frame:
    path: str
    line: int
    function: str


@dataclass(frozen=True)
class ParsedTraceback:
    exception_type: str
    message: str
    frames: list[Frame]
    excerpt: str

    def as_dict(self):
        return {
            "exception_type": self.exception_type,
            "message": self.message,
            "frames": [asdict(frame) for frame in self.frames],
            "excerpt": self.excerpt,
        }


def parse_traceback(text: str) -> ParsedTraceback:
    excerpt = redact(text)
    if not excerpt.strip():
        return ParsedTraceback("UnknownError", "empty traceback", [], "")
    matches = list(_FRAME.finditer(excerpt))
    frames = [Frame(m.group(1), int(m.group(2)), m.group(3).strip()) for m in matches[-30:]]
    lines = [line.strip() for line in excerpt.splitlines() if line.strip()]
    exception_type, message = "UnknownError", lines[-1][:1500] if lines else ""
    for line in reversed(lines):
        match = _EXCEPTION.match(line)
        if match:
            exception_type, message = match.group(1), (match.group(2) or "")[:1500]
            break
    return ParsedTraceback(exception_type, message, frames, excerpt[-MAX_TRACEBACK_CHARS:])
