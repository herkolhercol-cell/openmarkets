"""Authenticated REST adapter for the OpenMarkets mobile dashboard."""

import hmac
import logging
import socket
import time
from pathlib import Path
from typing import Any

from curl_cffi import requests as curl_requests

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

logger = logging.getLogger(__name__)

MOBILE_TOOLS = frozenset({
    "get_energy_prices",
    "get_metals_prices",
    "get_major_currencies",
    "get_top_cryptocurrencies",
    "get_option_chain",
    "get_global_indices",
    "get_market_status",
    "get_iran_market_snapshot",
    "get_iran_option_market",
    "get_signal_journal",
    "get_signal_performance",
})


def _dashboard_html() -> str:
    directory = Path(__file__).parent
    html = (directory / "dashboard.html").read_text(encoding="utf-8")
    script = (directory / "dashboard.js").read_text(encoding="utf-8")
    html = html.replace(
        "</main>",
        """
<section id="mobile-login" class="panel" style="max-width:440px;margin:24px auto">
  <h2>ورود امن به OpenMarkets</h2>
  <p class="sub">توکن دسترسی سرور را وارد کنید. توکن فقط تا زمان بسته‌شدن این صفحه در حافظه می‌ماند.</p>
  <form id="mobile-login-form">
    <input id="mobile-token" type="password" autocomplete="current-password"
      placeholder="توکن دسترسی" required
      style="width:100%;padding:12px;margin:12px 0;background:#0b1120;color:#e7edf7;border:1px solid #385477;border-radius:8px">
    <button type="submit">اتصال امن</button>
    <span id="mobile-login-error" class="negative"></span>
  </form>
</section>
</main>""",
    )
    adapter = """
let mobileToken = "";
let resolveConnection;
const connectionReady = new Promise(resolve => { resolveConnection = resolve; });
document.getElementById("mobile-login-form").addEventListener("submit", async event => {
  event.preventDefault();
  mobileToken = document.getElementById("mobile-token").value.trim();
  const response = await fetch("/api/mobile/verify", {
    method: "POST",
    headers: {"Authorization": "Bearer " + mobileToken}
  });
  if (!response.ok) {
    mobileToken = "";
    document.getElementById("mobile-login-error").textContent = "توکن نامعتبر است یا سرور تنظیم نشده است.";
    return;
  }
  document.getElementById("mobile-login").hidden = true;
  resolveConnection();
});
globalThis.OpenMarketsMcpSdk = {App: class {
  async connect() { await connectionReady; }
  async callServerTool({name, arguments: args}) {
    const response = await fetch("/api/mobile/tool/" + encodeURIComponent(name), {
      method: "POST",
      headers: {"Content-Type": "application/json", "Authorization": "Bearer " + mobileToken},
      body: JSON.stringify(args || {})
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.message || data.error || "خطا در دریافت اطلاعات");
    return data;
  }
}};
"""
    return html.replace(
        "</body>",
        '<script type="module">' + adapter + "\n" + script + "</script></body>",
    )


