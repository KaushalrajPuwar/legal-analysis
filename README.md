# Legal Analysis

Evidence-preserving analysis of privacy policies and terms documents under India's
Digital Personal Data Protection Act, 2023.

The system ingests a policy supplied as a public URL, a PDF upload, pasted plain text,
or a curated corpus source; builds a publisher-agnostic section hierarchy; forms
verbatim-anchored logical clauses and tags their scope using a local System One
decision model (**Kev**); and returns an auditable report.

The corpus contains the DPDP Act 2023 and three real privacy policies: Google, Eternal
(formerly Zomato) and TikTok. See [`corpus/README.md`](corpus/README.md).

It deliberately does **not** issue legal verdicts. The DPDP Act 2023 is indexed into a
verbatim-anchored statutory leaf tree (`corpus/legal/dpdp-act-2023/structure/statute_tree.json`),
Stage 5 pins applicable policy clauses many-to-many onto DPDP leaves with calibrated
evidence-backed assessments, and Stage 6 rolls those assessments up by obligation polarity
and official Parliament Schedule penalty caps into both JSON (`ReportRollup`) and
citizen-readable Markdown reports.

## What is implemented

| Capability | Status |
|---|---|
| Stage 1 — URL (`trafilatura` + BeautifulSoup fallback, SSRF guarded), PDF (`PyMuPDF`), plain text, and corpus ingestion | Implemented |
| Stage 1 — Unified `\n\n` canonical text, `BlockKind`, `heading_level`, `effective_date` extraction | Implemented |
| Stage 2 — Universal stack-based `SectionNode` tree, `section_path` breadcrumbs, `DocumentKind` classification | Implemented |
| Stage 3 — Abbreviation-safe atomic unit splitter + Kev (`/v1/systemone`) clause formation & scope tagging | Implemented |
| Stage 4 — Official DPDP Act 2023 Gazette PDF extractor & statutory AST tree (44 titles, 62 mappable leaves, 28 Sec 2 definitions, 196 cross-refs, Sec 40 rules links, Schedule penalties) | Implemented |
| Stage 5 — Hierarchical Tree Descent (5A section routing → 5B prefix-cached leaf pinning) + 5C leaf-centric verification & posture assessment | Implemented |
| Stage 6 — Deterministic polarity-separated tree roll-up (Chapters II–IV), Schedule-weighted `review_highlights`, and Markdown report renderer | Implemented |
| Ephemeral analysis storage and expiry | Implemented, SQLite WAL |
| Report & Statute API (`corpus`, `statutes`, `url`, `pdf`, `text`, `get`, `markdown`, `delete`) & CLI (`--format json\|markdown`) | Implemented |
| Evaluation harness & Citizen Frontend UI | Next |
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

Start the web workbench (React 19 + TypeScript + Vite + Tailwind CSS v4) in a separate terminal:

```bash
cd frontend
pnpm install
pnpm dev
```

The UI is served at <http://localhost:5173> and proxies `/v1` and `/health` to `http://127.0.0.1:8000`. The standalone DPDP Act 2023 tree (`/statute`) works immediately even if Kev is stopped.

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
| `GET` | `/v1/system/status` | API health, Kev reachability, and loaded statute metadata |
| `GET` | `/v1/corpus` | List curated corpus sources (with scope notes) |
| `GET` | `/v1/statutes/{slug}` | Retrieve a full verified statutory tree (`dpdp-act-2023`) |
| `GET` | `/v1/statutes/{slug}/leaves` | List mappable statutory leaves (filterable by `obligation_kind`) |
| `GET` | `/v1/statutes/{slug}/nodes/{node_id}` | Retrieve a single statutory provision node by canonical ID |
| `POST` | `/v1/analyses/corpus/{slug}` | Analyse a corpus source synchronously |
| `POST` | `/v1/analyses/pdf` | Analyse an uploaded PDF synchronously |
| `POST` | `/v1/analyses/url` | Analyse a public policy URL synchronously |
| `POST` | `/v1/analyses/text` | Analyse pasted policy text or Markdown synchronously |
| `POST` | `/v1/jobs/{corpus\|url\|pdf\|text}` | Start an async analysis job with Stage 1–6 progress tracking |
| `GET` | `/v1/jobs/{job_id}` | Poll live Stage 1–6 progress and resulting `analysis_id` |
| `GET` | `/v1/analyses` | List recent non-expired analysis summaries |
| `GET` | `/v1/analyses/{id}` | Retrieve a report (JSON with `rollup`) |
| `GET` | `/v1/analyses/{id}/markdown` | Retrieve a citizen-readable Markdown report |
| `DELETE` | `/v1/analyses/{id}` | Delete a report immediately |

Configuration (via `.env` or environment variables — see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `LEGAL_ANALYSIS_DB` | `./legal_analysis.sqlite3` | Analysis store path |
| `ANALYSIS_RETENTION_HOURS` | `24` | Report lifetime |
| `CORS_ORIGINS` | `http://localhost:5173,...` | Comma-separated allowed browser origins |
| `KEV_BASE_URL` | `http://127.0.0.1:8009` | Kev `/v1/systemone` server URL |
| `KEV_MODEL` | `kev-latest` | Model name sent to `/v1/systemone` |
| `KEV_RUN_ID` | `jaredpalmer/kev-0.8b` | Checkpoint loaded by `scripts/start_kev.sh` |
| `KEV_TIMEOUT_SECONDS` | `60` | HTTP timeout for Kev requests |
| `CLAUSE_MERGE_THRESHOLD` | `0.55` | Calibrated `P(continue_same_clause)` threshold |
| `CLAUSE_MAX_UNITS` | `8` | Upper bound on merged units per clause |
| `CLAUSE_WINDOW_UNITS` | `12` | Sliding window size for Pass 3A boundary calls |
| `MAP_SECTION_THRESHOLD` | `0.40` | Stage 5A coarse DPDP section routing threshold |
| `MAP_LEAF_THRESHOLD` | `0.40` | Stage 5B leaf pinning threshold |
| `MAP_VERIFY_THRESHOLD` | `0.45` | Stage 5C leaf-centric clause verification threshold |
| `MAP_ABSTAIN_THRESHOLD` | `0.35` | Stage 5C minimum confidence before forcing `unclear_abstain` |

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
Stage 5 (mapping)     Pass 5A (14 DPDP sections) -> Pass 5B (prefix-cached leaf pinning)
                      -> Pass 5C (leaf-centric verification + coverage posture across 62 Stage 4 leaves)
   |
   v
Stage 6 (reporting)   polarity-separated Chapters II-IV tree roll-up + Schedule-weighted highlights
                      -> verbatim-checked JSON report & deterministic Markdown renderer (24h TTL)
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
  statute.py      Stage 4 Gazette PDF extractor, DPDP Act 2023 AST tree, enrichment & loader
  mapping.py      Stage 5 hierarchical tree descent (5A/5B) & leaf-centric assessment (5C)
  reporting.py    Stage 6 statutory tree roll-up, Schedule highlights & Markdown renderer
  service.py      pipeline composition, span + link integrity gates, optional persistence
  store.py        SQLite WAL store with retention
  main.py         FastAPI application factory (returns 503 if Kev is unavailable)
  cli.py          local analysis command
corpus/           DPDP Act 2023 and three real privacy policies, with indices
scripts/          corpus builder, Kev launcher and live smoke test
tests/            ingestion, fetch, security, structure, decision, clauses, store, API, CLI
```
