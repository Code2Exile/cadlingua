# Deploying CADlingua

Three ways to run it, from simplest to a public server. All of them use the same settings
(environment variables: the table below is the complete list; [.env.example](.env.example) is a template of the usual ones).

| Variable | Meaning |
|---|---|
| `DEEPL_API_KEY` | DeepL key. Without it the service refuses to start, unless `ENGINE_DEMO=1`. |
| `CADLINGUA_ODA_PATH` | CLI only: full path of the ODA File Converter (or its folder) for DWG input. Optional; see the README. |
| `ENGINE_DEMO=1` | No key needed, in the web app and the CLI: valid output DXF, labels only marked `[DE] …`. A banner (web) or a stderr note (CLI) says so. |
| `SOURCE_LANG`, `TARGET_LANG` | Default languages (DeepL codes). The page lets the user pick the target. |
| `GLOSSARY_<SRC>_<TGT>` | DeepL glossary id for one language pair, e.g. `GLOSSARY_ES_DE`, `GLOSSARY_EN_FR`. |
| `DOMAIN_PACK` | Path to a per-company domain pack JSON (see `engine/domains/example_industrial.json`; `public_corpus/domains/titleblock_es_de.json` for short title-block words). A missing or broken pack stops the start with its path and the cause. |
| `ALLOWED_HOSTS` | Extra host names the app may be reached by (comma separated). The app only answers write requests that come from `localhost`, `127.0.0.1` or `::1`; behind a reverse proxy or on a LAN, list the name or address people type, e.g. `translate.example.com`. |
| `CORS_ORIGINS`, `ALLOW_UNSAFE_CORS` | Web origins allowed to call the API from a browser (comma separated); empty by default. `*` is refused unless `ALLOW_UNSAFE_CORS=1`. |
| `MAX_UPLOAD_MB`, `LOG_LEVEL` | Upload size limit (default 50) and log level. There is no request timeout setting: a translation runs until it ends. |

## 1. On your own computer

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install ".[web]"                # installs the cadlingua package the web app imports, and its dependencies
cp .env.example .env                 # then put your DeepL key in .env
uvicorn app.main:app --app-dir backend --port 8000 --env-file .env
```

Open http://127.0.0.1:8000. Check it with `pip install -r requirements-dev.txt` (the checkout as an editable package, plus pytest) and `python run_tests.py` (no key needed).

## 2. Docker

```bash
docker build -t cadlingua .
docker run -d --name cadlingua --restart unless-stopped \
  -p 127.0.0.1:8000:8000 --env-file .env cadlingua
curl http://127.0.0.1:8000/api/health
```

`-p 127.0.0.1:8000:8000` publishes the port on this machine only. `-p 8000:8000` would publish it on every network
interface, and the service has no login: anyone who reaches it spends your DeepL quota. Leave it on `127.0.0.1`
unless you put access control in front (see the end of step 3).

The image runs as a non-root user and has a health check on `/api/health`. The CI does not build the image, so a
change can break it unnoticed: after updating, run `docker build` and the health check above.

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

Add `ALLOWED_HOSTS=translate.example.com` to `.env` (the proxy passes that name as `Host`, and the app only answers write requests that come under a name it knows), restart the container, then `sudo systemctl reload caddy`. Point the DNS record of `translate.example.com` at the server first.

**Before exposing it to the internet:** the service has *no login*. Anyone who can reach
the URL can spend your DeepL quota. The app also refuses write requests from another web origin or under another
host name (`ALLOWED_HOSTS`), which stops a web page in your own browser, not someone on your network. Restrict access (VPN, IP allow-list, or HTTP basic auth in
Caddy with `basic_auth`) or keep it on an internal network.

## Updating

```bash
git pull
docker build -t cadlingua .
docker rm -f cadlingua && docker run -d --name cadlingua --restart unless-stopped \
  -p 127.0.0.1:8000:8000 --env-file .env cadlingua
```

No data needs migrating: there is no database, and uploads and results live in a temporary folder
that is deleted after each download.
