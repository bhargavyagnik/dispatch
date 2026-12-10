import argparse
import asyncio
import os
import re
import time
from collections import deque
from pathlib import Path

import httpx
from dotenv import load_dotenv
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from supabase import acreate_client

from .adapters import ADAPTERS, AdapterResult, MockAdapter, endpoint, run_short
from .router import route
from .summary import compact, summarize

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / "worker/.env")
console = Console()


class Store:
    def __init__(self, url, key):
        self.url = url.rstrip("/")
        self.key = key
        headers = {"apikey": key, "Prefer": "return=representation"}
        if key.startswith("ey"):
            headers["Authorization"] = "Bearer " + key
        self.client = httpx.AsyncClient(
            base_url=self.url + "/rest/v1/", headers=headers, timeout=10
        )

    async def request(self, method, path, **kw):
        r = await self.client.request(method, path, **kw)
        if r.is_error:
            raise RuntimeError(
                f"Database {path}: HTTP {r.status_code} ({r.text[:160]})"
            )
        return r.json() if r.content else None

    async def secret(self, name):
        return await self.request(
            "POST", "rpc/worker_get_secret", json={"p_name": name}
        )

    async def claim(self, id):
        rows = await self.request(
            "PATCH",
            "tasks",
            params={"id": "eq." + id, "status": "eq.queued"},
            json={"status": "running"},
        )
        return rows[0] if rows else None

    async def update(self, id, **values):
        for delay in (0, 1, 3, 6):
            await asyncio.sleep(delay)
            try:
                return await self.request(
                    "PATCH", "tasks", params={"id": "eq." + id}, json=values
                )
            except Exception:
                if delay == 6:
                    raise

    async def listen(self, wake):
        while True:
            try:
                client = await acreate_client(self.url, self.key)
                channel = client.channel("dispatch-worker")
                channel.on_postgres_changes(
                    "INSERT",
                    schema="public",
                    table="tasks",
                    callback=lambda _: wake.set(),
                )
                await channel.subscribe()
                await asyncio.Future()
            except Exception:
                console.print("Realtime unavailable. Polling continues.")
                await asyncio.sleep(10)


async def credentials(db, row):
    values = {}
    for name in row["secret_names"]:
        value = await db.secret(name)
        if value:
            values[name] = value
    return values


async def preflight(db, agents, fallback):
    table = Table(title="DISPATCH   /   Pre-flight")
    for title in ("Agent", "Kind", "Binary/URL", "Version", "Secrets", "Status"):
        table.add_column(title)
    for a in agents:
        kind = a["kind"]
        target = version = "—"
        keys = {}
        status = "DISABLED" if not a["enabled"] else "LIVE"
        if a["enabled"]:
            try:
                if kind == "portal":
                    target = "agent.html"
                    status = "PORTAL"
                    keys = {}
                else:
                    keys = await credentials(db, a)
                if len(keys) != len(a["secret_names"]):
                    raise ValueError("missing credentials")
                if kind == "portal":
                    pass
                elif kind == "cli":
                    target = a["argv_template"][0]
                    version = (
                        await asyncio.to_thread(run_short, [target, "--version"])
                    ).splitlines()[0][:50]
                    if a.get("auth_probe") and not keys:
                        await asyncio.to_thread(run_short, [target, *a["auth_probe"]])
                elif kind == "mock":
                    status = "MOCK"
                else:
                    target = endpoint(keys[a["secret_names"][0]])
            except Exception:
                status = "PORTAL" if kind == "portal" else ("MOCK" if fallback else "DISABLED")
        names = (
            ", ".join(
                n + (" ✓" if n in keys else " missing") for n in a["secret_names"]
            )
            or "—"
        )
        table.add_row(a["display_name"], kind, target, version, names, status)
    console.print(table)
    console.print(
        "LIVE checks configuration, binary versions and optional CLI login probes. Remote delivery is tested on dispatch."
    )


class Context:
    def __init__(self, db, task):
        self.db, self.task, self.url = db, task, db.url
        self.repo = (ROOT / os.getenv("TARGET_REPO", "demo_repo")).resolve()
        self.log = (ROOT / os.getenv("DEMO_LOG", "demo_logs/prod.log")).resolve()
        self.secrets = {}
        self.command = ""
        self.raw_log = ""
        self.tail = deque(maxlen=9)
        self.start = time.monotonic()
        self.last = -1
        self.pending = ""
        self.name, self.color = "Routing", "white"
        self.sim = False

    def clean(self, text):
        for value in [self.db.key, *self.secrets.values()]:
            if value:
                text = text.replace(value, "[redacted]")
        return re.sub(r"(?i)bearer\s+[^\s\"]+", "Bearer [redacted]", text)

    async def emit(self, message, stream=False, level="info"):
        line = self.clean(message).strip()
        if not line:
            return
        self.tail.append(line[:220])
        if stream:
            self.pending = line
            if time.monotonic() - self.last < 0.5:
                return
            self.last = time.monotonic()
            self.pending = ""
        try:
            await self.db.request(
                "POST",
                "task_events",
                json=dict(task_id=self.task["id"], level=level, message=line[:1200]),
            )
        except Exception:
            self.tail.append("Event write failed. Continuing task.")

    async def flush(self):
        if self.pending:
            await asyncio.sleep(max(0, 0.5 - (time.monotonic() - self.last)))
            await self.emit(self.pending, stream=True)

    def panel(self):
        tag = ("SIMULATED · " if self.sim else "") + self.name.upper()
        return Panel(
            Group(
                Text(self.task["transcript"], style="bold"),
                Text(tag, style="bold " + self.color),
                Text(self.clean(self.command), style="dim"),
                Text("\n".join(self.tail)),
            ),
            title=f"DISPATCH   /   {time.monotonic() - self.start:.1f}s",
            border_style=self.color,
        )


