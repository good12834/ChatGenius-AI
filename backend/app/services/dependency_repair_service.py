"""Cross-file dependency analysis and coordinated patch validation (11.6.4).

Builds a dependency graph from the existing repository index (imports,
dependents, top-level symbols, imported symbols) and checks a proposed patch
set for consistency across files:

* a removed/renamed symbol that another unpatched file still imports,
* a dangling import in the simulated post-patch repository.

It does not execute or apply patches: the 11.6.1 patch engine keeps that job.
"""

from __future__ import annotations

import ast
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services.repository_service import RepositoryError, RepositoryService

logger = logging.getLogger(__name__)

MAX_GRAPH_FILES = 2000
MAX_RELATED = 12
MAX_ISSUES = 20

_JS_SYMBOL = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function|class|const|let|var)\s+([A-Za-z_$][\w$]*)",
    re.MULTILINE,
)
_PY_FROM_IMPORT = re.compile(
    r"^\s*from\s+([\w.]+)\s+import\s+([^\n#]+)", re.MULTILINE
)
_PY_IMPORT = re.compile(r"^\s*import\s+([\w.]+)", re.MULTILINE)


def extract_symbols(source: str, extension: str) -> List[str]:
    """Top-level symbols defined in a file."""
    if extension == ".py":
        try:
            tree = ast.parse(source or "")
        except SyntaxError:
            return []
        symbols = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                symbols.append(node.name)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = (
                    node.targets
                    if isinstance(node, ast.Assign)
                    else [node.target]
                )
                for target in targets:
                    if isinstance(target, ast.Name):
                        symbols.append(target.id)
        return list(dict.fromkeys(symbols))

    return list(dict.fromkeys(_JS_SYMBOL.findall(source or "")))


def extract_imported_symbols(source: str) -> List[Tuple[str, str]]:
    """(module, symbol) pairs imported by a Python source."""
    pairs: List[Tuple[str, str]] = []
    for match in _PY_FROM_IMPORT.finditer(source or ""):
        module = match.group(1)
        for part in match.group(2).split(","):
            name = part.strip().split(" as ")[0].strip()
            if name and name != "*" and name.isidentifier():
                pairs.append((module, name))
    return pairs


@dataclass
class DependencyGraph:
    imports: Dict[str, List[str]] = field(default_factory=dict)
    imported_by: Dict[str, List[str]] = field(default_factory=dict)
    symbols: Dict[str, List[str]] = field(default_factory=dict)
    imported_symbols: Dict[str, List[List[str]]] = field(default_factory=dict)

    def related(self, path: str, depth: int = 1) -> List[str]:
        seen: Set[str] = set()
        frontier = [path]
        for _ in range(max(1, depth)):
            next_frontier = []
            for item in frontier:
                neighbors = self.imports.get(item, []) + self.imported_by.get(
                    item, []
                )
                for neighbor in neighbors:
                    if neighbor != path and neighbor not in seen:
                        seen.add(neighbor)
                        next_frontier.append(neighbor)
            frontier = next_frontier
        return sorted(seen)[:MAX_RELATED]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "files": len(self.symbols),
            "imports": {key: list(value) for key, value in self.imports.items()},
            "imported_by": {
                key: list(value) for key, value in self.imported_by.items()
            },
            "symbols": {key: list(value) for key, value in self.symbols.items()},
        }


