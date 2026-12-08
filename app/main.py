"""FastAPI application for the legal analysis backend."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from app.corpus import list_entries, load_document
from app.decision import DecisionClient, DecisionServiceUnavailableError, KevHttpClient
from app.domain import AnalysisReport
from app.ingestion import fetch_url, ingest_plain_text, read_pdf_upload
from app.reporting import render_markdown_report
from app.service import analyse_document
from app.statute import ObligationKind, StatuteNode, StatuteTree, load_statute_tree
from app.store import AnalysisStore

load_dotenv()

DEFAULT_DB_PATH = Path("./legal_analysis.sqlite3")
DEFAULT_RETENTION_HOURS = 24


class URLAnalysisRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)


class TextAnalysisRequest(BaseModel):
    text: str = Field(min_length=1)
    title: str | None = Field(default=None, max_length=300)
    publisher: str | None = Field(default=None, max_length=300)


def _store_from_environment() -> AnalysisStore:
    db_path = Path(os.getenv("LEGAL_ANALYSIS_DB", str(DEFAULT_DB_PATH)))
    retention = int(os.getenv("ANALYSIS_RETENTION_HOURS", str(DEFAULT_RETENTION_HOURS)))
    return AnalysisStore(db_path, retention_hours=retention)


def create_app(
    store: AnalysisStore | None = None,
    decision_client: DecisionClient | None = None,
) -> FastAPI:
    """Build the app. Tests inject a temporary store and stub decision client."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.store = store or _store_from_environment()
        app.state.decision_client = decision_client or KevHttpClient.from_environment()
        app.state.store.purge_expired()
        yield

    app = FastAPI(
        title="Legal Analysis API",
        version="0.3.0",
        description=(
            "Evidence-preserving policy clause analysis and DPDP Act, 2023 statutory tree "
            "roll-up. Returns verbatim-anchored clauses, links, and non-conclusive review reports."
        ),
        lifespan=lifespan,
    )

    @app.exception_handler(DecisionServiceUnavailableError)
    async def decision_unavailable_handler(
        request: Request, exc: DecisionServiceUnavailableError
    ) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "legal-analysis-api"}

    @app.get("/v1/corpus", tags=["corpus"])
    def corpus_sources() -> list[dict[str, str]]:
        return [
            {
                "slug": entry.slug,
                "kind": entry.kind,
                "title": entry.title,
                "publisher": entry.publisher,
                "source_url": entry.source_url,
            }
            for entry in list_entries()
        ]

    @app.get("/v1/statutes/{slug}", response_model=StatuteTree, tags=["statutes"])
    def get_statute(slug: str) -> StatuteTree:
        try:
            return load_statute_tree(slug)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Unknown statute tree: {slug}") from exc

    @app.get("/v1/statutes/{slug}/leaves", response_model=list[StatuteNode], tags=["statutes"])
    def get_statute_leaves(
        slug: str,
        obligation_kind: ObligationKind | None = None,
    ) -> list[StatuteNode]:
        try:
            tree = load_statute_tree(slug)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Unknown statute tree: {slug}") from exc
        if obligation_kind is not None:
            return tree.leaves_by_obligation_kind(obligation_kind)
        return tree.mappable_leaves()

    @app.get("/v1/statutes/{slug}/nodes/{node_id:path}", response_model=StatuteNode, tags=["statutes"])
    def get_statute_node(slug: str, node_id: str) -> StatuteNode:
        try:
            tree = load_statute_tree(slug)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Unknown statute tree: {slug}") from exc
        node = tree.get_node(node_id)
        if node is None:
            raise HTTPException(status_code=404, detail=f"Unknown statute node: {node_id}")
        return node

    @app.post("/v1/analyses/corpus/{slug}", response_model=AnalysisReport, status_code=201, tags=["analyses"])
    def analyse_corpus(slug: str) -> AnalysisReport:
        document = load_document(slug)
        store_inst: AnalysisStore = app.state.store
        return analyse_document(
            document,
            decision_client=app.state.decision_client,
            store=store_inst,
            retention_hours=store_inst.retention_hours,
        )

    @app.post("/v1/analyses/url", response_model=AnalysisReport, status_code=201, tags=["analyses"])
    def analyse_url(request: URLAnalysisRequest) -> AnalysisReport:
        document = fetch_url(request.url)
        store_inst: AnalysisStore = app.state.store
        return analyse_document(
            document,
            decision_client=app.state.decision_client,
            store=store_inst,
            retention_hours=store_inst.retention_hours,
        )

    @app.post("/v1/analyses/pdf", response_model=AnalysisReport, status_code=201, tags=["analyses"])
    async def analyse_pdf(file: UploadFile = File(...)) -> AnalysisReport:
        document = await read_pdf_upload(file)
        store_inst: AnalysisStore = app.state.store
        return analyse_document(
            document,
            decision_client=app.state.decision_client,
            store=store_inst,
            retention_hours=store_inst.retention_hours,
        )

    @app.post("/v1/analyses/text", response_model=AnalysisReport, status_code=201, tags=["analyses"])
    def analyse_text(request: TextAnalysisRequest) -> AnalysisReport:
        document = ingest_plain_text(
            request.text,
            title=request.title,
            publisher=request.publisher,
        )
        store_inst: AnalysisStore = app.state.store
        return analyse_document(
            document,
            decision_client=app.state.decision_client,
            store=store_inst,
            retention_hours=store_inst.retention_hours,
        )

    @app.get("/v1/analyses/{analysis_id}", response_model=AnalysisReport, tags=["analyses"])
    def get_analysis(analysis_id: str) -> AnalysisReport:
        report = app.state.store.get(analysis_id)
        if report is None:
            raise HTTPException(status_code=404, detail="Analysis not found or expired")
        return report

    @app.get("/v1/analyses/{analysis_id}/markdown", response_class=PlainTextResponse, tags=["analyses"])
    def get_analysis_markdown(analysis_id: str) -> PlainTextResponse:
        report = app.state.store.get(analysis_id)
        if report is None:
            raise HTTPException(status_code=404, detail="Analysis not found or expired")
        return PlainTextResponse(
            content=render_markdown_report(report),
            media_type="text/markdown; charset=utf-8",
        )

    @app.delete("/v1/analyses/{analysis_id}", status_code=204, tags=["analyses"])
    def delete_analysis(analysis_id: str) -> None:
        if not app.state.store.delete(analysis_id):
            raise HTTPException(status_code=404, detail="Analysis not found")

    return app


app = create_app()
