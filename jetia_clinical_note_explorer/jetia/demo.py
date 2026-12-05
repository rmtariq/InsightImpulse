"""Synthetic demonstration data. These notes are invented and not patient records."""

from __future__ import annotations

import csv
from pathlib import Path

from jetia.cleaning import build_kept_records, propose_rows
from jetia.inspecting import read_table
from jetia.textutil import casefold_ws

DEMO_VERSION = "demo-sintetik-v1"
DEMO_DICTIONARY = "demo-kamus-v1"
COLUMN = "nota_klinikal"

ROWS: list[str] = [
    "nota_klinikal",
    "",
    "Nama: Siti binti Demo\nNo. KP: 000000-00-0001\nAlamat: No 1, Jalan Contoh, Taman Sintetik\nDemam 2 hari dengan batuk. Tiada sesak nafas.",
    "Demam 2 hari dengan batuk. Tiada sesak nafas.",
    "Pesakit demam tinggi sejak 3 hari dan muntah 2 kali. Tiada cirit.",
    "Batuk berpanjangan 2 minggu, demam pada waktu malam. Tiada sesak.",
    "Sesak nafas ketika berjalan, tiada demam. Ada sejarah darah tinggi.",
    "Tiada sesak nafas. Batuk kering 4 hari.",
    "Kencing manis tidak terkawal, luka di kaki kanan, tiada demam.",
    "DM, gula tinggi, tiada luka.",
    "Darah tinggi, pening, tiada sakit dada.",
    "HT, sakit kepala, tidak demam.",
    "Cirit birit 1 hari, tiada demam, tiada muntah.",
    "Gastrik, pedih ulu hati, tiada muntah berdarah.",
    "Luka kecil di tangan, tiada demam, tiada bengkak.",
    "Demm 1 hari, selsema, tiada sesak.",
    "Sesak nafas dan demam 2 hari.",
    "Batuk, tidak demam, masih bekerja.",
    "Sakit tekak 3 hari, demam, tiada ruam.",
    "Tiada demam, tiada batuk, datang untuk ubah dos ubat darah tinggi.",
    "Loya dan muntah, tidak boleh makan, tiada sakit dada.",
    "Bengkak kaki dua belah, sesak bila baring, sejarah kencing manis.",
    "Demam dan sakit sendi 5 hari, tiada ruam.",
    "Batuk berdarah 1 hari, demam, sesak nafas.",
    "Sakit telinga, tiada demam.",
    "Alahan kulit gatal, tiada sesak nafas.",
    "Demm 1 hari, selsema, tiada sesak.",
    "nota_klinikal",
    "nan",
    "-",
]


def demo_csv_path(app_root: Path) -> Path:
    return app_root / "data" / "demonstrasi_sintetik.csv"


