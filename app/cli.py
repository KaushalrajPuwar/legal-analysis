"""Command-line entry point for analysing a corpus source, a local PDF, plain text or a URL.

Usage:
    python -m app.cli --corpus zomato-privacy
    python -m app.cli --corpus dpdp-act-2023 --no-store
    python -m app.cli policy.pdf
    python -m app.cli --text policy.md --no-store
    python -m app.cli --url https://example.com/privacy
    python -m app.cli --list-corpus
    python -m app.cli --statute-leaves
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from app.corpus import list_entries, load_document
from app.decision import DecisionClient, DecisionServiceUnavailableError, KevHttpClient
from app.ingestion import fetch_url, ingest_pdf_bytes, ingest_plain_text
from app.reporting import render_markdown_report
from app.service import analyse_document
from app.statute import DPDP_SLUG, load_statute_tree
from app.store import AnalysisStore

load_dotenv()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Analyse a policy document")
    parser.add_argument("source", nargs="?", help="Path to a PDF/text file, or a URL when --url is set")
    parser.add_argument("--url", action="store_true", help="Treat the source as a public URL")
    parser.add_argument("--text", action="store_true", help="Treat the source path as a plain-text or Markdown file")
    parser.add_argument("--corpus", metavar="SLUG", help="Analyse a curated corpus source by slug")
    parser.add_argument("--list-corpus", action="store_true", help="List corpus sources and exit")
    parser.add_argument(
        "--statute-leaves",
        action="store_true",
        help="List mappable DPDP Act 2023 statutory leaves with obligation kind and Schedule penalty",
    )
    parser.add_argument("--kev-url", help="Override KEV_BASE_URL for the Kev decision server")
    parser.add_argument(
        "--skip-mapping",
        action="store_true",
        help="Run Stages 1-3 only and skip Stage 5 DPDP statutory mapping",
    )
    parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="Output format for analysis reports (default: json)",
    )
    parser.add_argument("--db", default="./legal_analysis.sqlite3", help="Analysis store path")
    parser.add_argument("--no-store", action="store_true", help="Analyse without persisting the report")
    return parser


def main(
    argv: list[str] | None = None,
    decision_client: DecisionClient | None = None,
) -> int:
    args = _parser().parse_args(argv)

    if args.list_corpus:
        for entry in list_entries():
            print(f"{entry.slug:20} {entry.kind:9} {entry.title}")
        return 0

    if args.statute_leaves:
        tree = load_statute_tree(DPDP_SLUG)
        for leaf in tree.mappable_leaves():
            penalty = (
                f"INR {leaf.schedule_penalty.max_penalty_inr:,}"
                if leaf.schedule_penalty and leaf.schedule_penalty.max_penalty_inr is not None
                else "-"
            )
            rules_tag = "rules" if leaf.depends_on_rules else "-"
            print(f"{leaf.node_id:16} {leaf.obligation_kind.value:32} {rules_tag:5} {penalty:18} {leaf.citation}")
        return 0

    if args.corpus:
        document = load_document(args.corpus)
    elif args.url:
        if not args.source:
            print("--url requires a URL argument", file=sys.stderr)
            return 2
        document = fetch_url(args.source)
    elif args.text:
        if not args.source:
            print("--text requires a file path argument", file=sys.stderr)
            return 2
        path = Path(args.source)
        if not path.is_file():
            print(f"No such file: {path}", file=sys.stderr)
            return 2
        document = ingest_plain_text(path.read_text(encoding="utf-8"), title=path.name)
    else:
        if not args.source:
            print("A PDF path, --url, --text or --corpus is required", file=sys.stderr)
            return 2
        path = Path(args.source)
        if not path.is_file():
            print(f"No such file: {path}", file=sys.stderr)
            return 2
        document = ingest_pdf_bytes(path.read_bytes(), path.name)

    client = decision_client
    if client is None:
        if args.kev_url:
            client = KevHttpClient(base_url=args.kev_url)
        else:
            client = KevHttpClient.from_environment()

    store = None if args.no_store else AnalysisStore(Path(args.db))
    try:
        report = analyse_document(
            document,
            decision_client=client,
            store=store,
            retention_hours=store.retention_hours if store else 24,
            enable_statutory_mapping=not args.skip_mapping,
        )
    except DecisionServiceUnavailableError as exc:
        print(str(exc), file=sys.stderr)
        return 3

    if args.format == "markdown":
        print(render_markdown_report(report))
    else:
        print(json.dumps(json.loads(report.model_dump_json()), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
