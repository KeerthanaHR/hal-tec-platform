"""Extract and map text-based, non-AcroForm PDFs into editable form-builder data."""
from __future__ import annotations

import io
import re
from functools import lru_cache
from typing import Any

from pypdf import PdfReader

from .pdf_extractor import DOCUMENT_CLASSIFICATION, extract_acroform_pdf


STANDARD_FIELDS = (
    ("tender", "Tender / Enquiry number", 100, ("tender / enquiry no", "tender / enquiry number", "tender", "tender no", "tender number", "enquiry", "enquiry no", "rfq", "rfq no")),
    ("part", "Part number", 100, ("part", "part no", "part number", "item no", "item number")),
    ("qty", "Quantity", 60, ("qty", "quantity", "required quantity")),
    ("product", "Product description", 180, ("product", "product description", "item description", "description", "equipment", "equipment name")),
)
REFERENCE_FIELDS = (
    ("document_reference", "Document reference", 100, ("document reference",)),
    ("revision", "Revision / issue date", 100, ("revision issue date", "revision")),
)

_NUMBERED_LINE = re.compile(r"^\s*(?:item\s*)?(\d{1,3})(?:[.)\s:-]+)(\S.+)$", re.IGNORECASE)
_KEY_VALUE_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 /&()._-]{1,60})\s*(?::|\s+-\s+)\s*(\S.*?)\s*$")
_SPACE = re.compile(r"[ \t]+")
_NUMERIC_SERIAL = re.compile(r"\d{1,3}(?:\.\d+)*")
_ENUMERATED_CLAUSE = re.compile(
    r"^(?:\((?:\d+|[ivxlcdm]+)\)\s*|(?:\d{1,3}|[ivxlcdm]+)[.)]\s+)\S", re.IGNORECASE
)
_SERIAL_CELL = re.compile(r"^(?:\(?[A-Z]\)?|\(?[IVXLCDM]+\)?|\d{1,3}(?:\.\d+)*)\.?$", re.IGNORECASE)
_CLASS_CELL = re.compile(r"^(?:e[a-z]*ential|des[a-z]*rable)$", re.IGNORECASE)
_CLASS_HEADER = re.compile(r"^(?:classification|e[a-z]*ential des[a-z]*rable)$", re.IGNORECASE)
_MAX_REQUIREMENT_SOURCE = 20_000
_TABLE_HEADER = re.compile(
    r"(?:sl\s*\.?\s*no|\bs\s*/\s*n\b|serial\s*no|vendor\s+compl|essential\s*/\s*des|"
    r"detailed\s+specifications?)",
    re.IGNORECASE,
)


def _clean(value: str, limit: int = 1500) -> str:
    value = _SPACE.sub(" ", value.replace("\x00", " ")).strip(" \t:;-|.")
    return value[:limit]


