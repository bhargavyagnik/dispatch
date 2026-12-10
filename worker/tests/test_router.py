import pytest

from dispatch_worker.router import route

agents = [
    dict(slug=k, aliases=v.split("|"))
    for k, v in {
        "claude": "clawed|cloud code|claude code",
        "muse": "muse code|mews|news",
        "grok": "grock|groc|grok build|grok cloud",
        "codex": "code x|codecs",
        "webhook": "web hook",
        "muse_personal": "assistant",
    }.items()
] + [dict(slug="off", enabled=False)]


@pytest.mark.parametrize(
    "speech,requested,agent,prompt",
    [
        ("check the museum hours", "auto", "claude", "check the museum hours"),
        ("cloud code, fix the test", "auto", "claude", "fix the test"),
        ("Ask Muse to check prod logs.", "auto", "muse", "check prod logs."),
        ("Tell Grok build: Deploy!", "auto", "grok", "Deploy!"),
        ("Grok cloud, ping", "auto", "grok", "ping"),
        ("NEWS, check logs", "auto", "muse", "check logs"),
        ("read the news", "auto", "claude", "read the news"),
        ("Code-X, fix A.py", "auto", "codex", "fix A.py"),
        ("web hook: hello", "auto", "webhook", "hello"),
        ("Mews, unread email", "auto", "muse_personal", "unread email"),
        ("Muse, text Sam", "muse", "muse", "text Sam"),
        ("Muse code, check context", "auto", "muse", "check context"),
        ("Groc, check", "off", "grok", "check"),
        ("Grok, check", "codex", "codex", "Grok, check"),
        ("clawed: run", "auto", "claude", "run"),
        ("codecs, test", "auto", "codex", "test"),
        ("museum, check", "auto", "claude", "museum, check"),
    ],
)
def test_routing(speech, requested, agent, prompt):
    assert route(speech, requested, agents) == (agent, prompt)
