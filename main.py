
import os
import asyncio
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

# Maximum simultaneous download-info requests
semaphore = asyncio.Semaphore(10)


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
    title="NetMirror Resolver",
    version="2.1.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"]
)


@app.get("/")
async def root():
    return {
        "ok": True,
        "service": "netmirror-resolver",
        "version": "2.1.0"
    }


@app.get("/health")
async def health():
    return {"ok": True}


async def get_variant_qualities(
    client,
    variant,
    media_type,
    season,
    episode
):
    language = variant.get("language") or "Unknown"
    subject_id = str(variant.get("dubSubjectId") or "")

    if not subject_id:
        return {
            "language": language,
            "ok": False,
            "reason": "no subjectId",
            "qualities": []
        }

    params = {"subjectId": subject_id}

    if media_type == "tv":
        params["se"] = season
        params["ep"] = episode

    try:
        async with semaphore:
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
            key=lambda x: int(x["res"] or 0),
            reverse=True
        )

        return {
            "language": language,
            "subjectId": subject_id,
            "ok": bool(qualities),
            "qualities": qualities
        }

    except (httpx.TimeoutException, httpx.RequestError) as e:
        return {
            "language": language,
            "subjectId": subject_id,
            "ok": False,
            "reason": f"Network error: {str(e)[:150]}",
            "qualities": []
        }

    except Exception as e:
        return {
            "language": language,
            "subjectId": subject_id,
            "ok": False,
            "reason": str(e)[:150],
            "qualities": []
        }


@app.get("/resolve")
async def resolve(
    tmdbId: int = Query(..., gt=0),
    type: str = Query("movie", pattern="^(movie|tv)$"),
    season: int = Query(0, ge=0),
    episode: int = Query(0, ge=0)
):
    client = app.state.client

    if type == "tv" and (season < 1 or episode < 1):
        return JSONResponse(
            {
                "ok": False,
                "reason": "TV requires season and episode"
            },
            status_code=400
        )

    try:
        # Fetch all language variants
        response = await client.get(
            f"{NETMIRROR_BASE}/api/variants-tmdb/{type}/{tmdbId}",
            timeout=10.0
        )

        if response.status_code != 200:
            return JSONResponse({
                "ok": False,
                "reason": f"variants HTTP {response.status_code}"
            }, status_code=502)

        data = response.json()
        variants = data.get("variants") or []

        if not variants:
            return {
                "ok": False,
                "reason": "no variants"
            }

        # Fetch every language concurrently
        results = await asyncio.gather(
            *[
                get_variant_qualities(
                    client,
                    variant,
                    type,
                    season,
                    episode
                )
                for variant in variants
            ]
        )

        successful = [
            item for item in results
            if item["ok"]
        ]

        return {
            "ok": bool(successful),
            "tmdbId": tmdbId,
            "type": type,
            "title": data.get("title"),
            "totalVariants": len(results),
            "availableVariants": len(successful),
            "variants": results
        }

    except httpx.TimeoutException:
        return JSONResponse({
            "ok": False,
            "reason": "NetMirror request timed out"
        }, status_code=504)

    except httpx.RequestError as e:
        return JSONResponse({
            "ok": False,
            "reason": f"Network error: {str(e)[:150]}"
        }, status_code=502)

    except Exception as e:
        return JSONResponse({
            "ok": False,
            "reason": str(e)[:200]
        }, status_code=500)
