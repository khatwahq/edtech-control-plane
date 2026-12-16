"""``/preview/<version>/…``: the platform's brand-preview bundle of one release, served by Django from the panel's own
preview volume (read-only there). The files are the platform's public sample (no brand data, no secret), and the
page is shown in an opaque-origin sandboxed frame, so there is no login here, but NOTHING ELSE is served: only a
release whose preview state is ``ok``, only files the unpack stored, only the types of ``preview.CONTENT_TYPES``.

Headers (docs/design in the PR, the platform's contract v1):
- everywhere under ``/preview/`` (404s too): ``X-Content-Type-Options: nosniff`` and ``X-Frame-Options: SAMEORIGIN``;
- ``index.html``: the platform's CSP, exactly;
- every other file: ``Access-Control-Allow-Origin: *`` (an opaque-origin frame fetches its scripts and fonts
  cross-origin), and a sandboxing CSP so a file opened on its own in a tab (an SVG) has no access to the panel.
Django's own middleware leaves a CSP or an X-Frame-Options a view already set (``setdefault``), so the panel's
``DENY`` and its CSP stay what they are everywhere else.
"""

from __future__ import annotations

import re

from django.http import FileResponse, HttpResponse

from . import preview, preview_jobs
from .models import TAG_PATTERN

_TAG = re.compile(TAG_PATTERN)

INDEX_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; "
    "connect-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'"
)
ASSET_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'"


def _mark(response):
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Frame-Options"] = "SAMEORIGIN"
    return response


def _missing() -> HttpResponse:
    response = HttpResponse("Not found", status=404, content_type="text/plain; charset=utf-8")
    response["Content-Security-Policy"] = ASSET_CSP
    return _mark(response)


def serve(request, rest: str):
    if request.method not in ("GET", "HEAD"):
        response = HttpResponse("Method not allowed", status=405, content_type="text/plain; charset=utf-8")
        response["Allow"] = "GET, HEAD"
        return _mark(response)
    version, slash, tail = rest.partition("/")
    row = preview_jobs.serving(version) if slash and _TAG.fullmatch(version) else None
    found = preview.resolve(version, row.sha256, tail) if row is not None else None
    if found is None:
        return _missing()
    path, content_type = found
    response = FileResponse(open(path, "rb"), content_type=content_type)  # noqa: SIM115 (FileResponse closes it)
    if tail in ("", preview.INDEX):  # the page itself, however it was asked for
        response["Content-Security-Policy"] = INDEX_CSP
        response["Cache-Control"] = "no-cache"
    else:
        response["Content-Security-Policy"] = ASSET_CSP
        response["Access-Control-Allow-Origin"] = "*"
        response["Cache-Control"] = "public, max-age=300"
    return _mark(response)
