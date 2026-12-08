"""Typed System One decision-model client (Kev / TypeSafe ``POST /v1/systemone``).

Kev evaluates a shared document ``state`` against a dictionary of isolated,
typed questions (``noul`` yes/no, ``choice`` categorical, ``score`` ordinal) in
a single prefill-only forward pass and returns calibrated probabilities.

Switching between a local laptop model (``jaredpalmer/kev-0.8b``) and a lab GPU
model (``jaredpalmer/kev-4b`` / ``kev-9b``) requires changing only
``KEV_BASE_URL`` in the environment.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol
from urllib.parse import urlsplit

import httpx

DEFAULT_KEV_BASE_URL = "http://127.0.0.1:8009"
DEFAULT_KEV_MODEL = "kev-latest"
DEFAULT_KEV_TIMEOUT_SECONDS = 60.0

QuestionType = Literal["noul", "choice", "score"]


class DecisionServiceUnavailableError(RuntimeError):
    """Raised when the configured Kev decision server cannot be reached or fails."""


@dataclass(frozen=True)
class DecisionQuestion:
    type: QuestionType
    instructions: str
    criteria: dict[str, str | None] | list[str] | None = None

    def to_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "type": self.type,
            "instructions": self.instructions,
        }
        if self.criteria is not None:
            payload["criteria"] = self.criteria
        return payload


@dataclass(frozen=True)
class DecisionAnswer:
    type: QuestionType
    noul: float | None = None
    choice: str | None = None
    score: float | None = None
    confidence: float | None = None
    probabilities: dict[str, float] = field(default_factory=dict)

    @property
    def calibrated_confidence(self) -> float:
        """Return a [0, 1] probability representing certainty in the predicted answer."""
        if self.type == "noul" and self.noul is not None:
            return float(self.noul)
        if self.type == "choice" and self.choice is not None and self.choice in self.probabilities:
            return float(self.probabilities[self.choice])
        if self.confidence is not None:
            return float(self.confidence)
        if self.probabilities:
            return float(max(self.probabilities.values()))
        return 0.0


@dataclass(frozen=True)
class DecisionResponse:
    answers: dict[str, DecisionAnswer]
    model: str = DEFAULT_KEV_MODEL
    latency_ms: float | None = None


class DecisionClient(Protocol):
    """Minimal interface for any System One decision backend."""

    def decide(
        self,
        state: str,
        questions: dict[str, DecisionQuestion],
    ) -> DecisionResponse: ...


def _parse_answer(question_id: str, raw: dict[str, object]) -> DecisionAnswer:
    q_type = str(raw.get("type", ""))
    if q_type not in {"noul", "choice", "score"}:
        raise DecisionServiceUnavailableError(
            f"Unexpected decision answer type {q_type!r} for question {question_id!r}"
        )

    raw_probs = raw.get("probabilities")
    probabilities: dict[str, float] = {}
    if isinstance(raw_probs, dict):
        probabilities = {str(k): float(v) for k, v in raw_probs.items()}

    noul = float(raw["noul"]) if raw.get("noul") is not None else None
    choice = str(raw["choice"]) if raw.get("choice") is not None else None
    score = float(raw["score"]) if raw.get("score") is not None else None
    confidence = float(raw["confidence"]) if raw.get("confidence") is not None else None

    return DecisionAnswer(
        type=q_type,  # type: ignore[arg-type]
        noul=noul,
        choice=choice,
        score=score,
        confidence=confidence,
        probabilities=probabilities,
    )


class KevHttpClient:
    """HTTP client for ``kev.serve`` (or any TypeSafe ``/v1/systemone`` server)."""

    def __init__(
        self,
        base_url: str = DEFAULT_KEV_BASE_URL,
        model: str = DEFAULT_KEV_MODEL,
        timeout_seconds: float = DEFAULT_KEV_TIMEOUT_SECONDS,
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.api_key = api_key
        self._transport = transport

    @classmethod
    def from_environment(cls) -> KevHttpClient:
        return cls(
            base_url=os.getenv("KEV_BASE_URL", DEFAULT_KEV_BASE_URL),
            model=os.getenv("KEV_MODEL", DEFAULT_KEV_MODEL),
            timeout_seconds=float(os.getenv("KEV_TIMEOUT_SECONDS", str(DEFAULT_KEV_TIMEOUT_SECONDS))),
            api_key=os.getenv("KEV_API_KEY") or None,
        )

    def decide(
        self,
        state: str,
        questions: dict[str, DecisionQuestion],
    ) -> DecisionResponse:
        if not questions:
            return DecisionResponse(answers={}, model=self.model)

        endpoint = f"{self.base_url}/v1/systemone"
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"

        payload = {
            "state": state,
            "model": self.model,
            "questions": {qid: q.to_payload() for qid, q in questions.items()},
        }
        client_kwargs: dict[str, object] = {"timeout": self.timeout_seconds}
        host = (urlsplit(self.base_url).hostname or "").lower()
        if host in {"127.0.0.1", "localhost", "::1"}:
            client_kwargs["trust_env"] = False
        if self._transport is not None:
            client_kwargs["transport"] = self._transport

        try:
            with httpx.Client(**client_kwargs) as client:
                response = client.post(endpoint, json=payload, headers=headers)
                response.raise_for_status()
                body = response.json()
        except httpx.HTTPStatusError as exc:
            raise DecisionServiceUnavailableError(
                f"Decision model server at {endpoint} returned HTTP {exc.response.status_code}"
            ) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise DecisionServiceUnavailableError(
                f"Decision model server (Kev) is unavailable at {endpoint}: {type(exc).__name__}"
            ) from exc

        raw_answers = body.get("answers")
        if not isinstance(raw_answers, dict):
            raise DecisionServiceUnavailableError(
                f"Decision model server at {endpoint} returned malformed payload (missing 'answers')"
            )

        answers: dict[str, DecisionAnswer] = {}
        for qid in questions:
            if qid not in raw_answers or not isinstance(raw_answers[qid], dict):
                raise DecisionServiceUnavailableError(
                    f"Decision model server response is missing answer for question {qid!r}"
                )
            answers[qid] = _parse_answer(qid, raw_answers[qid])

        latency = body.get("latency_ms")
        return DecisionResponse(
            answers=answers,
            model=str(body.get("model", self.model)),
            latency_ms=float(latency) if latency is not None else None,
        )

    def health(self) -> dict[str, object]:
        """Query ``GET /v1/models`` to verify the Kev server and active checkpoint."""
        endpoint = f"{self.base_url}/v1/models"
        client_kwargs: dict[str, object] = {"timeout": min(self.timeout_seconds, 10.0)}
        host = (urlsplit(self.base_url).hostname or "").lower()
        if host in {"127.0.0.1", "localhost", "::1"}:
            client_kwargs["trust_env"] = False
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        try:
            with httpx.Client(**client_kwargs) as client:
                response = client.get(endpoint)
                response.raise_for_status()
                return dict(response.json())
        except (httpx.HTTPError, ValueError) as exc:
            raise DecisionServiceUnavailableError(
                f"Decision model server (Kev) is unavailable at {endpoint}: {type(exc).__name__}"
            ) from exc


class StubDecisionClient:
    """Deterministic test double implementing ``DecisionClient`` for offline tests."""

    def __init__(
        self,
        handler: Callable[[str, str, DecisionQuestion], DecisionAnswer] | None = None,
        default_noul: float = 0.2,
    ) -> None:
        self._handler = handler
        self._default_noul = default_noul
        self.calls: list[tuple[str, dict[str, DecisionQuestion]]] = []

    def decide(
        self,
        state: str,
        questions: dict[str, DecisionQuestion],
    ) -> DecisionResponse:
        self.calls.append((state, questions))
        answers: dict[str, DecisionAnswer] = {}
        for qid, question in questions.items():
            if self._handler is not None:
                answers[qid] = self._handler(state, qid, question)
                continue
            if question.type == "noul":
                answers[qid] = DecisionAnswer(type="noul", noul=self._default_noul)
            elif question.type == "choice":
                if isinstance(question.criteria, dict) and question.criteria:
                    options = list(question.criteria.keys())
                elif isinstance(question.criteria, list) and question.criteria:
                    options = list(question.criteria)
                else:
                    options = ["unknown"]
                chosen = "applicable_disclosure" if "applicable_disclosure" in options else options[0]
                remainder = round((1.0 - 0.85) / max(len(options) - 1, 1), 4)
                probs = {opt: (0.85 if opt == chosen else remainder) for opt in options}
                answers[qid] = DecisionAnswer(
                    type="choice",
                    choice=chosen,
                    confidence=0.85,
                    probabilities=probs,
                )
            else:
                answers[qid] = DecisionAnswer(type="score", score=0.0, confidence=0.8)
        return DecisionResponse(answers=answers, model="stub-decision-v1", latency_ms=0.1)
