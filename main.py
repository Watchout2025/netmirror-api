"""NetMirror direct-stream resolver (JSON only, no video bytes through here).

Flow (all server-side, because NetMirror sends no CORS headers):
  1. GET /api/variants-tmdb/{movie|tv}/{tmdbId}  -> language variants
  2. Pick Hindi dub first, else Default, else first variant
  3. GET /api/download-info?subjectId=... (&se=&ep= for TV)
     -> qualities, each a whole-file MP4 behind NetMirror's own proxy
     (/api/proxy/video). The browser plays that proxy URL directly,
     so video bytes never pass through this service.
"""
import os

import httpx
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

NETMIRROR_BASE = os.environ.get("NETMIRROR_BASE", "https://net79.cc").rstrip("/")

app = FastAPI(title="NetMirror Resolver", version="1.0.0")

# The site calls /resolve straight from the browser (no Vercel relay),
# so the API must allow cross-origin reads. It returns public stream
# URLs only — no auth, no user data.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)

_proxy = os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy") or None
# SSL_CA_BUNDLE: path to a CA bundle for TLS verification (only needed
# where an egress proxy MITMs TLS with a private CA; unset = system default).
_verify = os.environ.get("SSL_CA_BUNDLE") or True
_client = httpx.AsyncClient(
    timeout=30.0, follow_redirects=True, trust_env=False, proxy=_proxy, verify=_verify
)


def _pick_variant(variants):
    """Hindi dub first, else Default, else first variant."""
    if not variants:
        return None
    for v in variants:
        if "hindi" in str(v.get("language", "")).lower():
            return v
    for v in variants:
        if str(v.get("language", "")).strip().lower() == "default":
            return v
    return variants[0]


@app.get("/")
async def root():
    return {"ok": True, "service": "netmirror-resolver", "base": NETMIRROR_BASE}


@app.get("/resolve")
async def resolve(
    tmdbId: int = Query(..., gt=0),
    type: str = Query("movie", pattern="^(movie|tv)$"),
    season: int = Query(0, ge=0),
    episode: int = Query(0, ge=0),
):
    try:
        r = await _client.get(f"{NETMIRROR_BASE}/api/variants-tmdb/{type}/{tmdbId}")
        if r.status_code != 200:
            return JSONResponse({"ok": False, "reason": f"variants HTTP {r.status_code}"})
        data = r.json()
        variants = data.get("variants") or []
        picked = _pick_variant(variants)
        if not picked:
            return JSONResponse({"ok": False, "reason": "no variants"})
        subject_id = str(picked.get("dubSubjectId") or "")
        if not subject_id:
            return JSONResponse({"ok": False, "reason": "no subjectId"})

        params = {"subjectId": subject_id}
        if type == "tv":
            params["se"] = season
            params["ep"] = episode
        r2 = await _client.get(f"{NETMIRROR_BASE}/api/download-info", params=params)
        if r2.status_code != 200:
            return JSONResponse({"ok": False, "reason": f"download-info HTTP {r2.status_code}"})
        d2 = r2.json()
        qualities = []
        for q in d2.get("qualities") or []:
            url = q.get("url") or ""
            if url.startswith("/"):
                url = NETMIRROR_BASE + url
            qualities.append(
                {
                    "res": q.get("res"),
                    "size": q.get("size"),
                    "url": url,
                    "raw": q.get("raw") or "",
                }
            )
        qualities.sort(key=lambda x: x.get("res") or 0, reverse=True)
        if not qualities:
            return JSONResponse({"ok": False, "reason": "no qualities"})
        return {
            "ok": True,
            "tmdbId": tmdbId,
            "type": type,
            "title": data.get("title"),
            "language": picked.get("language"),
            "subjectId": subject_id,
            "qualities": qualities,
        }
    except Exception as e:
        return JSONResponse({"ok": False, "reason": str(e)[:200]})
