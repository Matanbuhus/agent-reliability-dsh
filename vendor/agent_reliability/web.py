"""Read-only web view for the Knowledge Vault (stdlib http.server, no dependencies)."""
from __future__ import annotations

import html
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, quote, unquote, urlparse

from .journal import ErrorJournal


def _page(title: str, body: str) -> str:
    return (
        "<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:980px;margin:24px auto;padding:0 16px;line-height:1.45}"
        "table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ddd;padding:6px;text-align:left;vertical-align:top}"
        "code{background:#f4f4f4;padding:1px 4px} .muted{color:#666} a{color:#0b57d0}"
        "input[type=search]{width:340px;padding:6px}</style></head><body>"
        "<p><a href='/'>Главная</a> · <a href='/archive'>Архив</a> · <a href='/export'>Экспорт .md</a></p>"
        f"<h1>{html.escape(title)}</h1>{body}</body></html>"
    )


def render_home(jr: ErrorJournal) -> str:
    stats = jr.stats()
    items = jr.rules(include_archived=False)
    rows = []
    for e in items:
        eid = quote(str(e.get("id", "")))
        rows.append(
            f"<tr><td><a href='/entry/{eid}'><code>{html.escape(str(e.get('id','')))}</code></a></td>"
            f"<td>{html.escape(str(e.get('cat','')))}</td>"
            f"<td>{html.escape(str(e.get('symptom','')))}</td>"
            f"<td>{html.escape(str(e.get('rule','')))}</td></tr>"
        )
    if not rows:
        rows.append("<tr><td colspan='4' class='muted'>Активных правил пока нет.</td></tr>")
    body = (
        f"<p class='muted'>Всего: {stats['total']} · активных: {stats['active']} · архив: {stats['archived']}</p>"
        "<form action='/search' method='get'><input type='search' name='q' placeholder='Поиск по симптом/причина/правило'>"
        " <button type='submit'>Найти</button></form>"
        "<h2>Активные правила</h2><table><tr><th>ID</th><th>Тип</th><th>Симптом</th><th>Правило</th></tr>"
        + "".join(rows) + "</table>"
    )
    return _page("Knowledge Vault", body)


def render_search(jr: ErrorJournal, query: str) -> str:
    q = (query or "").strip()
    results = jr.search(q, limit=50) if q else []
    body = (
        "<form action='/search' method='get'><input type='search' name='q' "
        f"value='{html.escape(q)}' placeholder='Поиск'> <button type='submit'>Найти</button></form>"
        f"<p class='muted'>Запрос: <code>{html.escape(q)}</code> · найдено: {len(results)}</p>"
    )
    if results:
        rows = []
        for e in results:
            eid = quote(str(e.get("id", "")))
            status = "активное" if e.get("active", True) else "архив"
            rows.append(
                f"<tr><td><a href='/entry/{eid}'><code>{html.escape(str(e.get('id','')))}</code></a></td>"
                f"<td>{html.escape(str(e.get('cat','')))}</td>"
                f"<td>{html.escape(str(e.get('symptom','')))}</td>"
                f"<td>{html.escape(str(e.get('rule','')))}</td><td>{status}</td></tr>"
            )
        body += "<table><tr><th>ID</th><th>Тип</th><th>Симптом</th><th>Правило</th><th>Статус</th></tr>" + "".join(rows) + "</table>"
    elif q:
        body += "<p class='muted'>Ничего не найдено.</p>"
    return _page("Поиск по Knowledge Vault", body)


def render_archive(jr: ErrorJournal) -> str:
    items = [e for e in jr.rules(include_archived=True) if not e.get("active", True)]
    rows = []
    for e in items:
        eid = quote(str(e.get("id", "")))
        rows.append(
            f"<tr><td><a href='/entry/{eid}'><code>{html.escape(str(e.get('id','')))}</code></a></td>"
            f"<td>{html.escape(str(e.get('cat','')))}</td>"
            f"<td>{html.escape(str(e.get('symptom','')))}</td>"
            f"<td>{html.escape(str(e.get('rule','')))}</td></tr>"
        )
    if not rows:
        rows.append("<tr><td colspan='4' class='muted'>Архив пуст.</td></tr>")
    body = "<table><tr><th>ID</th><th>Тип</th><th>Симптом</th><th>Правило</th></tr>" + "".join(rows) + "</table>"
    return _page("Архив Knowledge Vault", body)


def render_entry(jr: ErrorJournal, eid: str) -> Optional[str]:
    for e in jr.load(all=True):
        if str(e.get("id")) == eid:
            status = "активное" if e.get("active", True) else "архив"
            body = (
                f"<p><code>{html.escape(eid)}</code> · {html.escape(str(e.get('cat','')))} · {status}</p>"
                f"<p><b>Симптом:</b> {html.escape(str(e.get('symptom','')))}</p>"
                f"<p><b>Причина:</b> {html.escape(jr._cause_of(e))}</p>"
                f"<p><b>Правило:</b> {html.escape(str(e.get('rule','')))}</p>"
                f"<p class='muted'>Где: {html.escape(str(e.get('where','')))} · дата: {html.escape(str(e.get('date','')))}</p>"
            )
            return _page(f"Запись {eid}", body)
    return None


def make_server(root: str | Path, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    jr = ErrorJournal(Path(root).resolve())

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # keep test/server output quiet
            return

        def _send(self, code: int, text: str, ctype: str = "text/html; charset=utf-8") -> None:
            data = text.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            u = urlparse(self.path)
            path = u.path
            try:
                if path == "/":
                    self._send(200, render_home(jr))
                elif path == "/archive":
                    self._send(200, render_archive(jr))
                elif path == "/search":
                    q = parse_qs(u.query).get("q", [""])[0]
                    self._send(200, render_search(jr, q))
                elif path.startswith("/entry/"):
                    eid = unquote(path[len("/entry/"):])
                    page = render_entry(jr, eid)
                    if page is None:
                        self._send(404, _page("Не найдено", "<p>Запись не найдена.</p>"))
                    else:
                        self._send(200, page)
                elif path == "/export":
                    self._send(200, jr.export_markdown(), "text/markdown; charset=utf-8")
                else:
                    self._send(404, _page("Не найдено", "<p>Страница не найдена.</p>"))
            except Exception as e:  # noqa: BLE001
                self._send(500, _page("Ошибка", f"<pre>{html.escape(str(e))}</pre>"))

    return ThreadingHTTPServer((host, int(port)), Handler)


def serve(root: str | Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    srv = make_server(root, host, port)
    h, p = srv.server_address[0], srv.server_address[1]
    print(f"Knowledge Vault: http://{h}:{p}/", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
