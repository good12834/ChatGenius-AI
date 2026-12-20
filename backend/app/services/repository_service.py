"""Safe repository inspection, indexing and cross-file context.

All access is confined to an explicit repository root: paths are resolved
(including symlinks) and must stay inside it. Indexing is bounded (file count,
file size, extension allowlist, skipped directories) and read-only.
"""

from __future__ import annotations

import ast
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

MAX_FILES = 2000
MAX_FILE_BYTES = 200_000
MAX_CONTEXT_CHARS = 12000
MAX_SNIPPET_CHARS = 3000

ALLOWED_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".md", ".css",
    ".html", ".sql", ".yml", ".yaml", ".toml", ".cfg", ".txt", ".ini",
}

SKIPPED_DIRECTORIES = {
    ".git", "node_modules", "venv", ".venv", "env", "__pycache__",
    "dist", "build", ".pytest_cache", ".mypy_cache", "test-results",
    "playwright-report", ".idea", ".vscode", "private_uploads",
    "private_reports", "uploads",
}

# Files that must never be modified by an agent.
PROTECTED_NAMES = {
    ".env", ".env.local", ".env.example", "id_rsa", "id_ed25519",
    "credentials.json", "secrets.json",
}
PROTECTED_SUFFIXES = (".pem", ".key", ".p12", ".pfx")

_JS_IMPORT = re.compile(
    r"""(?:import\s[^;]*?from\s*|import\s*|require\s*\(\s*)["']([^"']+)["']"""
)


class RepositoryError(ValueError):
    """The repository path is unsafe or invalid."""


@dataclass
class RepositoryFile:
    path: str  # relative, POSIX-style
    absolute_path: str
    extension: str
    size_bytes: int
    imports: List[str] = field(default_factory=list)
    imported_by: List[str] = field(default_factory=list)
    protected: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "extension": self.extension,
            "size_bytes": self.size_bytes,
            "imports": list(self.imports),
            "imported_by": list(self.imported_by),
            "protected": self.protected,
            "modifiable": not self.protected,
        }


def _module_name(path: str) -> str:
    stem = posix_stem(path)
    return stem.replace("/", ".")


def posix_stem(path: str) -> str:
    return os.path.splitext(str(path).replace("\\", "/"))[0]


