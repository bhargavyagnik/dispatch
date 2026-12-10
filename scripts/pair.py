# /// script
# dependencies = ["qrcode[pil]>=8,<9"]
# ///
"""Generate an offline, private pairing QR. The fragment is removed before the SDK loads."""

import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlencode, urlsplit
import qrcode

parser = argparse.ArgumentParser()
parser.add_argument("dashboard", help="HTTPS address of your own Dispatch dashboard")
parser.add_argument(
    "--phone-key",
    type=Path,
    help="File containing an optional separate phone device key",
)
parser.add_argument("--read-only", action="store_true")
args = parser.parse_args()
url = urlsplit(args.dashboard)
if url.scheme != "https" or not url.hostname or url.fragment or url.query:
    parser.error("Use your trusted HTTPS dashboard URL without query or fragment")
private = Path(__file__).resolve().parents[1] / ".dispatch"
cfg = json.loads((private / "client.json").read_text())
if args.phone_key:
    cfg["device"] = args.phone_key.read_text().strip()
if args.read_only:
    cfg["device"] = ""
os.umask(0o077)
out = private / ("read-only.png" if args.read_only else "pair-phone.png")
qrcode.make(
    args.dashboard.rstrip("/") + "/#" + urlencode(cfg), box_size=10, border=5
).save(out)
out.chmod(0o600)
print(
    f"Private pairing image saved to {out}. Scan it and tap Connect. Do not share the image."
)
