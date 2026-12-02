"""Main entry point for NetworkOverlap — Always-On-Top Real-Time Network HUD."""

from __future__ import annotations

import signal
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from network_monitor import NetworkMonitor
from overlay_window import NetworkOverlayWindow
from settings import OverlaySettings
from win32_utils import SingleInstanceLock


def main() -> int:
    instance_lock = SingleInstanceLock()
    if not instance_lock.acquire():
        return 0

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("NetworkOverlap")
    app.setQuitOnLastWindowClosed(False)

    # Allow clean Ctrl+C exit when launched from terminal
    signal.signal(signal.SIGINT, lambda *_: app.quit())

    settings = OverlaySettings.load()
    monitor = NetworkMonitor(ping_host=settings.ping_host)
    window = NetworkOverlayWindow(settings=settings, monitor=monitor)
    app.aboutToQuit.connect(window.cleanup)
    app.aboutToQuit.connect(instance_lock.release)
    window.show()

    try:
        return app.exec()
    finally:
        instance_lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
