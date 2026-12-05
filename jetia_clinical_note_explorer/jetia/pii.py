"""Flag possible identifiers. This is not an anonymisation guarantee."""

from __future__ import annotations

import re

IC_RE = re.compile(r"\b\d{6}-\d{2}-\d{4}\b")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?60|0)1\d[\s-]?\d{3,4}[\s-]?\d{4}(?!\d)")
ADMIN_LINE_RE = re.compile(
    r"^\s*(nama|pesakit|alamat|no\.?\s*k\.?\s*p\.?|no\.?\s*kp|nombor\s*kp|"
    r"ic|telefon|tel|hp|emel|email|e-mel|poskod)\s*[:\-]",
    flags=re.IGNORECASE,
)
ADDRESS_RE = re.compile(
    r"\b(jalan|jln\.?|jl\.?|lorong|taman|kampung|kg\.?|kp\.?|poskod|bandar|"
    r"gang|gg\.?|desa|dusun|kecamatan|kabupaten|kelurahan|blok|rt|rw)\b",
    flags=re.IGNORECASE,
)
DATE_RE = re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b")
INLINE_ADMIN_RE = re.compile(
    r"\s+(?=(?:Nama|Alamat|No\.?\s*KP|Telefon|Tel|Emel)\s*[:\-])",
    flags=re.IGNORECASE,
)
CLINICAL_RE = re.compile(
    r"\b(demam|batuk|sakit|sesak|loya|muntah|cirit|diare|luka|darah|tekanan|kencing|"
    r"ubat|pening|pusing|bengkak|gatal|selsema|gastrik|pedih|sendi|tekak|telinga|ruam|"
    r"gula|dos|tidak|tiada|demm|nafas|flu|pilek|nyeri|diabetes|hipertensi|gigi|"
    r"capek|dahak|kembung|mual|panas|lemas|lemah|maag|kepala|perut|dada)\b",
    flags=re.IGNORECASE,
)


def pii_flags(text: str | None) -> list[str]:
    raw = text or ""
    flags: list[str] = []
    if IC_RE.search(raw):
        flags.append("corak_nombor_kp")
    if EMAIL_RE.search(raw):
        flags.append("emel")
    if PHONE_RE.search(raw):
        flags.append("telefon")
    if ADDRESS_RE.search(raw):
        flags.append("corak_alamat")
    if DATE_RE.search(raw):
        flags.append("tarikh")
    if raw.count("|") >= 2:
        flags.append("medan_bercampur")
    if ADMIN_LINE_RE.search(raw) or any(
        ADMIN_LINE_RE.search(line) for line in raw.splitlines()
    ):
        flags.append("baris_pentadbiran")
    return flags


def looks_mixed(text: str | None) -> bool:
    raw = text or ""
    if raw.count("|") >= 2 and (DATE_RE.search(raw) or CLINICAL_RE.search(raw)):
        return True
    return bool(CLINICAL_RE.search(raw) and pii_flags(raw))


def _segment_is_address(segment: str) -> bool:
    if CLINICAL_RE.search(segment) and not ADDRESS_RE.search(segment):
        return False
    if ADDRESS_RE.search(segment) and not CLINICAL_RE.search(segment):
        return True
    if re.fullmatch(r"(?:no\.?\s*)?\d+[A-Za-z]?", segment.strip(), flags=re.IGNORECASE):
        return True
    return False


def _strip_dates(text: str) -> str:
    cleaned = DATE_RE.sub(" ", text)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip(" ,;-")


def _complaint_from_field(field: str) -> tuple[str, list[str]]:
    """Keep the complaint at the start of a field and drop a trailing address."""
    kept: list[str] = []
    removed: list[str] = []
    for segment in [part.strip() for part in field.split(",")]:
        if not segment:
            continue
        if _segment_is_address(segment):
            removed.append(segment)
            if kept:
                break
            continue
        kept.append(segment)
    return ", ".join(kept).strip(), removed


def _extract_piped(raw: str) -> tuple[str, list[str]]:
    """Split Nama | Tarikh | Umur | Alamat dan keluhan | ... without printing them.

    Short fields and dates stay out of the note. The complaint is taken from the
    long field. This is a proposal for review, not an anonymisation guarantee.
    """
    fields = [part.strip() for part in raw.split("|")]
    nonempty = [field for field in fields if field]
    longest = max(nonempty, key=len) if nonempty else ""
    clinical: list[str] = []
    removed: list[str] = []
    for field in fields:
        if not field:
            continue
        if DATE_RE.fullmatch(field):
            removed.append(field)
            continue
        use_as_note = field == longest or bool(CLINICAL_RE.search(field)) or "," in field or len(field.split()) >= 3
        if use_as_note:
            complaint, dropped = _complaint_from_field(field)
            complaint = _strip_dates(complaint)
            removed.extend(dropped)
            if complaint:
                clinical.append(complaint)
            else:
                removed.append(field)
            continue
        removed.append(field)
    return _strip_dates(", ".join(clinical)), removed


def extract_clinical(text: str | None) -> tuple[str, list[str]]:
    """Split a mixed cell into clinical lines and removed administrative lines.

    The original quotation kept for display is the clinical extraction, not the
    address or identity lines. Callers still record that identifiers were seen.
    """
    raw = text or ""
    if raw.count("|") >= 2:
        return _extract_piped(raw)
    prepared = INLINE_ADMIN_RE.sub("\n", raw.replace(";", "\n"))
    clinical: list[str] = []
    removed: list[str] = []
    for line in prepared.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        flags = pii_flags(stripped)
        if ADMIN_LINE_RE.search(stripped) or (
            flags and not CLINICAL_RE.search(stripped)
        ):
            removed.append(stripped)
            continue
        if ADDRESS_RE.search(stripped) and not CLINICAL_RE.search(stripped):
            removed.append(stripped)
            continue
        clinical.append(stripped)
    return " ".join(clinical).strip(), removed
