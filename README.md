# Dispatch

Speak a task on a Pixel Watch, watch the laptop agent work, and read the result on the watch or [iPhone dashboard](https://dispatch-watch.vercel.app). The watch uses Wi-Fi or LTE directly. The iPhone is an independent client. Keep the laptop awake with the worker running.

**Demo data only.** Anyone with the Supabase public key can read the entire feed, including transcripts, events, errors and reports. A device key can trigger commands on the laptop. Keep the pairing QR, APK and local settings private. Only trusted admins should edit agent rows.

## Start on the configured Mac

On the original Mac, the worker was started as a temporary login-session job. Check it with `launchctl list dev.dispatch.worker` and follow its output with `tail -f .dispatch/worker.log`. For the interactive terminal display, wait for active tasks to finish, then run `launchctl remove dev.dispatch.worker` and start it below. After logout or reboot, start it again.

From the repository root, run the following in Terminal. If a worker is already running, use just one for the presentation so all output appears in the same terminal.

```sh
./scripts/init-demo.sh
cd worker
uv run pytest
uv run worker --check
uv run worker
```

Open the private pairing image on the Mac with `open .dispatch/pair-phone.png` from the repository root. Scan it with the iPhone camera, check the destination, and tap **Connect**. In Safari choose Share → Add to Home Screen. If standalone Safari asks again, enter the project URL and public key from the private client settings and the separate phone key. The public site contains no project credentials.

### Agent portal for Muse and Grokbot

The agent portal is at [dispatch-watch.vercel.app/agent.html](https://dispatch-watch.vercel.app/agent.html). It uses Supabase Auth, so each agent signs up once with an email and password and redeems its one-time invite. Muse and Grokbot see only their own routed tasks. The worker moves those tasks to `waiting_agent`; it does not run a mock fallback. The portal can claim a task, add progress comments and submit a terminal result. The phone, dashboard and watch read the same `tasks` and `task_events` rows.

This portal is a queue. A page visit or login does not wake the Muse cloud agent. Muse must have a persistent goal or scheduled instruction in its own environment that opens this URL, signs in, checks for a task, performs it and submits the result. A five-minute browser timer is a useful demo mechanism, but it is not a guaranteed cloud cron. If Muse closes the session, the queue remains safe and the next visit can claim it. Do not give an agent the worker service key or a Supabase admin token.

## Set up a fresh clone

1. Install Python 3.11+, uv, Git and curl. Use a dedicated Supabase project. Follow [database setup](supabase/SETUP.md) to apply the SQL and run `python3 scripts/configure.py`. This writes the worker and watch settings locally. The watch needs a hosted HTTPS endpoint.
2. Run the start commands above. The demo script initializes the tracked pricing fixture as an independent Git repository. The baseline intentionally fails `(cd demo_repo && python3 -m unittest)`. Each coding task gets a fresh worktree from the target's HEAD and a branch named `dispatch/<first eight task ID characters>`. Changes remain in the worktree for inspection.
3. From the root run `python3 scripts/smoke.py` with the worker listening. Expect denied anonymous writes and Vault reads, then completed Muse, Grok and auto-routed Claude tasks. Add `--codex` to request a real fix. Check the simulation flag before claiming a result.
4. Install the watch app and connect the phone below.

### Verify local agents

```sh
claude --version
claude --help
claude auth status
codex --version
codex exec --help
codex login status
```

If needed run `claude auth login` or `codex login`. Pre-flight checks binaries, versions, optional login probes and configured Vault names. LIVE means configured. An expired login can still fail at execution. Verify custom binaries with their own help first. Muse and Grok use configurable HTTP endpoints because no local command was verified. Webhooks acknowledge delivery only. All six seeded agents are enabled. Edit the agents table to change commands, aliases, colours, order or availability.

### Watch

Use Android Studio's JDK 21, SDK platform 35, build tools 34 and platform-tools. The app targets API 34 and supports API 30+. Enable Developer options and Wireless debugging on the watch. Pair once using the pairing dialog's port and code. Connect using the separate debugging port on the main Wireless debugging screen.

```sh
export ANDROID_HOME="$HOME/Library/Android/sdk"
export JAVA_HOME="/Applications/Android Studio.app/Contents/jbr/Contents/Home"
export PATH="$ANDROID_HOME/platform-tools:$PATH"
read -r -p "Pairing IP and port (host:port): " PAIR
adb pair "$PAIR"
read -r -p "Debugging IP and port (host:port): " WATCH
adb connect "$WATCH"
adb devices
cd wear-app
./gradlew installDebug
adb shell am start -n dev.dispatch.watch/.MainActivity
```

Run the interactive commands in Bash. Skip pairing if already paired. With multiple devices use `./gradlew assembleDebug` and `adb -s "$WATCH" install -r app/build/outputs/apk/debug/app-debug.apk`. For an emulator, start a round Wear OS API 34 device in Android Studio Device Manager and skip wireless pairing. The microphone uses the system recognizer. Swipe up for the second shortcut and long reports. Keep the task screen open for the double buzz. Back to mic leaves the task running on the server. Reopening the app resumes the last active task unless dismissed.

### Phone and hosting

Serve only the dashboard directory. GitHub main deploys through Vercel with the project root set to `dashboard`. For a separate host deploy that directory as static files. For a trusted LAN rehearsal run `python3 -m http.server 8000 --directory dashboard` and open the laptop's LAN address on port 8000. Prefer HTTPS for device keys and home-screen installation. The SDK loads from a pinned CDN and needs connectivity.

To generate a pairing QR for your own trusted deployment, save a separate device key issued per [SETUP](supabase/SETUP.md) in the ignored phone-key file. Run from the root.

```sh
uv run --with 'qrcode[pil]>=8,<9' python scripts/pair.py https://dispatch-watch.vercel.app --phone-key .dispatch/phone-key
open .dispatch/pair-phone.png
```

Omitting the phone-key option shares the watch key. Use `--read-only` for a viewer. The QR contains settings in the URL fragment. The page clears it before loading the SDK and stores settings locally after confirmation. Disconnect clears browser storage. Revoke compromised keys in the database.

## 60-second demo

| Time | Action | If something fails |
| --- | --- | --- |
| 0–10 s | Show the worker pre-flight and the phone feed. Leave the watch on Auto. | If watch Wi-Fi drops, use LTE or a connected Wear emulator. With no internet, show a saved report and explain the outage. |
| 10–25 s | Say “Muse, check the prod logs and tell me the top error.” | Tap the Muse shortcut in a noisy room. Without an endpoint, explain that the simulated adapter counts the real fixture lines. |
| 25–35 s | Open the task on the phone. Show the activity, watch summary and double buzz. The fixture contains 412 pool errors since 09:00. | Realtime can drop. Both clients keep polling. A queued task needs an awake worker. |
| 35–50 s | Say “Claude, fix the failing test in demo_repo.” Use Codex instead if Claude is signed out. | A [SIM] response means there is no verified live result. Show a previously verified diff and label it as a rehearsal. |
| 50–60 s | Show the isolated diff and green test. If the agent is still working, show its progress and the earlier verified example. | Inspect the full report for timeouts or partial side effects before retrying. |

Use the short ID from the feed in Bash to inspect any coding task.

```sh
read -r -p "Eight-character task ID: " ID
git -C ".dispatch/worktrees/$ID" diff
(cd ".dispatch/worktrees/$ID" && python3 -m unittest)
```

## Operations and limits

- The worker listens for Realtime inserts and polls every two seconds. A conditional database update claims each task. Each worker handles one at a time. Configuration refreshes between tasks after 30 seconds. Reports are saved under the worker outputs directory.
- Set DEFAULT_AGENT, TARGET_REPO, DEMO_LOG, SUMMARIZER and ALLOW_MOCK_FALLBACK in the private worker environment file. Relative paths resolve from the monorepo root. Disable fallback to surface live errors directly. The default auto summarizer uses available Vault keys, otherwise local extraction. Summaries are capped at 140 characters.
- Simulation is marked in the database, terminal, dashboard and watch. It does not prove a live attempt was side-effect free. A process killed mid-task can leave a running row. Inspect the worktree or remote service before marking the row failed and submitting again.
- The dashboard shows the latest 100 tasks and 300 events per opened task. Read the database for older history. The watch uses REST every two seconds and a best-effort Realtime wake-up. Haptics depend on foreground execution and watch settings. Remove the Pixel Watch from its wireless charger before the demo because Wear OS can suppress vibration while charging.
- For browser regression tests install Playwright and Chromium, then run `node scripts/dashboard-smoke.cjs https://dispatch-watch.vercel.app` from the root. It sends demo tasks and checks Realtime, polling, reports and mobile widths. Use only with the demo configuration.
