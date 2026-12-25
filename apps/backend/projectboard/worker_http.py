"""Bound decoded worker responses even when Content-Length is absent or compressed."""
import json
from hashlib import sha256
from time import monotonic

MAX_RESPONSE_BYTES = 8 * 1024 * 1024


def worker_json(client, method, url, *, allow_empty=False, deadline=None, revalidate=False,
                cache_scope=None, page_cache=None, **kwargs):
    if deadline is not None:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("Worker deadline")
        kwargs["timeout"] = min(remaining, kwargs.get("timeout", 20.0))
    cached = None
    if revalidate and method == "GET":
        # Bounded by client or serial worker. Scope includes integration, URL, query and auth.
        # Never retain credentials as keys. Every reuse requires a fresh 304.
        digest = sha256(json.dumps([cache_scope, url, kwargs.get("params"), kwargs.get("headers")],
                                   sort_keys=True).encode()).digest()
        cache = page_cache if page_cache is not None else getattr(client, "_pb_pages", None)
        if cache is None:
            cache = client._pb_pages = {}
        cached = cache.pop(digest, None)
        if cached and monotonic() - cached[0] < 900:
            kwargs["headers"] = {**kwargs.get("headers", {}), "If-None-Match": cached[1]}
        else:
            cached = None
    else:
        cache = None
    with client.stream(method, url, **kwargs) as response:
        if cached and response.status_code == 304:
            if ("no-store" not in response.headers.get("cache-control", "").lower()
                    and "vary" not in response.headers and "set-cookie" not in response.headers):
                cache[digest] = cached
            return json.loads(cached[2])
        response.raise_for_status()
        body = bytearray()
        for block in response.iter_bytes(chunk_size=32768):
            if deadline is not None and monotonic() >= deadline:
                raise TimeoutError("Worker deadline")
            if len(block) > MAX_RESPONSE_BYTES - len(body):
                raise ValueError("Worker response too large")
            body.extend(block)
    if not body and allow_empty:
        return None
    decoded = json.loads(body)
    if cache is not None and len(body) <= 64 * 1024:
        tag = response.headers.get("etag", "")
        if (response.status_code == 200 and tag and len(tag) <= 256 and tag.isascii()
                and tag.isprintable() and "no-store" not in response.headers.get("cache-control", "").lower()
                and "set-cookie" not in response.headers and "vary" not in response.headers):
            if len(cache) >= 8:
                del cache[next(iter(cache))]
            cache[digest] = (monotonic(), tag, body)
    return decoded
