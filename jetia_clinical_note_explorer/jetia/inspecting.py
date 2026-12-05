"""List local files without executing notebooks or treating old outputs as results."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pandas as pd

TABLE_SUFFIXES = {".csv", ".tsv", ".xlsx", ".xlsm"}
HISTORICAL_MARKERS = ("silhouette", "kmeans", "k-means", "tfidf", "tf-idf", "lda", "topic", "cluster")


def read_table(path: Path, sheet: str | None = None, header: bool = True) -> pd.DataFrame:
    suffix = path.suffix.lower()
    header_arg = 0 if header else None
    if suffix == ".csv":
        frame = _read_csv(path, header_arg)
    elif suffix == ".tsv":
        frame = _read_csv(path, header_arg, sep="\t")
    elif suffix in {".xlsx", ".xlsm"}:
        frame = pd.read_excel(
            path,
            sheet_name=sheet if sheet and sheet != "(csv)" else 0,
            header=header_arg,
            dtype=str,
            keep_default_na=False,
            engine="openpyxl",
        )
    else:
        raise ValueError(f"Jenis fail tidak disokong untuk import: {path.name}")
    if not header:
        frame.columns = [f"lajur_{i + 1}" for i in range(frame.shape[1])]
    frame.columns = [str(column) for column in frame.columns]
    return frame


def _read_csv(path: Path, header, sep: str = ",") -> pd.DataFrame:
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return pd.read_csv(
                path,
                sep=sep,
                header=header,
                dtype=str,
                keep_default_na=False,
                encoding=encoding,
            )
        except UnicodeDecodeError as exc:
            last_error = exc
    raise ValueError(f"Pengekodan fail tidak dapat dibaca: {last_error}")


def list_sheets(path: Path) -> list[str]:
    if path.suffix.lower() in {".csv", ".tsv"}:
        return ["(csv)"]
    if path.suffix.lower() in {".xlsx", ".xlsm"}:
        book = pd.ExcelFile(path, engine="openpyxl")
        return list(book.sheet_names)
    return []


def sheet_profile(path: Path, sheet: str) -> dict:
    if path.suffix.lower() not in TABLE_SUFFIXES:
        return {"columns": [], "historical": False, "reason": ""}
    frame = read_table(path, None if sheet == "(csv)" else sheet, header=True)
    columns = [str(column) for column in frame.columns]
    folded = " ".join(columns).casefold()
    historical = any(marker in folded for marker in HISTORICAL_MARKERS)
    reason = ""
    if historical:
        reason = (
            "Helaian ini nampak seperti output model lama (LDA, K-Means, TF-IDF atau Silhouette). "
            "Ia bukan data sumber klinikal. Skor Silhouette lama bukan ketepatan klinikal."
        )
    return {"columns": columns, "historical": historical, "reason": reason, "rows": len(frame)}


def classify_file(path: Path) -> dict:
    suffix = path.suffix.lower()
    entry = {
        "path": str(path),
        "name": path.name,
        "kind": "lain",
        "note": "",
        "sheets": [],
    }
    if suffix == ".ipynb":
        entry["kind"] = "notebook"
        entry["note"] = "Notebook tidak dilaksanakan. Output lama bukan keputusan aplikasi ini."
        return entry
    if suffix == ".py":
        entry["kind"] = "skrip"
        entry["note"] = "Skrip tidak dijalankan secara automatik."
        return entry
    if suffix in {".png", ".jpg", ".jpeg", ".gif", ".svg", ".pdf"}:
        entry["kind"] = "rajah"
        entry["note"] = "Rajah penyelidikan. Bukan data sumber."
        return entry
    if suffix == ".zip":
        entry["kind"] = "zip"
        entry["note"] = "Arkib. Keluarkan fail jadual dahulu. Notebook di dalamnya tidak dijalankan."
        return entry
    if suffix in TABLE_SUFFIXES:
        entry["kind"] = "jadual"
        try:
            entry["sheets"] = list_sheets(path)
        except Exception as exc:  # noqa: BLE001
            entry["note"] = f"Tidak dapat membaca helaian: {exc}"
        if "demonstrasi_sintetik" in path.name:
            entry["note"] = "Data demonstrasi sintetik yang disertakan bersama aplikasi."
        return entry
    return entry


INTERESTING_SUFFIXES = TABLE_SUFFIXES | {
    ".zip",
    ".ipynb",
    ".py",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".pdf",
}


def _interesting(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in INTERESTING_SUFFIXES and not path.name.startswith(".")


def discover_files(app_root: Path, repo_root: Path) -> list[dict]:
    paths: list[Path] = []
    inbox = app_root / "inbox"
    data_dir = app_root / "data"
    for folder in (inbox, data_dir):
        if folder.exists():
            paths.extend(item for item in folder.rglob("*") if _interesting(item))
    if repo_root.exists():
        for item in repo_root.iterdir():
            if item.name.startswith("."):
                continue
            if item.is_file() and item.suffix.lower() in TABLE_SUFFIXES | {".zip", ".ipynb"}:
                paths.append(item)
            elif item.is_dir() and "jetia" in item.name.casefold() and item != app_root:
                paths.extend(child for child in item.rglob("*") if _interesting(child))
    unique: list[Path] = []
    seen = set()
    for path in paths:
        resolved = str(path.resolve())
        if resolved in seen:
            continue
        if path.name.startswith("."):
            continue
        seen.add(resolved)
        unique.append(path)
    entries = [classify_file(path) for path in unique]
    entries.sort(key=lambda item: (item["kind"], item["name"].casefold()))
    return entries


def extract_zip(zip_path: Path, dest_dir: Path) -> tuple[list[Path], list[str]]:
    """Extract archive contents without running anything inside them."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    extracted: list[Path] = []
    skipped: list[str] = []
    with zipfile.ZipFile(zip_path) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            raw_name = Path(info.filename)
            if raw_name.is_absolute() or ".." in raw_name.parts:
                skipped.append(f"{info.filename}: laluan tidak selamat, tidak dikeluarkan")
                continue
            target = (dest_dir / raw_name).resolve()
            if not target.is_relative_to(dest_dir.resolve()):
                skipped.append(f"{info.filename}: laluan tidak selamat, tidak dikeluarkan")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, target.open("wb") as handle:
                handle.write(source.read())
            extracted.append(target)
    return extracted, skipped


def suggest_text_column(columns: list[str], frame: pd.DataFrame) -> str:
    if not columns:
        return ""
    best = columns[0]
    best_len = -1.0
    for column in columns:
        series = frame[column].astype(str)
        mean_len = float(series.str.len().mean()) if len(series) else 0.0
        if mean_len > best_len:
            best = column
            best_len = mean_len
    return best
