"""Builds the OpenAPI 3.1 document from the route registry and the Pydantic models."""
from __future__ import annotations

from pydantic.json_schema import models_json_schema

from . import models as m
from .registry import OPERATIONS

MODELS = [m.MarketOverview, m.TrendingList, m.StockList, m.StockDetail, m.Price, m.PriceHistory,
          m.Watchlist, m.WatchlistItem, m.ErrorResponse]


def build_openapi() -> dict:
    _, defs = models_json_schema([(x, "serialization") for x in MODELS], by_alias=True,
                                 ref_template="#/components/schemas/{model}")
    paths: dict = {}
    for op in OPERATIONS:
        o = {"operationId": op.operation_id, "summary": op.summary, "tags": [op.tag]}
        if op.description:
            o["description"] = op.description
        if op.params:
            o["parameters"] = [{"name": p.name, "in": p.location, "required": p.required or p.location == "path",
                                "description": p.description, "schema": p.schema,
                                **({"example": p.example} if p.example is not None else {})} for p in op.params]
        o["responses"] = {}
        for r in op.responses:
            body = {"description": r.description}
            if r.model:
                body["content"] = {"application/json": {
                    "schema": {"$ref": f"#/components/schemas/{r.model.__name__}"},
                    "examples": {k: {"value": v} for k, v in r.examples.items()}}}
            if r.status in (429, 503):
                body["headers"] = {"Retry-After": {"description": "Seconds to wait", "schema": {"type": "integer"}}}
            o["responses"][str(r.status)] = body
        if op.auth:
            o["security"] = [{"bearerAuth": []}]
        paths.setdefault(op.path, {})[op.method.lower()] = o
    return {
        "openapi": "3.1.0",
        "info": {"title": "Personal Investment Dashboard API", "version": "1.0.0",
                 "description": "Delayed US market data (NYSE, Nasdaq common stock) and a private Watchlist. "
                                "Prices carry providerTime and a freshness label; a missing price is null, never 0."},
        "servers": [{"url": "https://api.dashboard.example.com"}],
        "tags": [{"name": "Market"}, {"name": "Watchlist"}],
        "paths": paths,
        "components": {"schemas": defs["$defs"],
                       "securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT",
                                                          "description": "Access token from the Identity Provider (OIDC)"}}},
    }
