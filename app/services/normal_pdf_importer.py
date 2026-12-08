"""Extract and map text-based, non-AcroForm PDFs into editable form-builder data."""
from __future__ import annotations

import io
import re
from functools import lru_cache
from typing import Any

from pypdf import PdfReader


STANDARD_FIELDS = (
    ("tender", "Tender / Enquiry number", 100, ("tender / enquiry no", "tender / enquiry number", "tender", "tender no", "tender number", "enquiry", "enquiry no", "rfq", "rfq no")),
    ("part", "Part number", 100, ("part", "part no", "part number", "item no", "item number")),
    ("qty", "Quantity", 60, ("qty", "quantity", "required quantity")),
    ("product", "Product description", 180, ("product", "product description", "item description", "description", "equipment", "equipment name")),
)

_NUMBERED_LINE = re.compile(r"^\s*(?:item\s*)?(\d{1,3})(?:[.)\s:-]+)(\S.+)$", re.IGNORECASE)
_KEY_VALUE_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 /&()._-]{1,60})\s*(?::|\s+-\s+)\s*(\S.*?)\s*$")
_SPACE = re.compile(r"[ \t]+")
_SERIAL_CELL = re.compile(r"^(?:\(?[A-Z]\)?|\(?[IVXLCDM]+\)?|\d{1,3}(?:\.\d+)?)\.?$", re.IGNORECASE)
_CLASS_CELL = re.compile(r"^(?:e[a-z]*ential|des[a-z]*rable)$", re.IGNORECASE)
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
        value = _clean(value)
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
        return serial, _clean(parts[0])
    return serial, _clean(parts[0] + ": " + " - ".join(parts[1:]))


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
    return _clean(f"{section}: {text}")


