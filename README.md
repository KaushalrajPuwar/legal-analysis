# Legal Analysis

Evidence-preserving analysis of privacy policies and terms documents under India's
Digital Personal Data Protection Act, 2023.

The system ingests a policy supplied as a public URL, a PDF upload, pasted plain text,
or a curated corpus source; builds a publisher-agnostic section hierarchy; forms
verbatim-anchored logical clauses and tags their scope using a local System One
decision model (**Kev**); and returns an auditable report.

The corpus contains the DPDP Act 2023 and three real privacy policies: Google, Eternal
(formerly Zomato) and TikTok. See [`corpus/README.md`](corpus/README.md).

It deliberately does **not** issue legal verdicts. Indexing the DPDP Act into its
statutory leaf tree and mapping policy clauses onto DPDP provisions are the next
milestones; until they exist, every clause carries
`legal_mapping_status: "not_available"`.

## What is implemented

| Capability | Status |
|---|---|
| Stage 1 — URL (`trafilatura` + BeautifulSoup fallback, SSRF guarded), PDF (`PyMuPDF`), plain text, and corpus ingestion | Implemented |
| Stage 1 — Unified `\n\n` canonical text, `BlockKind`, `heading_level`, `effective_date` extraction | Implemented |
| Stage 2 — Universal stack-based `SectionNode` tree, `section_path` breadcrumbs, `DocumentKind` classification | Implemented |
| Stage 3 — Abbreviation-safe atomic unit splitter + Kev (`/v1/systemone`) clause formation & scope tagging | Implemented |
| Ephemeral analysis storage and expiry | Implemented, SQLite WAL |
| Report API (`corpus`, `url`, `pdf`, `text`, `get`, `delete`) & CLI | Implemented |
| DPDP Act 2023 statutory leaf tree (Sections 4–17) | Next |
| Bidirectional clause ↔ DPDP retrieval, linking & abstention | Planned |
| Tree roll-up, citizen impact summary & Frontend UI | Planned |
| OCR for scanned PDFs | Deferred |

## Quickstart

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

1. Copy `.env.example` to `.env` (defaults to `jaredpalmer/kev-0.8b` on port `8009`;
   swap `KEV_BASE_URL` / `KEV_RUN_ID` when moving to a lab GPU with `kev-4b` or `kev-9b`).
2. Start the local Kev decision-model server in one terminal:

```bash
bash scripts/start_kev.sh
```

3. Start the Legal Analysis API in another terminal:

```bash
uv sync
uv run uvicorn app.main:app --reload
```

Interactive API documentation is then at <http://127.0.0.1:8000/docs>.

List the corpus and analyse a real policy:

```bash
curl -s http://127.0.0.1:8000/v1/corpus

curl -s -X POST http://127.0.0.1:8000/v1/analyses/corpus/zomato-privacy
```

Run a fast Stage 3 smoke test against a live Kev server:

```bash
uv run python scripts/smoke_kev.py --corpus zomato-privacy --max-sections 3
```

Run the checks (offline — uses injected `StubDecisionClient`):

```bash
uv run pytest
uv run ruff check .
```

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Liveness |
| `GET` | `/v1/corpus` | List curated corpus sources |
| `POST` | `/v1/analyses/corpus/{slug}` | Analyse a corpus source |
| `POST` | `/v1/analyses/pdf` | Analyse an uploaded PDF |
| `POST` | `/v1/analyses/url` | Analyse a public policy URL |
| `POST` | `/v1/analyses/text` | Analyse pasted policy text or Markdown |
| `GET` | `/v1/analyses/{id}` | Retrieve a report |
| `DELETE` | `/v1/analyses/{id}` | Delete a report immediately |

Configuration (via `.env` or environment variables — see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `LEGAL_ANALYSIS_DB` | `./legal_analysis.sqlite3` | Analysis store path |
| `ANALYSIS_RETENTION_HOURS` | `24` | Report lifetime |
| `KEV_BASE_URL` | `http://127.0.0.1:8009` | Kev `/v1/systemone` server URL |
| `KEV_MODEL` | `kev-latest` | Model name sent to `/v1/systemone` |
| `KEV_RUN_ID` | `jaredpalmer/kev-0.8b` | Checkpoint loaded by `scripts/start_kev.sh` |
| `KEV_TIMEOUT_SECONDS` | `60` | HTTP timeout for Kev requests |
| `CLAUSE_MERGE_THRESHOLD` | `0.55` | Calibrated `P(continue_same_clause)` threshold |
| `CLAUSE_MAX_UNITS` | `8` | Upper bound on merged units per clause |
| `CLAUSE_WINDOW_UNITS` | `12` | Sliding window size for Pass 3A boundary calls |

## Pipeline

```text
URL, PDF, plain text or corpus source
   |
   v
Stage 1 (ingestion)   canonical text + typed DocumentBlocks (block_kind, heading_level, offsets)
   |
   v
Stage 2 (structure)   nested SectionNode tree + section_path breadcrumbs + DocumentKind
   |
   v
Stage 3 (clauses)     abbreviation-safe atomic units -> Kev Pass 3A (clause boundaries)
                      -> Kev Pass 3B (scope: applicable | definition | foreign | boilerplate)
   |
   v
report                verbatim-checked (text[start:end] == quote), persisted, 24h expiry
```

## Layout

```text
app/
  domain.py       clause, span, metadata and report models
  security.py     SSRF URL validation
  ingestion.py    URL (trafilatura + BS4), PDF (PyMuPDF) and plain-text ingestion
  corpus.py       curated corpus loader
  structure.py    Stage 2 SectionNode tree and DocumentKind classification
  decision.py     Kev (/v1/systemone) HTTP client and test stub
  clauses.py      Stage 3 atomic unit splitter, Pass 3A clause formation, Pass 3B scope
  service.py      pipeline composition, span invariant gate, optional persistence
  store.py        SQLite WAL store with retention
  main.py         FastAPI application factory (returns 503 if Kev is unavailable)
  cli.py          local analysis command
corpus/           DPDP Act 2023 and three real privacy policies, with indices
scripts/          corpus builder, Kev launcher and live smoke test
tests/            ingestion, fetch, security, structure, decision, clauses, store, API, CLI
```
