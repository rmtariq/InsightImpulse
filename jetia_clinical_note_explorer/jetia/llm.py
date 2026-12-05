"""Optional local generation through Ollama. Search never depends on this."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from urllib.parse import urlparse

PROMPT_TEMPLATE = """Anda pembantu carian nota klinikal.
Jawab hanya menggunakan nota yang disenaraikan.
Jangan cipta diagnosis, rawatan atau hasil pesakit.
Setiap rekod ialah pesakit yang berbeza. Jangan gabungkan rekod.
Nyatakan ID rekod dan petikan sokongan daripada nota tersebut.
Jika nota tidak menyokong jawapan, tulis tepat ayat ini dan tiada ayat lain:
Maklumat tidak mencukupi

Soalan:
{question}

Nota:
{notes}
"""

INSUFFICIENT = "Maklumat tidak mencukupi"


def is_local_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def build_prompt(question: str, passages: list[tuple[str, str]]) -> str:
    blocks = []
    for record_id, quote in passages:
        blocks.append(f"Rekod {record_id} (pesakit berasingan):\n\"{quote}\"")
    notes = "\n\n".join(blocks) if blocks else "(tiada nota ditemui)"
    return PROMPT_TEMPLATE.format(question=question.strip(), notes=notes)


def find_label_leak(
    prompt: str,
    reference_answers: list[str],
    question: str,
    quotations: list[str],
) -> str | None:
    """Return the leaked reference if a gold answer slipped into the prompt."""
    haystack = prompt.casefold()
    allowed = "\n".join([PROMPT_TEMPLATE, question, *quotations]).casefold()
    for reference in reference_answers:
        ref = (reference or "").strip()
        if len(ref) < 40:
            continue
        folded = ref.casefold()
        if folded in {"maklumat tidak mencukupi", "maklumat tidak mencukupi."}:
            continue
        if folded in allowed:
            continue
        if folded in haystack:
            return ref
    return None


def ollama_available(base_url: str, timeout: float = 3.0) -> tuple[bool, str]:
    if not is_local_url(base_url):
        return False, "Hanya sambungan Ollama pada komputer ini dibenarkan."
    url = base_url.rstrip("/") + "/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        names = [item.get("name", "") for item in payload.get("models", [])]
        if names:
            return True, "Ollama tempatan bersedia. Model: " + ", ".join(names)
        return True, "Ollama tempatan bersedia, tetapi tiada model dimuat turun."
    except Exception as exc:  # noqa: BLE001 — show the connection failure to the user
        return (
            False,
            "Ollama tidak dapat dihubungi "
            f"({exc}). Carian masih tersedia. Aplikasi ini tidak menghasilkan jawapan tiruan.",
        )


def generate(
    *,
    base_url: str,
    model: str,
    prompt: str,
    temperature: float,
    num_predict: int,
    timeout: float,
    allow_remote: bool = False,
) -> tuple[str | None, str | None]:
    """Return (answer, error). On failure the answer is None — never a fake answer."""
    if not is_local_url(base_url) and not allow_remote:
        return (
            None,
            "Sambungan jauh ditolak. Nota klinikal tidak dihantar ke perkhidmatan luar. "
            "Carian masih tersedia.",
        )
    if not is_local_url(base_url) and allow_remote:
        return (
            None,
            "Prototip ini tidak menghantar nota ke perkhidmatan luar walaupun tetapan "
            "jauh dihidupkan. Gunakan Ollama pada localhost.",
        )
    url = base_url.rstrip("/") + "/api/generate"
    body = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": temperature, "num_predict": num_predict},
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        return (
            None,
            "Ollama tidak dapat dihubungi "
            f"({exc}). Carian masih tersedia. Aplikasi ini tidak menghasilkan jawapan tiruan.",
        )
    except Exception as exc:  # noqa: BLE001
        return None, f"Permintaan Ollama gagal ({exc}). Jawapan tiruan tidak diisi."
    text = str(payload.get("response") or "").strip()
    if not text:
        return None, "Ollama memulangkan jawapan kosong. Jawapan tiruan tidak diisi."
    return text, None


def handles_unanswerable(answer: str | None) -> bool | None:
    """Whether a generated answer correctly refuses an unanswerable question.

    None means generation did not run, which is not scored as a failure.
    """
    if answer is None or not str(answer).strip():
        return None
    text = " ".join(str(answer).strip().split())
    folded = text.casefold().rstrip(".")
    if folded == INSUFFICIENT.casefold():
        return True
    return False
