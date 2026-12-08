from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.decision import DecisionServiceUnavailableError, StubDecisionClient
from app.ingestion import IngestedDocument
from app.main import create_app
from app.service import analyse_document
from app.store import AnalysisStore


@pytest.fixture
def client(store: AnalysisStore, decision_client: StubDecisionClient):
    with TestClient(create_app(store=store, decision_client=decision_client)) as test_client:
        yield test_client


def test_health(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_pdf_upload_returns_traceable_clauses(client: TestClient, sample_pdf_bytes: bytes) -> None:
    response = client.post(
        "/v1/analyses/pdf",
        files={"file": ("policy.pdf", sample_pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["metadata"]["source_type"] == "pdf_upload"
    assert body["metadata"]["page_count"] == 1
    assert len(body["metadata"]["content_sha256"]) == 64
    assert body["clauses"]
    assert body["clause_counts_by_scope"]
    assert body["statute_slug"] == "dpdp-act-2023"
    assert len(body["leaf_assessments"]) == 62
    assert body["leaf_counts_by_status"]
    assert body["limitations"]
    assert all(
        clause["legal_mapping_status"] in {"mapped", "no_statutory_match", "skipped_out_of_scope"}
        for clause in body["clauses"]
    )
    for clause in body["clauses"]:
        span = clause["source_span"]
        assert span["quote"]
        assert span["end"] > span["start"]


def test_get_and_delete_analysis(client: TestClient, sample_pdf_bytes: bytes) -> None:
    created = client.post(
        "/v1/analyses/pdf",
        files={"file": ("policy.pdf", sample_pdf_bytes, "application/pdf")},
    ).json()

    fetched = client.get(f"/v1/analyses/{created['analysis_id']}")
    assert fetched.status_code == 200
    assert fetched.json()["analysis_id"] == created["analysis_id"]

    deleted = client.delete(f"/v1/analyses/{created['analysis_id']}")
    assert deleted.status_code == 204

    assert client.get(f"/v1/analyses/{created['analysis_id']}").status_code == 404
    assert client.delete(f"/v1/analyses/{created['analysis_id']}").status_code == 404


def test_rejects_non_pdf_upload(client: TestClient) -> None:
    response = client.post(
        "/v1/analyses/pdf",
        files={"file": ("policy.html", b"<html>policy</html>", "text/html")},
    )

    assert response.status_code == 415


def test_rejects_pdf_claim_without_pdf_content(client: TestClient) -> None:
    response = client.post(
        "/v1/analyses/pdf",
        files={"file": ("policy.pdf", b"not really a pdf", "application/pdf")},
    )

    assert response.status_code == 415


def test_url_analysis_uses_injected_fetcher(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    sample_document: IngestedDocument,
) -> None:
    monkeypatch.setattr("app.main.fetch_url", lambda url: sample_document)

    response = client.post("/v1/analyses/url", json={"url": "https://www.zomato.com/privacy"})

    assert response.status_code == 201
    body = response.json()
    assert body["metadata"]["source_url"] == "https://www.zomato.com/privacy"
    assert body["clauses"]


def test_expired_analysis_is_not_served(
    client: TestClient,
    sample_document: IngestedDocument,
    decision_client: StubDecisionClient,
) -> None:
    store: AnalysisStore = client.app.state.store
    report = analyse_document(sample_document, decision_client=decision_client, store=store)
    expired = report.model_copy(
        update={"expires_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat()}
    )
    store.delete(report.analysis_id)
    store.save(expired)

    assert client.get(f"/v1/analyses/{expired.analysis_id}").status_code == 404


def test_report_carries_no_compliance_verdict(
    client: TestClient, sample_pdf_bytes: bytes
) -> None:
    body = client.post(
        "/v1/analyses/pdf",
        files={"file": ("policy.pdf", sample_pdf_bytes, "application/pdf")},
    ).json()

    serialised = str(body).lower()
    assert "non-compliant" not in serialised
    assert "compliant" not in serialised


def test_corpus_listing(client: TestClient) -> None:
    response = client.get("/v1/corpus")

    assert response.status_code == 200
    slugs = {item["slug"] for item in response.json()}
    assert {"dpdp-act-2023", "google-privacy", "zomato-privacy", "tiktok-privacy"} <= slugs


def test_corpus_analysis(client: TestClient) -> None:
    response = client.post("/v1/analyses/corpus/zomato-privacy")

    assert response.status_code == 201
    body = response.json()
    assert body["metadata"]["source_type"] == "corpus_policies"
    assert body["metadata"]["source_url"] == "https://www.zomato.com/privacy"
    assert body["clauses"]
    for clause in body["clauses"]:
        assert clause["source_span"]["quote"]


def test_unknown_corpus_slug_returns_404(client: TestClient) -> None:
    response = client.post("/v1/analyses/corpus/not-a-source")

    assert response.status_code == 404


def test_text_analysis_returns_traceable_report(client: TestClient) -> None:
    response = client.post(
        "/v1/analyses/text",
        json={
            "title": "Sample App Policy",
            "publisher": "Sample Pvt Ltd",
            "text": (
                "# Sample App Privacy Policy\n\n"
                "Last updated on July 25, 2025.\n\n"
                "We collect your email address and precise location data.\n\n"
                "We share personal data with third party advertising partners."
            ),
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["metadata"]["source_type"] == "text_input"
    assert body["metadata"]["title"] == "Sample App Policy"
    assert body["metadata"]["publisher"] == "Sample Pvt Ltd"
    assert body["metadata"]["effective_date"] == "July 25, 2025"
    assert body["clauses"]


def test_text_analysis_rejects_whitespace_only(client: TestClient) -> None:
    response = client.post("/v1/analyses/text", json={"text": "   \n  "})

    assert response.status_code == 422


def test_returns_503_when_kev_decision_server_is_unavailable(store: AnalysisStore) -> None:
    class FailingClient:
        def decide(self, state, questions):
            raise DecisionServiceUnavailableError("Kev server offline")

    with TestClient(create_app(store=store, decision_client=FailingClient())) as test_client:
        response = test_client.post(
            "/v1/analyses/text",
            json={"text": "# Policy\n\nWe collect your email address when you register."},
        )

    assert response.status_code == 503
    assert "Kev server offline" in response.json()["detail"]


def test_system_status_and_cors_headers(client: TestClient) -> None:
    response = client.get("/v1/system/status", headers={"Origin": "http://localhost:5173"})

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
    body = response.json()
    assert body["status"] == "ok"
    assert body["statute_slug"] == "dpdp-act-2023"
    assert body["mappable_leaves"] == 62


def test_list_analyses_returns_created_reports(client: TestClient) -> None:
    first = client.post(
        "/v1/analyses/text",
        json={"title": "Policy A", "text": "# Privacy\n\nWe collect your email address for login."},
    ).json()
    second = client.post(
        "/v1/analyses/text",
        json={"title": "Policy B", "text": "# Privacy\n\nWe retain your account data for 30 days."},
    ).json()

    listed = client.get("/v1/analyses")
    assert listed.status_code == 200
    items = listed.json()
    assert [item["analysis_id"] for item in items[:2]] == [
        second["analysis_id"],
        first["analysis_id"],
    ]
    assert items[0]["title"] == "Policy B"
    assert items[0]["mandatory_total"] == 30


def test_async_job_text_completes_and_persists_report(client: TestClient) -> None:
    import time

    started = client.post(
        "/v1/jobs/text",
        json={
            "title": "Async Policy",
            "publisher": "Async Co",
            "text": "# Privacy\n\nWe collect your phone number to verify your account.",
        },
    )
    assert started.status_code == 202
    job_id = started.json()["job_id"]

    status = started.json()
    for _ in range(100):
        poll = client.get(f"/v1/jobs/{job_id}")
        assert poll.status_code == 200
        status = poll.json()
        if status["status"] in {"completed", "failed"}:
            break
        time.sleep(0.02)

    assert status["status"] == "completed"
    assert status["progress"] == 1.0
    assert status["analysis_id"]
    report = client.get(f"/v1/analyses/{status['analysis_id']}")
    assert report.status_code == 200
    assert report.json()["metadata"]["title"] == "Async Policy"


def test_async_job_corpus_and_validation_errors(client: TestClient, sample_pdf_bytes: bytes) -> None:
    import time

    assert client.post("/v1/jobs/corpus/does-not-exist").status_code == 404
    assert client.get("/v1/jobs/non-existent-job-id").status_code == 404
    assert (
        client.post(
            "/v1/jobs/pdf",
            files={"file": ("not-pdf.txt", b"hello", "text/plain")},
        ).status_code
        == 415
    )

    started = client.post(
        "/v1/jobs/pdf",
        files={"file": ("policy.pdf", sample_pdf_bytes, "application/pdf")},
    )
    assert started.status_code == 202
    job_id = started.json()["job_id"]
    for _ in range(100):
        status = client.get(f"/v1/jobs/{job_id}").json()
        if status["status"] in {"completed", "failed"}:
            break
        time.sleep(0.02)
    assert status["status"] == "completed"
    assert status["analysis_id"]


def test_async_job_reports_kev_unavailable_failure(store: AnalysisStore) -> None:
    import time

    class FailingClient:
        def decide(self, state, questions):
            raise DecisionServiceUnavailableError("Kev down during job")

    with TestClient(create_app(store=store, decision_client=FailingClient())) as test_client:
        started = test_client.post(
            "/v1/jobs/text",
            json={"text": "# Privacy\n\nWe collect device identifiers when you open the app."},
        )
        assert started.status_code == 202
        job_id = started.json()["job_id"]
        status = started.json()
        for _ in range(100):
            status = test_client.get(f"/v1/jobs/{job_id}").json()
            if status["status"] in {"completed", "failed"}:
                break
            time.sleep(0.02)

    assert status["status"] == "failed"
    assert status["error_status_code"] == 503
    assert "Kev down during job" in (status["error"] or "")
