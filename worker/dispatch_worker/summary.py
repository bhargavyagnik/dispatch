import re

import httpx


def compact(text, simulated=False):
    text = re.sub(r"^\s*\[SIM\]\s*", "", text)
    lines = [re.sub(r"^\s*(?:[-+>] |\d+\. )", "", s.strip()) for s in text.splitlines()]
    lines = [
        s
        for s in lines
        if s and not s.startswith(("```", "I have analyzed", "I will "))
    ]
    best = next(
        (
            s
            for s in lines
            if re.search(
                r"^(top error|fixed|failed|dispatched|\d+ |error|passed)", s, re.I
            )
        ),
        None,
    )
    s = best or next(
        (s for s in lines if not s.startswith("#")),
        lines[0] if lines else "No output returned",
    )
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"[*`#~]|__", "", s).strip()
    result = ("[SIM] " if simulated else "") + " ".join(s.split())
    return result if len(result) <= 140 else result[:139].rstrip() + "…"


async def summarize(text, mode, secret, simulated):
    if not simulated:
        for provider in ["anthropic", "openai"] if mode == "auto" else [mode]:
            if provider not in ("anthropic", "openai"):
                continue
            try:
                key = await secret(provider.upper() + "_API_KEY")
                if not key:
                    continue
                prompt = (
                    "Give just the outcome first, plain text under 140 characters. Summarize this report:\n"
                    + text[-6000:]
                )
                async with httpx.AsyncClient(timeout=8) as client:
                    if provider == "anthropic":
                        r = await client.post(
                            "https://api.anthropic.com/v1/messages",
                            headers={
                                "x-api-key": key,
                                "anthropic-version": "2023-06-01",
                            },
                            json=dict(
                                model="claude-haiku-4-5",
                                max_tokens=90,
                                messages=[dict(role="user", content=prompt)],
                            ),
                        )
                        value = r.raise_for_status().json()["content"][0]["text"]
                    else:
                        r = await client.post(
                            "https://api.openai.com/v1/chat/completions",
                            headers={"Authorization": "Bearer " + key},
                            json=dict(
                                model="gpt-4o-mini",
                                messages=[dict(role="user", content=prompt)],
                            ),
                        )
                        value = r.raise_for_status().json()["choices"][0]["message"][
                            "content"
                        ]
                if value.strip():
                    return compact(value)
            except Exception:
                continue
    return compact(text, simulated)
