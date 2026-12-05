"""Propose exclusions. The researcher accepts or rejects each one."""

from __future__ import annotations

import hashlib
import math
import re
from collections import defaultdict

import pandas as pd

from jetia.pii import extract_clinical, looks_mixed, pii_flags
from jetia.textutil import casefold_ws, preserve_original

HEADER_LEXICON = frozenset(
    {
        "nota",
        "nota klinikal",
        "nota_klinikal",
        "clinical note",
        "clinical notes",
        "tanggal nama umur alamat penyakit",
        "teks",
        "text",
        "nama",
        "nama pesakit",
        "alamat",
        "no",
        "bil",
        "no.",
        "diagnosis",
        "rekod",
        "pesakit",
        "komentar",
        "catatan",
        "keluhan",
        "aduan",
        "patient",
        "note",
        "notes",
        "column1",
        "unnamed: 0",
    }
)

_EMPTY = frozenset({"", "nan", "none", "null", "-", "na", "n/a", "tiada rekod", "--"})


def cell_str(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    text = str(value).strip()
    if text.lower() in {"nan", "none"}:
        return ""
    return text


def is_empty_cell(value) -> bool:
    return casefold_ws(cell_str(value)) in _EMPTY


def is_heading_cell(value, column_name: str = "") -> bool:
    text = casefold_ws(cell_str(value)).replace("_", " ")
    if not text or text in _EMPTY:
        return False
    column = casefold_ws(column_name).replace("_", " ")
    if column and text == column:
        return True
    return text in {item.replace("_", " ") for item in HEADER_LEXICON}


def make_record_id(source_file: str, sheet: str, source_row: int, original_text: str) -> str:
    """Stable anonymous id from file, sheet, original row and cleaned text.

    Identical wording in two rows does not share an id. The row number keeps
    them distinct, so the same sentence is not treated as the same patient.
    """
    name = str(source_file).replace("\\", "/").split("/")[-1]
    payload = f"{name}|{sheet}|{int(source_row)}|{original_text}"
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:10].upper()
    return f"JET-{digest}"


def validate_ids(record_ids: list[str]) -> list[str]:
    """Return human-readable problems. Missing and duplicate ids are errors."""
    problems: list[str] = []
    seen: dict[str, int] = defaultdict(int)
    for record_id in record_ids:
        if not record_id or not re.fullmatch(r"JET-[0-9A-F]{10}", record_id):
            problems.append(f"ID rekod tiada atau tidak sah: {record_id!r}")
            continue
        seen[record_id] += 1
    for record_id, count in seen.items():
        if count > 1:
            problems.append(f"ID rekod pendua: {record_id} ({count} kali)")
    return problems


def duplicate_key(text: str) -> str:
    folded = casefold_ws(text)
    if not folded:
        return ""
    return hashlib.sha256(folded.encode("utf-8")).hexdigest()[:12]


def propose_rows(
    frame: pd.DataFrame,
    text_column: str,
    source_file: str,
    sheet: str,
    *,
    header_row: bool = True,
) -> list[dict]:
    if text_column not in frame.columns:
        raise ValueError(f"Lajur tidak dijumpai: {text_column}")
    raw_rows: list[dict] = []
    for idx, value in frame[text_column].items():
        source_row = int(idx) + (2 if header_row else 1)
        raw = cell_str(value)
        issues: list[str] = []
        removed: list[str] = []
        mixed = looks_mixed(raw)
        if mixed:
            clinical, removed = extract_clinical(raw)
            issues.append("lajur_bercampur")
        else:
            clinical = preserve_original(raw)
        flags = pii_flags(raw)
        if is_empty_cell(raw) or is_empty_cell(clinical):
            issues.append("baris_kosong")
            clinical = ""
        elif is_heading_cell(raw, text_column) or is_heading_cell(clinical, text_column):
            issues.append("tajuk_jadual")
        raw_rows.append(
            {
                "baris": source_row,
                "teks_asal": raw,
                "teks_klinikal": clinical,
                "isu": issues,
                "pii_flags": flags,
                "baris_dibuang": removed,
                "kunci_serupa": duplicate_key(clinical),
                "sumber_fail": source_file,
                "sumber_helaian": sheet,
                "lajur": text_column,
            }
        )
    counts: dict[str, list[int]] = defaultdict(list)
    for row in raw_rows:
        if row["kunci_serupa"] and "baris_kosong" not in row["isu"] and "tajuk_jadual" not in row["isu"]:
            counts[row["kunci_serupa"]].append(row["baris"])
    for row in raw_rows:
        siblings = counts.get(row["kunci_serupa"], [])
        if len(siblings) > 1:
            row["isu"].append("teks_serupa")
            row["baris_serupa"] = [n for n in siblings if n != row["baris"]]
        else:
            row["baris_serupa"] = []
        row["cadangan"] = _advice(row)
        # Duplicates are kept. Identical notes are not the same patient.
        row["kecualikan"] = "tajuk_jadual" in row["isu"] or "baris_kosong" in row["isu"]
        still_pii = pii_flags(row["teks_klinikal"])
        row["pii_dalam_teks"] = still_pii
        row["indeks_tempatan"] = not still_pii and not row["kecualikan"]
        row["isu_paparan"] = ", ".join(row["isu"]) if row["isu"] else "tiada"
    return raw_rows