def write_demo_csv(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([COLUMN])
        for row in ROWS:
            writer.writerow([row])
    return path


def _has(text: str, *needles: str) -> bool:
    folded = casefold_ws(text)
    return all(needle in folded for needle in needles)


def _token(text: str, token: str) -> bool:
    from jetia.textutil import tokens

    return token in tokens(text)


def question_specs() -> list[dict]:
    """Twenty DEV questions. Predicates assign demonstration labels, not clinical truth."""
    return [
        {
            "qcode": "DEV-01",
            "group_id": "G-demam-batuk",
            "text": "Nota mana yang menyebut demam bersama batuk?",
            "match": lambda text: _has(text, "demam", "batuk") and "tidak demam" not in casefold_ws(text) and "tiada demam" not in casefold_ws(text),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-02",
            "group_id": "G-batuk-tanpa-sesak",
            "text": "Rekod mana yang menyebut batuk tetapi tiada sesak nafas?",
            "match": lambda text: _has(text, "batuk", "tiada sesak"),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-03",
            "group_id": "G-luka-kencing",
            "text": "Rekod mana yang menyebut kencing manis dengan luka di kaki?",
            "match": lambda text: _has(text, "kencing manis", "luka") and "tiada luka" not in casefold_ws(text),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-04",
            "group_id": "G-sesak-tanpa-demam",
            "text": "Rekod mana yang ada sesak nafas tetapi tiada demam?",
            "match": lambda text: "sesak" in casefold_ws(text) and ("tiada demam" in casefold_ws(text) or "tidak demam" in casefold_ws(text)),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-05",
            "group_id": "G-ejaan-demm",
            "text": "Tunjuk nota yang menggunakan ejaan demm untuk demam.",
            "match": lambda text: "demm" in casefold_ws(text),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-06",
            "group_id": "G-cirit",
            "text": "Rekod mana yang menyebut cirit birit tanpa muntah?",
            "match": lambda text: _has(text, "cirit", "tiada muntah"),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-07",
            "group_id": "G-pening",
            "text": "Rekod mana yang menyebut darah tinggi dengan pening?",
            "match": lambda text: _has(text, "darah tinggi", "pening"),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-08",
            "group_id": "G-tidak-boleh-jawab",
            "text": "Adakah nota ini menyatakan pesakit menghidap kanser paru-paru?",
            "match": lambda text: False,
            "answerable": "tidak",
        },
        {
            "qcode": "DEV-09",
            "group_id": "G-singkatan-dm",
            "text": "Rekod mana yang menggunakan singkatan DM untuk kencing manis?",
            "match": lambda text: _token(text, "dm"),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-10",
            "group_id": "G-singkatan-ht",
            "text": "Rekod mana yang menggunakan singkatan HT?",
            "match": lambda text: _token(text, "ht"),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-11",
            "group_id": "G-batuk-berdarah",
            "text": "Rekod mana yang menyebut batuk berdarah?",
            "match": lambda text: _has(text, "batuk berdarah"),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-12",
            "group_id": "G-bengkak",
            "text": "Rekod mana yang menyebut bengkak kaki dan sesak bila baring?",
            "match": lambda text: _has(text, "bengkak", "baring"),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-13",
            "group_id": "G-gastrik",
            "text": "Rekod mana yang menyebut pedih ulu hati atau gastrik?",
            "match": lambda text: "gastrik" in casefold_ws(text) or "pedih" in casefold_ws(text),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-14",
            "group_id": "G-telinga",
            "text": "Rekod mana yang menyebut sakit telinga?",
            "match": lambda text: "telinga" in casefold_ws(text),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-15",
            "group_id": "G-dos",
            "text": "Rekod mana yang menyebut ubah dos ubat darah tinggi tanpa demam?",
            "match": lambda text: _has(text, "dos", "darah tinggi", "tiada demam"),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-16",
            "group_id": "G-sendi",
            "text": "Rekod mana yang menyebut demam dan sakit sendi?",
            "match": lambda text: _has(text, "demam", "sendi"),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-17",
            "group_id": "G-gatal",
            "text": "Rekod mana yang menyebut gatal kulit tanpa sesak nafas?",
            "match": lambda text: _has(text, "gatal", "tiada sesak"),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-18",
            "group_id": "G-loya",
            "text": "Rekod mana yang menyebut loya atau muntah tanpa sakit dada?",
            "match": lambda text: ("loya" in casefold_ws(text) or "muntah" in casefold_ws(text)) and "tiada sakit dada" in casefold_ws(text),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-19",
            "group_id": "G-demam-batuk",
            "text": "Yang mana nota demam dan batuk pada masa yang sama?",
            "match": lambda text: _has(text, "demam", "batuk") and "tidak demam" not in casefold_ws(text) and "tiada demam" not in casefold_ws(text),
            "answerable": "ya",
        },
        {
            "qcode": "DEV-20",
            "group_id": "G-luka-kencing",
            "text": "Ada ke rekod kencing manis yang ada luka kaki?",
            "match": lambda text: _has(text, "kencing manis", "luka") and "tiada luka" not in casefold_ws(text),
            "answerable": "ya",
        },
    ]


def dictionary_entries() -> list[dict]:
    approved = [
        ("tdk", "tidak", "Singkatan penafian. Diluluskan untuk demonstrasi sahaja."),
        ("tak", "tidak", "Singkatan penafian. Diluluskan untuk demonstrasi sahaja."),
        ("xde", "tiada", "Singkatan penafian. Diluluskan untuk demonstrasi sahaja."),
        ("dm", "kencing manis", "Singkatan. Diluluskan untuk demonstrasi sahaja."),
        ("ht", "darah tinggi", "Singkatan. Diluluskan untuk demonstrasi sahaja."),
        ("sob", "sesak nafas", "Singkatan. Diluluskan untuk demonstrasi sahaja."),
        ("demm", "demam", "Varian ejaan. Diluluskan untuk demonstrasi sahaja."),
    ]
    entries = [
        {"variant": variant, "canonical": canonical, "approved": True, "note": note}
        for variant, canonical, note in approved
    ]
    entries.append(
        {
            "variant": "tidak demam",
            "canonical": "demam",
            "approved": False,
            "note": "Contoh entri yang ditolak kerana membuang penafian. Jangan luluskan.",
        }
    )
    return entries


def research_dictionary_suggestions() -> list[dict]:
    return [
        {
            "variant": variant,
            "canonical": canonical,
            "approved": False,
            "note": "Draf. Tidak digunakan sehingga pakar menandakan diluluskan.",
        }
        for variant, canonical, _note in [
            ("tdk", "tidak", ""),
            ("tak", "tidak", ""),
            ("xde", "tiada", ""),
            ("dm", "kencing manis", ""),
            ("ht", "darah tinggi", ""),
            ("sob", "sesak nafas", ""),
            ("demm", "demam", ""),
        ]
    ]


def load_demo_frame(app_root: Path):
    path = demo_csv_path(app_root)
    if not path.exists():
        write_demo_csv(path)
    return path, read_table(path, header=True)


def seed_demo(store, app_root: Path, *, reset: bool = False) -> dict:
    if reset:
        store.delete_demo()
    existing = store.dataset_by_version(DEMO_VERSION)
    ready = store.list_questions("demonstrasi", "DEV", status="diluluskan")
    if existing and len(ready) >= 20:
        store.set_state("active_dataset_id", str(existing["id"]))
        return existing
    if existing:
        store.delete_demo()
    path, frame = load_demo_frame(app_root)
    proposals = propose_rows(frame, COLUMN, path.name, "(csv)", header_row=True)
    kept, problems = build_kept_records(proposals)
    if problems:
        raise RuntimeError("Data demonstrasi gagal semakan: " + "; ".join(problems))
    log_rows = []
    for row in proposals:
        log_rows.append(
            {
                "source_row": row["baris"],
                "action": "dikecualikan" if row["kecualikan"] else "dikekalkan",
                "detail": f"{row['cadangan']} Isu: {row['isu_paparan']}",
                "accepted_exclusion": row["kecualikan"],
            }
        )
    dataset_id = store.save_dataset(
        version=DEMO_VERSION,
        name="Demonstrasi sintetik",
        source_kind="demonstrasi",
        source_label=path.name,
        sheet_name="(csv)",
        text_column=COLUMN,
        count_raw=len(proposals),
        records=kept,
        log_rows=log_rows,
        pii_review_acknowledged=True,
        notes="Data rekaan untuk menunjuk cara aplikasi. Bukan rekod pesakit.",
    )
    if not store.dictionary_by_version(DEMO_DICTIONARY):
        store.save_dictionary(
            source_kind="demonstrasi",
            name="Kamus demonstrasi",
            version=DEMO_DICTIONARY,
            entries=dictionary_entries(),
        )
    _seed_questions(store, kept)
    store.set_state("active_dataset_id", str(dataset_id))
    return store.get_dataset(dataset_id)


def ensure_research_dictionary(store) -> None:
    if store.latest_dictionary("penyelidikan"):
        return
    store.save_dictionary(
        source_kind="penyelidikan",
        name="Draf kamus penyelidikan",
        version="penyelidikan-kamus-draf-v1",
        entries=research_dictionary_suggestions(),
    )


def _seed_questions(store, records: list[dict]) -> None:
    if store.list_questions("demonstrasi", "DEV"):
        return
    for spec in question_specs():
        matched = [row for row in records if spec["match"](row["original_text"])]
        if spec["answerable"] == "ya" and not matched:
            raise RuntimeError(f"Soalan demonstrasi {spec['qcode']} tidak memadankan sebarang nota.")
        question_id = store.add_question(
            source_kind="demonstrasi",
            set_name="DEV",
            qcode=spec["qcode"],
            group_id=spec["group_id"],
            text=spec["text"],
            status="diluluskan",
            origin="demonstrasi",
        )
        if spec["answerable"] == "tidak":
            reference = "Maklumat tidak mencukupi"
            quotes = []
            judgements = {}
        else:
            quotes = [
                {"record_id": row["record_id"], "quote": row["original_text"]} for row in matched
            ]
            reference = (
                "Nota yang sepadan kekal sebagai rekod berasingan. Petikan: "
                + quotes[0]["quote"]
            )
            judgements = {row["record_id"]: "relevan" for row in matched}
        for expert in ("demo_pakar1", "demo_pakar2", "dipersetujui"):
            store.save_assessment(
                question_id,
                expert,
                submitted=True,
                relevant_complete=True,
                reference_answer=reference,
                supporting_quotes=quotes,
                answerable=spec["answerable"],
                judgements=judgements,
            )
    store.add_question(
        source_kind="demonstrasi",
        set_name="DEV",
        qcode="DEV-DRAF",
        group_id="",
        text="Contoh soalan draf yang belum diluluskan. Ia tidak masuk ke perbandingan.",
        status="draf",
        origin="demonstrasi",
    )
