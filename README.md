# NetMirror Resolver

Small FastAPI service that resolves NetMirror direct MP4 streams as JSON.

NetMirror sends no CORS headers, so the browser cannot call its API
directly — this service does the two API calls server-side and returns
the stream URLs. **Video bytes never pass through here**: the browser
plays NetMirror's own proxy URL (`net79.cc/api/proxy/video`) directly.

## Endpoints

- `GET /` — health check
- `GET /resolve?tmdbId=597&type=movie` — movie (Titanic)
- `GET /resolve?tmdbId=1396&type=tv&season=1&episode=1` — TV episode (Breaking Bad S1E1)

Picks the Hindi dub variant first, else Default. Returns qualities
(1080/720/480/360) with proxy MP4 URLs, highest first.

## Deploy (Render, free, no card)

- Build Command: `pip install -r requirements.txt`
- Start Command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
- Instance Type: Free

Env (optional): `NETMIRROR_BASE` to override the NetMirror domain
(default `https://net79.cc` — the domain rotates).
