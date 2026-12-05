"""Run every selected method on the same questions. Labels stay out of retrieval."""

from __future__ import annotations

import hashlib
import random
import re

from jetia.llm import PROMPT_TEMPLATE, build_prompt, find_label_leak, generate
from jetia.search import METHOD_LABELS, LexicalIndex, SemanticIndex
from jetia.timefmt import stamp_myt

JET_ID_RE = re.compile(r"JET-[0-9A-F]{10}")


def question_fingerprint(questions: list[dict]) -> str:
    payload = "\n".join(
        f"{row['id']}|{row['qcode']}|{row['status']}|{row['text']}" for row in questions
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _citation_warning(answer: str | None, retrieved_ids: list[str]) -> str:
    if not answer:
        return ""
    cited = JET_ID_RE.findall(answer)
    unknown = sorted({item for item in cited if item not in set(retrieved_ids)})
    if unknown:
        return "Jawapan menyebut ID yang tiada dalam hasil carian: " + ", ".join(unknown)
    return ""


def run_comparison(
    store,
    *,
    dataset: dict,
    questions: list[dict],
    methods: list[str],
    encoder=None,
    dictionary_version: str = "",
    dictionary_entries: list[tuple[str, str]] | None = None,
    llm_enabled: bool = False,
    llm_model: str = "",
    llm_settings: dict | None = None,
    generate_fn=None,
) -> dict:
    """Freeze the settings used for this run and save every result, including failures.

    Reference answers and expert labels are not passed to the index or the prompt.
    They are read only as a guard that aborts a prompt if a gold answer leaked in.
    """
    if not methods:
        raise ValueError("Pilih sekurang-kurangnya satu kaedah.")
    approved = [row for row in questions if row["status"] == "diluluskan"]
    if not approved:
        raise ValueError("Tiada soalan diluluskan dalam set ini.")
    records = store.records(dataset["id"], index_only=True)
    entries = list(dictionary_entries or [])
    settings = dict(llm_settings or {})
    lexical: dict[str, LexicalIndex] = {}
    semantic: dict[str, SemanticIndex] = {}
    index_build: dict[str, dict] = {}
    embed_revision = ""
    if "lexical_word" in methods:
        lexical["lexical_word"] = LexicalIndex(records, "word")
    if "lexical_char" in methods:
        lexical["lexical_char"] = LexicalIndex(records, "char")
    for key in ("lexical_word", "lexical_char"):
        if key in lexical:
            index_build[key] = {"bina_ms": round(lexical[key].build_ms, 3), "ralat": lexical[key].error}
    if "semantic" in methods or "semantic_dict" in methods:
        if encoder is None:
            raise ValueError("Model semantik tidak disediakan.")
        embed_revision = getattr(encoder, "revision", "") or getattr(encoder, "name", "")
        if "semantic" in methods:
            semantic["semantic"] = SemanticIndex(records, encoder, entries=None)
        if "semantic_dict" in methods:
            semantic["semantic_dict"] = SemanticIndex(records, encoder, entries=entries)
        for key, index in semantic.items():
            index_build[key] = {"bina_ms": round(index.build_ms, 3), "ralat": index.error}

    code = f"{dataset['source_kind']}-{questions[0]['set_name']}-{stamp_myt()}"
    experiment_id = store.create_experiment(
        {
            "code": code,
            "set_name": questions[0]["set_name"],
            "source_kind": dataset["source_kind"],
            "dataset_id": dataset["id"],
            "dataset_version": dataset["version"],
            "question_fingerprint": question_fingerprint(approved),
            "question_ids": [row["id"] for row in approved],
            "methods": methods,
            "embed_model": getattr(encoder, "name", "") if encoder else "",
            "embed_revision": embed_revision,
            "dictionary_version": dictionary_version if "semantic_dict" in methods else "",
            "dictionary_snapshot": [
                {"variant": variant, "canonical": canonical} for variant, canonical in entries
            ]
            if "semantic_dict" in methods
            else [],
            "llm_model": llm_model if llm_enabled else "",
            "llm_prompt_template": PROMPT_TEMPLATE if llm_enabled else "",
            "llm_settings": settings if llm_enabled else {},
            "lexical_settings": {
                "lexical_word": "tfidf perkataan ngram 1-2",
                "lexical_char": "tfidf char_wb ngram 3-5",
            },
            "index_build": index_build,
            "frozen": questions[0]["set_name"] == "TEST",
            "status": "selesai",
            "n_errors": 0,
        }
    )

    rng = random.Random(experiment_id)
    errors = 0
    for question in approved:
        order = list(methods)
        rng.shuffle(order)
        store.add_slots(experiment_id, question["id"], order)
        for method in methods:
            item = _run_one(
                store,
                question,
                method,
                lexical,
                semantic,
                llm_enabled,
                llm_model,
                settings,
                generate_fn,
            )
            if item.get("error") or item.get("llm_error"):
                errors += 1
            store.add_item(experiment_id, item)
    store.conn.execute(
        "UPDATE experiments SET n_errors = ? WHERE id = ?",
        (errors, experiment_id),
    )
    store.conn.commit()
    return store.get_experiment(experiment_id)


def _run_one(store, question, method, lexical, semantic, llm_enabled, llm_model, settings, generate_fn) -> dict:
    retrieved_ids: list[str] = []
    scores: list[float] = []
    quotations: list[dict] = []
    error = ""
    latency = 0.0
    try:
        if method in lexical:
            index = lexical[method]
            if index.error:
                error = index.error
                hits = []
            else:
                hits, latency = index.search(question["text"], k=5)
        elif method in semantic:
            index = semantic[method]
            if index.error:
                error = index.error
                hits = []
            else:
                hits, latency = index.search(question["text"], k=5)
        else:
            hits = []
            error = f"Kaedah tidak dikenali: {method}"
        retrieved_ids = [hit.record_id for hit in hits]
        scores = [round(hit.score, 6) for hit in hits]
        quotations = [{"record_id": hit.record_id, "quote": hit.original_text} for hit in hits]
    except Exception as exc:  # noqa: BLE001
        error = str(exc)

    prompt = None
    answer = None
    llm_error = None
    llm_used = False
    if llm_enabled and not error:
        passages = [(row["record_id"], row["quote"]) for row in quotations]
        prompt = build_prompt(question["text"], passages)
        assessment = store.get_assessment(question["id"], "dipersetujui")
        references = []
        if assessment and assessment.get("reference_answer"):
            references.append(assessment["reference_answer"])
        leaked = find_label_leak(
            prompt,
            references,
            question["text"],
            [row["quote"] for row in quotations],
        )
        if leaked:
            error = "Perlindungan: jawapan rujukan tersalah masuk ke prom. Permintaan dihentikan."
            prompt = None
        else:
            llm_used = True
            caller = generate_fn or generate
            try:
                answer, llm_error = caller(
                    base_url=settings.get("base_url", ""),
                    model=llm_model,
                    prompt=prompt,
                    temperature=float(settings.get("temperature", 0.0)),
                    num_predict=int(settings.get("num_predict", 400)),
                    timeout=float(settings.get("timeout", 120)),
                    allow_remote=bool(settings.get("allow_remote", False)),
                )
            except Exception as exc:  # noqa: BLE001
                answer, llm_error = None, f"Permintaan gagal ({exc}). Jawapan tiruan tidak diisi."
            if llm_error:
                answer = None
    warning = _citation_warning(answer, retrieved_ids)
    return {
        "question_id": question["id"],
        "question_text": question["text"],
        "method": method,
        "retrieved_ids": retrieved_ids,
        "scores": scores,
        "quotations": quotations,
        "prompt": prompt,
        "answer": answer,
        "latency_ms": round(latency, 3),
        "error": error,
        "llm_used": llm_used,
        "llm_error": llm_error,
        "citation_warning": warning,
    }


def method_label(method: str) -> str:
    return METHOD_LABELS.get(method, method)
