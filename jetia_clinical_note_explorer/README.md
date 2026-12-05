# JETIA Clinical Note Explorer

Local research prototype for searching short clinical notes in Bahasa Melayu. It retrieves text that is already in the file. It does not invent a diagnosis, a treatment, or a patient outcome.

Search works without a language model. A local [Ollama](https://ollama.com) connection can optionally draft an answer from the retrieved notes only. If Ollama is not running, search still works and the app does not fill in a pretend answer.

Demonstration data and demonstration scores stay separate from research data. Old LDA, K-Means, TF-IDF and Silhouette files are listed as historical material. They are not results of this application. A Silhouette score is not a measure of clinical accuracy.

## Launch

From this folder:

```bash
cd jetia_clinical_note_explorer
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Then open the local address Streamlit prints (usually `http://localhost:8501`).

Python 3.11 or 3.12 is expected. On an Intel Mac, install the CPU build of PyTorch first if `pip install -r requirements.txt` cannot find a wheel:

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
```

The first semantic search downloads `paraphrase-multilingual-MiniLM-L12-v2` into the local Hugging Face cache. You can download it before opening the app:

```bash
python -m jetia.download_model
```

No clinical text is sent to download the model. Copy `config.example.toml` to `config.toml` only if you want to change the Ollama model name or the generation settings.

## Which file to upload

Upload the JETIA ZIP. Inside it, the source file is `JETIA/Dokumen Medis/Rekam Medis.xlsx`, sheet `Lembar1`. That sheet has one column. Each cell mixes a name, a date, age, an address and the complaint, separated by `|`. The app proposes a clinical extract and asks you to review it before saving.

Do not use these as the note source:

- the notebooks in `JETIA/Aplication/` (they are not executed)
- `JETIA/Hasil Analisis/` (LDA, K-Means, TF-IDF and Silhouette). Those are old outputs. A Silhouette score is not clinical accuracy
- the two PNG diagrams

You can also place the ZIP or the extracted folder in `inbox/`. On the Data page, click **Imbas fail**. Choose the workbook, the sheet, and the column that holds the clinical text. The app shows a preview before anything is saved.

If one cell mixes a name, an address and a note, review the separated clinical text before you save. Identical sentences in two rows stay as two records. The app does not treat them as the same patient.

## First three actions

For your own file:

1. **Muat naik** the ZIP or Excel, or click **Imbas fail** after placing it in `inbox/`.
2. Choose the file, sheet and note column, then click **Semak pembersihan**.
3. Accept or reject each proposed exclusion, then click **Sahkan dan simpan dataset**.

To learn the screens before the real file is ready, click **Muat data demonstrasi** instead. That set is synthetic and is stored as `demonstrasi`, not as research.

## What needs an expert, and what needs Ollama

These steps need a person:

- approving dictionary entries for method C
- approving questions, including any AI draft
- marking relevant records, the reference answer, the supporting quotation, and whether the question can be answered
- the agreed final assessment after both experts have submitted
- blinded answer scores (method names stay hidden until both experts finish)

These steps need a local Ollama server:

- **Jana jawapan tempatan dengan Ollama** on Cari nota
- **Cadang soalan draf dengan Ollama** on Semakan pakar

Retrieval, the comparison of search methods, and the report all run without Ollama. The report says **Belum ada keputusan yang disahkan** until a research run has the expert labels required for each metric. Missing labels are left blank. They are not turned into zero.

## Checks

```bash
python -m jetia.checks
```

The checks cover table headings entering the dataset, missing or duplicate record IDs, negation, expert labels leaking into retrieval, missing labels treated as zero, and metric calculation plus export.

## Pages

1. **Data** — inspect files, preview, clean, save a version and a cleaning log.
2. **Cari nota** — TF-IDF (words or character n-grams), multilingual semantic search, and semantic search plus an approved dictionary.
3. **Semakan pakar** — DEV, TEST and EXTERNAL questions. Pakar 1 and Pakar 2 do not see each other's answers until both have submitted.
4. **Uji dan bandingkan** — **Jalankan Perbandingan** runs the selected methods on the same approved questions. A TEST run freezes the dataset version, question text, dictionary, model, prompt and settings.
5. **Laporan** — tables and charts from saved runs only, plus CSV, Excel and a Markdown report.

Scores on the search page are search scores (cosine similarity), not clinical accuracy. Processing time is computer time. It is not evidence that staff time was saved.

## Privacy

Records stay in `var/jetia.sqlite` on this computer. That folder is gitignored. Possible identity numbers, phone numbers, emails and address lines are flagged for review. The automatic flags do not guarantee anonymisation. Unreviewed identity numbers left inside the clinical text are not indexed. The app refuses to send notes to an Ollama server that is not on localhost.

## Configuration

`config.example.toml` sets the embedding model, the top-five cutoff, and the local Ollama URL, model, temperature and length. The same prompt template and the same generation settings are used for every method in a run.
