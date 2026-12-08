from __future__ import annotations

import json

import httpx
import pytest

from app.decision import (
    DecisionQuestion,
    DecisionServiceUnavailableError,
    KevHttpClient,
    StubDecisionClient,
)


def test_kev_http_client_serialises_systemone_request_and_parses_answers() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "model": "kev-latest",
                "answers": {
                    "b_0_1": {"type": "noul", "noul": 0.91},
                    "scope": {
                        "type": "choice",
                        "choice": "applicable_disclosure",
                        "confidence": 0.78,
                        "probabilities": {
                            "applicable_disclosure": 0.88,
                            "definition_or_glossary": 0.12,
                        },
                    },
                },
                "latency_ms": 142.5,
            },
        )

    client = KevHttpClient(
        base_url="http://127.0.0.1:8009/",
        model="kev-latest",
        api_key="test-token",
        transport=httpx.MockTransport(handler),
    )

    response = client.decide(
        state="Section: Data of Minors\n\n[U0] We do not serve minors.",
        questions={
            "b_0_1": DecisionQuestion(type="noul", instructions="Continue same clause?"),
            "scope": DecisionQuestion(
                type="choice",
                instructions="Classify scope.",
                criteria={
                    "applicable_disclosure": "Active disclosure",
                    "definition_or_glossary": "Pure definition",
                },
            ),
        },
    )

    assert captured["url"] == "http://127.0.0.1:8009/v1/systemone"
    assert captured["auth"] == "Bearer test-token"
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["model"] == "kev-latest"
    assert set(body["questions"].keys()) == {"b_0_1", "scope"}

    assert response.latency_ms == 142.5
    assert response.answers["b_0_1"].noul == 0.91
    assert response.answers["b_0_1"].calibrated_confidence == 0.91
    assert response.answers["scope"].choice == "applicable_disclosure"
    assert response.answers["scope"].calibrated_confidence == 0.88


def test_kev_http_client_raises_unavailable_on_connection_or_http_error() -> None:
    def fail_connect(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    client = KevHttpClient(transport=httpx.MockTransport(fail_connect))
    with pytest.raises(DecisionServiceUnavailableError, match="unavailable"):
        client.decide("state", {"q": DecisionQuestion(type="noul", instructions="test?")})

    error_client = KevHttpClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(500, text="boom"))
    )
    with pytest.raises(DecisionServiceUnavailableError, match="HTTP 500"):
        error_client.decide("state", {"q": DecisionQuestion(type="noul", instructions="test?")})


def test_kev_http_client_rejects_missing_question_in_response() -> None:
    client = KevHttpClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"model": "kev-latest", "answers": {}})
        )
    )
    with pytest.raises(DecisionServiceUnavailableError, match="missing answer"):
        client.decide("state", {"q": DecisionQuestion(type="noul", instructions="test?")})


def test_kev_http_client_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KEV_BASE_URL", "http://gpu-box:9000")
    monkeypatch.setenv("KEV_MODEL", "kev-4b")
    monkeypatch.setenv("KEV_TIMEOUT_SECONDS", "90")

    client = KevHttpClient.from_environment()
    assert client.base_url == "http://gpu-box:9000"
    assert client.model == "kev-4b"
    assert client.timeout_seconds == 90.0


def test_stub_decision_client_handles_noul_and_choice() -> None:
    stub = StubDecisionClient(default_noul=0.72)
    response = stub.decide(
        "state",
        {
            "q1": DecisionQuestion(type="noul", instructions="yes or no?"),
            "q2": DecisionQuestion(
                type="choice",
                instructions="pick one",
                criteria={"a": "first", "b": "second"},
            ),
        },
    )

    assert response.answers["q1"].noul == 0.72
    assert response.answers["q2"].choice == "a"
    assert response.answers["q2"].calibrated_confidence == 0.85
    assert len(stub.calls) == 1


def test_kev_http_client_health_check() -> None:
    client = KevHttpClient(
        base_url="http://127.0.0.1:8009",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"models": [{"name": "kev-latest"}]})
        ),
    )
    info = client.health()
    assert info["models"] == [{"name": "kev-latest"}]
