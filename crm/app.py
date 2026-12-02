"""Colour Diam CRM dashboard. Approval-only. Nothing sends without a click."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from crm.import_csv import load as import_sheet
from crm.store import Crm

STATIC = Path(__file__).resolve().parent / "static"
crm = Crm()

app = FastAPI(title="Colour Diam CRM", docs_url=None, redoc_url=None, openapi_url=None)


def ok(data, status: int = 200):
    return JSONResponse(data, status_code=status)


@app.get("/", response_class=HTMLResponse)
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/api/stats")
def stats():
    return crm.stats()


@app.get("/api/prospects")
def prospects(
    q: str = "",
    country: str = "",
    category: str = "",
    status: str = "",
    min_score: int = 0,
    has_email: str = "",
    page: int = 1,
    page_size: int = 50,
):
    return crm.list_prospects(
        q=q, country=country, category=category, status=status,
        min_score=min_score, has_email=has_email, page=page, page_size=page_size,
    )


@app.get("/api/prospects/{pid}")
def prospect(pid: int):
    row = crm.get_prospect(pid)
    if not row:
        return ok({"error": "not found"}, 404)
    return row


@app.post("/api/prospects/{pid}")
async def update_prospect(pid: int, request: Request):
    body = await request.json()
    row = crm.update_prospect(pid, body)
    if not row:
        return ok({"error": "not found"}, 404)
    return row


@app.post("/api/prospects/{pid}/note")
async def add_note(pid: int, request: Request):
    body = await request.json()
    return crm.add_note(pid, body.get("body") or "")


@app.post("/api/prospects/{pid}/draft")
def create_draft(pid: int, wave: int = 1):
    result = crm.create_draft(pid, wave=wave)
    if result.get("error"):
        return ok(result, 400)
    return result


@app.post("/api/prospects/{pid}/rescore")
def rescore(pid: int):
    row = crm.rescore(pid)
    if not row:
        return ok({"error": "not found"}, 404)
    return row


@app.get("/api/drafts")
def drafts(status: str = "", page: int = 1):
    return crm.list_drafts(status=status, page=page)


@app.get("/api/drafts/{did}")
def draft(did: int):
    row = crm.get_draft(did)
    if not row:
        return ok({"error": "not found"}, 404)
    return row


@app.post("/api/drafts/{did}/edit")
async def edit_draft(did: int, request: Request):
    body = await request.json()
    row = crm.edit_draft(
        did,
        body.get("subject"),
        body.get("body_text"),
        body.get("body_html"),
    )
    if not row:
        return ok({"error": "cannot edit"}, 400)
    return row


@app.post("/api/drafts/{did}/approve")
def approve(did: int):
    result = crm.approve_draft(did)
    if result.get("error"):
        return ok(result, 400)
    return result


@app.post("/api/drafts/{did}/reject")
def reject(did: int):
    result = crm.reject_draft(did)
    if result.get("error"):
        return ok(result, 400)
    return result


@app.post("/api/drafts/approve-batch")
async def approve_batch(request: Request):
    body = await request.json()
    ids = [int(x) for x in (body.get("ids") or [])]
    return crm.approve_batch(ids)


@app.get("/api/sends")
def sends(page: int = 1):
    return crm.send_log(page=page)


@app.get("/api/activity")
def activity():
    return {"rows": crm.activity()}


@app.post("/api/suppress")
async def suppress(request: Request):
    body = await request.json()
    return crm.suppress(body.get("email") or "", body.get("reason") or "unsubscribe")


@app.post("/api/import")
def import_now():
    result = import_sheet()
    return result


@app.get("/api/discovery")
def discovery():
    return {
        "sources": [
            {"name": "OpenStreetMap Overpass", "script": "scripts/discover_osm.py", "status": "active"},
            {"name": "Nominatim", "script": "scripts/discover_nominatim.py", "status": "active"},
            {"name": "Wikidata SPARQL", "script": "scripts/discover_wikidata.py", "status": "flaky"},
            {"name": "HKJMA directory", "script": "scripts/discover_hkjma.py", "status": "imported"},
            {"name": "Website enrich", "script": "scripts/enrich_emails.py", "status": "active"},
        ],
        "blocked": ["Yellow Pages", "Justdial", "Google Maps scraper", "private collector lists"],
        "rule": "Trade jewellers only. Emails only from recorded websites. Never invent an address.",
    }


@app.get("/health")
def health():
    return {"ok": True, "sending": "approval-only"}
