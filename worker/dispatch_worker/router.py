"""Route only a spoken prefix and preserve punctuation in the remaining prompt."""

import re


def route(transcript, requested_agent, agents, default="claude"):
    enabled = {a["slug"]: a for a in agents if a.get("enabled", True)}
    explicit = (
        requested_agent
        if requested_agent != "auto" and requested_agent in enabled
        else None
    )
    words = list(re.finditer(r"[^\W_]+", transcript))
    tokens = [w.group().casefold() for w in words]
    start = int(tokens[:1] in (["ask"], ["tell"]))
    choices = []
    for slug, row in enabled.items():
        if explicit and slug != explicit:
            continue
        for alias in [slug, *row.get("aliases", [])]:
            parts = re.findall(r"[^\W_]+", alias.casefold())
            if parts and tokens[start : start + len(parts)] == parts:
                choices.append((len(parts), slug))
    prompt = transcript.strip()
    slug = explicit or default
    if choices:
        length, slug = max(choices)
        end = start + length
        if tokens[end : end + 1] == ["to"]:
            end += 1
        prompt = transcript[words[end - 1].end() :].lstrip(" \t\n,.:;!?–—")
    if not prompt:
        raise ValueError("Say a task after the agent name")
    personal = slug + "_personal"
    if (
        not explicit
        and personal in enabled
        and re.search(r"\b(calendar|emails?|unread|remind|text)\b", prompt, re.I)
    ):
        slug = personal
    if slug not in enabled:
        raise ValueError(f"Default agent {slug} unavailable")
    return slug, prompt
