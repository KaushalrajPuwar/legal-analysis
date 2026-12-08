# Legal Analysis: Architecture and Implementation Record

Status: **Stages 1–6 backend pipeline implemented and verified** (112 tests passing, 93% coverage across `app/`, `ruff` clean).

This document is the current architectural reference for the DPDP Act, 2023 policy analysis backend.

---

## 1. Overview

### What this system is
An **evidence-first** backend that analyses a company's privacy policy or terms document (URL, PDF upload, plain text/Markdown, or curated corpus entry) against **India's Digital Personal Data Protection (DPDP) Act, 2023**.

Every policy clause and every statutory provision is anchored to an exact verbatim character span (`text[start:end] == quote`). Instead of inventing an intermediate taxonomy or issuing legal verdicts, the system maps policy clauses **many-to-many** directly onto Parliament's own DPDP Act statutory tree and rolls evidence up by obligation polarity and official Schedule penalty weights.

### Non-negotiable invariants
1. **Verbatim source spans:** Every `PolicyClause.source_span` resolves verbatim in `document.text` (`_assert_spans_resolve`), and every `StatuteNode` in `statute_tree.json` resolves verbatim in `dpdp-act-2023/text/content.md` (`verify_spans`).
2. **Referential integrity:** Every `ClauseStatuteLink` and `StatuteLeafAssessment` is checked against existing `clause_id`s and `mappable_leaf_ids` before returning or storing (`_assert_mapping_integrity`).
3. **No legal verdicts:** No compliance score, `"compliant"`, or `"non-compliant"` field exists anywhere in the schema or rendered Markdown (enforced by tests).
4. **Honest abstention & polarity separation:** `"not_found_in_document"` never means `"violated"`, low-confidence decisions abstain (`unclear_abstain`), and permissive exemptions (`Sec 7, 16, 17`) or conditional Significant Data Fiduciary obligations (`Sec 10`) are never mixed into mandatory Data Fiduciary obligations (`30` leaves).
5. **Ephemeral by default:** Stored reports expire in 24 hours (SQLite WAL), purge on startup, and support immediate `DELETE`.

---

## 2. System Architecture

![System Architecture](diagrams/architecture.png)

*Editable source: [`docs/diagrams/architecture.mmd`](diagrams/architecture.mmd).*

### The 6 Implemented Stages

| Stage | Module(s) | Engine | Input → Output |
|---|---|---|---|
| **Stage 1: Ingestion & Security** | `app/ingestion.py`, `app/security.py`, `app/corpus.py` | Deterministic (`trafilatura`, BeautifulSoup, `PyMuPDF`) | URL/PDF/Text/Corpus → `IngestedDocument` (`\n\n` canonical text, typed `DocumentBlock`s with `block_kind`, `heading_level`, `effective_date`, exact offsets, SSRF guard) |
| **Stage 2: Structure & Kind** | `app/structure.py` | Deterministic (publisher-agnostic stack parser) | `IngestedDocument` → `StructuredDocument` (nested `SectionNode` tree, `section_path` breadcrumbs, `DocumentKind`) |
| **Stage 3: Clause Formation & Scope** | `app/clauses.py`, `app/decision.py` | Abbreviation-safe splitter + **Kev** (`/v1/systemone`) | `StructuredDocument` → `list[PolicyClause]` (Pass 3A windowed `noul` boundary merging + verbatim slicing; Pass 3B 4-way `choice` scope tagging) |
| **Stage 4: Official DPDP Statutory Tree** | `app/statute.py`, `scripts/build_corpus.py` | Deterministic (Gazette PDF line geometry + parliamentary AST) | `dpdp-act-2023.pdf` → spotless `content.md` + `statute_tree.json` (9 chapters, 44 resolved titles, 366 nodes, 62 mappable leaves, 28 Sec 2 definitions, 196 cross-refs, Sec 40(2) rules back-links, 7 Schedule penalties) |
| **Stage 5: Clause ↔ DPDP Leaf Mapping** | `app/mapping.py`, `app/decision.py` | **Kev** Hierarchical Tree Descent + PrefixCache | `list[PolicyClause]` + `StatuteTree` → `ClauseStatuteLink`s + 62 `StatuteLeafAssessment`s (5A 14-section router → 5B prefix-cached leaf pinning → 5C leaf-centric verification & posture) |
| **Stage 6: Tree Roll-Up & Reporting** | `app/reporting.py`, `app/service.py` | Deterministic (zero LLM) | Stage 5 records + `StatuteTree` → `ReportRollup` (Chapters II–IV roll-up, 4 polarity buckets, Schedule-weighted `review_highlights`) + citizen-readable Markdown renderer |

