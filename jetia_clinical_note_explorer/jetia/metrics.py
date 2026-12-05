"""Metrics that stay blank when expert labels are missing.

Unassessed records stay 'Belum dinilai'. They are not counted as irrelevant,
and a missing label is never converted into a zero score.
"""

from __future__ import annotations

from jetia.llm import handles_unanswerable

K = 5


def precision_at_5(retrieved: list[str], relevant: set[str] | None) -> float | None:
    if relevant is None:
        return None
    top = list(retrieved)[:K]
    hits = sum(1 for record_id in top if record_id in relevant)
    return hits / K


def hit_at_5(retrieved: list[str], relevant: set[str] | None) -> float | None:
    if relevant is None:
        return None
    top = list(retrieved)[:K]
    return 1.0 if any(record_id in relevant for record_id in top) else 0.0


def recall_at_5(retrieved: list[str], relevant: set[str] | None, complete: bool) -> float | None:
    """Recall only when the expert certified the full relevant set."""
    if relevant is None or not complete:
        return None
    if len(relevant) == 0:
        return None
    top = set(list(retrieved)[:K])
    return len(top & relevant) / len(relevant)


def _macro(values: list[float | None]) -> tuple[float | None, int, int]:
    usable = [value for value in values if value is not None]
    missing = len(values) - len(usable)
    if not usable:
        return None, 0, missing
    return sum(usable) / len(usable), len(usable), missing


def retrieval_relevant_set(assessment: dict | None, judgements: dict[str, str]) -> set[str] | None:
    """Gold relevant ids, or None when the label set is not safe to score."""
    if not assessment or not assessment.get("submitted"):
        return None
    if assessment.get("answerable") != "ya":
        return None
    if not assessment.get("relevant_complete"):
        return None
    return {record_id for record_id, label in judgements.items() if label == "relevan"}


def question_retrieval_metrics(
    retrieved: list[str],
    assessment: dict | None,
    judgements: dict[str, str],
) -> dict:
    if not assessment or not assessment.get("submitted"):
        return {
            "precision_at_5": None,
            "hit_at_5": None,
            "recall_at_5": None,
            "sebab": "Belum dinilai",
        }
    if assessment.get("answerable") == "tidak":
        return {
            "precision_at_5": None,
            "hit_at_5": None,
            "recall_at_5": None,
            "sebab": "Soalan tidak boleh dijawab. Metrik carian tidak dikira sebagai sifar.",
        }
    if assessment.get("answerable") != "ya" or not assessment.get("relevant_complete"):
        return {
            "precision_at_5": None,
            "hit_at_5": None,
            "recall_at_5": None,
            "sebab": "Senarai rekod relevan belum lengkap. Metrik tidak dikira.",
        }
    relevant = retrieval_relevant_set(assessment, judgements)
    complete = bool(assessment.get("relevant_complete"))
    return {
        "precision_at_5": precision_at_5(retrieved, relevant),
        "hit_at_5": hit_at_5(retrieved, relevant),
        "recall_at_5": recall_at_5(retrieved, relevant, complete),
        "sebab": "",
    }


def correctness_value(label: str | None) -> float | None:
    if label == "betul":
        return 1.0
    if label == "separa":
        return 0.5
    if label == "salah":
        return 0.0
    return None


def summarize_experiment(rows: list[dict]) -> dict:
    """Macro-average only over rows whose metric is present.

    `rows` are per question and method. A missing metric stays out of the
    denominator. The result is None, not 0, when nothing can be scored.
    """
    by_method: dict[str, list[dict]] = {}
    for row in rows:
        by_method.setdefault(row["method"], []).append(row)
    methods = {}
    for method, items in by_method.items():
        precision, p_n, p_miss = _macro([item.get("precision_at_5") for item in items])
        hit, h_n, h_miss = _macro([item.get("hit_at_5") for item in items])
        recall, r_n, r_miss = _macro([item.get("recall_at_5") for item in items])
        correct_1, c1_n, c1_miss = _macro([item.get("ketepatan_pakar1") for item in items])
        correct_2, c2_n, c2_miss = _macro([item.get("ketepatan_pakar2") for item in items])
        correct_both, cb_n, cb_miss = _macro([item.get("ketepatan_kedua") for item in items])
        unsupported, u_n, u_miss = _macro([item.get("tidak_disokong") for item in items])
        unanswerable, a_n, a_miss = _macro([item.get("pengendalian_tidak_boleh_jawab") for item in items])
        times = [item["latency_ms"] for item in items if item.get("latency_ms") is not None]
        methods[method] = {
            "precision_at_5": precision,
            "precision_n": p_n,
            "precision_tidak_dikira": p_miss,
            "hit_at_5": hit,
            "hit_n": h_n,
            "hit_tidak_dikira": h_miss,
            "recall_at_5": recall,
            "recall_n": r_n,
            "recall_tidak_dikira": r_miss,
            "ketepatan_pakar1": correct_1,
            "ketepatan_pakar1_n": c1_n,
            "ketepatan_pakar1_tidak_dikira": c1_miss,
            "ketepatan_pakar2": correct_2,
            "ketepatan_pakar2_n": c2_n,
            "ketepatan_pakar2_tidak_dikira": c2_miss,
            "ketepatan_kedua": correct_both,
            "ketepatan_kedua_n": cb_n,
            "ketepatan_kedua_tidak_dikira": cb_miss,
            "kadar_tidak_disokong": unsupported,
            "kadar_tidak_disokong_n": u_n,
            "kadar_tidak_disokong_tidak_dikira": u_miss,
            "pengendalian_tidak_boleh_jawab": unanswerable,
            "pengendalian_n": a_n,
            "pengendalian_tidak_dikira": a_miss,
            "masa_ms_purata": (sum(times) / len(times)) if times else None,
            "bilangan_soalan": len(items),
            "ralat": sum(1 for item in items if item.get("error")),
        }
    return {"kaedah": methods}


def missing_as_zero(summary: dict) -> bool:
    """True when a metric with no scored questions was stored as a number instead of blank."""
    pairs = (
        ("precision_at_5", "precision_n"),
        ("hit_at_5", "hit_n"),
        ("recall_at_5", "recall_n"),
        ("ketepatan_pakar1", "ketepatan_pakar1_n"),
        ("ketepatan_pakar2", "ketepatan_pakar2_n"),
        ("ketepatan_kedua", "ketepatan_kedua_n"),
        ("kadar_tidak_disokong", "kadar_tidak_disokong_n"),
        ("pengendalian_tidak_boleh_jawab", "pengendalian_n"),
    )
    for method in summary.get("kaedah", {}).values():
        for value_key, n_key in pairs:
            if method.get(n_key, 0) == 0 and method.get(value_key) is not None:
                return True
    return False


def unanswerable_score(answer: str | None, assessment: dict | None) -> float | None:
    if not assessment or not assessment.get("submitted"):
        return None
    if assessment.get("answerable") != "tidak":
        return None
    handled = handles_unanswerable(answer)
    if handled is None:
        return None
    return 1.0 if handled else 0.0
