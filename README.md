# 🖥️ System Monitor

![Docker](https://img.shields.io/badge/docker-ready-2496ED?logo=docker&logoColor=white)
![Python](https://img.shields.io/badge/python-3.12-blue?logo=python&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-green)

A containerized system monitor that watches the **host machine's** CPU, RAM, and disk usage, and sends a Telegram alert whenever any of them crosses a threshold. Built to run continuously as a Docker service: it runs as a non-root user, reports its own health, restarts itself after failures, shuts down gracefully, and keeps structured, rotating logs.

## 🐧 Platform support

**Linux only.** The monitor reads the host's `/proc` filesystem — `/proc/stat` for CPU and `/proc/meminfo` for RAM — and the Docker setup bind-mounts the host's `/proc`. Windows and macOS do not provide a Linux-style procfs, so they are not supported. On other platforms the monitor stops at startup with a clear error.

Docker Desktop on Windows or macOS runs Linux containers inside a VM. A `/proc` mount there belongs to that VM, not to the Windows or macOS host.

Native Windows or macOS support would require a separate port that uses each platform's native APIs instead of procfs. If you need it, please open an issue describing your use case.

## ✨ Features

- 📊 **Live resource monitoring** — CPU, RAM, and disk usage, checked on a configurable interval (default 60s); CPU is averaged over the whole interval, so a brief spike doesn't trigger an alert
- ⚙️ **Configurable thresholds** — set your own CPU/RAM/disk thresholds, check interval, and reminder interval via environment variables; invalid values, missing Telegram credentials, and an incomplete `/proc` mount stop the monitor at startup with a clear error message
- 📲 **Telegram alerts** — get notified the moment a resource crosses its threshold, and again when it recovers
- 🔕 **Alert deduplication** — no spam: an alert fires on a state change (normal → warning, or warning → normal), not on every check
- 📬 **Alertmanager-style delivery** — a message is sent when a metric crosses its threshold and again when it recovers, plus a reminder every `REPEAT_INTERVAL` (4 hours by default) while it stays in warning. Transient Telegram failures are retried with a growing delay (30 seconds, 1 minute, 2 minutes, … up to 5 minutes); permanent errors (bad token, bad chat ID, blocked bot) are logged at `CRITICAL` and are not retried in a tight loop. A `429` response is retried after Telegram's requested delay.
- 🐳 **True host monitoring from a container** — mounts the host's `/proc` (read-only) so CPU/RAM numbers reflect the actual machine, not just the container's own limited view
- 🔒 **Minimal host access** — from the host, the container can see only `/proc` (read-only, for CPU and RAM), one folder you choose on the disk to monitor (read-only, never read — only that disk's usage is measured), and the `logs/` folder it writes to
- 👤 **Runs as non-root** — the container uses an unprivileged user (uid 1000)
- 🤐 **Secrets stay out of the logs** — the Telegram bot token is redacted from request errors and hidden from the configuration's repr
- ❤️ **Real healthcheck** — Docker reports the container as `healthy` only while the monitor keeps completing checks and alert delivery is not stuck; a hung monitor or a pending undeliverable alert shows up as `unhealthy`
- 🛑 **Graceful shutdown** — listens for `SIGTERM`/`SIGINT` and exits cleanly, so `docker stop` doesn't cut it off mid-check
- 🔁 **Self-healing** — `restart: unless-stopped` brings it back after a crash or host reboot, and a temporary read failure is logged and retried instead of stopping the monitor
- 📁 **Structured logging with [Loguru](https://github.com/Delgan/loguru)** — color console output (routine status on stdout, warnings/errors on stderr), a rotating human-readable log file, and a rotating JSON log; set `DEBUG=1` for verbose output

## 🧠 Design notes

**Host mounting.** By default, a Docker container is isolated from the host — a monitoring tool running inside one would only see the container's own tiny resource footprint. This project mounts the host's `/proc` as read-only so `psutil` can read the real CPU/RAM stats, the same technique used by production agents like Prometheus's Node Exporter.

**Disk usage without reading the disk.** `disk_usage()` reports statistics per filesystem, not per folder, and it only needs a path that lives on that filesystem — it never reads the files in it. So the monitor mounts one small, harmless folder from the disk you want to watch and measures the disk behind it, instead of mounting a whole filesystem. A bind-mounted folder reports the stats of the host disk it comes from.

**Healthcheck.** A container's main process always exists while the container runs, so checking for it can never fail. Instead, the monitor touches a heartbeat file after every successful check and writes a small status file with the notification state. The healthcheck (`heartbeat.py`) fails if the heartbeat is stale, or if a notification is waiting for a retry or has hit a permanent Telegram error. A frozen monitor, a failed check loop, or a stuck notification path therefore becomes `unhealthy`.

**CPU measurement.** CPU usage is the average over the whole check interval, not a one-second snapshot: a short burst doesn't trigger an alert, and only sustained load does. The very first reading after startup covers just one second.

**Log levels vs. Telegram alerts.** These are deliberately separate concerns: the log records every check at `INFO` (or `WARNING` while a threshold is breached), so you always have a full history — while Telegram only gets a message on state *changes*, so you're not paged every minute a value stays elevated.

**Startup validation.** `BOT_KEY` and `CHAT_ID` must be set, `PROCFS_PATH` must contain `stat` and `meminfo`, and `DISK_PATH` must exist. This turns a missing credential or a broken host mount into one clear `Invalid configuration` line at startup, instead of a monitor that appears healthy but can never alert.

**How alerts are decided.** This follows the same ideas as Prometheus's Alertmanager. The monitor compares each metric with the last state it managed to *deliver*, not with the previous check, so a message lost to an outage isn't forgotten. A failed send is retried with a growing delay rather than on every check, and each failed attempt is logged, so an outage produces a few spaced-out errors instead of a flood. If the situation goes back to what your last delivered message already says before a retry succeeds (say RAM drops and rises again while Telegram is unreachable), the undelivered message is dropped, because your chat is already correct. While a metric stays in warning, a reminder is sent every `REPEAT_INTERVAL` seconds. Permanent Telegram errors are not retried forever: they are logged at `CRITICAL`, the alert is dropped for that state, and the healthcheck stays `unhealthy` until a later send succeeds. After fixing the credentials, restart the container so the current state is evaluated again.

## 🚀 Getting Started

Requires a Linux host (see **Platform support** above), Docker, and Docker Compose v2.

### 1. Clone the repository

```bash
git clone https://github.com/RissDevSec/system-monitor.git
cd system-monitor
```

### 2. Set up your Telegram bot

1. Message [@BotFather](https://t.me/BotFather) on Telegram and create a new bot to get a **bot token**.
2. Send any message to your new bot, then visit `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` to find your **chat ID**.

### 3. Configure environment variables

```bash
cp .env.example .env
chmod 600 .env
```

```dotenv
BOT_KEY=your_telegram_bot_token_here
CHAT_ID=your_telegram_chat_id_here

PROCFS_PATH=/host/proc
DISK_PATH=/host/disk
DISK_HOST_PATH=/usr

CPU_THRESHOLD=80
RAM_THRESHOLD=80
DISK_THRESHOLD=80

CHECK_INTERVAL=60

REPEAT_INTERVAL=14400

DEBUG=0
```

`BOT_KEY` and `CHAT_ID` are required — both the application and `docker compose` refuse to start without them. Thresholds must be between 1 and 100, and `CHECK_INTERVAL` (in seconds) must be at least 1. `REPEAT_INTERVAL` (in seconds) is how often you're reminded while something stays in warning; `0` turns reminders off. `DEBUG=1` enables verbose console and file logs.

`PROCFS_PATH` and `DISK_PATH` are paths inside the container and should stay as they are. Which disk gets measured is decided by `DISK_HOST_PATH` — see the next step.

### 4. Choose the disk to monitor

The monitor watches **one disk**: the one that the folder in `DISK_HOST_PATH` lives on. That folder is mounted read-only, and its contents are never read — only the disk's usage is measured.

The default, `/usr`, holds only public system files and sits on the root disk of almost every Linux install, so on most machines there's nothing to change. To check whether the disks you care about are the same device:

```bash
df -h / /var /home
```

Look at the `Filesystem` column:

| What you see | What to do |
|---|---|
| The same device on every line — for example a Btrfs install where `/`, `/var` and `/home` are subvolumes of one filesystem, or an ext4 install with a single partition | Keep the default (`DISK_HOST_PATH=/usr`); it measures that one disk |
| Different devices — for example an ext4 install with `/home` on its own partition, or a separate data disk | Point `DISK_HOST_PATH` at a folder on the disk you want to watch |

To watch a different disk, create an empty folder on it and use that, so nothing else from the disk is exposed:

```bash
mkdir -p /mnt/data/.monitor
```

```dotenv
DISK_HOST_PATH=/mnt/data/.monitor
```

Avoid pointing it at `/` or `/home` themselves: the container would get read access to everything under them. Create the folder before starting the monitor — if the path doesn't exist, Docker creates it as root.

### 5. Create the logs folder

```bash
mkdir -p logs
```

Create it yourself before the first run. If it doesn't exist, Docker creates it as root, and the container's unprivileged user can't write to it — the monitor still runs, but logs only go to the console (you'll see a `File logging is unavailable` warning). The container runs as uid 1000; if your user has a different uid, run `sudo chown -R 1000:1000 logs`.

### 6. Build and run

```bash
docker compose up --build -d
```

Check that it's running and healthy (the status shows `healthy` after the first successful check):

```bash
docker compose ps
```

### 7. Watch the logs

```bash
docker compose logs -f system-monitor
```

Warnings and errors only (filters out routine status lines):

```bash
docker compose logs system-monitor | grep -E '\[(WARNING|ERROR|CRITICAL)\]'
```

Add `-f` to follow live output:

```bash
docker compose logs -f system-monitor | grep --line-buffered -E '\[(WARNING|ERROR|CRITICAL)\]'
```

Or inspect the persisted log files directly:

```bash
tail -f logs/monitor.log     # human-readable
tail -f logs/monitor.json    # structured, one JSON object per line
```

Docker's own stdout log is capped at 10 MB × 3 files by `docker-compose.yaml`, so it cannot grow without bound.

### Stopping the monitor

```bash
docker compose down
```

### Upgrading from the flat layout

If you are coming from the earlier single-file version:

- `DISK_PATH` is now `/host/disk`, not `/host/root`. Set `DISK_HOST_PATH` to a folder on the disk you want to measure (the default is `/usr`).
- `REPEAT_INTERVAL` is new; it controls reminders while a metric stays in warning.
- The container now runs as uid 1000, so the `logs/` folder must be writable by that user.
- Alert state is committed only after Telegram accepts a message; a failed send is retried instead of being lost.

## 💻 Running without Docker

Useful for development:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

In your `.env`, comment out `PROCFS_PATH` and `DISK_PATH` — they point at paths that only exist inside the container, and the monitor exits with an error if they're set. `BOT_KEY` and `CHAT_ID` are still required. Then:

```bash
python main.py
```

## 📖 Example output

```
[2026-09-08 09:51:13] [INFO] System monitor started — interval: 60s | threshold CPU/RAM/Disk: 80%/80%/80% | reminders: every 14400s
[2026-09-08 09:51:14] [INFO] CPU: 9% | RAM: 61% (4.6/7.5 GB) | Disk: 55%
[2026-09-08 09:52:15] [WARNING] CPU: 12% | RAM: 83% (6.2/7.5 GB) ⚠ WARNING | Disk: 55%
[2026-09-08 09:53:16] [WARNING] CPU: 7% | RAM: 84% (6.3/7.5 GB) ⚠ WARNING | Disk: 55%
```

When RAM first crosses 80%, a Telegram alert is sent (`⚠️ WARNING - RAM almost full! (83%)`). While it stays above the threshold the log lines switch to `WARNING`, but Telegram only hears about it again as a reminder every `REPEAT_INTERVAL` (`⚠️ STILL WARNING - RAM is still almost full (84%)`), until it recovers (`✅ INFO - RAM back to normal`).

## 🧪 Testing the Telegram connection

Test your bot credentials independently, without running the full monitor:

```bash
docker compose run --rm system-monitor python notifier.py
```

The command exits with a non-zero status if the message can't be delivered, so it also works as a quick configuration check.

## 🩺 Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `BOT_KEY`/`CHAT_ID` is required when running `docker compose` | There's no `.env` yet — run `cp .env.example .env` and fill it in |
| `Invalid configuration: BOT_KEY and CHAT_ID must be set` | Running without Docker and the credentials are missing — add them to `.env` or the environment |
| `Invalid configuration: ...` in the logs, container keeps restarting | A value in `.env` is out of range, a path doesn't exist (for example an old `DISK_PATH` pointing at a folder that's no longer mounted), or `PROCFS_PATH` is not a real procfs (`stat`/`meminfo` missing) — fix it and run `docker compose up -d` again |
| `File logging is unavailable` warning | The `logs/` folder isn't writable by uid 1000 — see step 5 |
| The `Disk` percentage isn't the disk I expected | The monitor reports the disk that holds `DISK_HOST_PATH` — run `df -h <that folder>` on the host to see it, and see step 4 to pick another |
| `Failed to send Telegram notification ... Attempt N failed; next try in at least Ns` | A transient delivery failure (network, DNS, Telegram 5xx, or rate limiting). It is retried with a growing delay (up to 5 minutes, unless Telegram asks for a longer wait), until it goes through — you'll then see `delivered after N failed attempt(s)` |
| `Failed to send Telegram notification ... This error is permanent` | Telegram rejected the request (for example `API error [401]` for a bad token, or `[400]` for a bad chat ID). The alert is not retried in a loop. Fix `BOT_KEY`/`CHAT_ID`, then restart the container; the healthcheck stays `unhealthy` until a send succeeds |
| `Dropped the undelivered alert` in the logs | An alert couldn't be delivered, and before it could be, the situation went back to what your last delivered message already says (for example RAM went below the threshold and back up while Telegram was unreachable). Nothing is wrong — see *How alerts are decided* |
| Container shows `unhealthy` | No check has completed recently, or a Telegram alert is stuck retrying / hit a permanent error — look at `docker compose logs system-monitor` for the error |
| `system-monitor supports Linux hosts only` | The monitor was started on Windows, macOS, or another non-Linux platform. It reads `/proc`, which only exists on Linux; use a Linux host or a Linux VM. |

## 🛠️ Tech Stack

- Linux host with procfs (`/proc`)
- Python 3.12
- [psutil](https://github.com/giampaolo/psutil) — system resource stats
- [requests](https://requests.readthedocs.io/) — Telegram Bot API calls
- [loguru](https://github.com/Delgan/loguru) — structured, rotating logging
- [python-dotenv](https://github.com/theskumar/python-dotenv) — loads `.env` when running without Docker
- Docker & Docker Compose

## 📁 Project Structure

```
system-monitor/
├── main.py               # Thin entrypoint: load config, build the monitor, run it
├── config.py             # Typed configuration and startup validation
├── metrics.py            # Metric definitions and psutil-based collection
├── monitor.py            # Long-running service loop, scheduling, signal handling
├── alerts.py             # When to send, retry, and remind (the Alertmanager-style logic)
├── messages.py           # Status-line and Telegram message formatting
├── notifier.py           # Telegram transport and error classification
├── logger_config.py      # Loguru sink configuration (console, file, JSON)
├── heartbeat.py          # Heartbeat and notification-health files for the healthcheck
├── logs/                 # Persisted rotating logs (gitignored)
├── requirements.txt
├── Dockerfile
├── docker-compose.yaml
├── .env.example
├── README.md
└── LICENSE
```

## 📄 License

This project is licensed under the [MIT License](LICENSE) — feel free to use, modify, and distribute it.