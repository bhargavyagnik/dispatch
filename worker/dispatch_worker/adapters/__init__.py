import asyncio
import json
import os
import re
import shlex
import signal
import subprocess
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx


@dataclass
class AdapterResult:
    ok: bool
    raw_output: str
    error: str | None = None
    simulated: bool = False


def parse_output(raw, parser):
    if parser == "claude_json":
        data = json.loads(raw)
        if data.get("is_error"):
            raise ValueError(data.get("result", "Claude failed"))
        return data["result"]
    if parser == "jsonl_last":
        last = None
        for line in raw.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") == "turn.failed":
                raise ValueError("Agent reported a failed turn")
            item = event.get("item", {})
            if item.get("type") == "agent_message":
                last = item.get("text")
            elif event.get("result") or event.get("text"):
                last = event.get("result") or event.get("text")
        if not last:
            raise ValueError("No final agent message")
        return last
    return raw.strip()


def child_env():
    keep = (
        "PATH",
        "HOME",
        "USER",
        "LANG",
        "LC_ALL",
        "TMPDIR",
        "SHELL",
        "XDG_CONFIG_HOME",
        "OPENAI_HOME",
        "CODEX_HOME",
    )
    return {
        **{k: os.environ[k] for k in keep if k in os.environ},
        "GIT_TERMINAL_PROMPT": "0",
        "NO_COLOR": "1",
    }


def run_short(argv, cwd=None):
    return subprocess.run(
        argv,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
        env=child_env(),
        check=True,
    ).stdout.strip()


def worktree(repo, task_id):
    if (
        Path(run_short(["git", "rev-parse", "--show-toplevel"], repo)).resolve()
        != repo.resolve()
    ):
        raise ValueError(
            "TARGET_REPO must be its own Git root. Run scripts/init-demo.sh"
        )
    short = task_id[:8]
    dest = repo.parent / ".dispatch" / "worktrees" / short
    dest.parent.mkdir(parents=True, exist_ok=True)
    run_short(
        ["git", "worktree", "add", "-b", f"dispatch/{short}", str(dest), "HEAD"], repo
    )
    return dest


async def stream(argv, cwd, env, timeout, emit):
    proc = subprocess.Popen(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=True,
    )
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()

    def read():
        try:
            with proc.stdout as pipe:
                for line in pipe:
                    loop.call_soon_threadsafe(queue.put_nowait, line)
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=read, daemon=True).start()
    lines = []
    try:
        async with asyncio.timeout(timeout):
            while (line := await queue.get()) is not None:
                lines.append(line)
                await emit(line.strip(), stream=True)
            await asyncio.to_thread(proc.wait, timeout=timeout)
    except BaseException as exc:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=5)
        if isinstance(exc, TimeoutError):
            return AdapterResult(False, "".join(lines), f"Timed out after {timeout}s")
        raise
    return AdapterResult(
        proc.returncode == 0,
        "".join(lines),
        f"Exit {proc.returncode}" if proc.returncode else None,
    )


class BaseAdapter:
    def __init__(self, ctx):
        self.c = ctx

    async def run(self, prompt, agent_row, task_id) -> AdapterResult:
        raise NotImplementedError


class CliAdapter(BaseAdapter):
    async def run(self, prompt, agent_row, task_id):
        repo = await asyncio.to_thread(worktree, self.c.repo, task_id)
        await self.c.emit(f"Branch dispatch/{task_id[:8]} · {repo}")
        mapping = {"{repo}": str(repo), "{log}": str(self.c.log), "{prompt}": prompt}

        def render(value):
            return re.sub(r"\{(?:repo|log|prompt)\}", lambda m: mapping[m[0]], value)

        template = agent_row["argv_template"]
        if (
            not template
            or not all(isinstance(x, str) for x in template)
            or "{" in template[0]
        ):
            raise ValueError("Invalid CLI template")
        argv = [render(a) for a in template]
        cwd = (repo / render(agent_row["cwd"])).resolve()
        if not cwd.is_relative_to(repo.resolve()):
            raise ValueError("cwd must be in the task worktree")
        self.c.command = shlex.join(argv)
        result = await stream(
            argv,
            cwd,
            {**child_env(), **self.c.secrets},
            agent_row["timeout_s"],
            self.c.emit,
        )
        if result.ok:
            self.c.raw_log = result.raw_output
            try:
                result.raw_output = parse_output(
                    result.raw_output, agent_row["output_parser"]
                )
            except (ValueError, KeyError, TypeError) as exc:
                result.ok = False
                result.error = f"Output parse failed: {exc}"
        return result


