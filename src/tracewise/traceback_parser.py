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
_COLLECTION_HEADER = re.compile(r"^_* *ERROR collecting .+$")
_PYTEST_FRAME = re.compile(r"^(.+?\.pyi?):(\d{1,9}): in (.+)$")
_EXCEPTION = re.compile(
    r"^((?:[A-Za-z_]\w*\.)*(?:Exception|Warning|[A-Za-z_]\w*"
    r"(?:Error|Exception|Warning|Interrupt|Exit|Failure|Group)))(?::\s*(.*))?$"
)
_TRACEBACK_START = re.compile(
    r"^(?:Traceback(?: \(most recent call last\))?:|"
    r"Exception Group Traceback \(most recent call last\):)$"
)
_GROUP_BRANCH = re.compile(r"^\+(?:-\+)?-+ (?:\d+|\.\.\.) -+$")
_GROUP = re.compile(r"^((?:Base)?ExceptionGroup)(?::\s*(.*))?$")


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
    group_type: str | None = None
    collection_blocks: int = 0
    omitted_frames: int = 0
    message_truncated: bool = False
    type_omitted: bool = False

    def as_dict(self):
        result = {
            "exception_type": self.exception_type,
            "message": self.message,
            "frames": [asdict(frame) for frame in self.frames],
            "excerpt": self.excerpt,
        }
        if self.omitted_frames:
            result["omitted_frames"] = self.omitted_frames
        if self.message_truncated:
            result["message_truncated"] = True
        if self.type_omitted:
            result["type_omitted"] = True
        if self.group_type:
            result["group_type"] = self.group_type
        if self.collection_blocks > 1:
            result["collection_blocks"] = self.collection_blocks
        return result


def _final_block(text: str) -> tuple[list[str], str | None, int]:
    """只保留最后一段异常。没有独立栈帧的子异常也不能沿用上一分支的帧。"""
    active = []
    group_type = None
    collection_blocks = 0
    for raw in text.splitlines():
        line = re.sub(r"^E\s+", "", raw.strip()).strip()
        if _COLLECTION_HEADER.fullmatch(line):
            collection_blocks += 1
            group_type = None
            active.clear()
            continue
        if group_type and _GROUP_BRANCH.fullmatch(line):
            active.clear()
            continue
        if group_type and re.fullmatch(r"\+-+", line):
            continue
        nested = line.startswith("|")
        if nested or line.startswith("+ "):
            line = line[1:].strip()
        if _TRACEBACK_START.fullmatch(line):
            active.clear()
            if not nested:
                group_type = None
            continue
        if match := _GROUP.fullmatch(line):
            group_type = match[1]
        active.append(line)
    return active, group_type, collection_blocks


def parse_traceback(text: str) -> ParsedTraceback:
    """解析最后一段异常，保留省略标记，不把前一段栈帧混进最终异常。"""
    excerpt = redact(text)
    if not excerpt.strip():
        return ParsedTraceback("UnknownError", "empty traceback", [], "")

    active, group_type, collection_blocks = _final_block(excerpt)
    frames = []
    for line in active:
        if match := _FRAME.fullmatch(line) or _PYTEST_FRAME.fullmatch(line):
            frames.append(Frame(match[1], int(match[2]), match[3].strip()))

    exc = "UnknownError"
    message = next((line for line in reversed(active) if line), "")
    for line in reversed(active):
        if match := _EXCEPTION.fullmatch(line):
            exc, message = match[1], match[2] or ""
            break
    # 不把被截掉前缀的类型当成另一种真实异常。
    return ParsedTraceback(
        exc if len(exc) <= 200 else "UnknownError",
        message[:1500],
        frames[-30:],
        excerpt[-MAX_TRACEBACK_CHARS:],
        group_type,
        collection_blocks,
        omitted_frames=max(0, len(frames) - 30),
        message_truncated=len(message) > 1500,
        type_omitted=len(exc) > 200,
    )
