"""Entrypoint for the system monitor."""

from __future__ import annotations

from dotenv import load_dotenv
from loguru import logger

from alerts import AlertTracker
from config import Config, ConfigError, load_config
from logger_config import setup_logger
from metrics import SystemMetricsCollector, build_metric_specs
from monitor import SystemMonitor
from notifier import TelegramNotifier


def build_monitor(config: Config) -> SystemMonitor:
    specs = build_metric_specs(config)
    collector = SystemMetricsCollector(config.procfs_path, config.disk_path)
    alerts = AlertTracker(
        [spec.key for spec in specs],
        config.repeat_interval,
    )
    notifier = TelegramNotifier(config.bot_key, config.chat_id)

    return SystemMonitor(config, specs, collector, alerts, notifier)


def main() -> int:
    load_dotenv()
    setup_logger()

    try:
        config = load_config()
    except ConfigError as error:
        logger.error("Invalid configuration: {}", error)
        return 1

    try:
        monitor = build_monitor(config)
        monitor.register_signals()
        monitor.run()
    except Exception:  # noqa: BLE001 - top-level guard; log and exit cleanly
        logger.exception("Fatal error, system monitor stopped")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
