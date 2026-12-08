from __future__ import annotations

import json
from pathlib import Path

from app.cli import main
from app.decision import DecisionServiceUnavailableError, StubDecisionClient


def test_cli_analyses_pdf_without_store(
    sample_pdf_bytes: bytes, tmp_path: Path, capsys
) -> None:
    pdf = tmp_path / "policy.pdf"
    pdf.write_bytes(sample_pdf_bytes)

    exit_code = main(["--no-store", str(pdf)], decision_client=StubDecisionClient())
    output = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert len(output["analysis_id"]) == 36
    assert output["metadata"]["source_type"] == "pdf_upload"
    assert output["clauses"]


def test_cli_rejects_missing_file(tmp_path: Path, capsys) -> None:
    exit_code = main(["--no-store", str(tmp_path / "missing.pdf")], decision_client=StubDecisionClient())

    assert exit_code == 2
    assert "No such file" in capsys.readouterr().err


def test_cli_analyses_plain_text_file(tmp_path: Path, capsys) -> None:
    policy = tmp_path / "policy.md"
    policy.write_text(
        "# Privacy Policy\n\nLast updated: July 25, 2025.\n\nWe collect your personal information.\n",
        encoding="utf-8",
    )

    exit_code = main(["--text", "--no-store", str(policy)], decision_client=StubDecisionClient())
    output = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert output["metadata"]["source_type"] == "text_input"
    assert output["metadata"]["effective_date"] == "July 25, 2025"
    assert output["clauses"]


def test_cli_exits_3_when_kev_unavailable(tmp_path: Path, capsys) -> None:
    class OfflineClient:
        def decide(self, state, questions):
            raise DecisionServiceUnavailableError("Kev offline")

    policy = tmp_path / "policy.md"
    policy.write_text("# Privacy Policy\n\nWe collect your personal information.\n", encoding="utf-8")

    exit_code = main(["--text", "--no-store", str(policy)], decision_client=OfflineClient())

    assert exit_code == 3
    assert "Kev offline" in capsys.readouterr().err
