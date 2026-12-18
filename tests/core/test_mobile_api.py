from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from openmarkets.ui.mobile_api import mobile_routes


@pytest.fixture
def client():
    server = SimpleNamespace(
        _auth_secret="test-token",
        call_tool=AsyncMock(return_value=SimpleNamespace(
            model_dump=lambda **kwargs: {
                "content": [{"type": "text", "text": '{"ok": true}'}]
            }
        )),
    )
    app = Starlette(routes=mobile_routes(server))
    with TestClient(app) as test_client:
        yield test_client, server


def test_app_page_is_public(client):
    response = client[0].get("/app")
    assert response.status_code == 200
    assert "OpenMarkets" in response.text


def test_verify_accepts_valid_token(client):
    response = client[0].post(
        "/api/mobile/verify",
        headers={"Authorization": "Bearer test-token"},
    )
    assert response.status_code == 200
    assert response.json() == {"authenticated": True}


def test_verify_rejects_invalid_token(client):
    response = client[0].post(
        "/api/mobile/verify",
        headers={"Authorization": "Bearer wrong"},
    )
    assert response.status_code == 401


def test_tool_rejects_missing_token(client):
    response = client[0].post(
        "/api/mobile/tool/get_energy_prices",
        json={},
    )
    assert response.status_code == 401
    client[1].call_tool.assert_not_awaited()


def test_tool_rejects_non_whitelisted_tool(client):
    response = client[0].post(
        "/api/mobile/tool/delete_everything",
        headers={"Authorization": "Bearer test-token"},
        json={},
    )
    assert response.status_code == 403
    client[1].call_tool.assert_not_awaited()


def test_tool_calls_allowed_tool(client):
    response = client[0].post(
        "/api/mobile/tool/get_energy_prices",
        headers={"Authorization": "Bearer test-token"},
        json={},
    )
    assert response.status_code == 200
    assert response.json()["content"][0]["text"] == '{"ok": true}'
    client[1].call_tool.assert_awaited_once_with("get_energy_prices", {})


def test_iran_market_diagnostic_uses_real_tool(client):
    response = client[0].get(
        "/api/mobile/diagnostics/iran-market",
        headers={"Authorization": "Bearer test-token"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    client[1].call_tool.assert_awaited_once_with("get_iran_market_snapshot", {})


def test_iran_market_diagnostic_rejects_missing_token(client):
    response = client[0].get("/api/mobile/diagnostics/iran-market")
    assert response.status_code == 401
    client[1].call_tool.assert_not_awaited()
