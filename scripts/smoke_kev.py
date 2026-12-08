"""Smoke-test Stages 3 and 5 against a live Kev (/v1/systemone) server on real corpus policies.

Usage:
    # Start Kev in another terminal first:
    #   bash scripts/start_kev.sh
    uv run python scripts/smoke_kev.py --corpus zomato-privacy --max-sections 2
    uv run python scripts/smoke_kev.py --corpus zomato-privacy --max-sections 2 --skip-mapping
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
from app.domain import LeafCoverageStatus  # noqa: E402
from app.ingestion import IngestedDocument  # noqa: E402
from app.mapping import MappingConfig, map_clauses_to_statute  # noqa: E402
from app.statute import get_dpdp_tree  # noqa: E402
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
    parser = argparse.ArgumentParser(description="Smoke-test Stages 3 & 5 against a live Kev server")
    parser.add_argument("--corpus", default="zomato-privacy", help="Corpus slug to analyse")
    parser.add_argument(
        "--max-sections",
        type=int,
        default=2,
        help="Limit number of sections for a fast smoke test (0 = full document)",
    )
    parser.add_argument("--skip-mapping", action="store_true", help="Run Stage 3 only")
    parser.add_argument("--kev-url", help="Override KEV_BASE_URL")
    args = parser.parse_args()

    client = KevHttpClient(base_url=args.kev_url) if args.kev_url else KevHttpClient.from_environment()
    doc = load_document(args.corpus)
    structured = build_structure(doc)
    target = _slice_sections(structured, args.max_sections if args.max_sections > 0 else None)

    t0 = time.perf_counter()
    try:
        clauses = extract_clauses(target, client=client, config=ClauseConfig.from_environment())
    except DecisionServiceUnavailableError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print("Start Kev first with: bash scripts/start_kev.sh", file=sys.stderr)
        return 3
    t_stage3 = time.perf_counter() - t0
    bad_spans = sum(1 for c in clauses if not c.source_span.matches(doc.text))

    print(f"Corpus: {args.corpus} | kind={target.document_kind.value} | stage3={t_stage3:.2f}s")
    print(f"Clauses formed: {len(clauses)} | bad_spans={bad_spans} | scopes={count_by_scope(clauses)}")

    if args.skip_mapping:
        print("-" * 80)
        for clause in clauses[:10]:
            path = " > ".join(clause.source_span.section_path)
            preview = clause.source_span.quote.replace("\n", " ")[:140]
            print(
                f"{clause.clause_id} [{clause.scope.value} p={clause.scope_confidence:.2f}] "
                f"(units={clause.unit_count}) | {path}\n    {preview}..."
            )
        return 0 if bad_spans == 0 else 1

    t1 = time.perf_counter()
    tree = get_dpdp_tree()
    result = map_clauses_to_statute(
        clauses,
        tree,
        client,
        document_kind=target.document_kind,
        document_title=doc.title,
        config=MappingConfig.from_environment(),
    )
    t_stage5 = time.perf_counter() - t1

    print(
        f"Stage 5: elapsed={t_stage5:.2f}s | links={len(result.clause_links)} | "
        f"leaf_statuses={result.leaf_counts_by_status}"
    )
    print("-" * 80)
    matched = [a for a in result.leaf_assessments if a.status is not LeafCoverageStatus.NOT_FOUND]
    for item in matched[:15]:
        print(
            f"  {item.node_id:15} [{item.status.value:20} p={item.status_confidence:.2f}] "
            f"({item.obligation_kind}) clauses={item.matched_clause_ids}"
        )
    return 0 if bad_spans == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
