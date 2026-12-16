# Deploying CADlingua

Three ways to run it, from simplest to a public server. All of them use the same settings
(environment variables, see [.env.example](.env.example)).

| Variable | Meaning |
|---|---|
| `DEEPL_API_KEY` | DeepL key. Without it the service refuses to start, unless `ENGINE_DEMO=1`. |
| `SELF_HOSTED=1` | One trusted local user, no daily cap. Use it for a personal or team install. |
| `CADLINGUA_ODA_PATH` | CLI only: full path of the ODA File Converter (or its folder) for DWG input. Optional; see the README. |
| `ENGINE_DEMO=1` | No key needed, in the web app and the CLI: valid output DXF, labels only marked `[DE] …`. A banner (web) or a stderr note (CLI) says so. |
| `SOURCE_LANG`, `TARGET_LANG` | Default languages (DeepL codes). The page lets the user pick the target. |
| `GLOSSARY_<SRC>_<TGT>` | DeepL glossary id for one language pair, e.g. `GLOSSARY_ES_DE`, `GLOSSARY_EN_FR`. |
| `DOMAIN_PACK` | Path to a per-company domain pack JSON (see `engine/domains/example_industrial.json`). |
| `MAX_UPLOAD_MB`, `REQUEST_TIMEOUT_S`, `LOG_LEVEL` | Limits and logging. |
| `DATABASE_URL` | Optional `sqlite:///path/cadlingua.db`. Default is in memory, enough for `SELF_HOSTED=1`. |

## 1. On your own computer

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # then put your DeepL key in .env
uvicorn app.main:app --app-dir backend --port 8000 --env-file .env
```

Open http://127.0.0.1:8000. Check it with `python run_tests.py` (no key needed).

## 2. Docker

```bash
docker build -t cadlingua .
docker run -d --name cadlingua --restart unless-stopped \
  -p 8000:8000 --env-file .env cadlingua
curl http://127.0.0.1:8000/api/health
```

The image runs as a non-root user and has a health check on `/api/health`.

> Behind a corporate proxy or an antivirus that inspects HTTPS, `pip install` inside the build
> can fail with `CERTIFICATE_VERIFY_FAILED`. Build where the network is not intercepted, or add
> your organisation's CA certificate to the build.

## 3. A small server with HTTPS

Any Linux server with Docker works. Run the container
from step 2 bound to localhost only, and put a reverse proxy with automatic HTTPS in front,
for example [Caddy](https://caddyserver.com):

```bash
docker run -d --name cadlingua --restart unless-stopped \
  -p 127.0.0.1:8000:8000 --env-file .env cadlingua
```

`/etc/caddy/Caddyfile`:

```
translate.example.com {
    request_body {
        max_size 50MB
    }
    reverse_proxy 127.0.0.1:8000
}
```

Then `sudo systemctl reload caddy`. Point the DNS record of `translate.example.com` at the server first.

**Before exposing it to the internet:** `SELF_HOSTED=1` means *no login*. Anyone who can reach
the URL can spend your DeepL quota. Restrict access (VPN, IP allow-list, or HTTP basic auth in
Caddy with `basic_auth`) or keep it on an internal network.

## Updating

```bash
git pull
docker build -t cadlingua .
docker rm -f cadlingua && docker run -d --name cadlingua --restart unless-stopped \
  -p 127.0.0.1:8000:8000 --env-file .env cadlingua
```

No data needs migrating in self-hosted mode: uploads and results live in a temporary folder
that is deleted after each download.

## Running it as a public multi-user service

The building blocks exist (Supabase login with JWT verification, daily quota, rate limiting,
billing webhook ordering), but a few product decisions are still open and those code paths
fail loudly instead of guessing. See [docs/ROADMAP.md](docs/ROADMAP.md) before going that way.
