"""JS rendering fallback for scripts/enrich_emails.py."""

from scripts import enrich_emails as ee


def test_fetch_text_uses_httpx_when_body_present(monkeypatch):
    monkeypatch.setattr(ee, "_RENDER_JS", True)
    monkeypatch.setattr(ee, "_fetch_httpx", lambda client, url: "<html>mailto:info@a.com</html>")
    called = []
    monkeypatch.setattr(ee, "_render_html", lambda url: called.append(url) or "RENDERED")

    body = ee.fetch_text(object(), "https://a.example.com/contact")
    assert body == "<html>mailto:info@a.com</html>"
    assert called == []


def test_fetch_text_falls_back_to_render_when_empty(monkeypatch):
    monkeypatch.setattr(ee, "_RENDER_JS", True)
    monkeypatch.setattr(ee, "_fetch_httpx", lambda client, url: "")
    rendered = []

    def fake_render(url):
        rendered.append(url)
        return "<html>info@a.example.com</html>"

    monkeypatch.setattr(ee, "_render_html", fake_render)

    body = ee.fetch_text(object(), "https://a.example.com/contact")
    assert body == "<html>info@a.example.com</html>"
    assert rendered == ["https://a.example.com/contact"]


def test_fetch_text_skips_render_when_disabled(monkeypatch):
    monkeypatch.setattr(ee, "_RENDER_JS", False)
    monkeypatch.setattr(ee, "_fetch_httpx", lambda client, url: "")
    called = []
    monkeypatch.setattr(ee, "_render_html", lambda url: called.append(url) or "RENDERED")

    assert ee.fetch_text(object(), "https://a.example.com/contact") == ""
    assert called == []


def test_render_html_returns_empty_without_playwright(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("playwright"):
            raise ImportError("no playwright")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert ee._render_html("https://a.example.com") == ""


def test_close_browser_is_safe_when_idle(monkeypatch):
    monkeypatch.setattr(ee, "_browser", None)
    monkeypatch.setattr(ee, "_playwright", None)
    ee._close_browser()
    assert ee._browser is None
    assert ee._playwright is None
