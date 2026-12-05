"""SQLite store for datasets, reviews and experiment history."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from jetia.timefmt import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
    id INTEGER PRIMARY KEY,
    version TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    created_at TEXT NOT NULL,
    source_label TEXT,
    sheet_name TEXT,
    text_column TEXT,
    count_raw INTEGER,
    count_kept INTEGER,
    count_excluded INTEGER,
    pii_review_acknowledged INTEGER DEFAULT 0,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS records (
    dataset_id INTEGER NOT NULL,
    record_id TEXT NOT NULL,
    source_file TEXT,
    source_sheet TEXT,
    source_row INTEGER,
    original_text TEXT NOT NULL,
    search_text TEXT NOT NULL,
    pii_flags TEXT,
    index_allowed INTEGER NOT NULL,
    PRIMARY KEY (dataset_id, record_id)
);
CREATE TABLE IF NOT EXISTS cleaning_log (
    id INTEGER PRIMARY KEY,
    dataset_id INTEGER NOT NULL,
    source_row INTEGER,
    action TEXT,
    detail TEXT,
    accepted_exclusion INTEGER,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS dictionaries (
    id INTEGER PRIMARY KEY,
    version TEXT UNIQUE NOT NULL,
    source_kind TEXT NOT NULL,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dictionary_entries (
    id INTEGER PRIMARY KEY,
    dictionary_id INTEGER NOT NULL,
    variant TEXT NOT NULL,
    canonical TEXT NOT NULL,
    approved INTEGER NOT NULL,
    note TEXT
);
CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY,
    source_kind TEXT NOT NULL,
    set_name TEXT NOT NULL,
    qcode TEXT NOT NULL,
    group_id TEXT,
    text TEXT NOT NULL,
    status TEXT NOT NULL,
    origin TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (source_kind, set_name, qcode)
);
CREATE TABLE IF NOT EXISTS assessments (
    question_id INTEGER NOT NULL,
    expert TEXT NOT NULL,
    relevant_complete INTEGER NOT NULL DEFAULT 0,
    reference_answer TEXT,
    supporting_quotes TEXT,
    answerable TEXT,
    submitted INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT,
    PRIMARY KEY (question_id, expert)
);
CREATE TABLE IF NOT EXISTS judgements (
    question_id INTEGER NOT NULL,
    expert TEXT NOT NULL,
    record_id TEXT NOT NULL,
    label TEXT NOT NULL,
    PRIMARY KEY (question_id, expert, record_id)
);
CREATE TABLE IF NOT EXISTS experiments (
    id INTEGER PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    set_name TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    dataset_id INTEGER,
    dataset_version TEXT,
    question_fingerprint TEXT,
    question_ids TEXT,
    methods TEXT,
    embed_model TEXT,
    embed_revision TEXT,
    dictionary_version TEXT,
    dictionary_snapshot TEXT,
    llm_model TEXT,
    llm_prompt_template TEXT,
    llm_settings TEXT,
    lexical_settings TEXT,
    index_build_json TEXT,
    frozen INTEGER NOT NULL DEFAULT 0,
    status TEXT,
    created_at TEXT NOT NULL,
    n_errors INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS experiment_items (
    id INTEGER PRIMARY KEY,
    experiment_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    question_text TEXT NOT NULL,
    method TEXT NOT NULL,
    retrieved_ids TEXT,
    scores TEXT,
    quotations TEXT,
    prompt TEXT,
    answer TEXT,
    latency_ms REAL,
    error TEXT,
    llm_used INTEGER,
    llm_error TEXT,
    citation_warning TEXT
);
CREATE TABLE IF NOT EXISTS blind_slots (
    experiment_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    slot INTEGER NOT NULL,
    method TEXT NOT NULL,
    PRIMARY KEY (experiment_id, question_id, slot)
);
CREATE TABLE IF NOT EXISTS answer_reviews (
    experiment_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    expert TEXT NOT NULL,
    method TEXT NOT NULL,
    correctness TEXT,
    unsupported INTEGER,
    submitted INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT,
    PRIMARY KEY (experiment_id, question_id, expert, method)
);
CREATE TABLE IF NOT EXISTS import_drafts (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    source_label TEXT,
    sheet_name TEXT,
    text_column TEXT,
    source_kind TEXT,
    has_header INTEGER,
    payload_json TEXT,
    status TEXT
);
CREATE TABLE IF NOT EXISTS app_state (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def _dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _loads(value, default):
    if not value:
        return default
    return json.loads(value)


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def _all(self, sql: str, params: tuple = ()) -> list[dict]:
        return [dict(row) for row in self.conn.execute(sql, params).fetchall()]

    def _one(self, sql: str, params: tuple = ()) -> dict | None:
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def set_state(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO app_state(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self.conn.commit()

    def get_state(self, key: str, default: str = "") -> str:
        row = self._one("SELECT value FROM app_state WHERE key = ?", (key,))
        return row["value"] if row else default

    def save_dataset(
        self,
        *,
        version: str,
        name: str,
        source_kind: str,
        source_label: str,
        sheet_name: str,
        text_column: str,
        count_raw: int,
        records: list[dict],
        log_rows: list[dict],
        pii_review_acknowledged: bool,
        notes: str = "",
    ) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO datasets (
                version, name, source_kind, created_at, source_label, sheet_name,
                text_column, count_raw, count_kept, count_excluded,
                pii_review_acknowledged, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                version,
                name,
                source_kind,
                now_iso(),
                source_label,
                sheet_name,
                text_column,
                count_raw,
                len(records),
                count_raw - len(records),
                1 if pii_review_acknowledged else 0,
                notes,
            ),
        )
        dataset_id = int(cur.lastrowid)
        self.conn.executemany(
            """
            INSERT INTO records (
                dataset_id, record_id, source_file, source_sheet, source_row,
                original_text, search_text, pii_flags, index_allowed
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    dataset_id,
                    row["record_id"],
                    row.get("source_file", ""),
                    row.get("source_sheet", ""),
                    row.get("source_row"),
                    row["original_text"],
                    row["search_text"],
                    _dumps(row.get("pii_flags") or []),
                    1 if row.get("index_allowed") else 0,
                )
                for row in records
            ],
        )
        self.conn.executemany(
            """
            INSERT INTO cleaning_log (
                dataset_id, source_row, action, detail, accepted_exclusion, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    dataset_id,
                    row.get("source_row"),
                    row.get("action", ""),
                    row.get("detail", ""),
                    1 if row.get("accepted_exclusion") else 0,
                    now_iso(),
                )
                for row in log_rows
            ],
        )
        self.conn.commit()
        return dataset_id

    def list_datasets(self, source_kind: str | None = None) -> list[dict]:
        if source_kind:
            return self._all(
                "SELECT * FROM datasets WHERE source_kind = ? ORDER BY id DESC",
                (source_kind,),
            )
        return self._all("SELECT * FROM datasets ORDER BY id DESC")

    def get_dataset(self, dataset_id: int) -> dict | None:
        return self._one("SELECT * FROM datasets WHERE id = ?", (dataset_id,))

    def dataset_by_version(self, version: str) -> dict | None:
        return self._one("SELECT * FROM datasets WHERE version = ?", (version,))

    def records(self, dataset_id: int, *, index_only: bool = False) -> list[dict]:
        sql = "SELECT * FROM records WHERE dataset_id = ?"
        if index_only:
            sql += " AND index_allowed = 1"
        sql += " ORDER BY source_row"
        rows = self._all(sql, (dataset_id,))
        for row in rows:
            row["pii_flags"] = _loads(row["pii_flags"], [])
        return rows

    def cleaning_log(self, dataset_id: int) -> list[dict]:
        return self._all(
            "SELECT * FROM cleaning_log WHERE dataset_id = ? ORDER BY source_row, id",
            (dataset_id,),
        )

    def save_draft(self, payload: dict) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO import_drafts (
                created_at, updated_at, source_label, sheet_name, text_column,
                source_kind, has_header, payload_json, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'terbuka')
            """,
            (
                now_iso(),
                now_iso(),
                payload.get("source_label", ""),
                payload.get("sheet_name", ""),
                payload.get("text_column", ""),
                payload.get("source_kind", "penyelidikan"),
                1 if payload.get("has_header", True) else 0,
                _dumps(payload.get("rows", [])),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def latest_draft(self) -> dict | None:
        row = self._one(
            "SELECT * FROM import_drafts WHERE status = 'terbuka' ORDER BY id DESC LIMIT 1"
        )
        if not row:
            return None
        row["rows"] = _loads(row["payload_json"], [])
        return row

    def close_draft(self, draft_id: int) -> None:
        self.conn.execute(
            "UPDATE import_drafts SET status = 'diimport', updated_at = ? WHERE id = ?",
            (now_iso(), draft_id),
        )
        self.conn.commit()

    def save_dictionary(self, *, source_kind: str, name: str, version: str, entries: list[dict]) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO dictionaries (version, source_kind, name, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (version, source_kind, name, now_iso()),
        )
        dictionary_id = int(cur.lastrowid)
        self.conn.executemany(
            """
            INSERT INTO dictionary_entries (dictionary_id, variant, canonical, approved, note)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    dictionary_id,
                    entry["variant"],
                    entry["canonical"],
                    1 if entry.get("approved") else 0,
                    entry.get("note", ""),
                )
                for entry in entries
            ],
        )
        self.conn.commit()
        return dictionary_id

    def latest_dictionary(self, source_kind: str) -> dict | None:
        row = self._one(
            "SELECT * FROM dictionaries WHERE source_kind = ? ORDER BY id DESC LIMIT 1",
            (source_kind,),
        )
        if not row:
            return None
        row["entries"] = self.dictionary_entries(row["id"])
        return row

    def dictionary_by_version(self, version: str) -> dict | None:
        row = self._one("SELECT * FROM dictionaries WHERE version = ?", (version,))
        if not row:
            return None
        row["entries"] = self.dictionary_entries(row["id"])
        return row

    def dictionary_entries(self, dictionary_id: int) -> list[dict]:
        return self._all(
            "SELECT variant, canonical, approved, note FROM dictionary_entries WHERE dictionary_id = ? ORDER BY id",
            (dictionary_id,),
        )

    def approved_pairs(self, source_kind: str) -> tuple[str, list[tuple[str, str]]]:
        row = self.latest_dictionary(source_kind)
        if not row:
            return "", []
        pairs = [
            (entry["variant"], entry["canonical"])
            for entry in row["entries"]
            if entry["approved"]
        ]
        return row["version"], pairs

    def add_question(self, **fields) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO questions (
                source_kind, set_name, qcode, group_id, text, status, origin, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fields["source_kind"],
                fields["set_name"],
                fields["qcode"],
                fields.get("group_id") or "",
                fields["text"],
                fields.get("status", "draf"),
                fields.get("origin", "manusia"),
                now_iso(),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def update_question(self, question_id: int, **fields) -> None:
        allowed = {"text", "status", "group_id", "set_name", "qcode"}
        parts = []
        values = []
        for key, value in fields.items():
            if key in allowed:
                parts.append(f"{key} = ?")
                values.append(value)
        if not parts:
            return
        values.append(question_id)
        self.conn.execute(f"UPDATE questions SET {', '.join(parts)} WHERE id = ?", values)
        self.conn.commit()

    def list_questions(self, source_kind: str, set_name: str | None = None, status: str | None = None) -> list[dict]:
        sql = "SELECT * FROM questions WHERE source_kind = ?"
        params: list = [source_kind]
        if set_name:
            sql += " AND set_name = ?"
            params.append(set_name)
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY set_name, qcode"
        return self._all(sql, tuple(params))

    def get_question(self, question_id: int) -> dict | None:
        return self._one("SELECT * FROM questions WHERE id = ?", (question_id,))

    def save_assessment(self, question_id: int, expert: str, *, submitted: bool, relevant_complete: bool, reference_answer: str, supporting_quotes: list[dict], answerable: str, judgements: dict[str, str]) -> None:
        self.conn.execute(
            """
            INSERT INTO assessments (
                question_id, expert, relevant_complete, reference_answer,
                supporting_quotes, answerable, submitted, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(question_id, expert) DO UPDATE SET
                relevant_complete = excluded.relevant_complete,
                reference_answer = excluded.reference_answer,
                supporting_quotes = excluded.supporting_quotes,
                answerable = excluded.answerable,
                submitted = excluded.submitted,
                updated_at = excluded.updated_at
            """,
            (
                question_id,
                expert,
                1 if relevant_complete else 0,
                reference_answer,
                _dumps(supporting_quotes),
                answerable,
                1 if submitted else 0,
                now_iso(),
            ),
        )
        self.conn.execute(
            "DELETE FROM judgements WHERE question_id = ? AND expert = ?",
            (question_id, expert),
        )
        self.conn.executemany(
            """
            INSERT INTO judgements (question_id, expert, record_id, label)
            VALUES (?, ?, ?, ?)
            """,
            [
                (question_id, expert, record_id, label)
                for record_id, label in judgements.items()
                if label in {"relevan", "tidak_relevan"}
            ],
        )
        self.conn.commit()

    def get_assessment(self, question_id: int, expert: str) -> dict | None:
        row = self._one(
            "SELECT * FROM assessments WHERE question_id = ? AND expert = ?",
            (question_id, expert),
        )
        if not row:
            return None
        row["supporting_quotes"] = _loads(row["supporting_quotes"], [])
        return row

    def judgements_map(self, question_id: int, expert: str) -> dict[str, str]:
        rows = self._all(
            "SELECT record_id, label FROM judgements WHERE question_id = ? AND expert = ?",
            (question_id, expert),
        )
        return {row["record_id"]: row["label"] for row in rows}

    def both_experts_submitted(self, question_id: int) -> bool:
        rows = self._all(
            """
            SELECT expert, submitted FROM assessments
            WHERE question_id = ? AND expert IN ('pakar1', 'pakar2')
            """,
            (question_id,),
        )
        found = {row["expert"]: row["submitted"] for row in rows}
        return bool(found.get("pakar1") and found.get("pakar2"))

    def create_experiment(self, fields: dict) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO experiments (
                code, set_name, source_kind, dataset_id, dataset_version,
                question_fingerprint, question_ids, methods, embed_model,
                embed_revision, dictionary_version, dictionary_snapshot,
                llm_model, llm_prompt_template, llm_settings, lexical_settings,
                index_build_json, frozen, status, created_at, n_errors
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fields["code"],
                fields["set_name"],
                fields["source_kind"],
                fields["dataset_id"],
                fields["dataset_version"],
                fields["question_fingerprint"],
                _dumps(fields["question_ids"]),
                _dumps(fields["methods"]),
                fields.get("embed_model", ""),
                fields.get("embed_revision", ""),
                fields.get("dictionary_version", ""),
                _dumps(fields.get("dictionary_snapshot") or []),
                fields.get("llm_model", ""),
                fields.get("llm_prompt_template", ""),
                _dumps(fields.get("llm_settings") or {}),
                _dumps(fields.get("lexical_settings") or {}),
                _dumps(fields.get("index_build") or {}),
                1 if fields.get("frozen") else 0,
                fields.get("status", "selesai"),
                now_iso(),
                fields.get("n_errors", 0),
            ),
        )
        experiment_id = int(cur.lastrowid)
        self.conn.commit()
        return experiment_id

    def add_item(self, experiment_id: int, item: dict) -> None:
        self.conn.execute(
            """
            INSERT INTO experiment_items (
                experiment_id, question_id, question_text, method, retrieved_ids,
                scores, quotations, prompt, answer, latency_ms, error, llm_used,
                llm_error, citation_warning
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                experiment_id,
                item["question_id"],
                item["question_text"],
                item["method"],
                _dumps(item.get("retrieved_ids") or []),
                _dumps(item.get("scores") or []),
                _dumps(item.get("quotations") or []),
                item.get("prompt"),
                item.get("answer"),
                item.get("latency_ms"),
                item.get("error"),
                1 if item.get("llm_used") else 0,
                item.get("llm_error"),
                item.get("citation_warning"),
            ),
        )
        self.conn.commit()

    def add_slots(self, experiment_id: int, question_id: int, methods_in_order: list[str]) -> None:
        self.conn.executemany(
            """
            INSERT INTO blind_slots (experiment_id, question_id, slot, method)
            VALUES (?, ?, ?, ?)
            """,
            [(experiment_id, question_id, slot, method) for slot, method in enumerate(methods_in_order, start=1)],
        )
        self.conn.commit()

    def slots(self, experiment_id: int, question_id: int) -> list[dict]:
        return self._all(
            """
            SELECT slot, method FROM blind_slots
            WHERE experiment_id = ? AND question_id = ?
            ORDER BY slot
            """,
            (experiment_id, question_id),
        )

    def list_experiments(self, source_kind: str | None = None, set_name: str | None = None) -> list[dict]:
        sql = "SELECT * FROM experiments WHERE 1 = 1"
        params: list = []
        if source_kind:
            sql += " AND source_kind = ?"
            params.append(source_kind)
        if set_name:
            sql += " AND set_name = ?"
            params.append(set_name)
        sql += " ORDER BY id DESC"
        rows = self._all(sql, tuple(params))
        for row in rows:
            row["methods"] = _loads(row["methods"], [])
            row["question_ids"] = _loads(row["question_ids"], [])
            row["llm_settings"] = _loads(row["llm_settings"], {})
            row["dictionary_snapshot"] = _loads(row["dictionary_snapshot"], [])
            row["index_build"] = _loads(row["index_build_json"], {})
            row["lexical_settings"] = _loads(row["lexical_settings"], {})
        return rows

    def get_experiment(self, experiment_id: int) -> dict | None:
        rows = [row for row in self.list_experiments() if row["id"] == experiment_id]
        return rows[0] if rows else None

    def items(self, experiment_id: int) -> list[dict]:
        rows = self._all(
            """
            SELECT * FROM experiment_items
            WHERE experiment_id = ?
            ORDER BY question_id, method
            """,
            (experiment_id,),
        )
        for row in rows:
            row["retrieved_ids"] = _loads(row["retrieved_ids"], [])
            row["scores"] = _loads(row["scores"], [])
            row["quotations"] = _loads(row["quotations"], [])
        return rows

    def save_answer_review(self, experiment_id: int, question_id: int, expert: str, method: str, correctness: str, unsupported: bool, submitted: bool) -> None:
        self.conn.execute(
            """
            INSERT INTO answer_reviews (
                experiment_id, question_id, expert, method, correctness,
                unsupported, submitted, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(experiment_id, question_id, expert, method) DO UPDATE SET
                correctness = excluded.correctness,
                unsupported = excluded.unsupported,
                submitted = excluded.submitted,
                updated_at = excluded.updated_at
            """,
            (
                experiment_id,
                question_id,
                expert,
                method,
                correctness,
                1 if unsupported else 0,
                1 if submitted else 0,
                now_iso(),
            ),
        )
        self.conn.commit()

    def answer_reviews(self, experiment_id: int) -> list[dict]:
        return self._all(
            "SELECT * FROM answer_reviews WHERE experiment_id = ?",
            (experiment_id,),
        )

    def reviews_complete(self, experiment_id: int) -> bool:
        items = self.items(experiment_id)
        needed = {
            (item["question_id"], item["method"])
            for item in items
            if item.get("answer")
        }
        if not needed:
            return False
        reviews = self.answer_reviews(experiment_id)
        for expert in ("pakar1", "pakar2"):
            got = {
                (row["question_id"], row["method"])
                for row in reviews
                if row["expert"] == expert and row["submitted"]
            }
            if not needed <= got:
                return False
        return True

    def delete_demo(self) -> None:
        demo_questions = self._all("SELECT id FROM questions WHERE source_kind = 'demonstrasi'")
        qids = [row["id"] for row in demo_questions]
        demo_experiments = self._all("SELECT id FROM experiments WHERE source_kind = 'demonstrasi'")
        eids = [row["id"] for row in demo_experiments]
        if eids:
            marks = ",".join("?" for _ in eids)
            self.conn.execute(f"DELETE FROM answer_reviews WHERE experiment_id IN ({marks})", eids)
            self.conn.execute(f"DELETE FROM blind_slots WHERE experiment_id IN ({marks})", eids)
            self.conn.execute(f"DELETE FROM experiment_items WHERE experiment_id IN ({marks})", eids)
            self.conn.execute(f"DELETE FROM experiments WHERE id IN ({marks})", eids)
        if qids:
            marks = ",".join("?" for _ in qids)
            self.conn.execute(f"DELETE FROM judgements WHERE question_id IN ({marks})", qids)
            self.conn.execute(f"DELETE FROM assessments WHERE question_id IN ({marks})", qids)
            self.conn.execute(f"DELETE FROM questions WHERE id IN ({marks})", qids)
        datasets = self._all("SELECT id FROM datasets WHERE source_kind = 'demonstrasi'")
        dids = [row["id"] for row in datasets]
        if dids:
            marks = ",".join("?" for _ in dids)
            self.conn.execute(f"DELETE FROM cleaning_log WHERE dataset_id IN ({marks})", dids)
            self.conn.execute(f"DELETE FROM records WHERE dataset_id IN ({marks})", dids)
            self.conn.execute(f"DELETE FROM datasets WHERE id IN ({marks})", dids)
        self.conn.execute("DELETE FROM dictionaries WHERE source_kind = 'demonstrasi'")
        # dictionary entries become orphaned; remove them
        self.conn.execute(
            """
            DELETE FROM dictionary_entries
            WHERE dictionary_id NOT IN (SELECT id FROM dictionaries)
            """
        )
        self.conn.commit()
