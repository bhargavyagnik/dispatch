"""Write ignored local settings for a dedicated Supabase project."""

import argparse
import getpass
import os
from pathlib import Path
import subprocess
import json
import re

root = Path(__file__).resolve().parents[1]
os.chdir(root)
os.umask(0o077)
private = root / ".dispatch"
private.mkdir(exist_ok=True)
parser = argparse.ArgumentParser()
parser.add_argument("--local", action="store_true")
args = parser.parse_args()


def run(argv):
    return subprocess.check_output(argv, text=True, timeout=90).strip()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o600)


if args.local:
    status = json.loads(run(["npx", "--yes", "supabase", "status", "-o", "json"]))
    url = status["API_URL"]
    anon = status["ANON_KEY"]
    service = status["SERVICE_ROLE_KEY"]
    psql = ["psql", "-XqAt", "-v", "ON_ERROR_STOP=1", status["DB_URL"]]
    run(psql + ["-f", "supabase/schema.sql"])
    row = run(psql + ["-f", "supabase/seed.sql"])
    cache = private / "local-device"
    if row:
        write(cache, row.split("|")[-1])
    device = cache.read_text()
else:
    url = input("Project URL: ").strip().rstrip("/")
    anon = getpass.getpass("Anon or publishable key: ").strip()
    service = getpass.getpass("Worker service_role key: ").strip()
    device = getpass.getpass("Device key returned by seed.sql: ").strip()
if not (url.startswith("https://") or args.local) or not all([anon, service, device]):
    raise SystemExit("Incomplete configuration")
if anon == service or anon.startswith("sb_secret_"):
    raise SystemExit("Use the public client key")
if not re.fullmatch(r"[a-zA-Z0-9_-]{16,72}", device):
    raise SystemExit("Invalid device key")
env = root / "worker/.env"
old = env.read_text() if env.exists() else (root / "worker/.env.example").read_text()
rest = "".join(
    line
    for line in old.splitlines(True)
    if not line.startswith(("SUPABASE_URL=", "SUPABASE_SERVICE_ROLE_KEY="))
)
write(env, f"SUPABASE_URL={url}\nSUPABASE_SERVICE_ROLE_KEY={service}\n" + rest)
props = root / "wear-app/local.properties"
old = props.read_text() if props.exists() else ""
rest = "".join(
    line + "\n"
    for line in old.splitlines()
    if not line.startswith(("SUPABASE_URL=", "ANON_KEY=", "DEVICE_KEY="))
)
write(props, rest + f"SUPABASE_URL={url}\nANON_KEY={anon}\nDEVICE_KEY={device}\n")
write(
    private / "client.json",
    json.dumps(dict(url=url, anon=anon, device=device), indent=2),
)
print(
    "Configured worker/.env, wear-app/local.properties and .dispatch/client.json. Keep them private."
)
