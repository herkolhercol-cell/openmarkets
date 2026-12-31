from unittest import mock

import pytest

from openmarkets.core import mcpserver


@pytest.mark.parametrize("provider", ["tsetmc", "agah"])
def test_create_mcp_passes_iran_options_provider_to_service(
    monkeypatch,
    provider,
):
    config = mcpserver.Settings(
        profile="iran_options",
        iran_options_provider=provider,
    )

    server = mock.Mock()
    server.provider_runtime = mock.Mock()

    service = mock.Mock()
    service.tool_names.return_value = {"get_iran_option_market"}

    service_class = mock.Mock(return_value=service)

    monkeypatch.setattr(
        mcpserver,
        "_create_server",
        mock.Mock(return_value=server),
    )
    monkeypatch.setattr(
        mcpserver,
        "load_service",
        mock.Mock(return_value=service_class),
    )
    monkeypatch.setattr(
        mcpserver,
        "require_providers",
        mock.Mock(),
    )
    monkeypatch.setattr(
        mcpserver,
        "register_research_context",
        mock.Mock(),
    )

    result = mcpserver.create_mcp(config)

    assert result is server
    service_class.assert_called_once_with(
        runtime=server.provider_runtime,
        provider=provider,
    )
    service.register_tool_methods.assert_called_once()
