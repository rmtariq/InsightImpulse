"""Five-page Bahasa Melayu interface. Progress is stored in SQLite."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st

from jetia.cleaning import build_kept_records, decisions_from_editor, propose_rows
from jetia.config import Config
from jetia.demo import ensure_research_dictionary, seed_demo
from jetia.embeddings import LocalSentenceEncoder
from jetia.experiment import method_label, run_comparison
from jetia.inspecting import (
    discover_files,
    extract_zip,
    read_table,
    sheet_profile,
    suggest_text_column,
)
from jetia.llm import (
    PROMPT_TEMPLATE,
    build_prompt,
    generate,
    ollama_available,
)
from jetia.metrics import summarize_experiment
from jetia.report import (
    LIMITATIONS,
    build_metric_rows,
    chart_frame,
    coverage_table,
    export_bundle,
    has_validated_retrieval,
    render_markdown,
    summary_frame,
)
from jetia.search import SCORE_CAPTION, METHOD_LABELS, LexicalIndex, SemanticIndex
from jetia.storage import Store
from jetia.textutil import apply_dictionary, entry_rejection_reason
from jetia.timefmt import fmt_myt, stamp_myt

PAGES = [
    "1. Data",
    "2. Cari nota",
    "3. Semakan pakar",
    "4. Uji dan bandingkan",
    "5. Laporan",
]


@st.cache_resource
def open_store(db_path: str) -> Store:
    return Store(db_path)


def next_action(text: str) -> None:
    st.info("Langkah seterusnya: " + text)


def active_dataset(store: Store) -> dict | None:
    raw = store.get_state("active_dataset_id")
    if not raw:
        return None
    try:
        return store.get_dataset(int(raw))
    except ValueError:
        return None


def main(config: Config) -> None:
    store = open_store(str(config.db_path))
    ensure_research_dictionary(store)
    st.title("JETIA Clinical Note Explorer")
    st.caption(
        "Carian nota klinikal tempatan. Aplikasi ini mengambil nota yang ada. "
        "Ia tidak mencipta diagnosis, rawatan atau hasil pesakit."
    )
    dataset = active_dataset(store)
    with st.sidebar:
        st.header("Halaman")
        page = st.radio("Pilih halaman", PAGES, label_visibility="collapsed")
        st.divider()
        role = st.radio("Peranan pada komputer ini", ["Pakar 1", "Pakar 2"])
        st.caption(
            "Aplikasi tempatan ini tidak mengunci akaun. Isi hanya penilaian anda. "
            "Penilaian pakar yang satu lagi disembunyikan sehingga kedua-duanya dihantar."
        )
        st.divider()
        if dataset:
            st.write(f"Dataset aktif: `{dataset['version']}`")
            st.write(f"Jenis: {dataset['source_kind']}")
            st.write(f"Rekod kekal: {dataset['count_kept']} / {dataset['count_raw']}")
        else:
            st.write("Belum ada dataset aktif.")
        st.caption(SCORE_CAPTION)
    expert = "pakar1" if role == "Pakar 1" else "pakar2"
    st.session_state["expert_key"] = expert
    if page.startswith("1"):
        page_data(store, config)
    elif page.startswith("2"):
        page_search(store, config, dataset)
    elif page.startswith("3"):
        page_experts(store, dataset, expert)
    elif page.startswith("4"):
        page_compare(store, config, dataset)
    else:
        page_report(store, config)


def page_data(store: Store, config: Config) -> None:
    st.header("Data")
    st.write(
        "Pilih fail sumber sebenar dan lajur nota. Tajuk jadual, baris kosong dan teks serupa "
        "ditunjukkan dahulu. Anda menerima atau menolak setiap pengecualian."
    )
    next_action("Imbas atau muat naik fail, pilih lajur nota, kemudian semak pembersihan.")
    col_a, col_b = st.columns(2)
    with col_a:
        if st.button("Imbas fail"):
            st.session_state["file_scan"] = discover_files(config.app_root, config.repo_root)
    with col_b:
        if st.button("Muat data demonstrasi"):
            dataset = seed_demo(store, config.app_root)
            st.success(
                f"Data demonstrasi dimuatkan ({dataset['count_kept']} rekod kekal daripada "
                f"{dataset['count_raw']} baris). Ini bukan data penyelidikan."
            )
            st.rerun()
    upload = st.file_uploader(
        "Muat naik CSV, XLSX atau ZIP",
        type=["csv", "xlsx", "xlsm", "zip", "tsv"],
    )
    if upload is not None:
        token = f"{upload.name}:{getattr(upload, 'size', 0)}"
        if st.session_state.get("uploaded_token") != token:
            dest = config.inbox / Path(upload.name).name
            dest.write_bytes(upload.getvalue())
            st.session_state["uploaded_token"] = token
            if dest.suffix.lower() == ".zip":
                extracted, skipped = extract_zip(dest, config.inbox / "dikeluarkan" / dest.stem)
                st.success(
                    f"ZIP disimpan. {len(extracted)} fail dikeluarkan. "
                    "Tiada skrip atau notebook dijalankan."
                )
                for note in skipped:
                    st.warning(note)
            else:
                st.success(f"Fail disimpan di inbox: {dest.name}")
            st.session_state["file_scan"] = discover_files(config.app_root, config.repo_root)

    entries = st.session_state.get("file_scan") or discover_files(config.app_root, config.repo_root)
    tables = [item for item in entries if item["kind"] == "jadual"]
    others = [item for item in entries if item["kind"] != "jadual"]
    st.subheader("Fail jadual")
    if not tables:
        st.write("Tiada fail jadual dijumpai. Letakkan ZIP atau Excel dalam folder inbox, atau muat naik di atas.")
    else:
        labels = [f"{item['name']} — {item['note'] or item['path']}" for item in tables]
        choice = st.selectbox("Pilih fail sumber", range(len(tables)), format_func=lambda i: labels[i])
        selected = tables[choice]
        path = Path(selected["path"])
        if "demonstrasi_sintetik" in path.name:
            st.warning("Fail ini ialah data demonstrasi sintetik. Ia tidak akan disimpan sebagai data penyelidikan.")
        sheets = selected["sheets"] or ["(csv)"]
        sheet = st.selectbox("Helaian", sheets)
        profile = {}
        try:
            profile = sheet_profile(path, sheet)
        except Exception as exc:  # noqa: BLE001
            st.error(f"Fail tidak dapat dibaca: {exc}")
            return
        if profile.get("historical"):
            st.error(profile["reason"])
            st.write("Output lama tidak diimport sebagai keputusan aplikasi ini.")
            if not st.checkbox("Saya pasti helaian ini ialah nota klinikal sumber, bukan output model lama"):
                return
        has_header = st.checkbox("Baris pertama ialah pengepala", value=True)
        try:
            frame = read_table(path, None if sheet == "(csv)" else sheet, header=has_header)
        except Exception as exc:  # noqa: BLE001
            st.error(f"Pratonton gagal: {exc}")
            return
        column = st.selectbox(
            "Lajur nota klinikal",
            list(frame.columns),
            index=_column_index(frame, suggest_text_column(list(frame.columns), frame)),
        )
        st.write("Pratonton sebelum import")
        st.dataframe(frame.head(15), use_container_width=True)
        if st.button("Semak pembersihan"):
            proposals = propose_rows(
                frame,
                column,
                path.name,
                sheet,
                header_row=has_header,
            )
            draft_id = store.save_draft(
                {
                    "source_label": path.name,
                    "sheet_name": sheet,
                    "text_column": column,
                    "source_kind": "demonstrasi" if "demonstrasi_sintetik" in path.name else "penyelidikan",
                    "has_header": has_header,
                    "rows": proposals,
                }
            )
            st.session_state["proposals"] = proposals
            st.session_state["draft_id"] = draft_id
            st.session_state["import_kind"] = (
                "demonstrasi" if "demonstrasi_sintetik" in path.name else "penyelidikan"
            )

    if others:
        with st.expander("Bahan lain dalam folder (tidak diimport sebagai nota)"):
            for item in others:
                st.write(f"{item['name']}: {item['note'] or item['kind']}")
            st.caption("Notebook dan skrip tidak dijalankan. Rajah tidak dijadikan rekod.")

    draft = store.latest_draft()
    if draft and "proposals" not in st.session_state:
        if st.button("Sambung draf semakan yang disimpan"):
            st.session_state["proposals"] = draft["rows"]
            st.session_state["draft_id"] = draft["id"]
            st.session_state["import_kind"] = draft["source_kind"]
            st.rerun()

    proposals = st.session_state.get("proposals")
    if not proposals:
        return
    st.subheader("Semak pengecualian")
    st.write(
        "Tanda kecualikan untuk membuang baris. Teks yang sama pada dua baris dikekalkan sebagai "
        "dua rekod. Aplikasi ini tidak menganggap nota yang serupa milik pesakit yang sama."
    )
    edited = st.data_editor(
        _proposal_frame(proposals),
        column_config={
            "kecualikan": st.column_config.CheckboxColumn("Kecualikan"),
            "indeks_tempatan": st.column_config.CheckboxColumn("Benarkan indeks tempatan"),
            "teks_klinikal": st.column_config.TextColumn("Teks klinikal", width="large"),
        },
        disabled=["baris", "isu", "cadangan", "bendera", "teks_asal"],
        hide_index=True,
        use_container_width=True,
        key=f"editor-{proposals[0].get('sumber_fail','')}-{len(proposals)}",
    )
    before = len(edited)
    after = int((~edited["kecualikan"].astype(bool)).sum()) if before else 0
    st.write(f"Kiraan sebelum pembersihan: {before}. Kiraan selepas pilihan semasa: {after}.")
    mixed = [row for row in proposals if "lajur_bercampur" in row.get("isu", [])]
    if mixed:
        st.warning(
            f"{len(mixed)} baris mempunyai nama, alamat atau nombor bersama nota. "
            "Semak teks klinikal yang dipisahkan. Semakan automatik tidak menjamin anonimisasi."
        )
    flagged = [row for row in proposals if row.get("pii_flags")]
    acknowledged = True
    if flagged:
        st.warning(
            f"{len(flagged)} baris mempunyai corak maklumat pengenalan. "
            "Semakan automatik tidak menjamin anonimisasi. Data kekal di komputer ini dan tidak dihantar keluar."
        )
        acknowledged = st.checkbox(
            "Saya telah menyemak bendera ini dan faham ia bukan jaminan anonimisasi.",
            value=False,
        )
    if st.button("Sahkan dan simpan dataset"):
        if flagged and not acknowledged:
            st.error("Sahkan semakan maklumat pengenalan dahulu, atau kecualikan baris tersebut.")
            return
        merged = decisions_from_editor(proposals, edited.to_dict("records"))
        kept, problems = build_kept_records(merged)
        if problems:
            for problem in problems:
                st.error(problem)
            return
        digest = hashlib.sha256("".join(row["record_id"] for row in kept).encode("utf-8")).hexdigest()[:6]
        version = f"data-{stamp_myt()}-{digest}"
        kind = st.session_state.get("import_kind", "penyelidikan")
        dataset_id = store.save_dataset(
            version=version,
            name=version,
            source_kind=kind,
            source_label=proposals[0].get("sumber_fail", ""),
            sheet_name=proposals[0].get("sumber_helaian", ""),
            text_column=proposals[0].get("lajur", ""),
            count_raw=len(merged),
            records=kept,
            log_rows=[
                {
                    "source_row": row["baris"],
                    "action": "dikecualikan" if row["kecualikan"] else "dikekalkan",
                    "detail": f"{row['cadangan']} Isu: {row.get('isu_paparan', '')}",
                    "accepted_exclusion": bool(row["kecualikan"]),
                }
                for row in merged
            ],
            pii_review_acknowledged=acknowledged,
            notes="",
        )
        if st.session_state.get("draft_id"):
            store.close_draft(int(st.session_state["draft_id"]))
        store.set_state("active_dataset_id", str(dataset_id))
        st.session_state.pop("proposals", None)
        st.success(
            f"Dataset {version} disimpan. Sebelum: {len(merged)}. Selepas: {len(kept)}. "
            "Langkah seterusnya: buka halaman Cari nota."
        )
        st.rerun()

    dataset = active_dataset(store)
    if dataset:
        st.subheader("Log pembersihan dataset aktif")
        st.write(
            f"Versi {dataset['version']}. Sebelum: {dataset['count_raw']}. "
            f"Selepas: {dataset['count_kept']}. Dikecualikan: {dataset['count_excluded']}."
        )
        st.dataframe(pd.DataFrame(store.cleaning_log(dataset["id"])), use_container_width=True)


def page_search(store: Store, config: Config, dataset: dict | None) -> None:
    st.header("Cari nota")
    if not dataset:
        st.warning("Simpan dataset dahulu pada halaman Data.")
        return
    next_action("Tulis pertanyaan, pilih kaedah, kemudian tekan Cari. Penjanaan jawapan adalah pilihan.")
    st.write(f"Dataset: `{dataset['version']}` ({dataset['source_kind']}). {SCORE_CAPTION}")
    query = st.text_input("Pertanyaan", placeholder="Contoh: demam dan batuk, tiada sesak")
    methods = st.multiselect(
        "Kaedah",
        list(METHOD_LABELS),
        default=["lexical_word", "lexical_char"],
        format_func=lambda key: METHOD_LABELS[key],
    )
    entries, version = _dictionary_editor(store, dataset["source_kind"])
    if "semantic_dict" in methods:
        preview = apply_dictionary(query, entries)
        st.caption(f"Teks carian kaedah C selepas kamus {version or 'tiada'}: {preview or '(kosong)'}")
        if preview == (query or "").strip().casefold() and entries:
            st.caption("Kamus tidak menggantikan apa-apa dalam pertanyaan ini.")
        if not entries:
            st.warning("Tiada entri kamus yang diluluskan. Kaedah C tidak mengubah istilah.")
    use_llm = st.checkbox("Jana jawapan tempatan dengan Ollama", value=False)
    llm_ready = False
    llm_message = "Penjanaan tidak dihidupkan. Carian tetap tersedia."
    if use_llm:
        llm_ready, llm_message = ollama_available(config.ollama_base_url, timeout=3)
        if llm_ready:
            st.success(llm_message)
        else:
            st.warning(llm_message)
        with st.expander("Tetapan penjanaan yang sama untuk semua kaedah"):
            st.write(f"Model: {config.ollama_model}")
            st.write(f"Suhu: {config.ollama_temperature}")
            st.write(f"Panjang maksimum: {config.ollama_num_predict}")
            st.code(PROMPT_TEMPLATE)
    if st.button("Cari") and query.strip():
        records = store.records(dataset["id"], index_only=True)
        if not records:
            st.error("Tiada rekod dalam indeks. Semak bendera maklumat pengenalan atau pengecualian.")
            return
        encoder = None
        if any(method in methods for method in ("semantic", "semantic_dict")):
            encoder = _load_encoder(config)
            if encoder is None:
                methods = [method for method in methods if not method.startswith("semantic")]
                if not methods:
                    st.error("Model semantik tidak sedia dan tiada kaedah leksikal dipilih.")
                    return
        for method in methods:
            hits, latency, error = _search_method(method, records, query, entries, encoder, config.top_k)
            st.subheader(METHOD_LABELS[method])
            st.write(f"Masa carian: {latency:.1f} ms. {SCORE_CAPTION}")
            if error:
                st.error(error)
                continue
            if not hits:
                st.write("Tiada padanan dengan skor carian positif.")
                continue
            st.dataframe(_hits_frame(hits), use_container_width=True)
            if use_llm:
                if not llm_ready:
                    st.info(llm_message)
                    continue
                prompt = build_prompt(query, [(hit.record_id, hit.original_text) for hit in hits])
                answer, llm_error = generate(
                    base_url=config.ollama_base_url,
                    model=config.ollama_model,
                    prompt=prompt,
                    temperature=config.ollama_temperature,
                    num_predict=config.ollama_num_predict,
                    timeout=config.ollama_timeout,
                    allow_remote=config.allow_remote_llm,
                )
                if llm_error or not answer:
                    st.warning(llm_error or "Jawapan tidak dijana. Jawapan tiruan tidak diisi.")
                else:
                    st.write(answer)


def assessment_status_text(
    expert: str,
    *,
    submitted: bool,
    relevant_count: int,
    answerable: str,
    other_submitted: bool,
) -> str | None:
    """Visible confirmation after Hantar. None means this expert has not submitted."""
    if not submitted:
        return None
    title = {"pakar1": "Pakar 1", "pakar2": "Pakar 2", "dipersetujui": "Persetujuan"}.get(expert, expert)
    text = (
        f"{title}: penilaian sudah dihantar. "
        f"{relevant_count} rekod ditanda Relevan. "
        f"Boleh dijawab: {answerable or 'belum'}."
    )
    if expert in {"pakar1", "pakar2"} and not other_submitted:
        other = "Pakar 2" if expert == "pakar1" else "Pakar 1"
        text += f" Langkah seterusnya: pilih {other} di sebelah kiri dan hantar penilaian kedua."
    return text


def _show_my_status(store: Store, question: dict, expert: str) -> None:
    current = store.get_assessment(question["id"], expert) or {}
    judgements = store.judgements_map(question["id"], expert)
    other = {"pakar1": "pakar2", "pakar2": "pakar1"}.get(expert)
    other_row = store.get_assessment(question["id"], other) if other else None
    text = assessment_status_text(
        expert,
        submitted=bool(current.get("submitted")),
        relevant_count=sum(1 for label in judgements.values() if label == "relevan"),
        answerable=current.get("answerable") or "belum",
        other_submitted=bool(other_row and other_row.get("submitted")),
    )
    if text:
        st.success(text)


def page_experts(store: Store, dataset: dict | None, expert: str) -> None:
    st.header("Semakan pakar")
    if not dataset:
        st.warning("Simpan dataset dahulu.")
        return
    next_action("Pilih set soalan, luluskan draf, kemudian hantar penilaian anda.")
    kind = dataset["source_kind"]
    if kind == "demonstrasi":
        st.info(
            "Set DEV demonstrasi mempunyai 20 soalan. Label demonstrasi yang sedia ada "
            "bukan penilaian pakar sebenar dan tidak dicampur dengan penyelidikan."
        )
    set_name = st.selectbox("Set soalan", ["DEV", "TEST", "EXTERNAL"])
    _question_creator(store, kind, set_name)
    _question_importer(store, kind)
    if st.button("Cadang soalan draf dengan Ollama"):
        _suggest_questions(store, dataset)
    questions = store.list_questions(kind, set_name)
    if not questions:
        st.write("Belum ada soalan dalam set ini. Cipta atau import soalan.")
        return
    grouped: dict[str, list[dict]] = {}
    for question in questions:
        grouped.setdefault(question["group_id"] or "Tanpa kumpulan", []).append(question)
    labels = []
    flat = []
    for group, items in grouped.items():
        for question in items:
            labels.append(f"[{group}] {question['qcode']} — {question['status']} — {question['text'][:80]}")
            flat.append(question)
    index = st.selectbox("Soalan", range(len(flat)), format_func=lambda i: labels[i])
    question = flat[index]
    st.write(question["text"])
    st.caption(f"Asal: {question['origin']}. Status: {question['status']}.")
    _show_my_status(store, question, expert)
    if question["origin"] == "ai_draf":
        st.warning("Ini draf cadangan AI. Ia tidak digunakan sehingga anda meluluskannya.")
    if question["status"] != "diluluskan":
        if st.button("Luluskan soalan"):
            store.update_question(question["id"], status="diluluskan")
            st.rerun()
    records = store.records(dataset["id"])
    _assessment_editor(store, question, expert, records)
    if store.both_experts_submitted(question["id"]):
        st.subheader("Kedua-dua penilaian asal")
        for name, key in (("Pakar 1", "pakar1"), ("Pakar 2", "pakar2")):
            _show_assessment(store, question["id"], key, name)
        _agreement_editor(store, question, records, kind == "demonstrasi")
    else:
        mine = store.get_assessment(question["id"], expert)
        other = "pakar2" if expert == "pakar1" else "pakar1"
        other_row = store.get_assessment(question["id"], other)
        if mine and mine.get("submitted"):
            st.caption("Penilaian anda kekal disimpan. Kandungan pakar yang satu lagi masih disembunyikan.")
        elif other_row and other_row["submitted"]:
            st.info("Pakar yang satu lagi telah menghantar. Kandungannya disembunyikan sehingga anda juga menghantar.")
        else:
            st.info(
                "Penilaian anda belum dihantar selagi kotak hijau 'penilaian sudah dihantar' tidak muncul. "
                "Pakar yang satu lagi juga belum menghantar. Rekod yang tidak ditanda kekal Belum dinilai."
            )


def page_compare(store: Store, config: Config, dataset: dict | None) -> None:
    st.header("Uji dan bandingkan")
    if not dataset:
        st.warning("Simpan dataset dahulu.")
        return
    next_action("Pilih set dan kaedah, kemudian tekan Jalankan Perbandingan.")
    set_name = st.selectbox("Set soalan untuk larian", ["DEV", "TEST", "EXTERNAL"], key="compare_set")
    if set_name == "TEST":
        st.info(
            "Larian TEST membekukan versi dataset, soalan, kamus, model, prom dan tetapan. "
            "Jawapan rujukan dan label pakar tidak dimasukkan ke dalam indeks atau prom."
        )
    questions = store.list_questions(dataset["source_kind"], set_name, status="diluluskan")
    st.write(f"Soalan diluluskan: {len(questions)}. Soalan draf tidak disertakan.")
    methods = st.multiselect(
        "Kaedah yang dibandingkan",
        list(METHOD_LABELS),
        default=["lexical_word", "lexical_char"],
        format_func=lambda key: METHOD_LABELS[key],
        key="compare_methods",
    )
    version, entries = store.approved_pairs(dataset["source_kind"])
    st.write(f"Versi kamus semasa: {version or 'tiada'}. Entri diluluskan: {len(entries)}.")
    st.write(f"Model embedding dikonfigurasi: {config.embedding_model}")
    use_llm = st.checkbox("Sertakan penjanaan Ollama dengan tetapan yang sama untuk setiap kaedah", value=False)
    if use_llm:
        ready, message = ollama_available(config.ollama_base_url, timeout=3)
        st.write(message)
        if not ready:
            st.info("Carian masih akan dijalankan. Jawapan tiruan tidak akan diisi.")
    if st.button("Jalankan Perbandingan"):
        if not questions:
            st.error("Tiada soalan diluluskan.")
            return
        encoder = None
        if any(method in methods for method in ("semantic", "semantic_dict")):
            encoder = _load_encoder(config)
            if encoder is None:
                st.error("Model semantik tidak sedia. Pilih kaedah leksikal, atau muat turun model.")
                return
        settings = {
            "base_url": config.ollama_base_url,
            "temperature": config.ollama_temperature,
            "num_predict": config.ollama_num_predict,
            "timeout": config.ollama_timeout,
            "allow_remote": config.allow_remote_llm,
        }
        with st.spinner("Perbandingan sedang dijalankan. Label pakar tidak digunakan."):
            try:
                experiment = run_comparison(
                    store,
                    dataset=dataset,
                    questions=questions,
                    methods=methods,
                    encoder=encoder,
                    dictionary_version=version,
                    dictionary_entries=entries,
                    llm_enabled=use_llm,
                    llm_model=config.ollama_model if use_llm else "",
                    llm_settings=settings,
                )
            except Exception as exc:  # noqa: BLE001
                st.error(str(exc))
                return
        st.success(f"Larian disimpan: {experiment['code']}. Ralat item: {experiment['n_errors']}.")
        st.session_state["last_experiment"] = experiment["id"]
    experiments = store.list_experiments(dataset["source_kind"])
    if not experiments:
        return
    labels = [f"{row['code']} ({row['set_name']})" for row in experiments]
    picked = st.selectbox("Larian untuk dilihat", range(len(experiments)), format_func=lambda i: labels[i])
    experiment = experiments[picked]
    items = store.items(experiment["id"])
    st.dataframe(_item_frame(items), use_container_width=True)
    st.subheader("Penilaian jawapan buta")
    st.write(
        "Nama kaedah disembunyikan dan susunan jawapan diacak. "
        "Nilai jawapan, bukan nama kaedah. Rekod yang belum dinilai tidak menjadi salah."
    )
    _blind_review(store, experiment)


def page_report(store: Store, config: Config) -> None:
    st.header("Laporan")
    next_action("Pilih larian yang disimpan, kemudian eksport jika nombor sudah boleh dikira.")
    research = store.list_experiments("penyelidikan")
    research_rows = []
    for experiment in research:
        research_rows.extend(build_metric_rows(store, experiment))
    validated = has_validated_retrieval(research_rows) or any(
        row["ketepatan_pakar1"] is not None or row["ketepatan_pakar2"] is not None for row in research_rows
    )
    if not validated:
        st.error("Belum ada keputusan yang disahkan")
        st.write(
            "Keputusan penyelidikan dipaparkan hanya selepas larian disimpan dan penilaian pakar yang diperlukan lengkap. "
            "Label yang tiada tidak dikira sebagai sifar."
        )
    else:
        st.subheader("Penyelidikan")
        _show_runs(store, research)
    st.subheader("Demonstrasi")
    st.caption("Keputusan di bawah, jika ada, datang daripada data sintetik dan bukan penyelidikan.")
    demo_runs = store.list_experiments("demonstrasi")
    if not demo_runs:
        st.write("Belum ada larian demonstrasi. Jalankan perbandingan pada dataset demonstrasi.")
    else:
        _show_runs(store, demo_runs)
    st.subheader("Eksport")
    kind = st.selectbox("Jenis untuk dieksport", ["penyelidikan", "demonstrasi"])
    if st.button("Eksport CSV, Excel dan laporan"):
        dest = config.data_dir / "eksport" / f"{kind}-{stamp_myt()}"
        paths = export_bundle(store, dest, source_kind=kind)
        st.success(f"Fail ditulis ke {dest}")
        for path in paths:
            st.download_button(
                f"Muat turun {path.name}",
                data=path.read_bytes(),
                file_name=path.name,
                key=f"dl-{path.name}-{kind}",
            )
    st.subheader("Had")
    st.write(LIMITATIONS)
    st.caption(
        "Masa tindak balas komputer tidak dikemukakan sebagai penjimatan masa kakitangan. "
        "Tiada dakwaan manfaat klinikal atau taraf penerbitan dibuat oleh aplikasi ini."
    )


def _show_runs(store: Store, experiments: list[dict]) -> None:
    labels = [f"{row['code']} | {row['set_name']} | {fmt_myt(row['created_at'])}" for row in experiments]
    index = st.selectbox("Larian", range(len(experiments)), format_func=lambda i: labels[i], key=f"run-{experiments[0]['source_kind']}")
    experiment = experiments[index]
    rows = build_metric_rows(store, experiment)
    summary = summarize_experiment(rows)
    st.write(f"Dataset {experiment['dataset_version']}. Kamus {experiment['dictionary_version'] or 'tidak digunakan'}.")
    st.write(f"Model: {experiment['embed_model'] or 'tidak digunakan'} / {experiment['embed_revision'] or '-'}")
    st.markdown(render_markdown(store, experiment))
    frame = summary_frame(summary)
    if not frame.empty:
        st.dataframe(frame, use_container_width=True)
    chart = chart_frame(summary)
    if not chart.empty:
        st.bar_chart(chart.set_index("kaedah"), use_container_width=True)
        st.caption("Carta prestasi carian sahaja. Ia berasingan daripada kualiti jawapan.")
    else:
        st.write("Carta tidak dipaparkan kerana metrik carian belum boleh dikira.")
    st.dataframe(coverage_table(rows), use_container_width=True)
    st.caption("Setiap larian dikira berasingan. Ulangan model bukan soalan bebas yang baharu.")


def _proposal_frame(proposals: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "baris": row["baris"],
                "kecualikan": bool(row["kecualikan"]),
                "indeks_tempatan": bool(row["indeks_tempatan"]),
                "isu": row["isu_paparan"],
                "cadangan": row["cadangan"],
                "bendera": ", ".join(row.get("pii_flags") or []),
                "teks_asal": row["teks_asal"],
                "teks_klinikal": row["teks_klinikal"],
            }
            for row in proposals
        ]
    )


def _column_index(frame: pd.DataFrame, column: str) -> int:
    columns = list(frame.columns)
    return columns.index(column) if column in columns else 0


def _dictionary_editor(store: Store, source_kind: str) -> tuple[list[tuple[str, str]], str]:
    current = store.latest_dictionary(source_kind)
    entries = current["entries"] if current else []
    version = current["version"] if current else ""
    with st.expander("Kamus istilah kaedah C"):
        st.write(
            "Hanya entri yang ditanda diluluskan digunakan. Istilah tidak diganti semata-mata "
            "kerana ejaan hampir. Penafian seperti tidak dan tiada dikekalkan."
        )
        frame = pd.DataFrame(entries) if entries else pd.DataFrame(
            [{"variant": "", "canonical": "", "approved": False, "note": ""}]
        )
        edited = st.data_editor(
            frame,
            num_rows="dynamic",
            hide_index=True,
            key=f"kamus-{source_kind}",
            column_config={
                "variant": "Varian",
                "canonical": "Istilah standard",
                "approved": st.column_config.CheckboxColumn("Diluluskan pakar"),
                "note": "Nota",
            },
        )
        if st.button("Simpan versi kamus"):
            cleaned = []
            errors = []
            for row in edited.to_dict("records"):
                variant = str(row.get("variant") or "").strip()
                canonical = str(row.get("canonical") or "").strip()
                if not variant and not canonical:
                    continue
                approved = bool(row.get("approved"))
                if approved:
                    reason = entry_rejection_reason(variant, canonical)
                    if reason:
                        errors.append(f"{variant!r} → {canonical!r}: {reason}")
                        approved = False
                cleaned.append(
                    {
                        "variant": variant,
                        "canonical": canonical,
                        "approved": approved,
                        "note": str(row.get("note") or ""),
                    }
                )
            if errors:
                for error in errors:
                    st.error(error)
            else:
                new_version = f"{source_kind}-kamus-{stamp_myt()}"
                store.save_dictionary(
                    source_kind=source_kind,
                    name=new_version,
                    version=new_version,
                    entries=cleaned,
                )
                st.success(f"Kamus {new_version} disimpan.")
                st.rerun()
    approved = [(row["variant"], row["canonical"]) for row in entries if row.get("approved")]
    return approved, version


def _load_encoder(config: Config):
    try:
        with st.spinner("Memuatkan model embedding tempatan..."):
            encoder = LocalSentenceEncoder(config.embedding_model)
            encoder.load()
        return encoder
    except Exception as exc:  # noqa: BLE001
        st.error(
            "Model semantik tidak dapat dimuatkan. Carian leksikal masih tersedia. "
            f"Butiran: {exc}"
        )
        return None


def _search_method(method, records, query, entries, encoder, top_k):
    if method == "lexical_word":
        index = LexicalIndex(records, "word")
    elif method == "lexical_char":
        index = LexicalIndex(records, "char")
    elif method == "semantic":
        index = SemanticIndex(records, encoder)
    elif method == "semantic_dict":
        index = SemanticIndex(records, encoder, entries=entries)
    else:
        return [], 0.0, "Kaedah tidak dikenali."
    if index.error:
        return [], index.build_ms, index.error
    hits, latency = index.search(query, k=top_k)
    return hits, latency + index.build_ms, ""


def _hits_frame(hits) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "kedudukan": hit.rank,
                "id_rekod": hit.record_id,
                "skor_carian": round(hit.score, 4),
                "petikan_asal": hit.original_text,
            }
            for hit in hits
        ]
    )


def _question_creator(store: Store, kind: str, set_name: str) -> None:
    with st.expander("Cipta soalan"):
        qcode = st.text_input("Kod", value=f"{set_name}-")
        group_id = st.text_input("Kumpulan parafrasa (kosongkan jika tiada)")
        text = st.text_area("Soalan")
        if st.button("Simpan sebagai draf"):
            if not qcode.strip() or not text.strip():
                st.error("Kod dan soalan diperlukan.")
            else:
                try:
                    store.add_question(
                        source_kind=kind,
                        set_name=set_name,
                        qcode=qcode.strip(),
                        group_id=group_id.strip(),
                        text=text.strip(),
                        status="draf",
                        origin="manusia",
                    )
                except sqlite3.IntegrityError:
                    st.error("Kod soalan ini sudah wujud dalam set yang sama.")
                    return
                st.rerun()


def _question_importer(store: Store, kind: str) -> None:
    upload = st.file_uploader("Import soalan CSV", type=["csv"], key=f"import-soalan-{kind}")
    if upload is None:
        return
    frame = pd.read_csv(upload, dtype=str, keep_default_na=False)
    required = {"set", "kod", "soalan"}
    if not required <= {column.strip().lower() for column in frame.columns}:
        st.error("CSV perlu lajur set, kod dan soalan. Lajur kumpulan dan status adalah pilihan.")
        return
    renamed = {column: column.strip().lower() for column in frame.columns}
    frame = frame.rename(columns=renamed)
    if st.button("Import soalan sebagai draf"):
        for row in frame.to_dict("records"):
            status = (row.get("status") or "draf").strip().lower()
            if status not in {"draf", "diluluskan"}:
                status = "draf"
            try:
                store.add_question(
                    source_kind=kind,
                    set_name=(row.get("set") or "DEV").strip() or "DEV",
                    qcode=row["kod"].strip(),
                    group_id=(row.get("kumpulan") or "").strip(),
                    text=row["soalan"].strip(),
                    status=status,
                    origin="import",
                )
            except sqlite3.IntegrityError:
                st.warning(f"Kod {row['kod']} sudah wujud dan tidak diimport semula.")
        st.success("Soalan diimport. Semak status kelulusan sebelum perbandingan.")
        st.rerun()


def _suggest_questions(store: Store, dataset: dict) -> None:
    from jetia.config import load_config

    config = load_config()
    ready, message = ollama_available(config.ollama_base_url, timeout=3)
    if not ready:
        st.warning(message + " Tiada soalan tiruan dicipta.")
        return
    records = [
        row
        for row in store.records(dataset["id"], index_only=True)
        if not row["pii_flags"]
    ][:8]
    if not records:
        st.warning("Tiada nota tanpa bendera pengenalan untuk dihantar ke Ollama.")
        return
    notes = "\n".join(f"{row['record_id']}: {row['original_text']}" for row in records)
    prompt = (
        "Cadangkan 5 soalan carian pendek dalam Bahasa Melayu berdasarkan nota di bawah. "
        "Jangan cipta fakta, diagnosis atau soalan tentang pesakit yang tiada dalam nota. "
        "Tulis satu soalan setiap baris, tanpa nombor.\n"
        f"{notes}"
    )
    answer, error = generate(
        base_url=config.ollama_base_url,
        model=config.ollama_model,
        prompt=prompt,
        temperature=0.2,
        num_predict=300,
        timeout=config.ollama_timeout,
        allow_remote=False,
    )
    if error or not answer:
        st.warning(error or "Tiada cadangan. Soalan tiruan tidak diisi.")
        return
    count = 0
    for line in answer.splitlines():
        text = line.strip(" -\t0123456789.")
        if len(text) < 8:
            continue
        store.add_question(
            source_kind=dataset["source_kind"],
            set_name="DEV",
            qcode=f"AI-{stamp_myt()}-{count + 1}",
            group_id="draf-ai",
            text=text,
            status="draf",
            origin="ai_draf",
        )
        count += 1
    if count:
        st.success(f"{count} draf disimpan. Luluskan secara berasingan sebelum digunakan.")
        st.rerun()
    st.warning("Model tidak memulangkan soalan yang boleh disimpan.")


def _assessment_editor(store: Store, question: dict, expert: str, records: list[dict]) -> None:
    current = store.get_assessment(question["id"], expert) or {}
    judgements = store.judgements_map(question["id"], expert)
    st.write(f"Penilaian anda ({expert}). Rekod yang tidak ditanda kekal Belum dinilai.")
    query = st.text_input("Tapis rekod", key=f"tapis-{question['id']}-{expert}")
    shown = records
    if query.strip():
        folded = query.casefold()
        shown = [
            row
            for row in records
            if folded in row["original_text"].casefold() or folded in row["record_id"].casefold()
        ]
    shown = shown[:50]
    label_to_ui = {"relevan": "Relevan", "tidak_relevan": "Tidak relevan"}
    editor_rows = [
        {
            "record_id": row["record_id"],
            "petikan": row["original_text"],
            "penilaian": label_to_ui.get(judgements.get(row["record_id"]), "Belum dinilai"),
        }
        for row in shown
    ]
    edited = st.data_editor(
        pd.DataFrame(editor_rows),
        column_config={
            "penilaian": st.column_config.SelectboxColumn(
                "Penilaian",
                options=["Belum dinilai", "Relevan", "Tidak relevan"],
                required=True,
            )
        },
        disabled=["record_id", "petikan"],
        hide_index=True,
        key=f"nilai-{question['id']}-{expert}",
    )
    reference = st.text_area(
        "Jawapan rujukan",
        value=current.get("reference_answer") or "",
        key=f"rujukan-{question['id']}-{expert}",
    )
    quote_id = ""
    quote_text = ""
    quotes = current.get("supporting_quotes") or []
    if quotes:
        quote_id = quotes[0].get("record_id", "")
        quote_text = quotes[0].get("quote", "")
    quote_id = st.text_input("ID rekod untuk petikan sokongan", value=quote_id, key=f"qid-{question['id']}-{expert}")
    quote_text = st.text_area("Petikan sokongan", value=quote_text, key=f"qteks-{question['id']}-{expert}")
    answerable = st.selectbox(
        "Boleh dijawab daripada nota?",
        ["belum", "ya", "tidak"],
        index=["belum", "ya", "tidak"].index(current.get("answerable") or "belum"),
        key=f"jawab-{question['id']}-{expert}",
    )
    complete = st.checkbox(
        "Saya telah mengenal pasti semua rekod yang relevan",
        value=bool(current.get("relevant_complete")),
        key=f"lengkap-{question['id']}-{expert}",
    )
    st.caption(
        "Tanpa tanda ini, Recall@5 tidak dikira. Rekod yang tidak disentuh tidak ditukar kepada tidak relevan pada skrin."
    )
    submitted_already = bool(current.get("submitted"))
    _show_my_status(store, question, expert)
    button_label = "Hantar semula penilaian saya" if submitted_already else "Hantar penilaian saya"
    st.caption(
        "Selepas menghantar, butang bertukar kepada 'Hantar semula penilaian saya' dan kotak hijau muncul. "
        "Jika tiada, tutup senarai dalam jadual, kemudian tekan sekali lagi."
    )
    if st.button(button_label, key=f"hantar-{question['id']}-{expert}"):
        updated = dict(judgements)
        ui_to_label = {"Relevan": "relevan", "Tidak relevan": "tidak_relevan"}
        for row in edited.to_dict("records"):
            label = ui_to_label.get(row["penilaian"])
            if label:
                updated[row["record_id"]] = label
            else:
                updated.pop(row["record_id"], None)
        supporting = []
        if quote_id.strip() and quote_text.strip():
            supporting.append({"record_id": quote_id.strip(), "quote": quote_text.strip()})
        store.save_assessment(
            question["id"],
            expert,
            submitted=True,
            relevant_complete=complete,
            reference_answer=reference.strip(),
            supporting_quotes=supporting,
            answerable=answerable,
            judgements=updated,
        )
        st.success("Penilaian anda disimpan. Penilaian asal tidak ditulis ganti penilaian pakar yang lain.")
        st.rerun()


def _show_assessment(store: Store, question_id: int, expert: str, title: str) -> None:
    row = store.get_assessment(question_id, expert)
    if not row:
        st.write(f"{title}: Belum dinilai")
        return
    judgements = store.judgements_map(question_id, expert)
    relevant = [record_id for record_id, label in judgements.items() if label == "relevan"]
    st.write(f"{title}: boleh dijawab = {row['answerable']}; senarai lengkap = {bool(row['relevant_complete'])}")
    st.write("Rekod relevan: " + (", ".join(relevant) if relevant else "(tiada)"))
    st.write("Jawapan rujukan: " + (row["reference_answer"] or ""))
    for quote in row["supporting_quotes"]:
        st.write(f"Petikan {quote.get('record_id')}: {quote.get('quote')}")


def _agreement_editor(store: Store, question: dict, records: list[dict], demo: bool) -> None:
    st.subheader("Penilaian muktamad yang dipersetujui")
    st.write("Ini rekod berasingan. Penilaian asal Pakar 1 dan Pakar 2 tidak dipadam.")
    if demo:
        st.warning("Meluluskan borang ini menggantikan label demonstrasi untuk soalan ini.")
        if not st.checkbox("Saya mahu menetapkan persetujuan baharu bagi data demonstrasi", key=f"ganti-{question['id']}"):
            return
    current = store.get_assessment(question["id"], "dipersetujui") or {}
    if st.button("Salin penilaian Pakar 1 sebagai draf persetujuan", key=f"salin1-{question['id']}"):
        _copy_agreement(store, question["id"], "pakar1")
        st.rerun()
    if st.button("Salin penilaian Pakar 2 sebagai draf persetujuan", key=f"salin2-{question['id']}"):
        _copy_agreement(store, question["id"], "pakar2")
        st.rerun()
    _assessment_editor(store, question, "dipersetujui", records)
    if current.get("submitted"):
        st.caption("Persetujuan semasa sudah dihantar. Menghantar semula mengemas kini persetujuan sahaja.")


def _copy_agreement(store: Store, question_id: int, source_expert: str) -> None:
    source = store.get_assessment(question_id, source_expert)
    if not source:
        return
    store.save_assessment(
        question_id,
        "dipersetujui",
        submitted=False,
        relevant_complete=bool(source["relevant_complete"]),
        reference_answer=source["reference_answer"] or "",
        supporting_quotes=source["supporting_quotes"],
        answerable=source["answerable"] or "belum",
        judgements=store.judgements_map(question_id, source_expert),
    )


def _item_frame(items: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "soalan": item["question_text"],
                "kaedah": method_label(item["method"]),
                "id_rekod": ", ".join(item["retrieved_ids"]),
                "skor_carian": ", ".join(str(score) for score in item["scores"]),
                "masa_ms": item["latency_ms"],
                "ralat": item["error"] or item["llm_error"] or "",
                "jawapan": item["answer"] or "",
            }
            for item in items
        ]
    )


def _blind_review(store: Store, experiment: dict) -> None:
    items = store.items(experiment["id"])
    by_question: dict[int, list[dict]] = {}
    for item in items:
        by_question.setdefault(item["question_id"], []).append(item)
    if not by_question:
        return
    question_ids = list(by_question)
    choice = st.selectbox(
        "Soalan untuk dinilai",
        question_ids,
        format_func=lambda qid: by_question[qid][0]["question_text"][:90],
    )
    slots = store.slots(experiment["id"], choice)
    item_map = {item["method"]: item for item in by_question[choice]}
    expert = st.session_state.get("expert_key", "pakar1")
    revealed = store.reviews_complete(experiment["id"])
    for slot in slots:
        item = item_map[slot["method"]]
        title = method_label(slot["method"]) if revealed else f"Jawapan {slot['slot']}"
        st.markdown(f"**{title}**")
        if item.get("answer"):
            st.write(item["answer"])
        else:
            st.write("Tiada jawapan dijana untuk slot ini.")
        for quote in item["quotations"]:
            st.caption(f"{quote['record_id']}: {quote['quote']}")
        if item.get("answer"):
            correctness = st.selectbox(
                "Ketepatan jawapan",
                ["Belum dinilai", "Betul", "Separa", "Salah"],
                key=f"buta-{experiment['id']}-{choice}-{slot['slot']}-{expert}",
            )
            unsupported = st.checkbox(
                "Jawapan mengandungi dakwaan yang tidak disokong nota",
                key=f"sokong-{experiment['id']}-{choice}-{slot['slot']}-{expert}",
            )
            if st.button("Simpan penilaian jawapan", key=f"simpan-buta-{experiment['id']}-{choice}-{slot['slot']}-{expert}"):
                mapping = {"Betul": "betul", "Separa": "separa", "Salah": "salah"}
                if correctness not in mapping:
                    st.warning("Pilih Betul, Separa atau Salah. Belum dinilai tidak disimpan sebagai markah.")
                else:
                    store.save_answer_review(
                        experiment["id"],
                        choice,
                        expert,
                        slot["method"],
                        mapping[correctness],
                        unsupported,
                        True,
                    )
                    st.success("Penilaian jawapan disimpan tanpa mendedahkan nama kaedah.")
    if revealed:
        st.success("Kedua-dua pakar telah menilai. Nama kaedah kini dipaparkan.")
    else:
        st.caption("Nama kaedah kekal tersembunyi sehingga Pakar 1 dan Pakar 2 selesai menilai jawapan yang dijana.")
