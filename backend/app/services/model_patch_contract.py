"""Structured, model-generated multi-file patch sets.

The model returns JSON describing repository-relative changes with reasoning,
test changes and expected behavior. Parsing is strict, and the resulting patch
set must still pass the existing :class:`PatchEngine` validation (path
boundaries, protected files, conflicts) before it can become a proposal.

Model output never bypasses validation, the temporary workspace, approval or
rollback.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

MAX_FILES = 20
MAX_CONTENT_CHARS = 200_000
OPERATIONS = ("create", "update", "delete")

MODEL_PATCH_INSTRUCTIONS = (
    "Return a JSON object (optionally inside a ```json fence) with:\n"
    '{"summary": "one-line description",\n'
    ' "reasoning": "why the change is needed",\n'
    ' "files": [{"path": "repo/relative.py",\n'
    '            "operation": "create|update|delete",\n'
    '            "content": "full new file content (omit for delete)",\n'
    '            "description": "what changes in this file",\n'
    '            "reasoning": "why this file changes",\n'
    '            "test_changes": "tests added or updated",\n'
    '            "expected_behavior": "observable result after the patch"}]}\n'
    "Paths must be repository-relative. Never target .env or secret files."
)

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


class PatchSetContractError(ValueError):
    """The model's patch set does not match the contract."""


def _text(value: Any, name: str, *, required: bool, limit: int = 2000) -> str:
    if value is None:
        if required:
            raise PatchSetContractError(f"{name} is required.")
        return ""
    if not isinstance(value, str):
        raise PatchSetContractError(f"{name} must be a string.")
    text = value.strip()
    if required and not text:
        raise PatchSetContractError(f"{name} is required.")
    return text[:limit]


@dataclass
class StructuredPatchFile:
    path: str
    operation: str
    content: Optional[str]
    description: str
    reasoning: str = ""
    test_changes: str = ""
    expected_behavior: str = ""

    def to_patch(self) -> Dict[str, Any]:
        patch = {
            "path": self.path,
            "operation": self.operation,
        }
        if self.content is not None:
            patch["content"] = self.content
        return patch

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "operation": self.operation,
            "content_chars": len(self.content or ""),
            "description": self.description,
            "reasoning": self.reasoning,
            "test_changes": self.test_changes,
            "expected_behavior": self.expected_behavior,
        }


@dataclass
class StructuredPatchSet:
    summary: str
    reasoning: str = ""
    files: List[StructuredPatchFile] = field(default_factory=list)

    def to_patches(self) -> List[Dict[str, Any]]:
        return [item.to_patch() for item in self.files]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "summary": self.summary,
            "reasoning": self.reasoning,
            "files": [item.to_dict() for item in self.files],
            "file_count": len(self.files),
        }


def extract_json(text: str) -> Dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        raise PatchSetContractError("The model returned no patch set.")

    cleaned = text.strip()
    fenced = _FENCE.search(cleaned)
    if fenced:
        cleaned = fenced.group(1).strip()

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end <= start:
        raise PatchSetContractError("No JSON object was found.")

    try:
        payload = json.loads(cleaned[start:end + 1])
    except ValueError as error:
        raise PatchSetContractError("The patch set is not valid JSON.") from error

    if not isinstance(payload, dict):
        raise PatchSetContractError("The patch set must be an object.")
    return payload


def parse_patch_set(
    text: str,
    *,
    repository_root: Optional[str] = None,
) -> StructuredPatchSet:
    """Parse and validate a model patch set.

    When ``repository_root`` is given, the paths are also checked by the
    existing patch engine (boundaries, protected files, conflicts).
    """
    payload = extract_json(text)

    summary = _text(payload.get("summary"), "summary", required=True, limit=500)
    reasoning = _text(
        payload.get("reasoning"), "reasoning", required=False, limit=4000
    )

    raw_files = payload.get("files")
    if not isinstance(raw_files, list) or not raw_files:
        raise PatchSetContractError("files must be a non-empty list.")
    if len(raw_files) > MAX_FILES:
        raise PatchSetContractError(f"At most {MAX_FILES} files are allowed.")

    files: List[StructuredPatchFile] = []
    seen = set()

    for index, raw in enumerate(raw_files, start=1):
        if not isinstance(raw, dict):
            raise PatchSetContractError(f"files[{index}] must be an object.")

        path = _text(raw.get("path"), f"files[{index}].path", required=True, limit=500)
        if path.startswith(("/", "\\")) or ".." in path.replace("\\", "/").split("/"):
            raise PatchSetContractError(
                f"files[{index}].path must be repository-relative."
            )
        if path in seen:
            raise PatchSetContractError(
                f"files[{index}].path is duplicated."
            )
        seen.add(path)

        operation = str(raw.get("operation") or "update").strip().lower()
        if operation not in OPERATIONS:
            raise PatchSetContractError(
                f"files[{index}].operation is invalid."
            )

        content = raw.get("content")
        if operation == "delete":
            content = None
        else:
            if not isinstance(content, str) or not content.strip():
                raise PatchSetContractError(
                    f"files[{index}].content is required."
                )
            if len(content) > MAX_CONTENT_CHARS:
                raise PatchSetContractError(
                    f"files[{index}].content is too large."
                )

        files.append(StructuredPatchFile(
            path=path,
            operation=operation,
            content=content,
            description=_text(
                raw.get("description"),
                f"files[{index}].description",
                required=True,
                limit=1000,
            ),
            reasoning=_text(
                raw.get("reasoning"),
                f"files[{index}].reasoning",
                required=False,
                limit=2000,
            ),
            test_changes=_text(
                raw.get("test_changes"),
                f"files[{index}].test_changes",
                required=False,
                limit=2000,
            ),
            expected_behavior=_text(
                raw.get("expected_behavior"),
                f"files[{index}].expected_behavior",
                required=False,
                limit=2000,
            ),
        ))

    patch_set = StructuredPatchSet(
        summary=summary, reasoning=reasoning, files=files
    )

    if repository_root:
        from app.services.patch_engine import PatchEngine

        validation = PatchEngine(repository_root).validate(
            patch_set.to_patches()
        )
        if not validation.is_valid:
            raise PatchSetContractError(
                "; ".join(validation.errors)
            )

    return patch_set