def map_digital_table_matrices(
    page_tables: list[tuple[int, list[list[str | None]]]],
) -> dict[str, Any]:
    """Map coordinate-extracted tables into stable requirements.

    The mapper deliberately uses the Essential/Desirable or Vendor Compliance
    boundary instead of flattened reading order. This keeps nested parameter rows
    with their parent requirement and excludes pre-filled vendor answers.
    """
    rows: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    section = ""
    reference_pages: set[int] = set()
    used_pages: set[int] = set()

    def finish_current() -> None:
        nonlocal current
        if current and current.get("text"):
            full_text = _clean(current["text"], 20_000)
            chunks: list[str] = []
            while len(full_text) > 1450:
                split_at = max(
                    full_text.rfind(" | ", 0, 1450),
                    full_text.rfind("\n", 0, 1450),
                    full_text.rfind(". ", 0, 1450),
                    full_text.rfind(" ", 0, 1450),
                )
                if split_at < 500:
                    split_at = 1450
                chunks.append(full_text[:split_at].strip(" |"))
                full_text = full_text[split_at:].strip(" |")
            if full_text:
                chunks.append(full_text)
            for chunk_index, chunk in enumerate(chunks):
                item = dict(current)
                item["id"] = len(rows) + 1
                if chunk_index:
                    source = item.get("sourceSerial") or str(item["id"] - 1)
                    chunk = f"Continuation of requirement {source}: {chunk}"
                item["text"] = _clean(chunk)
                rows.append(item)
        current = None

    for page_number, matrix in page_tables:
        normalized = [[_clean(cell or "") for cell in raw_row] for raw_row in matrix]
        flat = " ".join(cell for raw_row in normalized for cell in raw_row if cell)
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
        has_compliance = bool(compliance_positions) or bool(re.search(r"vendor\s+compl", flat, re.IGNORECASE))
        if not positions and not has_compliance:
            reference_pages.add(page_number)
            continue

        # The first classification column is also the boundary before source answers.
        # Compliance-only annexures (test procedures) use the compliance column.
        boundary = min(positions) if positions else min(compliance_positions)
        compliance_only = not positions and has_compliance
        table_used = False

        for raw_row in normalized:
            joined = " ".join(cell for cell in raw_row if cell)
            if not joined:
                continue

            cell_classes = [
                (index, value)
                for index, cell in enumerate(raw_row)
                if (value := _classification_cell(cell))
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

            possible_section = _section_from_cells(left)
            if possible_section and classification is None and not (compliance_only and serial):
                finish_current()
                section = possible_section
                continue

            if classification and content:
                finish_current()
                current = {
                    "text": _prefix_section(content, section),
                    "classification": classification,
                    "required": True,
                    "sourcePage": page_number,
                }
                if serial:
                    current["sourceSerial"] = serial
                table_used = True
                continue

            if compliance_only and serial and content:
                finish_current()
                current = {
                    "text": _prefix_section(content, section),
                    "classification": "Essential",
                    "required": True,
                    "sourcePage": page_number,
                    "sourceSerial": serial,
                }
                table_used = True
                continue

            # A row without its own classification normally continues a merged
            # parent cell (for example INPUT/OUTPUT parameter blocks).
            if current and content:
                if content.casefold() not in current["text"].casefold():
                    current["text"] = _clean(current["text"] + " | " + content, 20_000)
                table_used = True

        if table_used:
            used_pages.add(page_number)

    finish_current()
    reference_pages.difference_update(used_pages)
    return {"rows": rows[:500], "referencePages": sorted(reference_pages), "layoutAware": bool(rows)}


def _standard_detail_fields(values: dict[str, str]) -> list[dict[str, Any]]:
    result = []
    for field_id, label, max_len, _aliases in STANDARD_FIELDS:
        result.append(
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
    return values


def _boxes_overlap(first, second) -> bool:
    return (
        first[0] < second[2]
        and first[1] < second[3]
        and first[2] > second[0]
        and first[3] > second[1]
    )


def _extract_table_matrices(page, tables) -> list[list[list[str | None]]]:
    """Read the text layer once and select characters by detected cell bounds."""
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

    return [
        [[cell_text(cell) for cell in row.cells] for row in table.rows]
        for table in tables
    ]


def _import_digital_tables(data: bytes) -> dict[str, Any] | None:
    try:
        import pymupdf
    except ImportError:
        return None

    try:
        document = pymupdf.open(stream=data, filetype="pdf")
        page_tables: list[tuple[int, list[list[str | None]]]] = []
        page_text: list[str] = []
        pages_with_tables: set[int] = set()
        for page_number, page in enumerate(document, start=1):
            page_text.append(page.get_text("text", sort=True))
            found = page.find_tables().tables
            if found:
                pages_with_tables.add(page_number)
                for matrix in _extract_table_matrices(page, found):
                    page_tables.append((page_number, matrix))
        mapped = map_digital_table_matrices(page_tables)
        if len(mapped["rows"]) < 2:
            return None
        values = _detect_document_values("\n".join(page_text))
        mapped["detailFields"] = _standard_detail_fields(values)
        mapped["nextId"] = len(mapped["rows"]) + 1
        mapped["nextFieldId"] = 1
        mapped["warnings"] = ["Layout-aware table extraction was used; verify the mapped rows against the source PDF."]
        non_table_pages = sorted(set(range(1, len(document) + 1)) - pages_with_tables)
        reference_pages = sorted(set(mapped.get("referencePages", [])) | set(non_table_pages))
        mapped["referencePages"] = reference_pages
        if reference_pages:
            mapped["warnings"].append(
                "Pages not mapped as requirements: " + ", ".join(map(str, reference_pages))
                + ". Add relevant pages under Reference attachments."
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
    for label, value in custom_pairs:
        canonical = _canonical_label(label)
        if canonical in seen_custom or canonical in aliases:
            continue
        seen_custom.add(canonical)
        detail_fields.append(
            {
                "id": f"custom_{custom_index}",
                "label": label,
                "value": value,
                "placeholder": f"Enter {label.lower()}",
                "required": False,
                "maxLength": 300,
            }
        )
        custom_index += 1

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
        has_acroform_fields = bool(reader.get_fields())
        page_text = [(page.extract_text() or "").strip() for page in reader.pages]
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("The PDF could not be read") from exc

    text = "\n".join(value for value in page_text if value)
    if len(text.strip()) < 10:
        mapped = _import_scanned_pdf(data)
    else:
        if len(text) > 2_000_000:
            text = text[:2_000_000]
        # Digital technical specifications are usually tables. Prefer geometric
        # cell extraction so merged rows, nested parameters, and compliance
        # columns retain their meaning; use the text mapper for prose/list PDFs.
        mapped = (
            map_extracted_text(text)
            if has_acroform_fields
            else (_import_digital_tables(data) or map_extracted_text(text))
        )
    mapped.update(
        {
            "file": filename,
            "pages": len(reader.pages),
            "charactersExtracted": len(text),
        }
    )
    return mapped