---

## 3. Why Hierarchical Tree Descent + Kev (Key Design Decisions)

- **Zero invented middleman taxonomy:** Early prototypes classified sentences into 7 hand-crafted regex buckets (`data_collection`, `data_sharing`, etc.) with arbitrary High/Medium/Low severity rules. That created a lossy middleman and brittle keyword heuristics. We replaced it with **one fixed tree (the DPDP Act 2023 itself)** and **official Parliament Schedule weights** (`₹250 Cr` Sec 8(5), `₹200 Cr` Sec 8(6) & Sec 9, `₹150 Cr` Sec 10, `₹50 Cr` residual mandatory, `₹10,000` Sec 15).
- **Single decision model, zero vector DB:** The DPDP Act 2023 has only **14 Chapters II–IV sections** and **62 mappable leaves** (~6,400 tokens total). Real policies suffer a severe lexical vocabulary chasm against Indian statutory phrasing (e.g., Zomato never uses `"child"`, `"erasure"`, `"Data Fiduciary"`, or `"Data Principal"`, instead writing `"minor"`, `"delete"`, `"we"`, `"you"`). Using **Kev** (`jaredpalmer/kev-0.8b` locally on Apple Silicon MLX; swappable via `.env` to `kev-4b`/`kev-9b` on a lab GPU) eliminates PostgreSQL/`pgvector`, separate embedding models, and cross-encoder rerankers while solving the vocabulary gap semantically in single-pass forward evaluations.
- **PrefixCache & Leaf-Centric Verification (Pass 5A → 5B → 5C):**
  - Pass 5A scores all 14 DPDP sections in 1 packed `noul` call per applicable clause.
  - Pass 5B sends the **identical clause `state`** (hitting Kev's KV `PrefixCache`) to score only leaves inside triggered sections.
  - Pass 5C flips to **leaf level**, combining all candidate policy clauses pinned to a leaf alongside the full statutory `resolved_text`, attached `Explanation`, Section 2 definitions (e.g., `child = under 18`), and resolved cross-references to prune false positives (`verify_i`) and assign a non-conclusive posture (`addressed`, `partially_addressed`, `potential_conflict`, or `unclear_abstain`).
- **Deterministic Stages 4 & 6:** Both the statutory AST (Stage 4) and tree roll-up / Markdown renderer (Stage 6) are 100% deterministic — zero randomness, zero latency overhead, and zero hallucinated prose.

---

## 4. Data Contracts (UML)

![UML Domain Model](diagrams/uml-model.png)

*Editable source: [`docs/diagrams/uml-model.mmd`](diagrams/uml-model.mmd).*

### Stage 6 Polarity Buckets & Section Roll-Up Precedence
All 62 mappable leaves across Chapters II–IV are partitioned cleanly into 4 buckets:
- `mandatory_fiduciary_obligation` (**30** leaves) — core Data Fiduciary obligations & Data Principal rights
- `conditional_sdf_obligation` (**3** leaves) — Section 10(2)(a)–(c), applicable only if notified as a Significant Data Fiduciary
- `permissive_ground_or_exemption` (**24** leaves) — Sections 5(2), 6(5)/(7), 7(a)–(i), 8(8), 11(2), 16(1)–(2), 17(1)–(2)
- `user_duty` (**5** leaves) — Section 15(a)–(e)

Section roll-up rules:
- For mandatory/SDF sections: any `potential_conflict` → `potential_conflict`; all `addressed` → `addressed`; all `not_found_in_document` → `not_found_in_document`; only `unclear_abstain` (+ not found) → `unclear_abstain`; mixed → `partially_addressed`.
- For purely permissive (`Sec 7, 16, 17`) or user-duty (`Sec 15`) sections: `potential_conflict` if conflicted, otherwise `referenced` (≥ 1 leaf matched) or `not_referenced` (0 matched).

---

## 5. API & CLI Surface

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Liveness check |
| `GET` | `/v1/corpus` | List curated corpus sources |
| `GET` | `/v1/statutes/{slug}` | Full verified `StatuteTree` (`dpdp-act-2023`) |
| `GET` | `/v1/statutes/{slug}/leaves` | Mappable statutory leaves (filterable by `obligation_kind`) |
| `GET` | `/v1/statutes/{slug}/nodes/{node_id}` | Single statutory node by canonical ID |
| `POST` | `/v1/analyses/corpus/{slug}` | Run Stages 1–6 on a curated corpus entry |
| `POST` | `/v1/analyses/pdf` | Run Stages 1–6 on an uploaded PDF (≤ 12 MB, ≤ 250 pages) |
| `POST` | `/v1/analyses/url` | Run Stages 1–6 on an SSRF-validated public URL |
| `POST` | `/v1/analyses/text` | Run Stages 1–6 on plain text or Markdown |
| `GET` | `/v1/analyses/{analysis_id}` | Fetch stored JSON `AnalysisReport` |
| `GET` | `/v1/analyses/{analysis_id}/markdown` | Render stored report as citizen-readable `text/markdown` |
| `DELETE` | `/v1/analyses/{analysis_id}` | Delete stored analysis immediately |

CLI (`app/cli.py`): supports `--corpus`, `--url`, `--text`, PDF path, `--list-corpus`, `--statute-leaves`, `--skip-mapping`, `--format json|markdown`, `--kev-url`, `--no-store`.

---

## 6. Security, Privacy & Configuration

- **URL SSRF guard (`app/security.py`):** allows only `http`/`https`, ports `80`/`443`, rejects embedded credentials, rejects local/private/link-local IPs before connect and re-checks connected peer IPs across redirects (max 4 redirects, 12 MB streaming cap, 15s timeout).
- **PDF guardrails (`app/ingestion.py`):** checks MIME type, `%PDF-` magic bytes, 12 MB limit, 250-page limit; warns on pages with no embedded text instead of fabricating OCR.
- **Configuration (`.env.example`):** `LEGAL_ANALYSIS_DB`, `ANALYSIS_RETENTION_HOURS`, `KEV_BASE_URL`, `KEV_MODEL`, `KEV_RUN_ID`, `KEV_TIMEOUT_SECONDS`, Stage 3 thresholds (`CLAUSE_*`), and Stage 5 thresholds (`MAP_*`).

---

## 7. File Map & Verification

| File | Responsibility |
|---|---|
| `app/domain.py` | Strict Pydantic schemas for clauses, links, leaf assessments, roll-up, and reports |
| `app/security.py` | Public HTTP URL validation & SSRF defence |
| `app/ingestion.py` | URL (`trafilatura` + BS4), PDF (`PyMuPDF`), and plain-text canonical ingestion |
| `app/corpus.py` | Curated corpus loader & provenance warning propagation |
| `app/structure.py` | Stage 2 nested `SectionNode` tree, `section_path` breadcrumbs, `DocumentKind` |
| `app/decision.py` | `DecisionClient` protocol, `KevHttpClient`, `StubDecisionClient` |
| `app/clauses.py` | Stage 3 atomic unit splitter, Pass 3A boundary grouping, Pass 3B scope tagging |
| `app/statute.py` | Stage 4 Gazette PDF geometry extractor, DPDP Act 2023 AST, enrichment & loader |
| `app/mapping.py` | Stage 5 hierarchical tree descent (5A/5B) & leaf-centric assessment (5C) |
| `app/reporting.py` | Stage 6 polarity roll-up, Schedule-weighted `review_highlights`, Markdown renderer |
| `app/service.py` | End-to-end orchestration, verbatim span & referential link integrity gates |
| `app/store.py` | Ephemeral SQLite WAL store with expiry & purge |
| `app/main.py` | FastAPI application factory (`503` when Kev unreachable) |
| `app/cli.py` | CLI entry point (JSON and Markdown output) |
| `scripts/build_corpus.py` | Deterministic offline corpus & `statute_tree.json` builder |
| `scripts/start_kev.sh` | Local Kev MLX/GPU sidecar launcher reading `.env` |
| `scripts/smoke_kev.py` | Live Stages 3 & 5 smoke runner against real corpus policies |

### Known Limitations & Next Milestones
1. **Model checkpoint calibration:** Local development uses `jaredpalmer/kev-0.8b` (8 GB Apple Silicon); switching `.env` to `kev-4b` or `kev-9b` on a lab GPU sharpens calibration and multi-clause conflict precision with zero code changes.
2. **Notified DPDP Rules (Section 40):** Operational timelines, notice formats, and parental-consent verification rules deferred to Section 40 are flagged via `depends_on_rules` + `rule_authority_ids` and ready to attach once notified rules are added to `corpus/legal/`.
3. **Evaluation harness & Frontend UI:** Next milestones after the 6-stage backend are labelled accuracy evaluation on real policies and the citizen-facing frontend UI.
4. **OCR & Indian languages:** Scanned PDFs emit warnings rather than OCR; English policies are supported first.
