"""The images and the entry text of the plugin catalog (Spec 41 section 15).

``GET /api/v1/plugins/assets/<source>/<revision>/<path>`` serves one image: one the cached catalog
lists, at the revision of that catalog and checked against its size and SHA-256, or one that the
README of a release names, at the commit of that release and within the limits of such a picture.
Both must have the magic bytes of a WebP, PNG or JPEG; it serves no other type, so no image carries
script, and with these four headers only. ``GET /api/v1/plugins/entry?id=&version=`` gives the
description and the changelog of one version of an item as text (never HTML), from its release. The
page never loads an image from the internet.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse, Response

from vector_trading.errors import ConfigError, DataError
from vector_trading.server.remote import make_error_body
from vector_trading.services.plugin_sources import files

router = APIRouter(prefix="/plugins", tags=["plugin catalog"])

#: Exactly these four, on every image.
ASSET_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "immutable",
}


def _refuse(kind: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(make_error_body(kind, message), status_code=status)


@router.get("/assets/{source}/{revision}/{path:path}", response_model=None)
def asset(source: str, revision: str, path: str) -> Any:
    try:
        data, media = files.read_asset(source, revision, path)
    except files.NotListed:
        return _refuse("NOT_FOUND", "not found", 404)
    except ConfigError as exc:
        return _refuse("REFUSED", str(exc)[:300], 422)
    except DataError as exc:
        return _refuse("UNAVAILABLE", str(exc)[:300], 503)
    return Response(data, media_type=media, headers=ASSET_HEADERS)


@router.get("/entry", response_model=None)
def entry(
    id: str = Query(..., min_length=1, max_length=100),
    version: str | None = Query(None, min_length=1, max_length=64),
) -> Any:
    try:
        return files.read_entry(id, version=version)
    except files.NotListed:
        return _refuse("NOT_FOUND", "not found", 404)
    except ConfigError as exc:
        return _refuse("REFUSED", str(exc)[:300], 422)
    except DataError as exc:
        return _refuse("UNAVAILABLE", str(exc)[:300], 503)
