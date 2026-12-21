"""Error and stack-trace intelligence.

Parses Python, JavaScript, React, Flask/Werkzeug and Node.js errors into one
bounded structure: language, exception type/message, ordered stack frames
(with internal frames such as site-packages/node_modules flagged) and, for
React, the failing component.

A parsed diagnosis is a *hypothesis* until a reproduction or test supports it;
this module only extracts evidence from text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

MAX_INPUT_CHARS = 20000
MAX_FRAMES = 40
MAX_MESSAGE_CHARS = 1000

INTERNAL_MARKERS = (
    "site-packages",
    "node_modules",
    "node:internal",
    "<frozen",
    "/venv/",
    "\\venv\\",
    "pythoncore",
)

_PY_FRAME = re.compile(
    r'File "(?P<file>[^"]+)", line (?P<line>\d+)'
    r'(?:, in (?P<func>.+))?'
)
_PY_EXC = re.compile(
    r"^(?P<type>[A-Za-z_][\w.]*(?:Error|Exception|Warning|Exit|Fault|"
    r"Interrupt|Overflow|NotFound|BadRequest|Unauthorized|Forbidden|"
    r"Conflict|Timeout))(?::\s*(?P<message>.*))?$",
    re.MULTILINE,
)
_JS_AT = re.compile(
    r"^\s*at\s+(?:(?P<func>[^(]+?)\s+\()?"
    r"(?P<file>.+?):(?P<line>\d+):(?P<col>\d+)\)?\s*$",
    re.MULTILINE,
)
_JS_AT_NO_LOC = re.compile(r"^\s*at\s+(?P<func>[^()]+?)\s*$", re.MULTILINE)
_JS_EXC = re.compile(
    r"^(?:Uncaught\s+)?(?P<type>[A-Za-z_][\w]*(?:Error|Exception)|Error)"
    r"(?::\s*(?P<message>.*))?$",
    re.MULTILINE,
)
_REACT_COMPONENT = re.compile(
    r"The above error occurred in the <(?P<component>[^>]+)> component"
)


@dataclass
class StackFrame:
    file: str
    line: Optional[int] = None
    column: Optional[int] = None
    function: str = ""
    internal: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "function": self.function,
            "internal": self.internal,
        }


@dataclass
class ParsedError:
    raw: str = ""
    language: str = "unknown"
    error_type: str = ""
    message: str = ""
    frames: List[StackFrame] = field(default_factory=list)
    component: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def project_frames(self) -> List[StackFrame]:
        return [frame for frame in self.frames if not frame.internal]

    @property
    def internal_frames(self) -> List[StackFrame]:
        return [frame for frame in self.frames if frame.internal]

    def summary(self) -> str:
        head = self.error_type or "Error"
        if self.message:
            head += f": {self.message}"
        return (
            f"[{self.language}] {head} "
            f"({len(self.project_frames)} project / "
            f"{len(self.internal_frames)} internal frame(s)"
            + (f", component <{self.component}>" if self.component else "")
            + ")"
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "language": self.language,
            "error_type": self.error_type,
            "message": self.message,
            "component": self.component,
            "summary": self.summary(),
            "frames": [frame.to_dict() for frame in self.frames],
            "project_frames": [
                frame.to_dict() for frame in self.project_frames
            ],
            "metadata": dict(self.metadata),
        }


def _is_internal(path: str) -> bool:
    lowered = (path or "").lower().replace("/", "\\")
    return any(
        marker.replace("/", "\\") in lowered for marker in INTERNAL_MARKERS
    )


def _clip(value: str, limit: int = MAX_MESSAGE_CHARS) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


class ErrorIntelligence:
    @staticmethod
    def detect_language(text: str) -> str:
        lowered = (text or "").lower()

        if "the above error occurred in the <" in lowered:
            return "react"
        if 'traceback (most recent call last)' in lowered or re.search(
            r'file ".*", line \d+', text or "", re.IGNORECASE
        ):
            if "werkzeug" in lowered or "flask" in lowered:
                return "flask"
            return "python"
        if "node:internal" in lowered or "at module._compile" in lowered:
            return "node"
        if re.search(r"\bat\s+.*:\d+:\d+", text or ""):
            return "javascript"
        return "unknown"

    @classmethod
    def _parse_python(cls, raw: str, parsed: ParsedError) -> None:
        for match in _PY_FRAME.finditer(raw):
            if len(parsed.frames) >= MAX_FRAMES:
                break
            file_name = match.group("file")
            parsed.frames.append(StackFrame(
                file=file_name,
                line=int(match.group("line")),
                function=(match.group("func") or "").strip(),
                internal=_is_internal(file_name),
            ))

        exceptions = list(_PY_EXC.finditer(raw))
        if exceptions:
            # The last exception line is the final (chained) cause.
            last = exceptions[-1]
            parsed.error_type = last.group("type")
            parsed.message = _clip(last.group("message") or "")

    @classmethod
    def _parse_javascript(cls, raw: str, parsed: ParsedError) -> None:
        for match in _JS_AT.finditer(raw):
            if len(parsed.frames) >= MAX_FRAMES:
                break
            file_name = match.group("file").strip()
            parsed.frames.append(StackFrame(
                file=file_name,
                line=int(match.group("line")),
                column=int(match.group("col")),
                function=(match.group("func") or "").strip(),
                internal=_is_internal(file_name),
            ))

        if len(parsed.frames) < MAX_FRAMES:
            for match in _JS_AT_NO_LOC.finditer(raw):
                function = match.group("func").strip()
                if not function or function.lower().startswith("async"):
                    continue
                parsed.frames.append(StackFrame(
                    file="",
                    function=function,
                    internal=function.startswith("node:"),
                ))
                if len(parsed.frames) >= MAX_FRAMES:
                    break

        exceptions = list(_JS_EXC.finditer(raw))
        if exceptions:
            first = exceptions[0]
            parsed.error_type = first.group("type")
            parsed.message = _clip(first.group("message") or "")

    @classmethod
    def parse(cls, text: str) -> ParsedError:
        raw = str(text or "")
        if len(raw) > MAX_INPUT_CHARS:
            raw = raw[:MAX_INPUT_CHARS]
        if not raw.strip():
            raise ValueError("No error text was provided.")

        language = cls.detect_language(raw)
        parsed = ParsedError(raw=raw, language=language)

        if language in ("python", "flask"):
            cls._parse_python(raw, parsed)
        elif language in ("javascript", "node", "react"):
            cls._parse_javascript(raw, parsed)
        else:
            cls._parse_python(raw, parsed)
            if not parsed.frames:
                cls._parse_javascript(raw, parsed)

        react = _REACT_COMPONENT.search(raw)
        if react:
            parsed.component = react.group("component").strip()
            if parsed.language in ("javascript", "node"):
                parsed.language = "react"

        if "werkzeug" in raw.lower() and parsed.language == "python":
            parsed.language = "flask"

        # Stable, deduplicated frames (project frames first in original order).
        seen = set()
        unique: List[StackFrame] = []
        for frame in parsed.frames:
            key = (frame.file, frame.line, frame.function)
            if key in seen:
                continue
            seen.add(key)
            unique.append(frame)
        parsed.frames = unique[:MAX_FRAMES]

        parsed.metadata = {
            "frame_count": len(parsed.frames),
            "project_frame_count": len(parsed.project_frames),
            "internal_frame_count": len(parsed.internal_frames),
            "truncated": len(str(text or "")) > MAX_INPUT_CHARS,
        }
        return parsed
