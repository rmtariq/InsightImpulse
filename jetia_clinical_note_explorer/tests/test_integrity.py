"""Integrity checks for cleaning, negation, labels, metrics and exports."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pandas as pd
import pytest

from jetia.cleaning import (
    build_kept_records,
    headings_in_records,
    make_record_id,
    propose_rows,
    validate_ids,
)
from jetia.demo import seed_demo
from jetia.embeddings import HashingEncoder
from jetia.experiment import run_comparison
from jetia.inspecting import classify_file, extract_zip, list_sheets, read_table, sheet_profile
from jetia.llm import build_prompt, find_label_leak, generate, handles_unanswerable
from jetia.metrics import (
    hit_at_5,
    missing_as_zero,
    precision_at_5,
    question_retrieval_metrics,
    recall_at_5,
    summarize_experiment,
)
from jetia.pii import extract_clinical
from jetia.report import build_metric_rows, export_bundle, render_markdown
from jetia.search import LexicalIndex, SemanticIndex, index_documents
from jetia.storage import Store
from jetia.textutil import apply_dictionary, entry_rejection_reason


def test_headings_do_not_enter_the_dataset():
    frame = pd.DataFrame(
        {"nota_klinikal": ["nota_klinikal", "", "Demam tiga hari", "nota klinikal"]}
    )
    proposals = propose_rows(frame, "nota_klinikal", "sumber.csv", "(csv)")
    kept, problems = build_kept_records(proposals)
    assert problems == []
    assert len(kept) == 1
    assert kept[0]["original_text"] == "Demam tiga hari"
    assert headings_in_records(kept, "nota_klinikal") == []
    proposals[0]["kecualikan"] = False
    _kept, blocked = build_kept_records(proposals)
    assert any("tajuk" in problem for problem in blocked)


def test_record_ids_are_stable_unique_and_not_merged_for_identical_notes():
    first = make_record_id("nota.csv", "(csv)", 4, "Demam 2 hari")
    again = make_record_id("nota.csv", "(csv)", 4, "Demam 2 hari")
    other_row = make_record_id("nota.csv", "(csv)", 5, "Demam 2 hari")
    assert first == again
    assert first != other_row
    assert validate_ids([first, other_row]) == []
    assert validate_ids(["", first])
    assert validate_ids([first, first])


def test_negation_is_preserved_and_fuzzy_replacement_is_not_used():
    assert entry_rejection_reason("tidak demam", "demam")
    assert apply_dictionary("tidak demam", [("tidak demam", "demam")]) == "tidak demam"
    assert apply_dictionary("tidak sakit", [("sakit", "kesakitan")]) == "tidak kesakitan"
    assert apply_dictionary("tak demam", [("tak", "tidak")]) == "tidak demam"
    # No edit-distance replacement: a merely similar token is left untouched.
    assert apply_dictionary("pneumonia", [("pneumoniae", "jangkitan paru")]) == "pneumonia"
    assert "tidak" in apply_dictionary("tidak demam", [("demm", "demam"), ("dm", "kencing manis")])


def test_character_ngram_finds_spelling_variant_that_word_tfidf_misses():
    records = [
        {"record_id": "JET-DEM M0001", "original_text": "Demm sehari", "search_text": "demm sehari"},
        {"record_id": "JET-BATUK0001", "original_text": "Batuk kering", "search_text": "batuk kering"},
        {"record_id": "JET-TELINGA01", "original_text": "Sakit telinga", "search_text": "sakit telinga"},
        {"record_id": "JET-LUKA00001", "original_text": "Luka di tangan", "search_text": "luka di tangan"},
        {"record_id": "JET-CICIT0001", "original_text": "Cirit birit", "search_text": "cirit birit"},
        {"record_id": "JET-DARAH0001", "original_text": "Darah tinggi", "search_text": "darah tinggi"},
    ]
    # The fixture ids above are illustrative; the search uses the record_id field as given.
    word_hits, _time = LexicalIndex(records, "word").search("demam", k=5)
    char_hits, _time = LexicalIndex(records, "char").search("demam", k=5)
    assert [hit.record_id for hit in word_hits] == []
    assert char_hits[0].record_id == "JET-DEM M0001"
    assert char_hits[0].original_text == "Demm sehari"


def test_dictionary_search_normalizes_abbreviation_without_dropping_negation():
    records = [
        {
            "record_id": "JET-DM0000001",
            "original_text": "Kencing manis tidak terkawal",
            "search_text": "kencing manis tidak terkawal",
        },
        {
            "record_id": "JET-BATUK0002",
            "original_text": "Batuk kering",
            "search_text": "batuk kering",
        },
    ]
    encoder = HashingEncoder()
    plain, _time = SemanticIndex(records, encoder).search("dm", k=5)
    guided, _time = SemanticIndex(records, encoder, entries=[("dm", "kencing manis")]).search("dm", k=5)
    assert plain == []
    assert [hit.record_id for hit in guided] == ["JET-DM0000001"]
    assert "tidak" in records[0]["original_text"]


def test_known_metric_values_and_missing_labels_are_not_zero():
    retrieved = ["A", "B", "C", "D", "E"]
    relevant = {"A", "C", "F"}
    assert precision_at_5(retrieved, relevant) == pytest.approx(0.4)
    assert hit_at_5(retrieved, relevant) == 1.0
    assert recall_at_5(retrieved, relevant, complete=True) == pytest.approx(2 / 3)
    assert recall_at_5(retrieved, relevant, complete=False) is None
    assert precision_at_5(retrieved, None) is None
    assert hit_at_5(retrieved, None) is None

    missing = question_retrieval_metrics(retrieved, None, {})
    assert missing["precision_at_5"] is None
    assert missing["hit_at_5"] is None
    assert missing["sebab"] == "Belum dinilai"

    incomplete = question_retrieval_metrics(
        retrieved,
        {"submitted": 1, "answerable": "ya", "relevant_complete": 0},
        {"A": "relevan"},
    )
    assert incomplete["precision_at_5"] is None
    assert incomplete["hit_at_5"] is None

    summary = summarize_experiment(
        [
            {
                "method": "lexical_word",
                "precision_at_5": None,
                "hit_at_5": None,
                "recall_at_5": None,
                "latency_ms": 2,
            }
        ]
    )
    assert summary["kaedah"]["lexical_word"]["precision_at_5"] is None
    assert summary["kaedah"]["lexical_word"]["precision_n"] == 0
    assert missing_as_zero(summary) is False
    forged = summarize_experiment(
        [{"method": "lexical_word", "precision_at_5": None, "hit_at_5": None, "recall_at_5": None}]
    )
    forged["kaedah"]["lexical_word"]["precision_at_5"] = 0.0
    assert missing_as_zero(forged) is True


def test_labels_do_not_enter_retrieval_or_prompt(tmp_path: Path):
    store = Store(tmp_path / "jetia.sqlite")
    store.save_dataset(
        version="data-ujian",
        name="ujian",
        source_kind="penyelidikan",
        source_label="ujian.csv",
        sheet_name="(csv)",
        text_column="nota",
        count_raw=1,
        records=[
            {
                "record_id": "JET-ABCDEF1234",
                "source_file": "ujian.csv",
                "source_sheet": "(csv)",
                "source_row": 2,
                "original_text": "Demam dua hari dan batuk.",
                "search_text": "demam dua hari dan batuk.",
                "pii_flags": [],
                "index_allowed": True,
            }
        ],
        log_rows=[],
        pii_review_acknowledged=True,
    )
    dataset = store.dataset_by_version("data-ujian")
    question_id = store.add_question(
        source_kind="penyelidikan",
        set_name="TEST",
        qcode="TEST-01",
        group_id="",
        text="Nota demam dan batuk?",
        status="diluluskan",
        origin="manusia",
    )
    secret = "LABEL-RAHSIA-UJIAN-12345 jawapan rujukan yang tidak wujud dalam nota klinikal."
    store.save_assessment(
        question_id,
        "dipersetujui",
        submitted=True,
        relevant_complete=True,
        reference_answer=secret,
        supporting_quotes=[{"record_id": "JET-ABCDEF1234", "quote": "Demam dua hari dan batuk."}],
        answerable="ya",
        judgements={"JET-ABCDEF1234": "relevan"},
    )
    drafts = store.add_question(
        source_kind="penyelidikan",
        set_name="TEST",
        qcode="TEST-DRAF",
        text="Draf ini tidak boleh dicari sebagai label.",
        status="draf",
        origin="manusia",
    )
    assert drafts
    corpus = index_documents(store.records(dataset["id"], index_only=True))
    assert secret not in corpus
    prompts = []

    def capture(**kwargs):
        prompts.append(kwargs["prompt"])
        return "Maklumat tidak mencukupi", None

    experiment = run_comparison(
        store,
        dataset=dataset,
        questions=store.list_questions("penyelidikan", "TEST"),
        methods=["lexical_word"],
        llm_enabled=True,
        llm_model="model-ujian",
        llm_settings={"base_url": "http://127.0.0.1:11434", "temperature": 0, "num_predict": 20, "timeout": 1},
        generate_fn=capture,
    )
    assert experiment["frozen"] == 1
    assert experiment["llm_prompt_template"]
    items = store.items(experiment["id"])
    assert len(items) == 1
    assert all(secret not in (item["prompt"] or "") for item in items)
    assert prompts and secret not in prompts[0]
    assert find_label_leak(prompts[0] + secret, [secret], "Nota demam dan batuk?", ["Demam dua hari dan batuk."])
    leaked_prompt = build_prompt("Nota demam dan batuk?", [("JET-ABCDEF1234", "Demam dua hari dan batuk.")])
    assert secret not in leaked_prompt


def test_remote_generation_is_refused_and_failures_are_not_invented():
    answer, error = generate(
        base_url="http://example.com",
        model="x",
        prompt="soalan",
        temperature=0,
        num_predict=10,
        timeout=1,
        allow_remote=True,
    )
    assert answer is None
    assert error
    assert handles_unanswerable(None) is None
    assert handles_unanswerable("Maklumat tidak mencukupi") is True
    assert handles_unanswerable("Pesakit menghidap radang paru-paru.") is False


def test_demo_experiment_export_and_separation(tmp_path: Path):
    app_root = tmp_path / "app"
    app_root.mkdir()
    (app_root / "inbox").mkdir()
    (app_root / "data").mkdir()
    store = Store(tmp_path / "jetia.sqlite")
    dataset = seed_demo(store, app_root)
    assert dataset["count_raw"] == 30
    assert dataset["count_kept"] == 25
    records = store.records(dataset["id"])
    assert headings_in_records(records, "nota_klinikal") == []
    assert len({row["record_id"] for row in records}) == len(records)
    demm = [row for row in records if "demm" in row["search_text"]]
    assert len(demm) == 2
    assert demm[0]["record_id"] != demm[1]["record_id"]
    negated = [row for row in records if "tidak demam" in row["search_text"]]
    assert negated
    mixed = [row for row in records if "000000-00-0001" in row["original_text"]]
    assert mixed == []
    flagged = [row for row in records if "corak_nombor_kp" in row["pii_flags"]]
    assert flagged
    assert "000000-00-0001" not in flagged[0]["original_text"]

    questions = store.list_questions("demonstrasi", "DEV", status="diluluskan")
    assert len(questions) == 20
    experiment = run_comparison(
        store,
        dataset=dataset,
        questions=questions,
        methods=["lexical_word", "lexical_char"],
        dictionary_version="demo-kamus-v1",
        dictionary_entries=[("dm", "kencing manis")],
    )
    assert experiment["source_kind"] == "demonstrasi"
    assert experiment["frozen"] == 0
    rows = build_metric_rows(store, experiment)
    unanswered = [row for row in rows if "kanser" in row["soalan"]]
    assert unanswered
    assert all(row["precision_at_5"] is None for row in unanswered)
    assert all("tidak" in row["sebab"] for row in unanswered)
    scored = [row for row in rows if row["precision_at_5"] is not None]
    assert scored
    cough = [
        row
        for row in store.items(experiment["id"])
        if row["method"] == "lexical_word" and "batuk berdarah" in row["question_text"]
    ]
    assert cough
    gold = {
        row["record_id"]
        for row in records
        if "batuk berdarah" in row["search_text"]
    }
    assert gold & set(cough[0]["retrieved_ids"])

    dest = tmp_path / "eksport"
    written = export_bundle(store, dest, source_kind="demonstrasi")
    names = {path.name for path in written}
    assert "data_dibersihkan.csv" in names
    assert "log_pembersihan.csv" in names
    assert "soalan_dan_penilaian.csv" in names
    assert "output_mentah.csv" in names
    assert "ringkasan.csv" in names
    assert "ringkasan.xlsx" in names
    summary = pd.read_csv(dest / "ringkasan.csv")
    assert "tidak dikira" not in set(summary["Precision@5"].astype(str)) or summary["Precision@5 n"].sum() > 0
    assert (summary["Precision@5 n"] > 0).any()
    workbook = pd.ExcelFile(dest / "ringkasan.xlsx")
    assert "had" in workbook.sheet_names
    report = next(dest.glob("laporan_*.md")).read_text(encoding="utf-8")
    assert "Keputusan demonstrasi" in report
    assert "penjimatan masa kakitangan" in report
    assert "LABEL-RAHSIA" not in report

    research_report = render_markdown(
        store,
        {
            "id": -1,
            "code": "tiada",
            "created_at": "2026-01-01T00:00:00+00:00",
            "set_name": "TEST",
            "dataset_version": "tiada",
            "question_fingerprint": "",
            "dictionary_version": "",
            "embed_model": "",
            "embed_revision": "",
            "llm_model": "",
            "frozen": 1,
            "source_kind": "penyelidikan",
            "llm_prompt_template": "",
        },
    )
    assert "Belum ada keputusan yang disahkan" in research_report
    assert store.list_experiments("penyelidikan") == []


def test_zip_slip_and_historical_outputs_are_not_treated_as_notes(tmp_path: Path):
    archive_path = tmp_path / "pakej.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("nota.csv", "nota\nDemam\n")
        archive.writestr("../rahsia.csv", "nota\nJangan keluarkan\n")
        archive.writestr("lama.ipynb", "{}")
    extracted, skipped = extract_zip(archive_path, tmp_path / "keluar")
    assert any(path.name == "nota.csv" for path in extracted)
    assert any(path.name == "lama.ipynb" for path in extracted)
    assert skipped
    assert not (tmp_path / "rahsia.csv").exists()
    notebook = next(path for path in extracted if path.suffix == ".ipynb")
    assert classify_file(notebook)["kind"] == "notebook"
    with pytest.raises(ValueError):
        read_table(notebook)

    old = tmp_path / "silhouette.xlsx"
    pd.DataFrame({"topic": ["a"], "silhouette": [0.33]}).to_excel(old, index=False)
    profile = sheet_profile(old, list_sheets(old)[0])
    assert profile["historical"] is True


def test_submitted_assessment_stays_visible():
    from jetia.ui import assessment_status_text

    assert (
        assessment_status_text(
            "pakar1",
            submitted=False,
            relevant_count=0,
            answerable="belum",
            other_submitted=False,
        )
        is None
    )
    saved = assessment_status_text(
        "pakar1",
        submitted=True,
        relevant_count=3,
        answerable="ya",
        other_submitted=False,
    )
    assert saved is not None
    assert "Pakar 1: penilaian sudah dihantar." in saved
    assert "3 rekod ditanda Relevan." in saved
    assert "Pakar 2" in saved
    both = assessment_status_text(
        "pakar2",
        submitted=True,
        relevant_count=0,
        answerable="tidak",
        other_submitted=True,
    )
    assert both is not None
    assert "Langkah seterusnya" not in both


def test_piped_medical_row_keeps_negation_and_drops_identity():
    raw = "Budi | 02/03/2024 | dewasa | tidak demam, batuk, Jl. Mawar No 8 |"
    clinical, removed = extract_clinical(raw)
    assert clinical == "tidak demam, batuk"
    assert "Budi" not in clinical
    assert "02/03/2024" not in clinical
    assert "Mawar" not in clinical
    assert "tidak" in clinical
    assert removed
    frame = pd.DataFrame({"rekod": ["Tanggal Nama Umur Alamat Penyakit", raw, ""]})
    proposals = propose_rows(frame, "rekod", "Rekam Medis.xlsx", "Lembar1", header_row=False)
    kept, problems = build_kept_records(proposals)
    assert problems == []
    assert len(kept) == 1
    assert kept[0]["original_text"] == "tidak demam, batuk"
    assert headings_in_records(kept, "rekod") == []


def test_mixed_cell_keeps_clinical_text_and_flags_identity():
    clinical, removed = extract_clinical(
        "Nama: Siti binti Demo\nNo. KP: 000000-00-0001\nAlamat: No 1, Jalan Contoh\nDemam 2 hari. Tiada sesak nafas."
    )
    assert "Demam 2 hari" in clinical
    assert "000000-00-0001" not in clinical
    assert removed
