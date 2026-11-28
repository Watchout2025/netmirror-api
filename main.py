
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
    title="NetMirror Resolver",
    version="3.0.0",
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
        "version": "3.0.0"
    }


@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/resolve")
async def resolve(
    tmdbId: int = Query(..., gt=0),
    type: str = Query("movie", pattern="^(movie|tv)$")
):
    client = app.state.client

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
            {
                "ok": False,
                "reason": "MovieBox request timed out"
            },
            status_code=504
        )

    except httpx.HTTPStatusError as e:
        return JSONResponse(
            {
                "ok": False,
                "reason": f"MovieBox HTTP {e.response.status_code}"
            },
            status_code=502
        )

    except httpx.RequestError as e:
        return JSONResponse(
            {
                "ok": False,
                "reason": f"Network error: {str(e)[:150]}"
            },
            status_code=502
        )

    except Exception as e:
        return JSONResponse(
            {
                "ok": False,
                "reason": str(e)[:200]
            },
            status_code=500
        )
