
import os
import httpx

from contextlib import asynccontextmanager
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

NETMIRROR_BASE = os.environ.get(
    "NETMIRROR_BASE", "https://net79.cc"
).rstrip("/")

_proxy = (
    os.environ.get("HTTP_PROXY")
    or os.environ.get("http_proxy")
    or None
)

_verify = os.environ.get("SSL_CA_BUNDLE") or True


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.client = httpx.AsyncClient(
        timeout=httpx.Timeout(
            connect=5.0,
            read=12.0,
            write=5.0,
            pool=3.0
        ),
        limits=httpx.Limits(
            max_connections=30,
            max_keepalive_connections=20,
            keepalive_expiry=30
        ),
        follow_redirects=True,
        trust_env=False,
        proxy=_proxy,
        verify=_verify
    )

    yield

    await app.state.client.aclose()


app = FastAPI(
    title="MovieBox Resolver",
    version="5.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"]
)


@app.get("/")
async def resolve(
    tmdbId: int = Query(None, gt=0),
    type: str = Query("movie", pattern="^(movie|tv)$"),
    subjectId: str = Query(None, min_length=1),
    season: int = Query(None, ge=1),
    episode: int = Query(None, ge=1)
):
    client = app.state.client

    # ==================================
    # 1. FETCH LANGUAGE VARIANTS
    # ==================================
    if tmdbId is not None:

        if subjectId:
            return JSONResponse(
                {"ok": False, "reason": "Use either tmdbId or subjectId"},
                status_code=400
            )

        if season is not None or episode is not None:
            return JSONResponse(
                {"ok": False, "reason": "Season and episode are only used with subjectId"},
                status_code=400
            )

        try:
            response = await client.get(
                f"{NETMIRROR_BASE}/api/variants-tmdb/{type}/{tmdbId}"
            )

            response.raise_for_status()
            data = response.json()

            variants = data.get("variants") or []

            return {
                "ok": True,
                "tmdbId": tmdbId,
                "type": type,
                "title": data.get("title"),
                "totalVariants": len(variants),
                "variants": variants
            }

        except httpx.TimeoutException:
            return JSONResponse(
                {"ok": False, "reason": "MovieBox request timed out"},
                status_code=504
            )

        except httpx.HTTPStatusError as e:
            return JSONResponse(
                {"ok": False, "reason": f"MovieBox HTTP {e.response.status_code}"},
                status_code=502
            )

        except httpx.RequestError as e:
            return JSONResponse(
                {"ok": False, "reason": f"Network error: {str(e)[:150]}"},
                status_code=502
            )

        except Exception as e:
            return JSONResponse(
                {"ok": False, "reason": str(e)[:200]},
                status_code=500
            )

    # ==================================
    # 2. FETCH SELECTED LANGUAGE QUALITIES
    # ==================================
    if subjectId:

        if type == "tv":
            if season is None or episode is None:
                return JSONResponse(
                    {
                        "ok": False,
                        "reason": "TV requires season and episode"
                    },
                    status_code=400
                )
        elif season is not None or episode is not None:
            return JSONResponse(
                {
                    "ok": False,
                    "reason": "Season and episode are only valid for TV"
                },
                status_code=400
            )

        try:
            params = {"subjectId": subjectId}

            if type == "tv":
                params["se"] = season
                params["ep"] = episode

            response = await client.get(
                f"{NETMIRROR_BASE}/api/download-info",
                params=params
            )

            response.raise_for_status()
            data = response.json()

            qualities = []

            for q in data.get("qualities") or []:
                url = q.get("url") or ""

                if url.startswith("/"):
                    url = NETMIRROR_BASE + url

                qualities.append({
                    "res": q.get("res"),
                    "size": q.get("size"),
                    "url": url,
                    "raw": q.get("raw") or ""
                })

            qualities.sort(
                key=lambda x: int(
                    str(x["res"] or "0").lower().replace("p", "")
                ),
                reverse=True
            )

            return {
                "ok": bool(qualities),
                "subjectId": subjectId,
                "type": type,
                "season": season if type == "tv" else None,
                "episode": episode if type == "tv" else None,
                "totalQualities": len(qualities),
                "qualities": qualities
            }

        except httpx.TimeoutException:
            return JSONResponse(
                {"ok": False, "reason": "MovieBox request timed out"},
                status_code=504
            )

        except httpx.HTTPStatusError as e:
            return JSONResponse(
                {"ok": False, "reason": f"MovieBox HTTP {e.response.status_code}"},
                status_code=502
            )

        except httpx.RequestError as e:
            return JSONResponse(
                {"ok": False, "reason": f"Network error: {str(e)[:150]}"},
                status_code=502
            )

        except Exception as e:
            return JSONResponse(
                {"ok": False, "reason": str(e)[:200]},
                status_code=500
            )

    return JSONResponse(
        {
            "ok": False,
            "reason": "Provide tmdbId or subjectId"
        },
        status_code=400
    )


@app.get("/health")
async def health():
    return {"ok": True}
