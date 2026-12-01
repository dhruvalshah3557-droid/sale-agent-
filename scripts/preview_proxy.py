"""Reverse proxy so the Sellbird dashboard is reachable through the platform
preview URL.

The dashboard refuses any Host header that is not loopback. This proxy listens
on 0.0.0.0:PORT, forwards to the dashboard on 127.0.0.1:UPSTREAM, and rewrites
Host / Origin / Referer / Sec-Fetch-* so the dashboard sees a local request.
"""

from __future__ import annotations

import os

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

UPSTREAM = os.environ.get("UPSTREAM", "http://127.0.0.1:5555")
LISTEN_HOST = os.environ.get("LISTEN_HOST", "0.0.0.0")
LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "8080"))

UPSTREAM_HOST = UPSTREAM.split("://", 1)[1]
UPSTREAM_ORIGIN = UPSTREAM

HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length",
}

client = httpx.AsyncClient(base_url=UPSTREAM, timeout=120.0, follow_redirects=False)


def _clean_headers(request: Request) -> list[tuple[str, str]]:
    headers: list[tuple[str, str]] = []
    for name, value in request.headers.items():
        lowered = name.lower()
        if lowered in HOP_BY_HOP or lowered == "host":
            continue
        if lowered in ("origin", "referer"):
            value = UPSTREAM_ORIGIN
        elif lowered == "sec-fetch-site":
            value = "same-origin"
        headers.append((name, value))
    headers.append(("host", UPSTREAM_HOST))
    return headers


async def proxy(request: Request) -> Response:
    body = await request.body()
    upstream_request = client.build_request(
        request.method,
        request.url.path,
        params=request.url.query,
        headers=_clean_headers(request),
        content=body or None,
    )
    try:
        upstream_response = await client.send(upstream_request, stream=True)
    except httpx.HTTPError as exc:
        return Response(f"Upstream error: {exc}", status_code=502)

    content = await upstream_response.aread()
    response_headers = {
        k: v for k, v in upstream_response.headers.items()
        if k.lower() not in HOP_BY_HOP
    }
    await upstream_response.aclose()
    return Response(
        content=content,
        status_code=upstream_response.status_code,
        headers=response_headers,
        media_type=upstream_response.headers.get("content-type"),
    )


app = Starlette(routes=[Route("/{path:path}", proxy, methods=[
    "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS",
])])


if __name__ == "__main__":
    uvicorn.run(app, host=LISTEN_HOST, port=LISTEN_PORT, log_level="warning")
