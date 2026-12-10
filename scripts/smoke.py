"""Exercise three real curl RPCs, check permissions and wait for terminal rows."""

import json
from pathlib import Path
import subprocess
import time
import sys

cfg = json.loads(
    (Path(__file__).resolve().parents[1] / ".dispatch/client.json").read_text()
)


def request(path, data=None, deny=False):
    cmd = [
        "curl",
        "-sS",
        "--max-time",
        "12",
        "-w",
        "\n%{http_code}",
        "-H",
        "apikey: " + cfg["anon"],
        "-H",
        "Content-Type: application/json",
    ]
    if cfg["anon"].startswith("ey"):
        cmd += ["-H", "Authorization: Bearer " + cfg["anon"]]
    if data is not None:
        cmd += ["--data-binary", "@-"]
    r = subprocess.run(
        cmd + [cfg["url"] + "/rest/v1/" + path],
        input=json.dumps(data),
        text=True,
        capture_output=True,
        timeout=15,
        check=True,
    )
    body, status = r.stdout.rsplit("\n", 1)
    if deny:
        assert int(status) in (401, 403, 404, 405), (path, status)
        return
    if not status.startswith("2"):
        raise RuntimeError(f"{path}: HTTP {status} {body[:180]}")
    return json.loads(body)


def send(agent, text):
    row = request(
        "rpc/dispatch_task",
        dict(
            p_device_key=cfg["device"],
            p_transcript=text,
            p_agent=agent,
            p_source="curl",
        ),
    )
    return (row[0] if isinstance(row, list) else row)["id"]


def wait(id, agent):
    for _ in range(180):
        row = request("tasks?id=eq." + id)[0]
        if row["status"] in ("completed", "failed"):
            print(
                id[:8], row["routed_agent"], row["status"], row["summary"], flush=True
            )
            assert row["status"] == "completed" and row["routed_agent"] == agent
            assert (
                bool(row["simulated"]) == row["summary"].startswith("[SIM]")
                and len(row["summary"]) <= 140
            )
            events = request("task_events?task_id=eq." + id)
            assert sum(e["message"].startswith("Routed to ") for e in events) == 1
            return
        time.sleep(1)
    raise TimeoutError(id)


if __name__ == "__main__":
    request("devices", deny=True)
    request("tasks", {"transcript": "must be rejected"}, deny=True)
    request("rpc/worker_get_secret", {"p_name": "MUSE_TOKEN"}, deny=True)
    request(
        "rpc/dispatch_task",
        {"p_device_key": "invalid-device-key", "p_transcript": "deny"},
        deny=True,
    )
    print(
        "Anonymous writes, device reads, Vault access and invalid device rejected.",
        flush=True,
    )
    tests = [
        ("muse", "Check the prod logs and tell me the top error.", "muse"),
        ("grok", "Summarize this demo request.", "grok"),
        (
            "auto",
            "Claude, report the failing test without editing any files.",
            "claude",
        ),
    ]
    if "--codex" in sys.argv:
        tests.append(
            (
                "codex",
                "Fix the failing discount test in this demo repository. Run python3 -m unittest and summarize the result. Leave the diff uncommitted.",
                "codex",
            )
        )
    for target, text, expected in tests:
        wait(send(target, text), expected)