class DependencyRepairService:
    def __init__(self, repository_root: Optional[str]):
        self.repository_root = repository_root

    def analyze(self) -> DependencyGraph:
        if not self.repository_root:
            raise RepositoryError("A repository root is required.")

        repository = RepositoryService(self.repository_root)
        repository.index()

        graph = DependencyGraph()

        for path, item in list(repository.files.items())[:MAX_GRAPH_FILES]:
            try:
                source = repository.read_file(path)
            except RepositoryError:
                source = ""

            graph.symbols[path] = extract_symbols(source, item.extension)
            graph.imports[path] = []
            graph.imported_by.setdefault(path, [])

            pairs = extract_imported_symbols(source)
            graph.imported_symbols[path] = [
                [module, symbol] for module, symbol in pairs
            ]

            for imported in item.imports:
                target = repository._find_module(imported)
                if target is None or target.path == path:
                    continue
                if target.path not in graph.imports[path]:
                    graph.imports[path].append(target.path)
                if path not in graph.imported_by.setdefault(target.path, []):
                    graph.imported_by[target.path].append(path)

        return graph

    # ------------------------------------------------------------------
    def _resolve_module(
        self,
        repository: RepositoryService,
        module: str,
        from_path: str,
    ) -> Optional[str]:
        candidate = repository._find_module(module)
        if candidate is not None:
            return candidate.path

        # Relative imports such as ".utils" or "app.utils".
        cleaned = module.lstrip(".")
        if cleaned:
            candidate = repository._find_module(cleaned)
            if candidate is not None:
                return candidate.path
        return None

    def validate_coordination(
        self,
        patches: List[Dict[str, Any]],
        *,
        scope: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Check a patch set for cross-file inconsistencies."""
        if not self.repository_root:
            return {
                "consistent": False,
                "issues": ["No repository is configured."],
                "suggested_files": [],
            }

        repository = RepositoryService(self.repository_root)
        repository.index()

        issues: List[str] = []
        suggested: List[str] = []

        patches = [item for item in patches or [] if isinstance(item, dict)]
        patched_paths = {str(item.get("path")) for item in patches}

        final_content: Dict[str, Optional[str]] = {}
        for item in patches:
            path = str(item.get("path"))
            if item.get("operation") == "delete":
                final_content[path] = None
            else:
                final_content[path] = str(item.get("content") or "")

        # 1. Symbols removed by the patch but still imported elsewhere.
        for path, content in final_content.items():
            try:
                original = repository.read_file(path)
            except RepositoryError:
                original = ""

            extension = repository.files[path].extension if path in repository.files else ".py"
            old_symbols = set(extract_symbols(original, extension))
            new_symbols = (
                set(extract_symbols(content, extension))
                if content is not None
                else set()
            )
            removed = old_symbols - new_symbols

            if not removed:
                continue

            for user_path, item in repository.files.items():
                if user_path == path:
                    continue
                try:
                    source = repository.read_file(user_path)
                except RepositoryError:
                    continue
                for module, symbol in extract_imported_symbols(source):
                    if symbol not in removed:
                        continue
                    target = self._resolve_module(
                        repository, module, user_path
                    )
                    if target != path:
                        continue
                    if user_path in patched_paths:
                        # The dependent is patched too; check the final
                        # content below instead.
                        continue
                    issues.append(
                        f"{user_path} imports '{symbol}' from {path}, "
                        "but the patch removes it."
                    )
                    if user_path not in suggested:
                        suggested.append(user_path)

        # 2. Dangling imports in the simulated post-patch repository.
        def final_source(path: str) -> Optional[str]:
            if path in final_content:
                return final_content[path]
            try:
                return repository.read_file(path)
            except RepositoryError:
                return None

        def final_symbols(path: str) -> Set[str]:
            source = final_source(path)
            if source is None:
                return set()
            extension = (
                repository.files[path].extension
                if path in repository.files
                else ".py"
            )
            return set(extract_symbols(source, extension))

        for path in list(patched_paths) + list(
            {dep for patched in patched_paths for dep in (
                repository.files[patched].imported_by
                if patched in repository.files else []
            )}
        ):
            source = final_source(path)
            if source is None:
                continue
            for module, symbol in extract_imported_symbols(source):
                target = self._resolve_module(repository, module, path)
                if target is None:
                    continue
                if final_source(target) is None:
                    issues.append(
                        f"{path} imports from {target}, but the patch "
                        "deletes it."
                    )
                elif symbol not in final_symbols(target):
                    issues.append(
                        f"{path} imports '{symbol}' from {target}, which no "
                        "longer defines it."
                    )

        issues = list(dict.fromkeys(issues))[:MAX_ISSUES]

        return {
            "consistent": not issues,
            "issues": issues,
            "suggested_files": suggested[:MAX_RELATED],
            "patched_files": sorted(patched_paths),
        }

    def plan_scope(self, error_text: str) -> Dict[str, Any]:
        """Related files for repair from an error, with rationale."""
        from app.services.root_cause_service import RootCauseAnalyzer

        graph = self.analyze()
        analysis = RootCauseAnalyzer(self.repository_root).analyze(
            error_text
        )

        seeds = [
            item.get("path")
            for item in analysis.related_files
            if item.get("path")
        ] + [
            hypothesis.file
            for hypothesis in analysis.root_causes
            if hypothesis.file
        ]

        scope: List[str] = []
        rationale: Dict[str, str] = {}
        for seed in dict.fromkeys(seeds):
            if seed not in scope:
                scope.append(seed)
                rationale[seed] = "Correlated with the error"
            for related in graph.related(seed, depth=1):
                if related not in scope:
                    scope.append(related)
                    rationale[related] = f"Dependency of {seed}"

        return {
            "scope": scope[:MAX_RELATED],
            "rationale": rationale,
            "graph": graph.to_dict(),
            "error_type": analysis.error_type,
        }
