# Connect a dedicated demo project

1. In the Supabase SQL Editor run [schema.sql](schema.sql), then [seed.sql](seed.sql). Both can be reapplied. Existing agents and keys are preserved. The first seed returns a single random **pixel-watch** device key. Copy it privately now. Only its bcrypt hash stays in the devices table.
2. In Project Settings find your project URL, anon or publishable key, and the legacy service_role key. From the repository root run `python3 scripts/configure.py`. Paste the values at the hidden prompts. This writes ignored, owner-only local settings. Keep the worker service key on the laptop. Never place it in the app, dashboard, Git or a screenshot.
3. Start the worker per the [README](../README.md). Run `python3 scripts/smoke.py` in a second terminal. The script uses curl to test access controls and three dispatches, then waits for their reports. It can trigger real agents.
4. In Database → Vault add API tokens as needed. Never store account passwords. Muse and Grok expect HTTPS endpoints named MUSE_URL and GROK_URL and tokens named MUSE_TOKEN and GROK_TOKEN. They receive JSON with prompt and task_id. Muse log requests also send up to 64,000 characters from the configured demo log. Return text or JSON with result, output or summary. Use a small translation service if a provider uses another contract. No vendor-specific Muse or Grok CLI is assumed.
5. For a webhook, set WEBHOOK_URL in Vault. For bearer auth add a second entry to the row's secret_names and put that token in Vault. Any 2xx means accepted. The callback metadata identifies the project and task only. There is no public callback writer. Configure CLI agents with argv arrays, optional Vault names exported as environment variables, a worktree-relative cwd, and one of raw, claude_json or jsonl_last. Verify every command locally before enabling it. Changes refresh between tasks every 30 seconds.
6. Optional summarizers use ANTHROPIC_API_KEY or OPENAI_API_KEY from Vault. Auto tries them in that order, then extracts locally. Set SUMMARIZER=regex to keep reports local to the worker and Supabase.

## Agent portal enrollment

Open `https://dispatch-watch.vercel.app/agent.html`. Create one Supabase Auth account per agent and redeem a one-time invite. Create invites from the SQL Editor without storing the raw code in the database:

```sql
with c as (select encode(extensions.gen_random_bytes(18),'hex') as code), i as (
  insert into public.agent_invites(code_hash,agent_slug)
  select extensions.crypt(code,extensions.gen_salt('bf',10)),'muse' from c
  returning agent_slug
)
select i.agent_slug,c.code from i cross join c;
```

Run the same query with `'grok'` for Grokbot. Give each raw code only to the matching agent during its first portal login. Muse and Grokbot tasks then remain in `waiting_agent` until the matching portal account claims them. The portal polls every five minutes while open. A recurring Muse instruction can visit the page, claim the task, work in Muse and submit comments and the final result. The portal does not create a server-side Muse cron and it cannot wake a closed Muse session.

## Access and rotation

Anyone holding the anon key can read all transcripts, summaries, full reports, errors, events and enabled agent configuration. Use synthetic data only. No anonymous table writes are allowed. A device key authorizes dispatch to the laptop. Treat it and the built APK as private. Only trusted project admins should edit agents, which control executable commands. A worktree isolates Git changes but does not sandbox the host. Run on a restricted demo account. Review a failed live attempt before retrying, as it may already have had side effects.

To issue a separate phone key, run this in the SQL Editor and use the returned value in the phone form. Change the name to pixel-watch to rotate a lost watch key and rebuild the app. Rotation invalidates the previous key immediately.

```sql
with k as materialized (select encode(extensions.gen_random_bytes(24),'hex') v),
d as (insert into public.devices(name,key_hash)
      select 'iphone',extensions.crypt(v,extensions.gen_salt('bf',10)) from k
      on conflict(name) do update set key_hash=excluded.key_hash returning name)
select name,v as one_time_device_key from d cross join k;
```

Delete a device row to revoke it. Vault reads via worker_get_secret are restricted to service_role. Project administrators still control the database. Never put secret values in prompts, agent rows, or logs. Known configured tokens are redacted on a best-effort basis. For production, replace public feed reads with per-user policies, add rate limits and isolate agent execution.
