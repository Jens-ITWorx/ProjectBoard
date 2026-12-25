"""PB-2106: hold the answers that the tests receive against the documented contract.

In production a documented response is only documentation (projectboard/responses.py), so a route and its model could
drift apart unnoticed. Here every successful JSON answer is validated against its model: types exactly as sent, and no
field that the model does not name.
"""
from functools import lru_cache

from fastapi.routing import iter_route_contexts
from pydantic import TypeAdapter, ValidationError
from starlette.routing import compile_path

adapter = lru_cache(maxsize=None)(TypeAdapter)


@lru_cache(maxsize=None)
def documented_routes(app):
    return [(compile_path(route.path)[0], route) for route in iter_route_contexts(app.routes) if route.path and route.methods]


def documented_model(route, status):
    model = ((route.responses or {}).get(status) or {}).get("model")
    if model is None and status == (route.status_code or 200):
        model = route.response_model
    return model


def check(app, method, response):
    """Fail when a successful JSON answer differs from what the API documents for it."""
    if not response.is_success or response.status_code == 204:
        return
    if not response.headers.get("content-type", "").startswith("application/json"):
        return
    path = response.request.url.path
    route = next((route for pattern, route in documented_routes(app) if method.upper() in route.methods and pattern.match(path)), None)
    # The executor's own protocol is not part of this contract (execution_routes.py leaves it out of the schema).
    if route is None or not getattr(route, "include_in_schema", False):
        return
    where = f"{method.upper()} {route.path} ({response.status_code})"
    model = documented_model(route, response.status_code)
    assert model is not None, f"{where} has no documented model; add responses=returns(...) from projectboard/responses.py"
    try:
        adapter(model).validate_json(response.content, strict=True, extra="forbid")
    except ValidationError as error:
        raise AssertionError(f"{where} does not match its documented model: {error}") from None
