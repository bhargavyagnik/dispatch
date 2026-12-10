import asyncio
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from dispatch_worker.adapters import child_env, endpoint, parse_output, stream
from dispatch_worker.main import Store, process
from dispatch_worker.summary import compact


class DB:
    url = "https://dispatch.invalid"
    key = "private-key"

    def __init__(self):
        self.row = {}
        self.events = []

    async def request(self, method, path, json):
        self.events.append(json["message"])

    async def update(self, id, **values):
        self.row.update(values)

    async def secret(self, name):
        return {
            "URL": "https://example.org/api/private",
            "TOKEN": "test-bearer-value",
        }.get(name)


task = dict(
    id="12345678-1234-1234-1234-123456789abc",
    transcript="Muse, check prod logs",
    requested_agent="auto",
)
agent = dict(
    slug="muse",
    display_name="Muse",
    color="#AABBCC",
    kind="http",
    secret_names=["MISSING"],
    timeout_s=2,
    aliases=[],
    cwd="{repo}",
    output_parser="raw",
)


@pytest.mark.parametrize("fallback", [True, False])
def test_failure(tmp_path, monkeypatch, fallback):
    async def fast(*args):
        pass

    monkeypatch.setattr(asyncio, "sleep", fast)
    db = DB()
    asyncio.run(process(db, task, [agent], fallback, tmp_path))
    assert db.row["simulated"] == fallback
    assert db.row["status"] == ("completed" if fallback else "failed")
    assert (
        db.row["summary"].startswith(
            "[SIM] Top error: DB pool exhausted (412x since 09:00)"
        )
        if fallback
        else "Missing" in db.row["summary"]
    )
    assert (tmp_path / (task["id"] + ".md")).exists()


def test_cli_isolated(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(
            ["git", *args], cwd=repo, timeout=10, text=True
        ).strip()

    git("init", "-b", "main")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "commit",
        "--allow-empty",
        "-m",
        "fixture",
    )
    monkeypatch.setenv("TARGET_REPO", str(repo))
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "must-never-reach-child")
    monkeypatch.setenv("SUMMARIZER", "regex")
    code = "import os,sys,pathlib;assert 'SUPABASE_SERVICE_ROLE_KEY' not in os.environ;pathlib.Path('edit').write_text(sys.argv[1]);print('fixed')"
    db = DB()
    prompt = "literal $(touch bad) {repo} & --help"
    asyncio.run(
        process(
            db,
            dict(task, transcript="Muse, " + prompt),
            [
                dict(
                    agent,
                    kind="cli",
                    secret_names=[],
                    argv_template=[sys.executable, "-c", code, "{prompt}"],
                )
            ],
            False,
            tmp_path,
        )
    )
    assert db.row["summary"] == "fixed"
    assert git("branch", "--show-current") == "main"
    dest = tmp_path / ".dispatch/worktrees/12345678"
    assert (dest / "edit").read_text() == prompt
    assert not (dest / "bad").exists()


def test_timeout():
    async def emit(*args, **kwargs):
        pass

    r = asyncio.run(
        stream(
            [sys.executable, "-c", "import time;time.sleep(5)"],
            Path.cwd(),
            child_env(),
            0.1,
            emit,
        )
    )
    assert not r.ok and "Timed out" in r.error


@pytest.mark.parametrize("kind", ["webhook", "http"])
def test_remote(tmp_path, monkeypatch, kind):
    async def post(self, url, headers, json):
        assert headers["Authorization"] == "Bearer test-bearer-value"
        if kind == "webhook":
            assert (
                json["callback"]["task_id"] == task["id"]
                and json["source"] == "dispatch"
            )
        else:
            assert json["log"].count("DB pool exhausted") == 412
        return httpx.Response(
            200,
            json={"result": "fixed test-bearer-value"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setenv("SUMMARIZER", "regex")
    db = DB()
    asyncio.run(
        process(
            db,
            task,
            [dict(agent, kind=kind, secret_names=["URL", "TOKEN"])],
            False,
            tmp_path,
        )
    )
    assert db.row["status"] == "completed"
    assert "test-bearer-value" not in str(db.row) + str(db.events)
    if kind == "webhook":
        assert db.row["summary"] == "Dispatched to Muse"


def test_portal_task_waits_for_agent(tmp_path):
    db = DB()
    portal = dict(agent, kind="portal", secret_names=[])
    asyncio.run(process(db, task, [portal], False, tmp_path))
    assert db.row["status"] == "waiting_agent"
    assert any("Waiting for Muse" in event for event in db.events)
    assert "summary" not in db.row


def test_formats():
    assert parse_output('{"result":"ok"}', "claude_json") == "ok"
    assert (
        parse_output(
            '{"item":{"type":"agent_message","text":"done"}}\n{"type":"turn.completed"}',
            "jsonl_last",
        )
        == "done"
    )
    assert compact("# Report\n**Fixed** the test.") == "Fixed the test."
    assert len(compact("x" * 300, True)) == 140
    with pytest.raises(ValueError):
        endpoint("http://example.org")


def test_conditional_claim(monkeypatch):
    async def run():
        db = Store("https://example.org", "key")
        state = ["queued"]

        async def request(method, path, params, json):
            assert method == "PATCH" and params == {
                "id": "eq.abc",
                "status": "eq.queued",
            }
            if state[0] != "queued":
                return []
            state[0] = json["status"]
            return [{"id": "abc"}]

        monkeypatch.setattr(db, "request", request)
        rows = await asyncio.gather(db.claim("abc"), db.claim("abc"))
        assert rows.count(None) == 1
        await db.client.aclose()

    asyncio.run(run())