async def execute(ctx, agents, fallback):
    task = ctx.task
    id = task["id"]
    slug, prompt = route(
        task["transcript"],
        task["requested_agent"],
        agents,
        os.getenv("DEFAULT_AGENT", "claude"),
    )
    a = next(x for x in agents if x["slug"] == slug)
    ctx.name, ctx.color = a["display_name"], a["color"]
    ctx.sim = a["kind"] == "mock"
    await ctx.db.update(id, prompt=prompt, routed_agent=slug, simulated=ctx.sim)
    await ctx.emit("Routed to " + ctx.name)
    if a["kind"] == "portal":
        await ctx.db.update(id, status="waiting_agent")
        await ctx.emit(f"Waiting for {ctx.name} to claim this task")
        return None
    try:
        ctx.secrets = await credentials(ctx.db, a)
        missing = set(a["secret_names"]) - ctx.secrets.keys()
        if missing:
            raise ValueError("Missing Vault entries: " + ", ".join(sorted(missing)))
        result = await ADAPTERS[a["kind"]](ctx).run(prompt, a, id)
    except Exception as exc:
        result = AdapterResult(False, "", str(exc) or type(exc).__name__)
    await ctx.flush()
    error = ctx.clean(result.error or "") or None
    previous = ""
    if not result.ok and fallback and not ctx.sim:
        ctx.sim = True
        await ctx.db.update(id, simulated=True, error=error)
        await ctx.emit("[SIM] Live attempt failed: " + str(error), level="warning")
        previous = "\n\nLive attempt failed: " + str(error) + "\n" + result.raw_output
        result = await MockAdapter(ctx).run(prompt, a, id)
    report = ctx.clean(result.raw_output + previous)
    if result.ok:
        summary = await summarize(
            ctx.clean(result.raw_output),
            os.getenv("SUMMARIZER", "auto"),
            ctx.db.secret,
            result.simulated,
        )
    else:
        summary = compact("Failed: " + str(error), ctx.sim)
    return dict(
        status="completed" if result.ok else "failed",
        summary=ctx.clean(summary)[:140],
        full_report=report or summary,
        simulated=ctx.sim or result.simulated,
        error=error,
    )


async def process(db, task, agents, fallback, outputs=ROOT / "worker/outputs"):
    ctx = Context(db, task)
    with Live(
        ctx.panel(),
        console=console,
        refresh_per_second=4,
        get_renderable=ctx.panel,
        transient=True,
    ):
        try:
            values = await execute(ctx, agents, fallback)
            if values is None:
                return
        except Exception as exc:
            error = ctx.clean(str(exc) or type(exc).__name__)
            values = dict(
                status="failed",
                error=error,
                summary=compact("Failed: " + error, ctx.sim),
                full_report=error,
                simulated=ctx.sim,
            )
        try:
            outputs.mkdir(parents=True, exist_ok=True)
            report = values["full_report"]
            if ctx.raw_log and ctx.raw_log.strip() != report.strip():
                report += "\n\n## CLI output\n\n" + ctx.clean(ctx.raw_log)
            (outputs / (task["id"] + ".md")).write_text(report + "\n")
        except OSError:
            await ctx.emit("Could not write local report", level="warning")
        await ctx.emit(
            values["summary"], level="error" if values["status"] == "failed" else "info"
        )
        await db.update(task["id"], **values)
    console.print(ctx.panel())


async def serve(check=False):
    db = Store(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])
    fallback = os.getenv("ALLOW_MOCK_FALLBACK", "true").lower() == "true"
    wake = asyncio.Event()
    listener = None
    agents = None
    refreshed = 0
    try:
        while True:
            try:
                wake.clear()
                if agents is None or time.monotonic() - refreshed >= 30:
                    rows = await db.request("GET", "agents", params={"order": "sort"})
                    if agents is None:
                        await preflight(db, rows, fallback)
                        if check:
                            return
                        listener = asyncio.create_task(db.listen(wake))
                        console.print("Listening for tasks · polling every 2s")
                    agents = rows
                    refreshed = time.monotonic()
                rows = await db.request(
                    "GET",
                    "tasks",
                    params={
                        "select": "id",
                        "status": "eq.queued",
                        "order": "created_at",
                        "limit": "1",
                    },
                )
                if rows:
                    task = await db.claim(rows[0]["id"])
                    if task:
                        await process(db, task, agents, fallback)
                    continue
            except Exception as exc:
                if check:
                    raise
                console.print(
                    Text(
                        f"Worker retry · {type(exc).__name__}: {str(exc).replace(db.key, '[redacted]')[:200]}"
                    )
                )
            try:
                await asyncio.wait_for(wake.wait(), 2)
            except TimeoutError:
                pass
    finally:
        if listener:
            listener.cancel()
        await db.client.aclose()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--check", action="store_true", help="Print pre-flight and exit"
    )
    args = parser.parse_args()
    if not all(os.getenv(k) for k in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY")):
        parser.error("Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in worker/.env")
    try:
        asyncio.run(serve(args.check))
    except KeyboardInterrupt:
        pass