class RepositoryService:
    def __init__(
        self,
        root: str,
        *,
        max_files: int = MAX_FILES,
        max_file_bytes: int = MAX_FILE_BYTES,
    ):
        if not root or not os.path.isdir(root):
            raise RepositoryError("A repository directory is required.")

        self.root = os.path.realpath(root)
        self.max_files = max(1, int(max_files))
        self.max_file_bytes = max(1024, int(max_file_bytes))
        self.files: Dict[str, RepositoryFile] = {}

    # ------------------------------------------------------------------
    # Boundaries
    # ------------------------------------------------------------------
    def resolve(self, relative_path: str) -> str:
        """Resolve a path inside the repository or raise."""
        if not isinstance(relative_path, str) or not relative_path.strip():
            raise RepositoryError("A file path is required.")

        candidate = relative_path.strip().replace("\\", "/")
        if os.path.isabs(candidate):
            raise RepositoryError("Absolute paths are not allowed.")

        resolved = os.path.realpath(
            os.path.join(self.root, candidate)
        )
        try:
            inside = os.path.commonpath([self.root, resolved]) == self.root
        except ValueError:
            inside = False

        if not inside:
            raise RepositoryError(
                "The path is outside the repository."
            )
        return resolved

    @staticmethod
    def is_protected(relative_path: str) -> bool:
        name = os.path.basename(relative_path).lower()
        if name in PROTECTED_NAMES:
            return True
        return name.endswith(PROTECTED_SUFFIXES)

    def can_modify(self, relative_path: str) -> bool:
        try:
            self.resolve(relative_path)
        except RepositoryError:
            return False
        return not self.is_protected(relative_path)

    # ------------------------------------------------------------------
    # Indexing and import analysis
    # ------------------------------------------------------------------
    def _python_imports(self, source: str) -> List[str]:
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return [match for match in re.findall(
                r"^\s*(?:from|import)\s+([\w.]+)", source, re.MULTILINE
            )]

        imports: List[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports.append(node.module)
        return list(dict.fromkeys(imports))

    @staticmethod
    def _js_imports(source: str) -> List[str]:
        return list(dict.fromkeys(
            match.group(1) for match in _JS_IMPORT.finditer(source)
        ))

    def index(self) -> Dict[str, RepositoryFile]:
        """Walk the repository within limits and analyze imports."""
        self.files = {}
        count = 0

        for current, directories, filenames in os.walk(self.root):
            directories[:] = sorted(
                name
                for name in directories
                if name not in SKIPPED_DIRECTORIES
                and not name.startswith(".")
            )

            for filename in sorted(filenames):
                if filename.startswith("."):
                    continue

                absolute = os.path.realpath(
                    os.path.join(current, filename)
                )
                try:
                    if os.path.commonpath(
                        [self.root, absolute]
                    ) != self.root:
                        continue
                except ValueError:
                    continue

                extension = os.path.splitext(filename)[1].lower()
                if extension not in ALLOWED_EXTENSIONS:
                    continue

                try:
                    size = os.path.getsize(absolute)
                except OSError:
                    continue
                if size > self.max_file_bytes:
                    continue

                relative = os.path.relpath(
                    absolute, self.root
                ).replace("\\", "/")

                imports: List[str] = []
                try:
                    with open(
                        absolute, "r", encoding="utf-8", errors="replace"
                    ) as handle:
                        source = handle.read(self.max_file_bytes)
                    if extension == ".py":
                        imports = self._python_imports(source)
                    elif extension in (".js", ".jsx", ".ts", ".tsx"):
                        imports = self._js_imports(source)
                except OSError:
                    continue

                self.files[relative] = RepositoryFile(
                    path=relative,
                    absolute_path=absolute,
                    extension=extension,
                    size_bytes=size,
                    imports=imports,
                    protected=self.is_protected(relative),
                )

                count += 1
                if count >= self.max_files:
                    break
            if count >= self.max_files:
                break

        self._link_dependents()
        return dict(self.files)

    def _link_dependents(self) -> None:
        for path, item in self.files.items():
            for imported in item.imports:
                target = self._find_module(imported)
                if target is not None and target.path != path:
                    if path not in target.imported_by:
                        target.imported_by.append(path)

    def _find_module(self, imported: str) -> Optional[RepositoryFile]:
        wanted = (imported or "").strip()
        if not wanted:
            return None

        candidates = {
            wanted.replace(".", "/"),
            wanted.replace(".", "/").split("/")[-1],
        }

        best = None
        for path, item in self.files.items():
            stem = posix_stem(path)
            name = os.path.basename(stem)
            if stem in candidates or name in candidates:
                if best is None or len(path) < len(best.path):
                    best = item
        return best

    # ------------------------------------------------------------------
    # Relevant file selection
    # ------------------------------------------------------------------
    def select(
        self,
        query: str,
        *,
        limit: int = 8,
    ) -> List[Dict[str, Any]]:
        """Rank indexed files by relevance to a query, with reasons."""
        terms = [
            term
            for term in re.findall(r"[a-z0-9_]+", (query or "").lower())
            if len(term) > 2
        ]
        if not terms or not self.files:
            return []

        scored: List[Tuple[float, RepositoryFile, List[str]]] = []

        for path, item in self.files.items():
            score = 0.0
            reasons: List[str] = []
            lowered_path = path.lower()

            for term in terms:
                if term in lowered_path:
                    score += 3.0
                    reasons.append(f"path contains '{term}'")

            module = _module_name(path).lower()
            for term in terms:
                for imported in item.imports:
                    if term in imported.lower():
                        score += 1.5
                        reasons.append(f"imports '{imported}'")
                        break
                for dependent in item.imported_by:
                    if term in dependent.lower():
                        score += 1.0
                        reasons.append(f"used by '{dependent}'")
                        break
                break

            if score > 0:
                scored.append((score, item, list(dict.fromkeys(reasons))))

        scored.sort(key=lambda entry: (-entry[0], entry[1].path))

        return [
            {
                **item.to_dict(),
                "score": round(score, 2),
                "reasons": reasons,
            }
            for score, item, reasons in scored[: max(1, limit)]
        ]

    # ------------------------------------------------------------------
    # Safe reading and cross-file context
    # ------------------------------------------------------------------
    def read_file(
        self, relative_path: str, *, max_chars: int = MAX_SNIPPET_CHARS
    ) -> str:
        absolute = self.resolve(relative_path)

        extension = os.path.splitext(absolute)[1].lower()
        if extension not in ALLOWED_EXTENSIONS:
            raise RepositoryError("This file type cannot be inspected.")
        if not os.path.isfile(absolute):
            raise RepositoryError("The file does not exist.")
        if os.path.getsize(absolute) > self.max_file_bytes:
            raise RepositoryError("The file is too large to inspect.")

        with open(absolute, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read(max_chars)

    def build_context(
        self,
        paths: Iterable[str],
        *,
        char_limit: int = MAX_CONTEXT_CHARS,
        per_file_chars: int = MAX_SNIPPET_CHARS,
    ) -> str:
        """Bounded cross-file context with headers and truncation markers."""
        blocks: List[str] = []
        used = 0

        for path in paths:
            try:
                if path not in self.files:
                    continue
                content = self.read_file(
                    path, max_chars=per_file_chars
                )
            except RepositoryError:
                continue

            header = f"=== FILE: {path} ==="
            remaining = char_limit - used - len(header) - 2
            if remaining <= 100:
                blocks.append("... context limit reached ...")
                break

            snippet = content[:remaining]
            source_size = (
                self.files[path].size_bytes if path in self.files else 0
            )
            if source_size > len(snippet):
                snippet += "\n... (truncated) ..."

            blocks.append(f"{header}\n{snippet}")
            used += len(header) + len(snippet) + 2

        return "\n\n".join(blocks)