def mobile_routes(server: Any) -> list[Route]:
    """Build the public app shell and token-protected mobile API routes."""

    async def app_page(_request: Request) -> Response:
        return HTMLResponse(_dashboard_html())

    async def verify(request: Request) -> Response:
        secret = getattr(server, "_auth_secret", "")
        if not isinstance(secret, str) or not secret.strip():
            return JSONResponse(
                {"error": "Not configured", "message": "Mobile API token is not configured."},
                status_code=503,
            )
        supplied = request.headers.get("Authorization", "")
        token = supplied.removeprefix("Bearer ").strip() if supplied.startswith("Bearer ") else ""
        if not token or not hmac.compare_digest(token, secret):
            return JSONResponse({"error": "Unauthorized", "message": "Invalid token."}, status_code=401)
        return JSONResponse({"authenticated": True})

    async def call_tool(request: Request) -> Response:
        secret = getattr(server, "_auth_secret", "")
        supplied = request.headers.get("Authorization", "")
        token = supplied.removeprefix("Bearer ").strip() if supplied.startswith("Bearer ") else ""
        if not isinstance(secret, str) or not secret.strip():
            return JSONResponse({"error": "Not configured"}, status_code=503)
        if not token or not hmac.compare_digest(token, secret):
            return JSONResponse({"error": "Unauthorized"}, status_code=401)

        name = request.path_params["name"]
        if name not in MOBILE_TOOLS:
            return JSONResponse({"error": "Forbidden", "message": "Tool is not available to the mobile app."}, status_code=403)

        try:
            arguments = await request.json()
        except Exception:
            return JSONResponse({"error": "Bad Request", "message": "Invalid JSON body."}, status_code=400)
        if not isinstance(arguments, dict):
            return JSONResponse({"error": "Bad Request", "message": "Arguments must be a JSON object."}, status_code=400)

        try:
            result = await server.call_tool(name, arguments)
            return JSONResponse(result.model_dump(mode="json", by_alias=True))
        except Exception:
            logger.exception("Mobile tool execution failed: %s", name)
            return JSONResponse(
                {"error": "Tool Error", "message": f"Error executing tool {name}"},
                status_code=400,
            )

    async def diagnose_iran_tool(request: Request) -> Response:
        secret = getattr(server, "_auth_secret", "")
        supplied = request.headers.get("Authorization", "")
        token = supplied.removeprefix("Bearer ").strip() if supplied.startswith("Bearer ") else ""
        if not isinstance(secret, str) or not secret.strip():
            return JSONResponse({"error": "Not configured"}, status_code=503)
        if not token or not hmac.compare_digest(token, secret):
            return JSONResponse({"error": "Unauthorized"}, status_code=401)

        tool_name = "get_iran_option_market" if request.url.path.endswith("/iran-options") else "get_iran_market_snapshot"
        started = time.monotonic()
        try:
            result = await server.call_tool(tool_name, {})
            return JSONResponse({
                "status": "ok",
                "tool": tool_name,
                "elapsed_seconds": round(time.monotonic() - started, 2),
                "result": result.model_dump(mode="json", by_alias=True),
            })
        except Exception as exc:
            chain = []
            cause = exc
            seen = set()

            while cause is not None and id(cause) not in seen:
                seen.add(id(cause))
                chain.append({
                    "type": type(cause).__name__,
                    "message": str(cause)[:500],
                })
                cause = cause.__cause__ or cause.__context__

            root = chain[-1] if chain else {"type": type(exc).__name__}
            logger.error(
                "Iran tool diagnostic failed: tool=%s error_chain=%s",
                tool_name,
                chain,
                exc_info=(type(exc), exc, exc.__traceback__),
            )
            return JSONResponse({
                "status": "error",
                "tool": tool_name,
                "error_type": type(exc).__name__,
                "root_error_type": root["type"],
                "elapsed_seconds": round(time.monotonic() - started, 2),
            }, status_code=502)


    async def diagnose_tsetmc_network(request: Request) -> Response:
        """Check DNS and HTTPS reachability of TSETMC option endpoints."""
        secret = getattr(server, "_auth_secret", "")
        supplied = request.headers.get("Authorization", "")
        token = supplied.removeprefix("Bearer ").strip() if supplied.startswith("Bearer ") else ""
        if not isinstance(secret, str) or not secret.strip():
            return JSONResponse({"error": "Not configured"}, status_code=503)
        if not token or not hmac.compare_digest(token, secret):
            return JSONResponse({"error": "Unauthorized"}, status_code=401)

        host = "cdn.tsetmc.com"
        started = time.monotonic()
        result = {"host": host, "dns": {}, "endpoints": []}

        try:
            addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
            result["dns"] = {
                "status": "ok",
                "addresses": sorted({item[4][0] for item in addresses}),
            }
        except Exception as exc:
            result["dns"] = {
                "status": "error",
                "error_type": type(exc).__name__,
                "message": str(exc)[:300],
            }

        for flow in (1, 2):
            url = f"https://{host}/api/Instrument/GetInstrumentOptionMarketWatch/{flow}"
            check_started = time.monotonic()
            try:
                response = curl_requests.get(
                    url,
                    headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                    timeout=7.0,
                )
                response.raise_for_status()
                payload = response.json()
                rows = payload.get("instrumentOptMarketWatch", [])
                result["endpoints"].append({
                    "flow": flow,
                    "status": "ok",
                    "http_status": response.status_code,
                    "rows": len(rows) if isinstance(rows, list) else None,
                    "elapsed_seconds": round(time.monotonic() - check_started, 2),
                })
            except Exception as exc:
                result["endpoints"].append({
                    "flow": flow,
                    "status": "error",
                    "error_type": type(exc).__name__,
                    "message": str(exc)[:300],
                    "elapsed_seconds": round(time.monotonic() - check_started, 2),
                })

        result["elapsed_seconds"] = round(time.monotonic() - started, 2)
        result["status"] = (
            "ok" if any(item["status"] == "ok" for item in result["endpoints"])
            else "error"
        )
        return JSONResponse(result, status_code=200 if result["status"] == "ok" else 502)

    return [
        Route("/api/mobile/diagnostics/tsetmc", diagnose_iran_tool, methods=["GET"], name="diagnose_iran_market",),
        Route("/api/mobile/diagnostics/iran-market", diagnose_iran_tool, methods=["GET"], name="diagnose_iran_market_alias",),
        Route("/api/mobile/diagnostics/iran-options", diagnose_iran_tool, methods=["GET"], name="diagnose_iran_options",),
        Route("/api/mobile/diagnostics/tsetmc-network", diagnose_tsetmc_network, methods=["GET"], name="diagnose_tsetmc_network",),
        Route("/app", app_page, methods=["GET"]),
        Route("/api/mobile/verify", verify, methods=["POST"]),
        Route("/api/mobile/tool/{name:str}", call_tool, methods=["POST"]),
    ]