def endpoint(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username:
        raise ValueError("Vault endpoint must use HTTPS")
    return parsed.hostname


async def send(ctx, agent, payload):
    names = agent["secret_names"]
    url = ctx.secrets[names[0]]
    host = endpoint(url)
    headers = (
        {"Authorization": "Bearer " + ctx.secrets[names[1]]} if len(names) > 1 else {}
    )
    ctx.command = f"POST https://{host}/[private]"
    await ctx.emit(f"Sending to {host}")
    try:
        async with (
            asyncio.timeout(agent["timeout_s"]),
            httpx.AsyncClient(timeout=agent["timeout_s"]) as client,
        ):
            response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            return response
    except httpx.HTTPStatusError as exc:
        raise ValueError(f"Endpoint returned HTTP {exc.response.status_code}") from None
    except (httpx.HTTPError, TimeoutError):
        raise ValueError(
            "Endpoint unavailable or timed out. Delivery uncertain."
        ) from None


class HttpAdapter(BaseAdapter):
    async def run(self, prompt, agent_row, task_id):
        payload = dict(prompt=prompt, task_id=task_id)
        if agent_row["slug"] == "muse" and re.search(r"\blogs?\b", prompt, re.I):
            payload["log"] = self.c.log.read_text()[-64000:]
        response = await send(self.c, agent_row, payload)
        try:
            data = response.json()
        except ValueError:
            data = None
        raw = (
            (data.get("result") or data.get("output") or data.get("summary"))
            if isinstance(data, dict)
            else None
        )
        return AdapterResult(True, str(raw or response.text or "Request accepted"))


class WebhookAdapter(BaseAdapter):
    async def run(self, prompt, agent_row, task_id):
        payload = dict(
            task_id=task_id,
            prompt=prompt,
            transcript=self.c.task["transcript"],
            source="dispatch",
            callback=dict(supabase_url=self.c.url, task_id=task_id),
        )
        await send(self.c, agent_row, payload)
        return AdapterResult(True, "Dispatched to " + agent_row["display_name"])


class MockAdapter(BaseAdapter):
    async def run(self, prompt, agent_row, task_id):
        name = agent_row["display_name"]
        await self.c.emit(f"[SIM] {name} · rehearsing request")
        await asyncio.sleep(1.6)
        if re.search(r"\blogs?\b", prompt, re.I):
            lines = self.c.log.read_text().splitlines()
            counts = Counter(x.split(" ERROR ", 1)[1] for x in lines if " ERROR " in x)
            error, count = counts.most_common(1)[0]
            start = next(x[11:16] for x in lines if x.endswith(" ERROR " + error))
            await self.c.emit(f"[SIM] Scanned {len(lines)} demo log lines")
            fix = " Fix: raise pool to 20." if error == "DB pool exhausted" else ""
            result = f"Top error: {error} ({count}x since {start}).{fix}"
        elif agent_row["slug"] in ("claude", "codex"):
            await self.c.emit("[SIM] Reviewing the pricing fixture")
            result = "Suggested fix: subtract the discount from the full price. No files changed or tests run."
        else:
            await self.c.emit(f"[SIM] Previewing {name} response")
            result = f"{name} preview only. No live result for {prompt}"
        await asyncio.sleep(1.6)
        return AdapterResult(True, "[SIM] " + result, simulated=True)


ADAPTERS = {
    "cli": CliAdapter,
    "http": HttpAdapter,
    "webhook": WebhookAdapter,
    "mock": MockAdapter,
}
