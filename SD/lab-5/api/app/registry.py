"""Small route registry: every operation is declared once in code; the Starlette routes
and the OpenAPI document are both generated from these declarations."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel


@dataclass
class Param:
    name: str
    location: str                 # "path" | "query"
    schema: dict
    description: str = ""
    required: bool = False
    example: Any = None


@dataclass
class Resp:
    status: int
    description: str
    model: type[BaseModel] | None = None
    examples: dict[str, Any] = field(default_factory=dict)   # name -> example value


@dataclass
class Operation:
    method: str
    path: str
    operation_id: str
    summary: str
    tag: str
    handler: Callable
    params: list[Param] = field(default_factory=list)
    responses: list[Resp] = field(default_factory=list)
    auth: bool = True
    description: str = ""


OPERATIONS: list[Operation] = []


def operation(method: str, path: str, **kw):
    def wrap(fn):
        OPERATIONS.append(Operation(method=method, path=path, handler=fn, **kw))
        return fn
    return wrap
