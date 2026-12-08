"""Smoke-test Stage 3 against a live Kev (/v1/systemone) server on real corpus policies.

Usage:
    # Start Kev in another terminal first:
    #   bash scripts/start_kev.sh
    uv run python scripts/smoke_kev.py --corpus zomato-privacy --max-sections 3
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.clauses import ClauseConfig, count_by_scope, extract_clauses  # noqa: E402
from app.corpus import load_document  # noqa: E402
from app.decision import DecisionServiceUnavailableError, KevHttpClient  # noqa: E402
from app.structure import StructuredDocument, build_structure  # noqa: E402

load_dotenv()


def _slice_sections(structured: StructuredDocument, max_sections: int | None) -> StructuredDocument:
    if max_sections is None or max_sections <= 0:
        return structured
    kept_blocks = []
    kept_paths: dict[int, tuple[str, ...]] = {}
    seen_sections: set[tuple[str, ...]] = set()
    for idx, block in enumerate(structured.document.blocks):
        path = structured.block_paths.get(idx, ())
        if not block.is_heading:
            seen_sections.add(path)
        if len(seen_sections) > max_sections:
            break
        kept_paths[len(kept_blocks)] = path
        kept_blocks.append(block)
    doc = structured.document
    from app.ingestion import IngestedDocument

    sliced_doc = IngestedDocument(
        text=doc.text,
        blocks=kept_blocks,
        source_type=doc.source_type,
        source_url=doc.source_url,
        retrieved_at=doc.retrieved_at,
        title=doc.title,
        publisher=doc.publisher,
        effective_date=doc.effective_date,
        content_sha256=doc.content_sha256,
        page_count=doc.page_count,
        warnings=doc.warnings,
    )
    return StructuredDocument(
        document=sliced_doc,
        document_kind=structured.document_kind,
        sections=structured.sections[:max_sections],
        block_paths=kept_paths,
        warnings=structured.warnings,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke-test Stage 3 against a live Kev server")
    parser.add_argument("--corpus", default="zomato-privacy", help="Corpus slug to analyse")
    parser.add_argument(
        "--max-sections",
        type=int,
        default=3,
        help="Limit number of sections for a fast smoke test (0 = full document)",
    )
    parser.add_argument("--kev-url", help="Override KEV_BASE_URL")
    args = parser.parse_args()

    client = KevHttpClient(base_url=args.kev_url) if args.kev_url else KevHttpClient.from_environment()
    doc = load_document(args.corpus)
    structured = build_structure(doc)
    target = _slice_sections(structured, args.max_sections if args.max_sections > 0 else None)

    started = time.perf_counter()
    try:
        clauses = extract_clauses(target, client=client, config=ClauseConfig.from_environment())
    except DecisionServiceUnavailableError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print("Start Kev first with: bash scripts/start_kev.sh", file=sys.stderr)
        return 3

    elapsed = time.perf_counter() - started
    bad_spans = sum(1 for c in clauses if not c.source_span.matches(doc.text))

    print(f"Corpus: {args.corpus} | kind={target.document_kind.value} | elapsed={elapsed:.2f}s")
    print(f"Clauses formed: {len(clauses)} | bad_spans={bad_spans} | scopes={count_by_scope(clauses)}")
    print("-" * 80)
    for clause in clauses[:10]:
        path = " > ".join(clause.source_span.section_path)
        preview = clause.source_span.quote.replace("\n", " ")[:140]
        print(
            f"{clause.clause_id} [{clause.scope.value} p={clause.scope_confidence:.2f}] "
            f"(units={clause.unit_count}, merges={clause.merge_confidences}) "
            f"| {path}\n    {preview}..."
        )
    return 0 if bad_spans == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
