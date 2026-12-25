"""The long-running monitor service."""

from __future__ import annotations

import signal
import threading
import time
from dataclasses import dataclass
from types import FrameType

import psutil
from loguru import logger

from alerts import AlertTracker
from config import Config
from heartbeat import beat, write_status
from messages import format_alert, format_status
from metrics import MetricReading, MetricSpec, SystemMetricsCollector
from notifier import TelegramError, TelegramNotifier

_STARTUP_WAIT_SECONDS = 1


@dataclass(frozen=True)
class CheckResult:
    readings: dict[str, MetricReading]
    warnings: dict[str, bool]
    notification_ok: bool
    pending_alerts: bool


class SystemMonitor:
    def __init__(
        self,
        config: Config,
        specs: tuple[MetricSpec, ...],
        collector: SystemMetricsCollector,
        alerts: AlertTracker,
        notifier: TelegramNotifier,
    ):
        self._config = config
        self._specs = specs
        self._collector = collector
        self._alerts = alerts
        self._notifier = notifier

        self._stop_event = threading.Event()
        self._stop_signal = "unknown"

        # Tracks whether the notification path is currently healthy. It stays
        # false after a permanent error until a later send succeeds.
        self._notification_ok = True

    def register_signals(self) -> None:
        def handle_shutdown(signum: int, _frame: FrameType | None) -> None:
            # Keep the handler minimal (no logging here): note which signal
            # arrived and wake the main loop up.
            self._stop_signal = signal.Signals(signum).name
            self._stop_event.set()

        signal.signal(signal.SIGTERM, handle_shutdown)
        signal.signal(signal.SIGINT, handle_shutdown)

    def check_once(self) -> CheckResult:
        readings = self._collector.collect(self._specs)
        warnings = {key: reading.is_warning for key, reading in readings.items()}

        notification_ok, pending_alerts = self._send_alerts(readings, warnings)

        log_line = format_status(readings)
        if any(warnings.values()):
            logger.warning(log_line)
        else:
            logger.info(log_line)

        self._update_health_files(
            notification_ok=notification_ok,
            pending_alerts=pending_alerts,
        )

        return CheckResult(
            readings=readings,
            warnings=warnings,
            notification_ok=notification_ok,
            pending_alerts=pending_alerts,
        )

    def _update_health_files(
        self,
        *,
        notification_ok: bool,
        pending_alerts: bool,
    ) -> None:
        try:
            beat()
        except OSError as error:
            logger.warning("Could not update the heartbeat file: {}", error)

        try:
            write_status(
                notification_ok=notification_ok,
                pending_alerts=pending_alerts,
            )
        except OSError as error:
            logger.warning("Could not write the monitor status file: {}", error)

    def _send_alerts(
        self,
        readings: dict[str, MetricReading],
        warnings: dict[str, bool],
    ) -> tuple[bool, bool]:
        pending = self._alerts.pending(warnings)

        if not pending:
            if self._alerts.failures:
                logger.info(
                    "Dropped the undelivered alert: the situation is back to "
                    "what you were last told."
                )
                self._alerts.forget_failures()
                self._notification_ok = True
            return self._notification_ok, False

        # A previous send failed: wait before trying again, not on every check.
        if self._alerts.backing_off():
            return False, True

        message = format_alert(readings, pending)
        summary = message.strip().replace("\n", " | ")

        try:
            self._notifier.send(message)
        except TelegramError as error:
            if not error.retryable:
                self._alerts.abandon(pending)
                self._notification_ok = False
                logger.critical(
                    "Failed to send Telegram notification ({}): {}. This error is "
                    "permanent; the alert will not be retried until the next state "
                    "change. Check BOT_KEY/CHAT_ID and the bot's access to the chat.",
                    summary,
                    error,
                )
                return False, False

            attempt, delay = self._alerts.failed(error.retry_after)
            self._notification_ok = False
            logger.error(
                "Failed to send Telegram notification ({}): {}. Attempt {} failed; "
                "next try in at least {}s.",
                summary,
                error,
                attempt,
                delay,
            )
            return False, True

        failures = self._alerts.delivered(pending)
        self._notification_ok = True

        if failures:
            logger.info(
                "Telegram notification ({}) delivered after {} failed attempt(s).",
                summary,
                failures,
            )

        return True, False

    def run(self) -> None:
        interval = self._config.check_interval
        repeat = self._config.repeat_interval
        reminders = f"every {repeat}s" if repeat else "off"

        logger.info(
            "System monitor started — interval: {}s | threshold CPU/RAM/Disk: "
            "{}%/{}%/{}% | reminders: {}",
            interval,
            self._config.cpu_threshold,
            self._config.ram_threshold,
            self._config.disk_threshold,
            reminders,
        )

        # cpu_percent() reports the average since its previous call, so call it
        # once now to set the starting point and let the first check cover a
        # short window; otherwise the first reading is always 0%.
        try:
            self._collector.prime_cpu()
        except (psutil.Error, OSError) as error:
            logger.error("Could not prime CPU sampling: {}", error)

        if self._stop_event.wait(timeout=_STARTUP_WAIT_SECONDS):
            self._log_shutdown()
            return

        # Schedule from the start of each check, not from the end, so the
        # configured interval does not grow by the check duration.
        next_check = time.monotonic()

        while not self._stop_event.is_set():
            wait = next_check - time.monotonic()
            if wait > 0 and self._stop_event.wait(timeout=wait):
                break

            started = time.monotonic()

            # A temporary read failure (e.g. the host mount is gone) must not
            # stop the whole monitor; log it and try again next cycle. Any
            # unexpected exception is allowed to escape so a real bug is visible.
            try:
                self.check_once()
            except (psutil.Error, OSError) as error:
                logger.error("Check failed, retrying next cycle: {}", error)

            next_check = max(next_check + interval, started)

        self._log_shutdown()

    def _log_shutdown(self) -> None:
        logger.info(
            "Received {}, system monitor stopped gracefully.", self._stop_signal
        )
