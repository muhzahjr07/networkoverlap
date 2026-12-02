"""Verification tests for NetworkOverlap telemetry, formatting, settings, and UI rendering."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from network_monitor import NetworkMonitor, format_bytes, format_speed
from overlay_window import NetworkOverlayWindow
from settings import OverlaySettings
from win32_utils import (
    SingleInstanceLock,
    get_startup_command,
    is_startup_enabled,
    set_startup_enabled,
)


class NetworkOverlapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_format_speed_bytes_and_bits(self) -> None:
        self.assertEqual(format_speed(512, use_bits=False), ("512", "B/s"))
        self.assertEqual(format_speed(2048, use_bits=False), ("2.00", "KB/s"))
        self.assertEqual(format_speed(15 * 1024 * 1024, use_bits=False), ("15.0", "MB/s"))
        self.assertEqual(format_speed(125_000, use_bits=True), ("1.00", "Mbps"))

    def test_format_bytes(self) -> None:
        self.assertEqual(format_bytes(500), "500 B")
        self.assertEqual(format_bytes(1024 * 1024 * 12), "12.00 MB")

    def test_settings_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.json"
            s = OverlaySettings(x=120, y=45, compact_mode=True, opacity=0.8, use_bits=True)
            s.save(p)
            loaded = OverlaySettings.load(p)
            self.assertEqual(loaded.x, 120)
            self.assertEqual(loaded.y, 45)
            self.assertTrue(loaded.compact_mode)
            self.assertAlmostEqual(loaded.opacity, 0.8)
            self.assertTrue(loaded.use_bits)

    def test_monitor_samples_real_data(self) -> None:
        mon = NetworkMonitor()
        try:
            time.sleep(0.25)
            snap = mon.sample()
            self.assertGreaterEqual(snap.download_bps, 0.0)
            self.assertGreaterEqual(snap.upload_bps, 0.0)
            self.assertEqual(len(snap.download_history), mon.HISTORY_LEN)
            self.assertEqual(len(snap.upload_history), mon.HISTORY_LEN)
        finally:
            mon.stop()

    def test_overlay_window_renders_both_modes(self) -> None:
        settings = OverlaySettings()
        mon = NetworkMonitor()
        win = NetworkOverlayWindow(settings=settings, monitor=mon)
        try:
            # Expanded mode render
            win.set_compact_mode(False)
            self.app.processEvents()
            pm_expanded = win.grab()
            self.assertFalse(pm_expanded.isNull())
            self.assertGreater(pm_expanded.width(), 200)
            self.assertGreater(pm_expanded.height(), 150)

            # Compact mode render
            win.set_compact_mode(True)
            self.app.processEvents()
            pm_compact = win.grab()
            self.assertFalse(pm_compact.isNull())
            self.assertGreater(pm_compact.width(), 250)
            self.assertLess(pm_compact.height(), 60)
        finally:
            win.cleanup()

    def test_single_instance_lock(self) -> None:
        name = "Local\\NetworkOverlap_UnitTest_Lock"
        first = SingleInstanceLock(name=name)
        second = SingleInstanceLock(name=name)
        try:
            self.assertTrue(first.acquire())
            self.assertFalse(second.acquire())
        finally:
            second.release()
            first.release()

    def test_startup_registry_helpers(self) -> None:
        test_key = "NetworkOverlap_UnitTest_Entry"
        try:
            self.assertTrue(set_startup_enabled(True, app_name=test_key, command='"C:\\test.exe"'))
            self.assertTrue(is_startup_enabled(app_name=test_key))
            self.assertEqual(get_startup_command(app_name=test_key), '"C:\\test.exe"')
            self.assertTrue(set_startup_enabled(False, app_name=test_key))
            self.assertFalse(is_startup_enabled(app_name=test_key))
        finally:
            set_startup_enabled(False, app_name=test_key)


if __name__ == "__main__":
    unittest.main(verbosity=2)
