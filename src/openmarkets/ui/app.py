"""MCP Apps dashboard registration for OpenMarkets."""

from pathlib import Path

from mcp.server.apps import Apps
from mcp.types import ToolAnnotations

DASHBOARD_URI = "ui://openmarkets/dashboard.html"


def create_dashboard_app() -> Apps:
    """Create the dashboard extension and publish its HTML resource."""
    apps = Apps()
    html_path = Path(__file__).with_name("dashboard.html")
    html = html_path.read_text(encoding="utf-8")
    sdk_path = Path(__file__).with_name("mcp-app-sdk.js")
    sdk = sdk_path.read_text(encoding="utf-8").rsplit("export{", 1)[0]
    sdk += "globalThis.OpenMarketsMcpSdk = {App: qB, PostMessageTransport: QU};"
    dashboard_js = Path(__file__).with_name("dashboard.js").read_text(encoding="utf-8")
    html = html.replace("</body>", '<script type="module">' + sdk + "\n" + dashboard_js + '</script></body>')
    apps.add_html_resource(DASHBOARD_URI, html)

    @apps.tool(
        name="openmarkets_dashboard",
        title="OpenMarkets Dashboard",
        description="Use this tool to open the OpenMarkets interactive market dashboard.",
        resource_uri=DASHBOARD_URI,
        visibility=["model", "app"],
        annotations=ToolAnnotations(title="OpenMarkets Dashboard", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False),
    )
    def openmarkets_dashboard() -> str:
        return "Open the OpenMarkets dashboard to view market data and signal performance."

    return apps
