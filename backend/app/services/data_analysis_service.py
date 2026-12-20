"""CSV / JSON / XLSX analysis, cleaning, statistics, charts and reports.

No pandas/openpyxl/matplotlib dependency: parsing uses the standard library
(csv, json, zipfile + ElementTree for XLSX), statistics uses ``statistics``
(and numpy when installed), and charts are rendered as SVG and text.

Every entry point is bounded (file size, rows, columns, cell length) and
returns plain JSON-safe dictionaries.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import statistics
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree
from xml.sax.saxutils import escape

logger = logging.getLogger(__name__)

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 5000
MAX_COLUMNS = 60
MAX_CELL_CHARS = 500
MAX_CHARTS = 3
TOP_VALUES = 5

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

TABULAR_EXTENSIONS = {".csv", ".tsv", ".json", ".xlsx", ".xls"}


class DataAnalysisError(RuntimeError):
    """The data could not be parsed or analyzed."""


@dataclass
class DataTable:
    headers: List[str] = field(default_factory=list)
    rows: List[List[Any]] = field(default_factory=list)

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def column_count(self) -> int:
        return len(self.headers)

    def column(self, index: int) -> List[Any]:
        return [
            row[index] if index < len(row) else None
            for row in self.rows
        ]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "headers": list(self.headers),
            "rows": [list(row) for row in self.rows],
            "row_count": self.row_count,
            "column_count": self.column_count,
        }


def _decode_text(content: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise DataAnalysisError("The file is not readable text.")


def _normalize_cell(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip()[:MAX_CELL_CHARS]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:MAX_CELL_CHARS]


def _coerce_number(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if not isinstance(value, str) or not value.strip():
        return value
    text = value.strip().replace(",", "")
    try:
        number = float(text)
    except ValueError:
        return value
    if number.is_integer() and "." not in text and "e" not in text.lower():
        return int(number)
    return number


def _pad(row: List[Any], width: int) -> List[Any]:
    return (list(row) + [""] * width)[:width]


class DataAnalysisService:
    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------
    @staticmethod
    def parse_csv(content: bytes) -> DataTable:
        text = _decode_text(content)
        sample = text[:8192]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel

        reader = csv.reader(io.StringIO(text), dialect)
        raw_rows = [
            row
            for row in reader
            if any(str(cell).strip() for cell in row)
        ]
        if not raw_rows:
            raise DataAnalysisError("The CSV file is empty.")

        headers = [
            _normalize_cell(cell) for cell in raw_rows[0][:MAX_COLUMNS]
        ]
        width = len(headers)
        rows = [
            [_normalize_cell(cell) for cell in _pad(row, width)]
            for row in raw_rows[1: MAX_ROWS + 1]
        ]
        return DataTable(headers=headers, rows=rows)

    @staticmethod
    def parse_json(content: bytes) -> DataTable:
        text = _decode_text(content)
        try:
            payload = json.loads(text)
        except ValueError as error:
            raise DataAnalysisError("The JSON file is invalid.") from error

        if isinstance(payload, dict):
            list_value = next(
                (
                    value
                    for value in payload.values()
                    if isinstance(value, list)
                ),
                None,
            )
            payload = list_value if list_value is not None else [payload]

        if not isinstance(payload, list) or not payload:
            raise DataAnalysisError("The JSON file has no tabular data.")

        records = payload[:MAX_ROWS]

        if all(isinstance(item, dict) for item in records):
            headers: List[str] = []
            for item in records:
                for key in item:
                    if str(key) not in headers:
                        headers.append(str(key))
                    if len(headers) >= MAX_COLUMNS:
                        break
            headers = headers[:MAX_COLUMNS]
            rows = [
                [
                    ""
                    if item.get(header) is None
                    else _normalize_cell(item.get(header))
                    for header in headers
                ]
                for item in records
            ]
        elif all(isinstance(item, list) for item in records):
            width = min(
                max(len(item) for item in records), MAX_COLUMNS
            )
            headers = [f"column_{index + 1}" for index in range(width)]
            rows = [
                [_normalize_cell(cell) for cell in _pad(item, width)]
                for item in records
            ]
        else:
            headers = ["value"]
            rows = [[_normalize_cell(item)] for item in records]

        return DataTable(headers=headers, rows=rows)

    @staticmethod
    def _column_index(reference: str) -> int:
        letters = "".join(
            character
            for character in (reference or "")
            if character.isalpha()
        ).upper()
        index = 0
        for character in letters:
            index = index * 26 + (ord(character) - 64)
        return max(0, index - 1)

    @classmethod
    def parse_xlsx(cls, content: bytes) -> DataTable:
        try:
            archive = zipfile.ZipFile(io.BytesIO(content))
        except zipfile.BadZipFile as error:
            raise DataAnalysisError(
                "The XLSX file is not a valid spreadsheet."
            ) from error

        with archive:
            names = set(archive.namelist())

            shared: List[str] = []
            if "xl/sharedStrings.xml" in names:
                root = ElementTree.fromstring(
                    archive.read("xl/sharedStrings.xml")
                )
                for item in root.findall(f"{_NS}si"):
                    shared.append(
                        "".join(
                            node.text or ""
                            for node in item.iter(f"{_NS}t")
                        )
                    )

            sheets = sorted(
                name
                for name in names
                if name.startswith("xl/worksheets/sheet")
                and name.endswith(".xml")
            )
            if not sheets:
                raise DataAnalysisError(
                    "The XLSX file contains no worksheets."
                )

            root = ElementTree.fromstring(archive.read(sheets[0]))

        raw_rows: List[Dict[int, Any]] = []

        for row in root.iter(f"{_NS}row"):
            values: Dict[int, Any] = {}
            for cell in row.findall(f"{_NS}c"):
                index = cls._column_index(cell.get("r") or "")
                if index >= MAX_COLUMNS:
                    continue

                cell_type = cell.get("t")
                value_node = cell.find(f"{_NS}v")
                inline = cell.find(f"{_NS}is")

                if cell_type == "s" and value_node is not None:
                    try:
                        value = shared[int(value_node.text)]
                    except (TypeError, ValueError, IndexError):
                        value = ""
                elif cell_type == "inlineStr" and inline is not None:
                    value = "".join(
                        node.text or ""
                        for node in inline.iter(f"{_NS}t")
                    )
                elif cell_type == "b" and value_node is not None:
                    value = value_node.text == "1"
                elif value_node is not None:
                    value = _coerce_number(value_node.text)
                else:
                    value = ""

                values[index] = _normalize_cell(value)

            if values:
                raw_rows.append(values)

        if not raw_rows:
            raise DataAnalysisError("The XLSX sheet is empty.")

        width = min(
            max(max(row) for row in raw_rows) + 1, MAX_COLUMNS
        )
        header_row = raw_rows[0]
        headers = [
            str(header_row.get(index) or f"column_{index + 1}")
            for index in range(width)
        ]
        rows = [
            [row.get(index, "") for index in range(width)]
            for row in raw_rows[1: MAX_ROWS + 1]
        ]
        return DataTable(headers=headers, rows=rows)

    @classmethod
    def parse(cls, content: bytes, filename: str) -> Tuple[DataTable, str]:
        if not isinstance(content, (bytes, bytearray)) or not content:
            raise DataAnalysisError("The file is empty.")
        if len(content) > MAX_BYTES:
            raise DataAnalysisError("The file is too large to analyze.")

        extension = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in (filename or "") else ""

        if extension in (".csv", ".tsv"):
            return cls.parse_csv(bytes(content)), "csv"
        if extension == ".json":
            return cls.parse_json(bytes(content)), "json"
        if extension == ".xlsx":
            return cls.parse_xlsx(bytes(content)), "xlsx"
        if extension == ".xls":
            raise DataAnalysisError(
                "Legacy .xls files are not supported; export them as .xlsx "
                "or CSV."
            )
        raise DataAnalysisError(
            "Unsupported data file. Use CSV, TSV, JSON or XLSX."
        )

    # ------------------------------------------------------------------
    # Cleaning
    # ------------------------------------------------------------------
    @classmethod
    def clean(cls, table: DataTable) -> Tuple[DataTable, Dict[str, Any]]:
        report = {
            "trimmed_cells": 0,
            "dropped_empty_rows": 0,
            "dropped_duplicate_rows": 0,
            "renamed_headers": 0,
            "numeric_columns": [],
        }

        headers: List[str] = []
        for index, header in enumerate(table.headers):
            name = " ".join(str(header or "").split()) or f"column_{index + 1}"
            base = name
            counter = 2
            while name in headers:
                name = f"{base}_{counter}"
                counter += 1
            if name != base:
                report["renamed_headers"] += 1
            headers.append(name)

        rows: List[List[Any]] = []
        for row in table.rows:
            cleaned = []
            for cell in row:
                if isinstance(cell, str):
                    trimmed = cell.strip()
                    if trimmed != cell:
                        report["trimmed_cells"] += 1
                    cell = trimmed
                cleaned.append(cell)
            if all(cell in ("", None) for cell in cleaned):
                report["dropped_empty_rows"] += 1
                continue
            rows.append(cleaned)

        seen = set()
        unique_rows = []
        for row in rows:
            key = tuple(str(cell) for cell in row)
            if key in seen:
                report["dropped_duplicate_rows"] += 1
                continue
            seen.add(key)
            unique_rows.append(row)

        # Coerce columns that are overwhelmingly numeric.
        for index, header in enumerate(headers):
            values = [
                row[index]
                for row in unique_rows
                if index < len(row) and row[index] not in ("", None)
            ]
            if not values:
                continue
            numeric = [
                value
                for value in values
                if isinstance(value, (int, float))
                or (
                    isinstance(value, str)
                    and _coerce_number(value) != value
                )
            ]
            if len(numeric) / len(values) >= 0.8:
                for row in unique_rows:
                    if index < len(row) and row[index] not in ("", None):
                        row[index] = _coerce_number(row[index])
                report["numeric_columns"].append(header)

        return DataTable(headers=headers, rows=unique_rows), report

    # ------------------------------------------------------------------
    # Profiling and statistics
    # ------------------------------------------------------------------
    @staticmethod
    def _numeric_stats(values: List[float]) -> Dict[str, Any]:
        stats = {
            "count": len(values),
            "min": round(min(values), 4),
            "max": round(max(values), 4),
            "mean": round(statistics.fmean(values), 4),
            "median": round(statistics.median(values), 4),
            "sum": round(sum(values), 4),
        }
        if len(values) > 1:
            stats["stdev"] = round(statistics.stdev(values), 4)
        return stats

    @staticmethod
    def _top_values(values: List[Any], limit: int = TOP_VALUES):
        counts = Counter(str(value) for value in values)
        return counts.most_common(limit)

    @classmethod
    def profile(cls, table: DataTable) -> List[Dict[str, Any]]:
        columns = []
        for index, header in enumerate(table.headers):
            values = [
                value
                for value in table.column(index)
                if value not in ("", None)
            ]
            numeric = [
                value
                for value in values
                if isinstance(value, (int, float))
                and not isinstance(value, bool)
            ]

            entry: Dict[str, Any] = {
                "name": header,
                "non_empty": len(values),
                "missing": table.row_count - len(values),
                "unique": len({str(value) for value in values}),
            }

            if numeric and len(numeric) == len(values):
                entry["type"] = "numeric"
                entry["stats"] = cls._numeric_stats(numeric)
            else:
                entry["type"] = "categorical"
                entry["top_values"] = cls._top_values(values)

            columns.append(entry)
        return columns

    # ------------------------------------------------------------------
    # Charts
    # ------------------------------------------------------------------
    @staticmethod
    def _histogram(values: List[float], bins: int = 5):
        low, high = min(values), max(values)
        if low == high:
            return [(f"{low:g}", len(values))]

        width = (high - low) / bins
        counts = [0] * bins
        for value in values:
            index = min(bins - 1, int((value - low) / width))
            counts[index] += 1

        return [
            (
                f"{low + index * width:.4g}–{low + (index + 1) * width:.4g}",
                count,
            )
            for index, count in enumerate(counts)
        ]

    @staticmethod
    def _text_chart(items) -> str:
        max_value = max((value for _, value in items), default=0) or 1
        lines = []
        for label, value in items:
            blocks = (
                max(1, round(value / max_value * 20)) if value else 0
            )
            lines.append(f"{str(label)[:28]:<28} {'█' * blocks} {value}")
        return "\n".join(lines)

    @staticmethod
    def _bar_svg(title: str, items) -> str:
        label_width = 170
        chart_width = 280
        bar_height = 22
        top = 30
        width = 540
        height = top + len(items) * bar_height + 12

        max_value = max((value for _, value in items), default=0) or 1

        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
            f'height="{height}" role="img" '
            f'aria-label="{escape(str(title))}">',
            f'<text x="0" y="18" font-family="Arial" font-size="13" '
            f'font-weight="bold">{escape(str(title))}</text>',
        ]

        for index, (label, value) in enumerate(items):
            y = top + index * bar_height
            bar_width = int(chart_width * value / max_value)
            parts.append(
                f'<text x="0" y="{y + 14}" font-family="Arial" '
                f'font-size="11">{escape(str(label)[:26])}</text>'
            )
            parts.append(
                f'<rect x="{label_width}" y="{y + 3}" '
                f'width="{bar_width}" height="12" fill="#3b82f6"/>'
            )
            parts.append(
                f'<text x="{label_width + bar_width + 4}" y="{y + 14}" '
                f'font-family="Arial" font-size="11">{value}</text>'
            )

        parts.append("</svg>")
        return "".join(parts)

    @classmethod
    def charts(cls, table: DataTable) -> List[Dict[str, Any]]:
        charts = []

        for index, header in enumerate(table.headers):
            values = [
                value
                for value in table.column(index)
                if value not in ("", None)
            ]
            numeric = [
                float(value)
                for value in values
                if isinstance(value, (int, float))
                and not isinstance(value, bool)
            ]

            if numeric and len(numeric) == len(values) and len(numeric) >= 2:
                items = cls._histogram(numeric)
                kind = "histogram"
            else:
                items = cls._top_values(values, limit=8)
                kind = "categories"

            if not items:
                continue

            charts.append({
                "title": header,
                "kind": kind,
                "items": items,
                "svg": cls._bar_svg(header, items),
                "text": cls._text_chart(items),
            })

            if len(charts) >= MAX_CHARTS:
                break

        return charts

    # ------------------------------------------------------------------
    # Report
    # ------------------------------------------------------------------
    @staticmethod
    def _column_summary(column: Dict[str, Any]) -> str:
        if column["type"] == "numeric":
            stats = column["stats"]
            return (
                f"mean {stats['mean']}, median {stats['median']}, "
                f"min {stats['min']}, max {stats['max']}"
            )
        top = ", ".join(
            f"{value} ({count})"
            for value, count in column.get("top_values") or []
        )
        return top or "no values"

    @classmethod
    def build_markdown(
        cls,
        table: DataTable,
        columns: List[Dict[str, Any]],
        cleaning: Dict[str, Any],
        charts: List[Dict[str, Any]],
        filename: str,
        file_format: str,
    ) -> str:
        numeric = sum(
            1 for column in columns if column["type"] == "numeric"
        )

        lines = [
            f"# Data report: {filename}",
            "",
            f"- Format: {file_format.upper()}",
            f"- Rows (after cleaning): {table.row_count}",
            f"- Columns: {table.column_count}",
            f"- Numeric columns: {numeric}",
            "",
            "## Columns",
            "",
            "| Column | Type | Non-empty | Missing | Unique | Summary |",
            "| --- | --- | ---: | ---: | ---: | --- |",
        ]

        for column in columns:
            lines.append(
                f"| {column['name']} | {column['type']} | "
                f"{column['non_empty']} | {column['missing']} | "
                f"{column['unique']} | {cls._column_summary(column)} |"
            )

        lines += ["", "## Cleaning", ""]
        cleaning_lines = [
            f"- Trimmed whitespace in {cleaning['trimmed_cells']} cell(s)",
            f"- Dropped {cleaning['dropped_empty_rows']} empty row(s)",
            f"- Dropped {cleaning['dropped_duplicate_rows']} duplicate row(s)",
            f"- Renamed {cleaning['renamed_headers']} header(s)",
            "- Numeric columns: "
            + (
                ", ".join(cleaning["numeric_columns"])
                if cleaning["numeric_columns"]
                else "none"
            ),
        ]
        lines += cleaning_lines

        if charts:
            lines += ["", "## Charts", ""]
            for chart in charts:
                lines += [
                    f"### {chart['title']} ({chart['kind']})",
                    "",
                    "```text",
                    chart["text"],
                    "```",
                    "",
                ]

        lines += [
            "## Notes",
            "",
            "- Statistics are computed on non-empty values only.",
            "- Chart SVG markup is available in the response metadata.",
            "- This report describes the data; it does not prove causation.",
        ]

        return "\n".join(lines)

    @classmethod
    def analyze(
        cls, content: bytes, filename: str
    ) -> Dict[str, Any]:
        table, file_format = cls.parse(content, filename)
        cleaned, cleaning = cls.clean(table)
        columns = cls.profile(cleaned)
        charts = cls.charts(cleaned)

        return {
            "file_name": filename,
            "format": file_format,
            "row_count": cleaned.row_count,
            "column_count": cleaned.column_count,
            "columns": columns,
            "cleaning": cleaning,
            "charts": charts,
            "markdown": cls.build_markdown(
                cleaned,
                columns,
                cleaning,
                charts,
                filename,
                file_format,
            ),
            "warnings": (
                ["Only the first worksheet and first 5000 rows are analyzed."]
                if file_format == "xlsx"
                else []
            ),
        }
