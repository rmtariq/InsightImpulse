"""Tables, charts data and exports from saved experiments only."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from jetia.experiment import method_label
from jetia.metrics import (
    correctness_value,
    question_retrieval_metrics,
    summarize_experiment,
    unanswerable_score,
)
from jetia.search import SCORE_CAPTION
from jetia.timefmt import fmt_myt

LIMITATIONS = """
Had yang perlu disebut bersama sebarang keputusan:

- Skor carian mengukur persamaan carian, bukan ketepatan diagnosis atau hasil pesakit.
- Skor Silhouette daripada analisis lama bukan ukuran ketepatan klinikal aplikasi ini.
- Keputusan LDA, K-Means dan TF-IDF yang lalu ialah bahan sejarah, bukan output perbandingan ini.
- Masa pemprosesan komputer tidak membuktikan penjimatan masa kakitangan.
- Semakan automatik maklumat pengenalan tidak menjamin anonimisasi.
- Soalan yang belum dinilai tidak dikira sebagai salah dan tidak dimasukkan sebagai sifar.
- Larian model yang diulang bukan soalan bebas yang baharu. Jangan jumlahkan n merentas larian.
- Set DEV, TEST dan EXTERNAL dilaporkan berasingan.
- Data demonstrasi bukan data penyelidikan.
- Aplikasi ini tidak mencipta diagnosis, rawatan atau hasil pesakit.
""".strip()


def frame_markdown(frame: pd.DataFrame) -> str:
    if frame.empty:
        return "(tiada baris)"
    columns = [str(column) for column in frame.columns]
    lines = [
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for _, row in frame.iterrows():
        cells = [str(row[column]).replace("\n", " ").replace("|", "/") for column in frame.columns]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _fmt_metric(value) -> str:
    if value is None:
        return "tidak dikira"
    return f"{value:.3f}"


def build_metric_rows(store, experiment: dict) -> list[dict]:
    items = store.items(experiment["id"])
    reviews = store.answer_reviews(experiment["id"])
    review_index = {
        (row["question_id"], row["method"], row["expert"]): row
        for row in reviews
        if row["submitted"]
    }
    rows = []
    for item in items:
        agreed = store.get_assessment(item["question_id"], "dipersetujui")
        judgements = store.judgements_map(item["question_id"], "dipersetujui")
        retrieval = question_retrieval_metrics(item["retrieved_ids"], agreed, judgements)
        pakar1 = review_index.get((item["question_id"], item["method"], "pakar1"))
        pakar2 = review_index.get((item["question_id"], item["method"], "pakar2"))
        score1 = correctness_value(pakar1["correctness"]) if pakar1 else None
        score2 = correctness_value(pakar2["correctness"]) if pakar2 else None
        both = None
        if score1 is not None and score2 is not None:
            both = (score1 + score2) / 2
        unsupported_values = []
        for review in (pakar1, pakar2):
            if review is not None:
                unsupported_values.append(1.0 if review["unsupported"] else 0.0)
        unsupported = sum(unsupported_values) / len(unsupported_values) if unsupported_values else None
        rows.append(
            {
                "experiment_id": experiment["id"],
                "set": experiment["set_name"],
                "source_kind": experiment["source_kind"],
                "question_id": item["question_id"],
                "soalan": item["question_text"],
                "method": item["method"],
                "kaedah": method_label(item["method"]),
                "precision_at_5": retrieval["precision_at_5"],
                "hit_at_5": retrieval["hit_at_5"],
                "recall_at_5": retrieval["recall_at_5"],
                "sebab": retrieval["sebab"],
                "ketepatan_pakar1": score1,
                "ketepatan_pakar2": score2,
                "ketepatan_kedua": both,
                "tidak_disokong": unsupported,
                "pengendalian_tidak_boleh_jawab": unanswerable_score(item.get("answer"), agreed),
                "latency_ms": item.get("latency_ms"),
                "error": item.get("error") or item.get("llm_error") or "",
                "citation_warning": item.get("citation_warning") or "",
                "jawapan": item.get("answer") or "",
                "rekod": ", ".join(item.get("retrieved_ids") or []),
                "skor_carian": ", ".join(str(score) for score in item.get("scores") or []),
            }
        )
    return rows


def has_validated_retrieval(rows: list[dict]) -> bool:
    return any(row.get("precision_at_5") is not None for row in rows)


def coverage_table(rows: list[dict]) -> pd.DataFrame:
    data = []
    seen = set()
    for row in rows:
        key = row["question_id"]
        if key in seen:
            continue
        seen.add(key)
        data.append(
            {
                "soalan": row["soalan"],
                "status_metrik_carian": "dikira" if row["precision_at_5"] is not None else "tidak dikira",
                "sebab": row["sebab"] or "Penilaian lengkap",
            }
        )
    return pd.DataFrame(data)


def summary_frame(summary: dict) -> pd.DataFrame:
    data = []
    for method, values in summary.get("kaedah", {}).items():
        data.append(
            {
                "kaedah": method_label(method),
                "Precision@5": _fmt_metric(values["precision_at_5"]),
                "Precision@5 n": values["precision_n"],
                "Precision@5 tidak dikira": values["precision_tidak_dikira"],
                "Hit@5": _fmt_metric(values["hit_at_5"]),
                "Hit@5 n": values["hit_n"],
                "Recall@5": _fmt_metric(values["recall_at_5"]),
                "Recall@5 n": values["recall_n"],
                "Ketepatan Pakar 1": _fmt_metric(values["ketepatan_pakar1"]),
                "Ketepatan Pakar 2": _fmt_metric(values["ketepatan_pakar2"]),
                "Ketepatan kedua-dua": _fmt_metric(values["ketepatan_kedua"]),
                "Kadar jawapan tidak disokong": _fmt_metric(values["kadar_tidak_disokong"]),
                "Pengendalian soalan tidak boleh dijawab": _fmt_metric(
                    values["pengendalian_tidak_boleh_jawab"]
                ),
                "Masa carian purata (ms)": _fmt_metric(values["masa_ms_purata"]),
                "Ralat": values["ralat"],
            }
        )
    return pd.DataFrame(data)


def chart_frame(summary: dict) -> pd.DataFrame:
    rows = []
    for method, values in summary.get("kaedah", {}).items():
        if values["precision_at_5"] is None and values["hit_at_5"] is None:
            continue
        rows.append(
            {
                "kaedah": method_label(method),
                "Precision@5": values["precision_at_5"],
                "Hit@5": values["hit_at_5"],
                "Recall@5": values["recall_at_5"] if values["recall_at_5"] is not None else float("nan"),
            }
        )
    return pd.DataFrame(rows)


def render_markdown(store, experiment: dict) -> str:
    rows = build_metric_rows(store, experiment)
    summary = summarize_experiment(rows)
    frame = summary_frame(summary)
    validated = has_validated_retrieval(rows) or any(
        row["ketepatan_pakar1"] is not None or row["ketepatan_pakar2"] is not None for row in rows
    )
    kind = "demonstrasi" if experiment["source_kind"] == "demonstrasi" else "penyelidikan"
    lines = [
        "# Laporan JETIA Clinical Note Explorer",
        "",
        f"Jenis: {kind}",
        f"Kod larian: {experiment['code']}",
        f"Masa disimpan: {fmt_myt(experiment['created_at'])}",
        f"Set soalan: {experiment['set_name']}",
        f"Versi dataset: {experiment['dataset_version']}",
        f"Cap jari soalan: {experiment['question_fingerprint']}",
        f"Versi kamus: {experiment['dictionary_version'] or 'tidak digunakan'}",
        f"Model embedding: {experiment['embed_model'] or 'tidak digunakan'}",
        f"Semakan model: {experiment['embed_revision'] or 'tidak digunakan'}",
        f"Model LLM: {experiment['llm_model'] or 'tidak digunakan'}",
        f"Konfigurasi dibekukan: {'ya' if experiment['frozen'] else 'tidak'}",
        "",
        SCORE_CAPTION,
        "",
    ]
    if kind == "penyelidikan" and not validated:
        lines.append("## Belum ada keputusan yang disahkan")
        lines.append("")
        lines.append("Larian ini disimpan, tetapi metrik tidak dikira kerana penilaian pakar belum lengkap.")
    elif kind == "demonstrasi":
        lines.append("## Keputusan demonstrasi")
        lines.append("")
        lines.append("Angka di bawah datang daripada data sintetik. Ia bukan keputusan penyelidikan.")
    else:
        lines.append("## Keputusan yang boleh dikira")
        lines.append("")
        lines.append("Hanya soalan dengan penilaian yang mencukupi masuk ke purata. Yang lain dinyatakan sebagai tidak dikira.")
    lines.append("")
    lines.append("## Prestasi carian")
    lines.append("")
    if frame.empty:
        lines.append("Tiada ringkasan carian.")
    else:
        lines.append(frame_markdown(frame))
    lines.append("")
    lines.append("## Kualiti jawapan")
    lines.append("")
    lines.append(
        "Ketepatan jawapan dan kadar jawapan tidak disokong hanya diisi selepas Pakar 1 dan Pakar 2 menilai jawapan secara berasingan."
    )
    answer_rows = [row for row in rows if row["jawapan"]]
    if not answer_rows:
        lines.append("Penjanaan jawapan tidak dijalankan untuk larian ini, atau semua permintaan gagal.")
    lines.append("")
    lines.append("## Liputan penilaian")
    lines.append("")
    lines.append(frame_markdown(coverage_table(rows)))
    lines.append("")
    lines.append("## Kegagalan")
    lines.append("")
    failures = [row for row in rows if row["error"] or row["citation_warning"]]
    if not failures:
        lines.append("Tiada ralat direkodkan untuk larian ini.")
    else:
        for row in failures:
            lines.append(
                f"- {row['kaedah']} / soalan {row['question_id']}: {row['error']} {row['citation_warning']}".strip()
            )
    lines.append("")
    lines.append("## Tetapan yang dibekukan")
    lines.append("")
    if experiment["llm_prompt_template"]:
        lines.append("Templat prom yang sama digunakan untuk setiap kaedah.")
        lines.append("")
        lines.append("```")
        lines.append(experiment["llm_prompt_template"].strip())
        lines.append("```")
    else:
        lines.append("LLM tidak digunakan. Templat prom tidak dimasukkan ke dalam larian.")
    lines.append("")
    lines.append("## Had")
    lines.append("")
    lines.append(LIMITATIONS)
    lines.append("")
    return "\n".join(lines)


def export_bundle(store, dest: Path, *, source_kind: str | None = None, experiment_id: int | None = None) -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    datasets = store.list_datasets(source_kind)
    record_rows = []
    log_rows = []
    for dataset in datasets:
        for record in store.records(dataset["id"]):
            record_rows.append(
                {
                    "dataset_version": dataset["version"],
                    "source_kind": dataset["source_kind"],
                    "record_id": record["record_id"],
                    "baris_asal": record["source_row"],
                    "teks_asal_dibersihkan": record["original_text"],
                    "teks_carian": record["search_text"],
                    "bendera_pengenalan": ", ".join(record["pii_flags"]),
                    "dalam_indeks": record["index_allowed"],
                }
            )
        for log in store.cleaning_log(dataset["id"]):
            log["dataset_version"] = dataset["version"]
            log_rows.append(log)
    questions = []
    for kind in sorted({dataset["source_kind"] for dataset in datasets}):
        for question in store.list_questions(kind):
            for expert in ("pakar1", "pakar2", "dipersetujui", "demo_pakar1", "demo_pakar2"):
                assessment = store.get_assessment(question["id"], expert)
                if not assessment:
                    continue
                questions.append(
                    {
                        "source_kind": question["source_kind"],
                        "set": question["set_name"],
                        "kod": question["qcode"],
                        "kumpulan": question["group_id"],
                        "soalan": question["text"],
                        "status": question["status"],
                        "asal": question["origin"],
                        "pakar": expert,
                        "dihantar": assessment["submitted"],
                        "boleh_dijawab": assessment["answerable"],
                        "senarai_lengkap": assessment["relevant_complete"],
                        "jawapan_rujukan": assessment["reference_answer"],
                        "petikan": json_quotes(assessment["supporting_quotes"]),
                        "rekod_relevan": ", ".join(
                            record_id
                            for record_id, label in store.judgements_map(question["id"], expert).items()
                            if label == "relevan"
                        ),
                    }
                )
    experiments = store.list_experiments(source_kind)
    if experiment_id is not None:
        experiments = [row for row in experiments if row["id"] == experiment_id]
    raw_rows = []
    summary_rows = []
    reports = []
    for experiment in experiments:
        metric_rows = build_metric_rows(store, experiment)
        summary = summarize_experiment(metric_rows)
        for row in metric_rows:
            raw_rows.append(row)
        frame = summary_frame(summary)
        frame.insert(0, "kod_larian", experiment["code"])
        frame.insert(1, "set", experiment["set_name"])
        frame.insert(2, "jenis", experiment["source_kind"])
        summary_rows.append(frame)
        text = render_markdown(store, experiment)
        report_path = dest / f"laporan_{experiment['code']}.md"
        report_path.write_text(text, encoding="utf-8")
        reports.append(report_path)
        written.append(report_path)

    paths = {
        "data_dibersihkan.csv": pd.DataFrame(record_rows),
        "log_pembersihan.csv": pd.DataFrame(log_rows),
        "soalan_dan_penilaian.csv": pd.DataFrame(questions),
        "output_mentah.csv": pd.DataFrame(raw_rows),
        "ringkasan.csv": pd.concat(summary_rows, ignore_index=True) if summary_rows else pd.DataFrame(),
    }
    for name, frame in paths.items():
        path = dest / name
        frame.to_csv(path, index=False)
        written.append(path)
    excel_path = dest / "ringkasan.xlsx"
    with pd.ExcelWriter(excel_path, engine="openpyxl") as writer:
        for name, frame in paths.items():
            frame.to_excel(writer, sheet_name=name.replace(".csv", "")[:31], index=False)
        note = pd.DataFrame({"had": LIMITATIONS.splitlines()})
        note.to_excel(writer, sheet_name="had", index=False)
    written.append(excel_path)
    return written


def json_quotes(quotes: list[dict]) -> str:
    parts = []
    for quote in quotes or []:
        parts.append(f"{quote.get('record_id', '')}: {quote.get('quote', '')}")
    return " | ".join(parts)