def _canonical_label(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()


def _classification(text: str) -> str:
    return "Desirable" if re.search(r"\b(desirable|preferred|optional)\b", text, re.IGNORECASE) else "Essential"


def _classification_cell(text: str) -> str | None:
    """Return the normalized classification for a standalone table cell."""
    value = re.sub(r"[^A-Za-z]", "", text)
    if not _CLASS_CELL.fullmatch(value):
        return None
    return "Desirable" if value.lower().startswith("des") else "Essential"


def _dedupe_cells(values: list[str]) -> list[str]:
    """Remove duplicate text created by merged-cell table extraction."""
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        value = _clean(value, _MAX_REQUIREMENT_SOURCE)
        key = value.casefold()
        if not value or key in seen:
            continue
        seen.add(key)
        result.append(value)
    return result


def _content_from_cells(values: list[str]) -> tuple[str, str]:
    """Return (serial, readable requirement text) from cells left of compliance."""
    parts = _dedupe_cells(values)
    serial = ""
    if parts and _SERIAL_CELL.fullmatch(parts[0].strip()):
        serial = parts.pop(0).strip().strip("().")
    if not parts:
        return serial, ""
    if len(parts) == 1:
        return serial, parts[0]
    return serial, _clean(parts[0] + ": " + " - ".join(parts[1:]), _MAX_REQUIREMENT_SOURCE)


def _section_from_cells(values: list[str]) -> str | None:
    """Recognize short table section dividers without mistaking wrapped values for headings."""
    parts = _dedupe_cells(values)
    if not parts:
        return None
    if len(parts) >= 2 and _SERIAL_CELL.fullmatch(parts[0]) and len(" ".join(parts[1:])) <= 100:
        return _clean(" ".join(parts[1:])).rstrip(":")
    if len(parts) == 1 and len(parts[0]) <= 100 and (
        parts[0].endswith(":")
        or re.match(r"^(?:annexure|section)\b", parts[0], re.IGNORECASE)
    ):
        return _clean(parts[0]).rstrip(":")
    return None


def _prefix_section(text: str, section: str) -> str:
    generic_section = re.sub(r"^\d{1,2}\s*[.)]\s*", "", section).strip()
    if not section or re.fullmatch(r"(?:technical\s+)?specifications?", generic_section, re.IGNORECASE):
        return text
    if text.casefold().startswith(section.casefold()):
        return text
    return _clean(f"{section}: {text}", _MAX_REQUIREMENT_SOURCE)



def _append_continuation(base: str, continuation: str) -> str:
    """Keep continuation text while removing overlap between adjacent cells."""
    existing = base.casefold().split()
    incoming = continuation.split()
    incoming_lower = [word.casefold() for word in incoming]
    if f" {' '.join(incoming_lower)} " in f" {' '.join(existing)} ":
        return base
    for count in range(min(len(existing), len(incoming), 20), 1, -1):
        if existing[-count:] == incoming_lower[:count]:
            return f"{base} {' '.join(incoming[count:])}".rstrip()
    return f"{base} | {continuation}" if base else continuation


def _enumerated_parts(text: str) -> list[str]:
    """Map a list within one table cell as separate checks."""
    lines = text.splitlines()
    starts = [index for index, line in enumerate(lines) if _ENUMERATED_CLAUSE.match(line.strip())]
    if len(starts) < 2 or starts[0] != 0:
        return [text]
    return ["\n".join(lines[start:end]).strip() for start, end in zip(starts, starts[1:] + [len(lines)])]


def _wrap_requirement(text: str) -> list[str]:
    chunks = []
    while len(text) > 1450:
        split_at = max(text.rfind(separator, 0, 1450) for separator in (" | ", "\n", ". ", " "))
        if split_at < 500:
            split_at = 1450
        chunks.append(text[:split_at].strip(" |"))
        text = text[split_at:].strip(" |")
    if text:
        chunks.append(text)
    return chunks


def map_digital_table_matrices(
    page_tables: list[tuple[int, list[list[str | None]]]],
) -> dict[str, Any]:
    """Map coordinate-extracted tables into stable requirements.

    The mapper deliberately uses the Essential/Desirable or Vendor Compliance
    boundary instead of flattened reading order. This keeps nested parameter rows
    with their parent requirement and excludes pre-filled vendor answers.
    """
    rows: list[dict[str, Any]] = []
    documents: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    section = ""
    reference_pages: set[int] = set()
    used_pages: set[int] = set()

    def finish_current() -> None:
        nonlocal current
        if current and current.get("text"):
            full_text = _clean(current["text"], _MAX_REQUIREMENT_SOURCE)
            parts = [full_text] if current.get("requirement") else _enumerated_parts(full_text)
            for part in parts:
                chunks = _wrap_requirement(part)
                for chunk_index, chunk in enumerate(chunks):
                    item = dict(current)
                    if len(chunks) > 1:
                        item.pop("parameter", None)
                        item.pop("requirement", None)
                    item["id"] = len(rows) + 1
                    if chunk_index:
                        source = item.get("sourceSerial") or str(item["id"] - 1)
                        chunk = f"Continuation of requirement {source}: {chunk}"
                    item["text"] = _clean(chunk)
                    rows.append(item)
        current = None

    for page_number, matrix in page_tables:
        normalized = [[_clean(cell or "", _MAX_REQUIREMENT_SOURCE) for cell in raw_row] for raw_row in matrix]
        headers = [[_canonical_label(cell) for cell in row] for row in normalized]
        document_header = next(
            ((index, row.index("vendor response")) for index, row in enumerate(headers)
             if "required documents" in row and "vendor response" in row),
            None,
        )
        if document_header:
            finish_current()
            header_index, boundary = document_header
            used_pages.add(page_number)
            for row in normalized[header_index + 1:]:
                cells = [cell.replace("\n", " ").strip() for cell in row[:boundary] if cell]
                name = re.sub(r"^\d{1,3}[.)]?\s+", "", " ".join(cells)).strip()
                if name and len(documents) < 500:
                    documents.append({"id": len(documents) + 1, "name": name[:300]})
            continue
        structured_columns = next(
            ((row.index(parameter), row.index(requirement))
             for row in headers
             for parameter, requirement in (
                 ("parameter", "description"), ("parameter", "hal requirement"),
                 ("detailed specifications", "parameters"),
             )
             if parameter in row and requirement in row),
            None,
        )
        grouped_columns = next(
            ((index, index + 1, index + 2)
             for row in headers for index in range(len(row) - 2)
             if row[index:index + 3] == ["parameter", "", "description"]),
            None,
        )
        group_name = ""
        group_classification = None
        legacy_tec_table = any("technical specification" in row and "vendor remarks deviations" in row for row in headers)
        classification_columns = [
            index
            for raw_row, labels in zip(normalized, headers)
            if _TABLE_HEADER.search(" ".join(raw_row))
            for index, label in enumerate(labels)
            if _CLASS_HEADER.fullmatch(label)
        ]
        positions = [
            index
            for raw_row in normalized
            for index, cell in enumerate(raw_row)
            if _classification_cell(cell)
        ]
        compliance_positions = [
            index
            for raw_row in normalized[:15]
            for index, cell in enumerate(raw_row)
            if re.search(r"compl(?:iance|ience|iances|iences)", cell, re.IGNORECASE)
        ]
        boundaries = classification_columns or positions or compliance_positions
        if not boundaries:
            reference_pages.add(page_number)
            continue

        # The first classification column is also the boundary before source answers.
        # Compliance-only annexures (test procedures) use the compliance column.
        boundary = min(boundaries)
        compliance_only = not (positions or classification_columns)
        table_used = False

        for raw_row, source_row in zip(normalized, matrix):
            joined = " ".join(cell for cell in raw_row if cell)
            if not joined:
                continue

            cell_classes = [
                (index, value)
                for index, cell in enumerate(raw_row)
                if (not classification_columns or index >= boundary) and (value := _classification_cell(cell))
            ]
            classification = cell_classes[0][1] if cell_classes else None
            row_boundary = min(index for index, _value in cell_classes) if cell_classes else boundary
            left = raw_row[:row_boundary]
            serial, content = _content_from_cells(left)

            is_header = not serial and (
                bool(_TABLE_HEADER.search(joined))
                or (
                    classification is None
                    and re.search(r"compl(?:iance|ience)", joined, re.IGNORECASE) is not None
                )
            )
            if is_header:
                possible_section = _content_from_cells(left)[1]
                possible_section = re.sub(
                    r"\b(?:vendor\s+)?compl(?:iance|ience)(?:\s*\(yes/no\))?\b.*$",
                    "",
                    possible_section,
                    flags=re.IGNORECASE,
                ).strip(" :-")
                if (
                    possible_section
                    and len(possible_section) <= 140
                    and not _TABLE_HEADER.search(possible_section)
                ):
                    section = possible_section
                continue

            numbered = bool(_NUMERIC_SERIAL.fullmatch(serial))
            possible_section = _section_from_cells(left)
            if possible_section and not numbered and classification is None and not (compliance_only and serial):
                finish_current()
                section = possible_section
                continue

            if serial and not numbered and re.fullmatch(r"[\w /&-]+ specifications", content, re.IGNORECASE):
                finish_current()
                section = content
                continue

            parameter = ""
            requirement = ""
            if grouped_columns and max(grouped_columns) < len(left):
                group_index, parameter_index, requirement_index = grouped_columns
                if left[group_index]:
                    group_name = left[group_index] if left[parameter_index] else ""
                    group_classification = classification
                if left[parameter_index] and left[requirement_index]:
                    parameter = " - ".join(part for part in (group_name, left[parameter_index]) if part)
                    requirement = " ".join((source_row[requirement_index] or "").split())
                    content = f"{parameter}: {requirement}"
                    classification = classification or group_classification
            elif structured_columns and max(structured_columns) < len(left):
                parameter_index, requirement_index = structured_columns
                parameter = " ".join((source_row[parameter_index] or "").split())
                requirement = " ".join((source_row[requirement_index] or "").split())
                if parameter and section:
                    parameter = section + " - " + parameter
            elif legacy_tec_table and ": " in content:
                parameter, requirement = (" ".join(part.split()) for part in content.split(": ", 1))

            enumerated = bool(_ENUMERATED_CLAUSE.match(content)) and not serial
            if content and (classification or numbered or enumerated or (compliance_only and serial)):
                finish_current()
                current = {
                    "text": _prefix_section(content, section),
                    "classification": classification or "Essential",
                    "required": True,
                    "sourcePage": page_number,
                }
                if serial:
                    current["sourceSerial"] = serial
                if requirement:
                    current.update(parameter=parameter, requirement=requirement)
                if classification is None and not compliance_only:
                    current["classificationInferred"] = True
                table_used = True
                continue

            if current and content:
                current["text"] = _append_continuation(current["text"], content)
                if "requirement" in current:
                    current["requirement"] = _append_continuation(current["requirement"], requirement or content)
                table_used = True

        if table_used:
            used_pages.add(page_number)

    finish_current()
    reference_pages.difference_update(used_pages)
    return {"rows": rows[:500], "documents": documents, "referencePages": sorted(reference_pages), "layoutAware": bool(rows)}


def _standard_detail_fields(values: dict[str, str]) -> list[dict[str, Any]]:
    result = []
    for field_id, label, max_len, _aliases in STANDARD_FIELDS + REFERENCE_FIELDS:
        required = field_id not in {"document_reference", "revision"}
        if not required and not values.get(field_id):
            continue
        result.append(
            {
                "id": field_id,
                "label": label,
                "value": values.get(field_id, "")[:max_len],
                "placeholder": f"Enter {label.lower()}",
                "required": required,
                "maxLength": max_len,
                "wide": field_id == "product",
            }
        )
    return result


def _detect_document_values(text: str) -> dict[str, str]:
    """Extract conservative document-level values without turning table cells into fields."""
    values: dict[str, str] = {}
    compact_lines = [_clean(line, 400) for line in text.replace("\r", "\n").split("\n")]
    compact_lines = [line for line in compact_lines if line]

    patterns = {
        "part": r"\bpart\s*(?:number|no\.?)(?:\s*[:\-])?\s*([^\n|]{2,100})",
        "tender": r"\b(?:tender|enquiry|rfq)\s*(?:number|no\.?)?(?:\s*[:\-])?\s*([^\n|]{2,100})",
    }
    for field_id, pattern in patterns.items():
        matched = re.search(pattern, text, re.IGNORECASE)
        if matched:
            values[field_id] = _clean(matched.group(1), 180)

    title_patterns = (
        r"Technical\s+Specification(?:s)?\s+of\s+([^\n:]{4,180})",
        r"Specifications?\s+of\s+([^\n:]{4,180})",
        r"([A-Z][A-Z0-9 /&()\-]+?\s+SPECIFICATIONS?\s*(?:-\s*QTY[^\n]*)?)",
    )
    for pattern in title_patterns:
        matched = re.search(pattern, text, re.IGNORECASE)
        if matched:
            product = _clean(matched.group(1), 180)
            product = re.sub(r"\s*-\s*QTY\s*[-:]?.*$", "", product, flags=re.IGNORECASE).strip()
            if product and not re.fullmatch(r"technical specifications?", product, re.IGNORECASE):
                values["product"] = product
                break

    if values.get("product"):
        values["product"] = re.sub(
            r"\s+(?:Essential|Desirable|Annexure\s*[-–]?\s*[A-Z0-9]+)\s*$",
            "",
            values["product"],
            flags=re.IGNORECASE,
        ).strip()

    if not values.get("product"):
        product_match = re.search(r"\bProduct\s*\n?\s*([^\n]{3,140})", text, re.IGNORECASE)
        if product_match:
            values["product"] = re.sub(
                r"\s+(?:Essential|Desirable)\s*$",
                "",
                _clean(product_match.group(1), 180),
                flags=re.IGNORECASE,
            ).strip()

    for index, line in enumerate(compact_lines[:80]):
        qty_match = re.match(r"^(?:Quantity|Qty)\s*[-:]\s*(.+)$", line, re.IGNORECASE)
        if qty_match:
            values["qty"] = _clean(qty_match.group(1), 60)
            break
        if re.fullmatch(r"(?:Quantity|Qty)", line, re.IGNORECASE) and index + 1 < len(compact_lines):
            values["qty"] = _clean(compact_lines[index + 1], 60)
            break
    if not values.get("qty"):
        qty_match = re.search(
            r"\bQTY\s*[-:]\s*([0-9]+(?:\s*\([^)]*\)|\s*Nos?)?)",
            "\n".join(compact_lines[:20]),
            re.IGNORECASE,
        )
        if qty_match:
            values["qty"] = _clean(qty_match.group(1), 60)
    explicit = {
        "tender": r"(?:tender(?:\s*/\s*enquiry)?|enquiry|rfq)\s*(?:number|no\.?)",
        "part": r"(?:part|item)\s*(?:number|no\.?)",
        "qty": r"(?:quantity|qty\.?)",
        "product": r"product description",
        "document_reference": r"document reference",
        "revision": r"revision(?:\s*/\s*issue date)?",
    }
    for field_id, label in explicit.items():
        match = re.search(rf"^[ \t]*{label}[ \t]*[:*][ \t]*(\S[^\r\n]*)", text, re.IGNORECASE | re.MULTILINE)
        if match:
            values[field_id] = _clean(match.group(1).lstrip("* "))
    return values


def _boxes_overlap(first, second) -> bool:
    return (
        first[0] < second[2]
        and first[1] < second[3]
        and first[2] > second[0]
        and first[3] > second[1]
    )


def _extract_table_matrices(page, tables, *, text_page=None) -> list[list[list[str | None]]]:
    """Read the text layer once and select characters by detected cell bounds."""
    if text_page is None:
        text_page = page.get_textpage()
    text_lines = [
        (
            line["bbox"],
            [
                (char["bbox"], char["c"])
                for span in line["spans"]
                for char in span["chars"]
            ],
        )
        for block in text_page.extractRAWDICT()["blocks"]
        for line in block.get("lines", [])
    ]

    def cell_text(cell) -> str | None:
        if cell is None:
            return None
        selected_lines = []
        for line_bounds, characters in text_lines:
            if _boxes_overlap(line_bounds, cell):
                text = "".join(char for bounds, char in characters if _boxes_overlap(bounds, cell))
                if text:
                    selected_lines.append(text)
        return "\n".join(selected_lines)

    matrices = []
    for table in tables:
        matrix = []
        previous_cells = {}
        for row in table.rows:
            values = [cell_text(cell) for cell in row.cells]
            serial = (values[0] or "").strip().rstrip(".") if values else ""
            for index, cell in enumerate(row.cells):
                if cell is not None:
                    previous_cells[index] = (cell, values[index])
                elif index and _NUMERIC_SERIAL.fullmatch(serial):
                    previous, value = previous_cells.get(index, (None, None))
                    if previous and previous[1] < row.bbox[1] < previous[3] - 0.1:
                        values[index] = value
            matrix.append(values)
        matrices.append(matrix)
    return matrices


def _find_page_matrices(page, text_page, text: str) -> list[list[list[str | None]]]:
    """Use ruled-table detection first, with layout analysis for uncovered tables."""
    try:
        tables = page.find_tables(use_layout=False).tables
    except TypeError as exc:
        if "use_layout" not in str(exc):
            raise
        return _extract_table_matrices(page, page.find_tables().tables, text_page=text_page)

    matrices = _extract_table_matrices(page, tables, text_page=text_page) if tables else []
    entries = [(table.bbox, matrix) for table, matrix in zip(tables, matrices)]
    marks = [
        line["bbox"]
        for block in text_page.extractDICT()["blocks"]
        for line in block.get("lines", [])
        if _classification_cell("".join(span["text"] for span in line["spans"]))
    ]
    uncovered = [mark for mark in marks if not any(_boxes_overlap(box, mark) for box, _ in entries)]
    has_table_header = bool(_TABLE_HEADER.search(text)) or "required documents" in text.casefold()
    if not uncovered and (entries or not has_table_header):
        return matrices

    layout_tables = page.find_tables().tables
    layout_matrices = _extract_table_matrices(page, layout_tables, text_page=text_page)
    for table, matrix in zip(layout_tables, layout_matrices):
        box = table.bbox
        overlaps = [entry for entry in entries if _boxes_overlap(box, entry[0])]
        # Keep ruled tables that cover the same requirements and add any region only the layout pass found.
        if overlaps and not any(_boxes_overlap(box, mark) for mark in uncovered):
            continue
        if overlaps:
            old_coverage = sum(any(_boxes_overlap(other, mark) for other, _ in overlaps) for mark in marks)
            new_coverage = sum(_boxes_overlap(box, mark) for mark in marks)
            if new_coverage <= old_coverage:
                continue
            entries = [entry for entry in entries if entry not in overlaps]
        entries.append((box, matrix))
    entries.sort(key=lambda entry: (entry[0][1], entry[0][0]))
    return [matrix for _, matrix in entries]


def _import_digital_tables(data: bytes) -> dict[str, Any] | None:
    try:
        import pymupdf
    except ImportError:
        return None

    try:
        page_tables: list[tuple[int, list[list[str | None]]]] = []
        page_text: list[str] = []
        pages_with_tables: set[int] = set()
        with pymupdf.open(stream=data, filetype="pdf") as document:
            for page_number, page in enumerate(document, start=1):
                text_page = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
                text = text_page.extractText(sort=True)
                page_text.append(text)
                matrices = _find_page_matrices(page, text_page, text)
                if matrices:
                    pages_with_tables.add(page_number)
                    page_tables.extend((page_number, matrix) for matrix in matrices)
        mapped = map_digital_table_matrices(page_tables)
        if not mapped["rows"]:
            return None
        values = _detect_document_values("\n".join(page_text))
        mapped["detailFields"] = _standard_detail_fields(values)
        mapped["nextId"] = len(mapped["rows"]) + 1
        mapped["nextFieldId"] = 1
        mapped["warnings"] = ["Layout-aware table extraction was used; verify the mapped rows against the source PDF."]
        inferred = [row for row in mapped["rows"] if row.get("classificationInferred")]
        if inferred:
            pages = ", ".join(map(str, sorted({row["sourcePage"] for row in inferred})))
            mapped["warnings"].append(
                f"{len(inferred)} requirements on source pages {pages} had no classification and were set to Essential for review."
            )
        non_table_pages = sorted(set(range(1, len(page_text) + 1)) - pages_with_tables)
        reference_pages = sorted(set(mapped.get("referencePages", [])) | set(non_table_pages))
        mapped["referencePages"] = reference_pages
        if reference_pages:
            mapped["warnings"].append(
                "Pages not mapped as requirements: " + ", ".join(map(str, reference_pages)) + "."
            )
        missing = [field["label"] for field in mapped["detailFields"] if not field["value"]]
        if missing:
            mapped["warnings"].append("Review unmapped standard fields: " + ", ".join(missing) + ".")
        return mapped
    except Exception:
        return None


def _strip_source_compliance(text: str) -> str:
    """Remove source-vendor answers when OCR/text places them at a row's end."""
    return _clean(
        re.sub(
            r"\s+(?:not\s+|part(?:ial)?ly\s+)?compl(?:ied|iant|iance|iences?)\.?\s*$",
            "",
            text,
            flags=re.IGNORECASE,
        )
    )


def map_extracted_text(text: str) -> dict[str, Any]:
    """Map extracted PDF text into the form generator's editable data structure."""
    lines = [_clean(line) for line in text.replace("\r", "\n").split("\n")]
    lines = [line for line in lines if line]

    aliases: dict[str, str] = {}
    specs_by_id = {field_id: (label, max_len) for field_id, label, max_len, _ in STANDARD_FIELDS}
    for field_id, _label, _max_len, field_aliases in STANDARD_FIELDS:
        for alias in field_aliases:
            aliases[_canonical_label(alias)] = field_id

    detected: dict[str, str] = {}
    custom_pairs: list[tuple[str, str]] = []
    numbered: list[dict[str, str]] = []
    current_number: int | None = None

    for line in lines:
        # Common document headers use a label followed by whitespace rather than a colon.
        standard_match = False
        canonical_line = _canonical_label(line)
        for alias in sorted(aliases, key=len, reverse=True):
            if canonical_line.startswith(alias + " "):
                raw_pattern = re.compile(r"^\s*" + r"[\s/._-]*".join(re.escape(part) for part in alias.split()) + r"\s*[:\-]?\s*(.+)$", re.IGNORECASE)
                matched = raw_pattern.match(line)
                if matched:
                    value = _clean(matched.group(1), 300)
                    if value:
                        detected.setdefault(aliases[alias], value)
                        standard_match = True
                        current_number = None
                        break
        if standard_match:
            continue

        numbered_match = _NUMBERED_LINE.match(line)
        if numbered_match:
            current_number = int(numbered_match.group(1))
            value = _strip_source_compliance(numbered_match.group(2))
            trailing_class = re.search(r"\s+(Essential|Desirable)\s*$", value, re.IGNORECASE)
            classification = _classification(value)
            if trailing_class:
                classification = trailing_class.group(1).title()
                value = _clean(value[: trailing_class.start()])
                current_number = None
            numbered.append({"text": value, "classification": classification})
            continue

        if current_number is not None and line.casefold() in {"essential", "desirable"}:
            numbered[-1]["classification"] = line.title()
            current_number = None
            continue

        key_match = _KEY_VALUE_LINE.match(line)
        if key_match:
            label, value = _clean(key_match.group(1), 100), _clean(key_match.group(2), 300)
            canonical = _canonical_label(label)
            standard_id = aliases.get(canonical)
            if standard_id and standard_id not in detected:
                detected[standard_id] = value
            elif canonical not in {"page", "date", "sl no", "serial no"} and len(value) <= 300:
                custom_pairs.append((label, value))
            current_number = None
            continue

        # Wrapped text immediately following a numbered requirement is joined to it.
        if current_number is not None and numbered and len(numbered[-1]["text"]) + len(line) < 1500:
            numbered[-1]["text"] = _strip_source_compliance(numbered[-1]["text"] + " " + line)

    # If the document has no numbered list, select requirement-like statements.
    if not numbered:
        requirement_terms = re.compile(r"\b(shall|must|should|required|minimum|maximum|compliance|specification)\b", re.IGNORECASE)
        ignored = re.compile(r"^(technical specification|instructions|vendor remarks|select complied)", re.IGNORECASE)
        numbered = [
            {"text": line, "classification": _classification(line)}
            for line in lines
            if len(line) >= 18 and requirement_terms.search(line) and not ignored.search(line)
        ]

    detail_fields: list[dict[str, Any]] = []
    for field_id, label, max_len, _ in STANDARD_FIELDS:
        detail_fields.append(
            {
                "id": field_id,
                "label": label,
                "value": detected.get(field_id, "")[:max_len],
                "placeholder": f"Enter {label.lower()}",
                "required": True,
                "maxLength": max_len,
                "wide": field_id == "product",
            }
        )

    seen_custom: set[str] = set()
    custom_index = 1
    reference_ids = {
        alias: field_id for field_id, _label, _max_len, aliases in REFERENCE_FIELDS for alias in aliases
    }
    used_reference_ids: set[str] = set()
    for label, value in custom_pairs:
        canonical = _canonical_label(label)
        if canonical in seen_custom or canonical in aliases:
            continue
        seen_custom.add(canonical)
        field_id = reference_ids.get(canonical)
        if field_id:
            if field_id in used_reference_ids:
                continue
            used_reference_ids.add(field_id)
            value = value[:100]
        else:
            field_id = f"custom_{custom_index}"
            custom_index += 1
        detail_fields.append(
            {
                "id": field_id,
                "label": label,
                "value": value,
                "placeholder": f"Enter {label.lower()}",
                "required": False,
                "maxLength": 100 if canonical in reference_ids else 300,
            }
        )

    seen_specs: set[str] = set()
    rows = []
    for item in numbered:
        value = _clean(item["text"])
        key = value.casefold()
        if not value or key in seen_specs:
            continue
        seen_specs.add(key)
        rows.append(
            {
                "id": len(rows) + 1,
                "text": value,
                "classification": item.get("classification") or _classification(value),
                "required": True,
            }
        )
        if len(rows) >= 500:
            break

    warnings = []
    missing = [specs_by_id[field_id][0] for field_id in specs_by_id if not detected.get(field_id)]
    if missing:
        warnings.append("Review unmapped standard fields: " + ", ".join(missing) + ".")
    if not rows:
        warnings.append("No numbered or requirement-like specification lines were detected; add rows manually.")

    return {
        "detailFields": detail_fields,
        "rows": rows,
        "nextId": len(rows) + 1,
        "nextFieldId": custom_index,
        "warnings": warnings,
    }


def _record(box: Any, text: str, score: float) -> dict[str, Any]:
    xs = [float(point[0]) for point in box]
    ys = [float(point[1]) for point in box]
    return {
        "text": _clean(str(text)),
        "score": float(score),
        "xmin": min(xs),
        "xmax": max(xs),
        "ymin": min(ys),
        "ymax": max(ys),
        "cx": (min(xs) + max(xs)) / 2,
        "cy": (min(ys) + max(ys)) / 2,
    }


def _find_record(records: list[dict[str, Any]], pattern: str) -> dict[str, Any] | None:
    regex = re.compile(pattern, re.IGNORECASE)
    return next((item for item in records if regex.search(item["text"])), None)


def _join_records(records: list[dict[str, Any]]) -> str:
    return _clean(" ".join(item["text"] for item in sorted(records, key=lambda item: (item["cy"], item["xmin"]))))


def _map_ocr_table_page(
    records: list[dict[str, Any]],
    page_width: float,
    horizontal_lines: list[float] | None = None,
) -> dict[str, Any] | None:
    """Map the common four-column specification scan while excluding vendor compliance."""
    sl_header = _find_record(records, r"\bsl\s*\.?\s*no\b")
    desc_header = _find_record(records, r"^description$")
    class_header = _find_record(records, r"essential|desirable")
    compliance_header = _find_record(records, r"vendor|compl(?:iance|ience|iances|iences)")
    if not all((sl_header, desc_header, class_header, compliance_header)):
        return None

    header_bottom = max(item["ymax"] for item in (sl_header, desc_header, class_header, compliance_header))
    desc_left = sl_header["xmax"] - page_width * 0.01
    class_left = class_header["xmin"] - page_width * 0.025
    compliance_left = compliance_header["xmin"] - page_width * 0.02
    if not (desc_left < class_left < compliance_left):
        return None

    serials = [
        item
        for item in records
        if item["cy"] > header_bottom
        and item["cx"] < desc_left
        and item["score"] >= 0.75
        and re.fullmatch(r"\d{1,3}", item["text"])
    ]
    serials.sort(key=lambda item: item["cy"])
    if not serials:
        return None

    intervals: list[tuple[dict[str, Any], float, float]] = []
    if horizontal_lines:
        table_lines = [line for line in horizontal_lines if line >= header_bottom - 6]
        for top, bottom in zip(table_lines, table_lines[1:]):
            serial = next((item for item in serials if top < item["cy"] < bottom), None)
            if serial:
                intervals.append((serial, top, bottom))
    if len(intervals) < max(1, len(serials) // 2):
        intervals = []
        for index, serial in enumerate(serials):
            top = header_bottom if index == 0 else (serials[index - 1]["cy"] + serial["cy"]) / 2
            bottom = float("inf") if index == len(serials) - 1 else (serial["cy"] + serials[index + 1]["cy"]) / 2
            intervals.append((serial, top, bottom))

    rows = []
    for _serial, top, bottom in intervals:
        description_records = [
            item
            for item in records
            if top <= item["cy"] < bottom and item["cx"] >= desc_left and item["cx"] < class_left
        ]
        description = _strip_source_compliance(_join_records(description_records))
        if not description:
            continue
        class_records = [
            item
            for item in records
            if top <= item["cy"] < bottom and item["cx"] >= class_left and item["cx"] < compliance_left
        ]
        class_text = _join_records(class_records)
        rows.append(
            {
                "id": len(rows) + 1,
                "text": description[:1500],
                "classification": "Desirable" if re.search(r"desirable", class_text, re.IGNORECASE) else "Essential",
                "required": True,
            }
        )

    values: dict[str, str] = {}
    label_patterns = {
        "part": r"part\s*(?:number|no)",
        "product": r"^\s*\d*\s*description\s*$",
        "qty": r"^\s*\d*\s*(?:quantity|qty)\s*$",
        "tender": r"tender|enquiry|rfq",
    }
    for field_id, pattern in label_patterns.items():
        label = _find_record(records, pattern)
        if not label or label["cy"] >= header_bottom:
            continue
        same_line = [
            item
            for item in records
            if item is not label
            and item["cx"] > page_width * 0.52
            and abs(item["cy"] - label["cy"]) <= max(14.0, label["ymax"] - label["ymin"])
        ]
        if same_line:
            values[field_id] = _join_records(same_line)

    standard = []
    for field_id, label, max_len, _aliases in STANDARD_FIELDS:
        standard.append(
            {
                "id": field_id,
                "label": label,
                "value": values.get(field_id, "")[:max_len],
                "placeholder": f"Enter {label.lower()}",
                "required": True,
                "maxLength": max_len,
                "wide": field_id == "product",
            }
        )
    return {"detailFields": standard, "rows": rows}


@lru_cache(maxsize=1)
def _ocr_engine():
    from rapidocr import RapidOCR

    return RapidOCR()


def _import_scanned_pdf(data: bytes) -> dict[str, Any]:
    try:
        import pymupdf
    except ImportError as exc:
        raise ValueError("This scanned PDF requires OCR support; install pymupdf and rapidocr") from exc

    try:
        document = pymupdf.open(stream=data, filetype="pdf")
        all_rows: list[dict[str, Any]] = []
        details: list[dict[str, Any]] | None = None
        fallback_lines: list[str] = []
        compliance_column_detected = False
        for page in document:
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
            image_bytes = pixmap.tobytes("png")
            result = _ocr_engine()(image_bytes)
            if not result or result.boxes is None:
                continue
            records = [_record(box, text, score) for box, text, score in zip(result.boxes, result.txts, result.scores)]
            horizontal_lines: list[float] = []
            try:
                import cv2
                import numpy as np

                image = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
                central = image[:, int(image.shape[1] * 0.07) : int(image.shape[1] * 0.93)]
                dark_counts = (central < 190).sum(axis=1)
                candidates = np.where(dark_counts > central.shape[1] * 0.50)[0]
                clusters: list[list[int]] = []
                for y_value in candidates:
                    y_int = int(y_value)
                    if not clusters or y_int > clusters[-1][-1] + 1:
                        clusters.append([y_int])
                    else:
                        clusters[-1].append(y_int)
                horizontal_lines = [sum(cluster) / len(cluster) for cluster in clusters]
            except Exception:
                horizontal_lines = []
            mapped = _map_ocr_table_page(records, pixmap.width, horizontal_lines)
            if mapped:
                compliance_column_detected = True
                if details is None:
                    details = mapped["detailFields"]
                for row in mapped["rows"]:
                    row["id"] = len(all_rows) + 1
                    all_rows.append(row)
            else:
                fallback_lines.extend(item["text"] for item in sorted(records, key=lambda item: (item["cy"], item["xmin"])))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("OCR could not process this scanned PDF") from exc

    if all_rows and details:
        missing = [field["label"] for field in details if not field["value"]]
        warnings = ["OCR was used; verify all extracted values against the source scan."]
        if missing:
            warnings.append("Review unmapped standard fields: " + ", ".join(missing) + ".")
        if compliance_column_detected:
            warnings.append("The source Vendor Compliances column was detected and ignored.")
        return {
            "detailFields": details,
            "rows": all_rows[:500],
            "nextId": min(len(all_rows), 500) + 1,
            "nextFieldId": 1,
            "warnings": warnings,
            "ocrUsed": True,
            "complianceColumnIgnored": compliance_column_detected,
        }

    if fallback_lines:
        mapped = map_extracted_text("\n".join(fallback_lines))
        mapped["warnings"].insert(0, "OCR was used; verify all extracted values against the source scan.")
        mapped["ocrUsed"] = True
        mapped["complianceColumnIgnored"] = False
        return mapped
    raise ValueError("No readable text was found in the scanned PDF")


def _map_tec_form(data: bytes, filename: str) -> dict[str, Any]:
    extracted = extract_acroform_pdf(data, filename)
    rows: list[dict[str, Any]] = []
    documents: list[dict[str, Any]] = []
    for row in extracted["rows"]:
        description = row["description"]
        if row["classification"] == DOCUMENT_CLASSIFICATION:
            if description and len(documents) < 500:
                documents.append({"id": len(documents) + 1, "name": description[:300]})
            continue
        if not description or len(rows) >= 500:
            continue
        parameter = row["parameter"]
        if parameter:
            requirement = description.removeprefix(parameter + ": ")
        else:
            candidate, separator, value = description.partition(": ")
            parameter, requirement = (candidate, value) if separator else ("", description)
        rows.append({
            "id": len(rows) + 1,
            "text": description,
            "parameter": parameter,
            "requirement": requirement,
            "classification": _classification_cell(row["classification"]) or "Essential",
            "required": True,
            "sourceSerial": row["serial"],
        })
    return {
        "detailFields": _standard_detail_fields(extracted["meta"]),
        "rows": rows,
        "documents": documents,
        "nextId": len(rows) + 1,
        "nextFieldId": 1,
        "warnings": ["TEC form definitions were imported. Review the requirements and required documents before issuing."],
    }


def import_normal_pdf(data: bytes, filename: str) -> dict[str, Any]:
    """Extract visible text from a regular PDF and return editable mapped fields."""
    if not data.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF document")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            try:
                if not reader.decrypt(""):
                    raise ValueError("Password-protected PDFs are not supported")
            except Exception as exc:
                raise ValueError("Password-protected PDFs are not supported") from exc
        if len(reader.pages) > 300:
            raise ValueError("PDF exceeds the 300-page import limit")
        fields = reader.get_fields() or {}
        is_tec_form = "vendor_name" in fields and any(re.fullmatch(r"req_\d+_description", key) for key in fields)
        page_text = [(page.extract_text() or "").strip() for page in reader.pages]
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("The PDF could not be read") from exc

    text = "\n".join(value for value in page_text if value)
    mapped = None
    if is_tec_form:
        try:
            mapped = _map_tec_form(data, filename)
        except ValueError:
            # Visible definitions can still be mapped when an older PDF has incomplete fields.
            pass
    if mapped is None:
        if len(text.strip()) < 10:
            mapped = _import_scanned_pdf(data)
        else:
            # Prefer coordinates for tables so vendor answers are ignored and wrapped cells stay together.
            mapped = _import_digital_tables(data) or map_extracted_text(text[:2_000_000])
    mapped.setdefault("documents", [])
    mapped.update(
        {
            "file": filename,
            "pages": len(reader.pages),
            "charactersExtracted": len(text),
        }
    )
    return mapped