def _advice(row: dict) -> str:
    if "tajuk_jadual" in row["isu"]:
        return "Kecualikan. Ini nampak seperti tajuk jadual, bukan nota pesakit."
    if "baris_kosong" in row["isu"]:
        return "Kecualikan. Baris kosong."
    if "teks_serupa" in row["isu"]:
        others = ", ".join(str(n) for n in row["baris_serupa"])
        return (
            "Kekalkan. Teks serupa dengan baris "
            f"{others}, tetapi ini tidak dianggap pesakit yang sama."
        )
    if "lajur_bercampur" in row["isu"]:
        return "Semak teks klinikal yang dipisahkan daripada nama atau alamat."
    if row["pii_flags"]:
        return "Semak bendera maklumat pengenalan sebelum carian."
    return "Kekalkan."


def decisions_from_editor(proposals: list[dict], edited_rows: list[dict]) -> list[dict]:
    by_row = {int(row["baris"]): row for row in edited_rows}
    merged = []
    for proposal in proposals:
        edit = by_row.get(int(proposal["baris"]), {})
        item = dict(proposal)
        if "teks_klinikal" in edit:
            item["teks_klinikal"] = preserve_original(edit["teks_klinikal"])
        if "kecualikan" in edit:
            item["kecualikan"] = bool(edit["kecualikan"])
        if "indeks_tempatan" in edit:
            item["indeks_tempatan"] = bool(edit["indeks_tempatan"])
        item["pii_dalam_teks"] = pii_flags(item["teks_klinikal"])
        merged.append(item)
    return merged


def build_kept_records(rows: list[dict]) -> tuple[list[dict], list[str]]:
    """Return kept records and blocking errors.

    A heading or empty cell that the user forces back in is refused.
    Unreviewed identity numbers still inside the clinical text are not indexed.
    """
    problems: list[str] = []
    kept: list[dict] = []
    for row in rows:
        if row.get("kecualikan"):
            continue
        text = preserve_original(row.get("teks_klinikal", ""))
        column = row.get("lajur", "")
        if is_empty_cell(text):
            problems.append(f"Baris {row['baris']} kosong dan tidak boleh masuk dataset.")
            continue
        if is_heading_cell(text, column) or is_heading_cell(row.get("teks_asal", ""), column):
            problems.append(
                f"Baris {row['baris']} masih merupakan tajuk jadual dan disekat."
            )
            continue
        original = text
        record_id = make_record_id(
            row.get("sumber_fail", ""),
            row.get("sumber_helaian", ""),
            int(row["baris"]),
            original,
        )
        flags = list(row.get("pii_flags") or [])
        in_text = pii_flags(original)
        index_allowed = bool(row.get("indeks_tempatan")) and not in_text
        if in_text and row.get("indeks_tempatan"):
            problems.append(
                f"Baris {row['baris']} masih mengandungi corak pengenalan dalam teks klinikal. "
                "Indeks tempatan tidak dihidupkan."
            )
            index_allowed = False
        kept.append(
            {
                "record_id": record_id,
                "source_file": row.get("sumber_fail", ""),
                "source_sheet": row.get("sumber_helaian", ""),
                "source_row": int(row["baris"]),
                "original_text": original,
                "search_text": casefold_ws(original),
                "pii_flags": flags,
                "index_allowed": index_allowed,
            }
        )
    problems.extend(validate_ids([row["record_id"] for row in kept]))
    return kept, problems


def headings_in_records(records: list[dict], column_name: str = "") -> list[str]:
    found = []
    for record in records:
        if is_heading_cell(record.get("original_text", ""), column_name):
            found.append(record.get("record_id") or record.get("original_text", ""))
    return found
