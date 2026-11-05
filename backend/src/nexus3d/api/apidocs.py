"""The API's description, only when asked for (``NEXUS3D_API_DOCS=true``) and only for
administrators with a session (finding 4 of the test of 2026-11-05: ``/docs``,
``/redoc`` and ``/openapi.json`` were open to anyone, and ``/docs`` loaded an unpinned
script from a CDN). The reference is plain HTML made here: no script, no other origin,
the console's content security policy applies unchanged."""

from html import escape
from typing import Any

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

from nexus3d.api.security import AdminDep

DOCS_PATH = "/api/docs"
OPENAPI_PATH = "/api/v1/openapi.json"
_METHODS = ("get", "post", "put", "patch", "delete")


def _reference(document: dict[str, Any]) -> str:
    info = document.get("info", {})
    title = escape(f"{info.get('title', 'API')} {info.get('version', '')}".strip())
    parts = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        f"<title>{title}</title></head><body>",
        f"<h1>{title}</h1>",
        f'<p>The machine-readable description: <a href="{OPENAPI_PATH}">{OPENAPI_PATH}</a>.</p>',
    ]
    for path, operations in sorted(document.get("paths", {}).items()):
        for method in _METHODS:
            op = operations.get(method)
            if not isinstance(op, dict):
                continue
            parts.append(f"<h2><code>{method.upper()} {escape(path)}</code></h2>")
            if op.get("summary"):
                parts.append(f"<p>{escape(str(op['summary']))}</p>")
            if op.get("description"):
                parts.append(f"<pre>{escape(str(op['description']))}</pre>")
            params = [p for p in op.get("parameters", []) if isinstance(p, dict)]
            if params:
                items = "".join(
                    f"<li><code>{escape(str(p.get('name', '')))}</code> "
                    f"({escape(str(p.get('in', '')))}"
                    f"{', required' if p.get('required') else ''})</li>"
                    for p in params
                )
                parts.append(f"<ul>{items}</ul>")
    parts.append("</body></html>")
    return "\n".join(parts)


def install_api_docs(app: FastAPI) -> None:
    @app.get(OPENAPI_PATH, include_in_schema=False)
    def openapi_document(_admin: AdminDep) -> JSONResponse:
        return JSONResponse(app.openapi())

    @app.get(DOCS_PATH, include_in_schema=False)
    def reference(_admin: AdminDep) -> HTMLResponse:
        return HTMLResponse(_reference(app.openapi()))
