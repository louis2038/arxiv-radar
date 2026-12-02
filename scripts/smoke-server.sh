#!/usr/bin/env bash
# Real Podman smoke test; the unique test volume is never a deployment volume.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
name="veille-smoke-${work##*.}"
name=${name,,}
image="localhost/$name:smoke"
container_created=false
volume_created=false
image_built=false
cleanup() {
  if $container_created; then podman rm -f "$name" >/dev/null || true; fi
  if $volume_created; then podman volume rm "$name" >/dev/null || true; fi
  if $image_built; then podman image rm "$image" >/dev/null || true; fi
  rm -r -- "$work"
}
trap cleanup EXIT

podman build -t "$image" .
image_built=true
podman run --rm "$image" python -c $'from pathlib import Path\nfrom shutil import which\nfrom importlib.util import find_spec\nimport os\nassert os.getuid() != 0\nassert not any(which(x) for x in ("chromium", "google-chrome", "brave", "Xvfb", "chromedriver"))\nassert not any(find_spec(x) for x in ("selenium", "seleniumbase", "playwright"))\nassert not list(Path("/app").rglob("*.sqlite3")) and not list(Path("/app").rglob(".env"))\nassert not list(Path("/data").iterdir())'

umask 077
python=${PYTHON:-python3}
"$python" - "$work/env" "$work/export.json" <<'PY'
import json
import secrets
import sys
from pathlib import Path
Path(sys.argv[1]).write_text(f'VEILLE_SESSION_SECRET={secrets.token_urlsafe(32)}\nVEILLE_IMPORT_TOKEN={secrets.token_urlsafe(32)}\n')
article = dict(arxiv_id='1706.03762', date='2017-06-12', title='Paper', abstract='Abstract', categories=['quant-ph'], authors=['Example'])
Path(sys.argv[2]).write_text(json.dumps({'articles': [article]}))
PY
podman volume create "$name" >/dev/null
volume_created=true
podman run --rm --env-file "$work/env" -v "$name:/data" "$image" python -c \
 'from pathlib import Path; from os import environ; from server_store import ServerStore; p=Path(environ["VEILLE_DB"]); ServerStore.initialize(p); s=ServerStore(p); s.create_account("tester", "test-password"); s.connection.close()'

start() {
  podman run -d --name "$name" --env-file "$work/env" -v "$name:/data" -p 127.0.0.1::8765 "$image" >/dev/null
  container_created=true
  binding=$(podman port "$name" 8765/tcp)
  default_bind=${binding%:*}; test "$default_bind" = 127.0.0.1
  url="http://$binding"
  for ((i=0; i<40; i++)); do
    if curl --silent --fail --max-time 1 "$url/login" >/dev/null 2>&1; then return; fi
    sleep .25
  done
  podman logs "$name" >&2
  return 1
}

browser_request() {
  "$python" - "$url" <<'PY'
import http.cookiejar
import json
import re
import sys
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor
base = sys.argv[1]
client = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
with client.open(base + '/login', timeout=5) as response:
    csrf = re.search(rb'name="csrf_token" value="([^"]+)"', response.read())[1].decode()
form = urlencode(dict(username='tester', password='test-password', csrf_token=csrf)).encode()
with client.open(base + '/login', form, timeout=5) as response:
    assert response.url == base + '/', response.url
with client.open(base + '/api/data', timeout=5) as response:
    data = json.load(response)
print(data['articles'][0]['arxiv_id'])
PY
}

mcp_push() {
  VEILLE_IMPORT_TOKEN=$(grep '^VEILLE_IMPORT_TOKEN=' "$work/env" | cut -d= -f2-) \
    "$python" push_articles.py --server "$url" --input "$work/export.json"
}

start
first_counts=$(mcp_push); test "$first_counts" = 'Import: 1 new articles, 0 already known.'
replay_counts=$(mcp_push); test "$replay_counts" = 'Import: 0 new articles, 1 already known.'
test "$(browser_request)" = '1706.03762'
podman rm -f "$name" >/dev/null
container_created=false
start
visible_id_after_recreate=$(browser_request); test "$visible_id_after_recreate" = '1706.03762'
printf 'Podman smoke passed: native MCP, loopback, web authentication, deduplication and persistent SQLite.\n'
