"""Starlette application (Starlette is the ASGI toolkit FastAPI is built on).
Run:   uvicorn app.main:app --port 8000      -> http://localhost:8000/docs
"""
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

from . import routes  # noqa: F401  (registers operations)
from .openapi import build_openapi
from .registry import OPERATIONS
from .routes import ApiError


def endpoint(op):
    async def handle(request: Request):
        try:
            result = await op.handler(request)
        except ApiError as e:
            return JSONResponse(e.body, status_code=e.status, headers=e.headers)
        return result if not isinstance(result, dict) else JSONResponse(result)
    return handle


async def openapi_json(request):
    return JSONResponse(build_openapi())


async def docs(request):
    return HTMLResponse("""<!doctype html><html><head><title>Dashboard API</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui.css"></head>
<body><div id="ui"></div><script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
<script>SwaggerUIBundle({url:'/openapi.json',dom_id:'#ui'})</script></body></html>""")


app = Starlette(routes=[Route(op.path, endpoint(op), methods=[op.method]) for op in OPERATIONS]
                + [Route("/openapi.json", openapi_json), Route("/docs", docs)])
