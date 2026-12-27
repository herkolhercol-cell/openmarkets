import json
from io import BytesIO
from types import SimpleNamespace
from urllib.error import HTTPError

from openmarkets.services import llm_committee


def test_missing_configuration_skips_llm():
    runtime = SimpleNamespace(llm_base_url="", llm_model="")
    assert llm_committee.analyze_specialist(runtime, {}, {}) is None


def test_valid_response_accepts_only_cited_evidence(monkeypatch):
    evidence = [{"independence_key": "ohlc:1", "quality": 0.9}]
    payload = {"choices": [{"message": {"content": json.dumps({"direction": "BUY", "confidence": 0.8, "reason": "Breakout", "evidence_ids": ["ohlc:1"]})}}]}
    monkeypatch.setattr(llm_committee, "urlopen", lambda *a, **k: BytesIO(json.dumps(payload).encode()))
    runtime = SimpleNamespace(llm_base_url="http://localhost:11434/v1", llm_model="test", llm_api_key="", llm_timeout=2)
    result = llm_committee.analyze_specialist(runtime, {"evidence": evidence}, {})
    assert result["direction"] == "BUY"
    assert result["evidence"] == evidence


def test_fabricated_evidence_id_is_rejected(monkeypatch):
    payload = {"choices": [{"message": {"content": json.dumps({"direction": "BUY", "confidence": 0.9, "evidence_ids": ["fabricated"]})}}]}
    monkeypatch.setattr(llm_committee, "urlopen", lambda *a, **k: BytesIO(json.dumps(payload).encode()))
    runtime = SimpleNamespace(llm_base_url="http://localhost:11434/v1", llm_model="test", llm_api_key="", llm_timeout=2)
    result = llm_committee.analyze_specialist(runtime, {"evidence": [{"independence_key": "real"}]}, {})
    assert result is None


def test_direction_without_evidence_is_demoted_to_wait(monkeypatch):
    payload = {"choices": [{"message": {"content": json.dumps({"direction": "BUY", "confidence": 0.9, "evidence_ids": []})}}]}
    monkeypatch.setattr(llm_committee, "urlopen", lambda *a, **k: BytesIO(json.dumps(payload).encode()))
    runtime = SimpleNamespace(llm_base_url="http://localhost:11434/v1", llm_model="test", llm_api_key="", llm_timeout=2)
    result = llm_committee.analyze_specialist(runtime, {"evidence": [{"independence_key": "real"}]}, {})
    assert result["direction"] == "WAIT"
    assert result["confidence"] <= 0.2


def test_malformed_provider_response_fails_closed(monkeypatch):
    monkeypatch.setattr(llm_committee, "urlopen", lambda *a, **k: BytesIO(b"not-json"))
    runtime = SimpleNamespace(llm_base_url="http://localhost:11434/v1", llm_model="test", llm_api_key="", llm_timeout=2)
    assert llm_committee.analyze_specialist(runtime, {"evidence": []}, {}) is None



def test_timeout_is_logged_without_exposing_exception_message(monkeypatch, caplog):
    def fail(*args, **kwargs):
        raise TimeoutError("do-not-log-this-secret")

    monkeypatch.setattr(llm_committee, "urlopen", fail)
    runtime = SimpleNamespace(
        llm_base_url="http://localhost:11434/v1",
        llm_model="test",
        llm_api_key="",
        llm_timeout=2,
    )

    assert llm_committee.analyze_specialist(runtime, {"evidence": []}, {}) is None
    assert "TimeoutError" in caplog.text
    assert "do-not-log-this-secret" not in caplog.text


def test_http_error_is_logged_without_exposing_response_details(monkeypatch, caplog):
    def fail(*args, **kwargs):
        raise HTTPError(
            "https://example.test",
            503,
            "do-not-log-this-response",
            None,
            None,
        )

    monkeypatch.setattr(llm_committee, "urlopen", fail)
    runtime = SimpleNamespace(
        llm_base_url="http://localhost:11434/v1",
        llm_model="test",
        llm_api_key="",
        llm_timeout=2,
    )

    assert llm_committee.analyze_specialist(runtime, {"evidence": []}, {}) is None
    assert "HTTPError" in caplog.text
    assert "do-not-log-this-response" not in caplog.text
