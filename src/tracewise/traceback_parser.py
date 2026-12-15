from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from .safety import MAX_TRACEBACK_CHARS, redact

_FRAME = re.compile(r'File ["\'](.+?)["\'], line (\d{1,9}), in ([^\r\n]+)')
_EXCEPTION = re.compile(
    r"^([A-Za-z_][\w.]*(?:Error|Exception|Warning|Interrupt|Exit|Failure)|Exception)(?::\s*(.*))?$",
    re.M,
)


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
