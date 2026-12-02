"""Frameless, always-on-top translucent network HUD overlay with tray integration."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Optional

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from network_monitor import NetworkMonitor, NetworkSnapshot, format_bytes, format_speed
from settings import OverlaySettings
from sparkline import SpeedSparkline
from win32_utils import (
    IS_WINDOWS,
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    WM_HOTKEY,
    is_startup_enabled,
    register_global_hotkey,
    set_startup_enabled,
    set_window_click_through,
    set_window_topmost,
    unregister_global_hotkey,
)

HOTKEY_CLICKTHROUGH_ID = 0x51A0
VK_T = 0x54
SNAP_DISTANCE = 14


def create_app_icon() -> QIcon:
    """Render a crisp neon network-pulse icon programmatically for the system tray & window."""
    size = 64
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    bg = QPainterPath()
    bg.addRoundedRect(4, 4, size - 8, size - 8, 16, 16)
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#0f172a"))
    grad.setColorAt(1.0, QColor("#1e293b"))
    p.fillPath(bg, grad)
    p.setPen(QPen(QColor("#38bdf8"), 2.2))
    p.drawPath(bg)

    # Pulse line
    pulse = QPainterPath()
    pulse.moveTo(12, 36)
    pulse.lineTo(22, 36)
    pulse.lineTo(28, 19)
    pulse.lineTo(36, 45)
    pulse.lineTo(43, 28)
    pulse.lineTo(52, 28)
    pen = QPen(QColor("#38bdf8"), 3.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawPath(pulse)

    # Live dot
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#22c55e"))
    p.drawEllipse(47, 23, 8, 8)
    p.end()
    return QIcon(pm)


class StatusDot(QWidget):
    """Glowing status indicator dot."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = QColor("#22c55e")
        self.setFixedSize(12, 12)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_color(self, hex_color: str) -> None:
        c = QColor(hex_color)
        if c != self._color:
            self._color = c
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        glow = QColor(self._color)
        glow.setAlpha(75)
        p.setBrush(glow)
        p.drawEllipse(1, 1, 10, 10)
        p.setBrush(self._color)
        p.drawEllipse(3, 3, 6, 6)


class NetworkOverlayWindow(QWidget):
    """Floating always-on-top network HUD window."""

    def __init__(self, settings: OverlaySettings, monitor: NetworkMonitor) -> None:
        super().__init__(None)
        self.settings = settings
        self.monitor = monitor
        self.monitor.set_interface(settings.selected_interface)

        self._drag_offset: Optional[QPoint] = None
        self._last_snapshot: Optional[NetworkSnapshot] = None
        self._hotkey_registered = False

        self._configure_window_flags()
        self._build_ui()
        self._apply_styles()
        self._setup_tray()
        self._restore_position()
        self._apply_view_mode(initial=True)
        self.setWindowOpacity(self.settings.opacity)

        # Data refresh timer
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_metrics)
        self._refresh_timer.start(self.settings.refresh_ms)

        # Gentle Win32 topmost reinforcement timer (no focus steal)
        self._topmost_timer = QTimer(self)
        self._topmost_timer.timeout.connect(self._enforce_topmost)
        self._topmost_timer.start(2500)

        # Initial sample immediately
        self._refresh_metrics()

    # ------------------------------------------------------------------
    # Window flags & Win32 native integration
    # ------------------------------------------------------------------
    def _configure_window_flags(self) -> None:
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        if self.settings.always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle("NetworkOverlap")
        self.setWindowIcon(create_app_icon())

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        hwnd = int(self.winId())
        if self.settings.always_on_top:
            set_window_topmost(hwnd, True)
        if self.settings.click_through:
            set_window_click_through(hwnd, True)
        if IS_WINDOWS and not self._hotkey_registered:
            self._hotkey_registered = register_global_hotkey(
                hwnd,
                HOTKEY_CLICKTHROUGH_ID,
                MOD_CONTROL | MOD_ALT | MOD_SHIFT,
                VK_T,
            )

    def cleanup(self) -> None:
        if IS_WINDOWS and self._hotkey_registered:
            unregister_global_hotkey(int(self.winId()), HOTKEY_CLICKTHROUGH_ID)
            self._hotkey_registered = False
        self._save_position()
        self.settings.save()
        self.monitor.stop()
        if hasattr(self, "tray_icon"):
            self.tray_icon.hide()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.cleanup()
        super().closeEvent(event)

    def nativeEvent(self, eventType, message):  # noqa: N802
        if IS_WINDOWS and eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_CLICKTHROUGH_ID:
                    self.set_click_through(not self.settings.click_through)
                    return True, 0
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def _enforce_topmost(self) -> None:
        if self.settings.always_on_top and self.isVisible():
            set_window_topmost(int(self.winId()), True)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)

        self.card = QFrame(self)
        self.card.setObjectName("hudCard")
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(0, 0, 0, 0)

        self.stack = QStackedWidget(self.card)
        self.stack.addWidget(self._build_expanded_page())
        self.stack.addWidget(self._build_compact_page())
        card_layout.addWidget(self.stack)

        root_layout.addWidget(self.card)

    def _build_expanded_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # --- Header row ---
        header = QHBoxLayout()
        header.setSpacing(6)

        self.exp_status_dot = StatusDot()
        header.addWidget(self.exp_status_dot)

        self.exp_title_lbl = QLabel("Connecting…")
        self.exp_title_lbl.setObjectName("headerTitle")
        header.addWidget(self.exp_title_lbl, 1)

        self.exp_ghost_badge = QLabel("GHOST")
        self.exp_ghost_badge.setObjectName("ghostBadge")
        self.exp_ghost_badge.setVisible(self.settings.click_through)
        header.addWidget(self.exp_ghost_badge)

        self.btn_compact = QPushButton("—")
        self.btn_compact.setObjectName("iconBtn")
        self.btn_compact.setFixedSize(22, 22)
        self.btn_compact.setToolTip("Switch to compact bar (or double-click)")
        self.btn_compact.clicked.connect(lambda: self.set_compact_mode(True))
        header.addWidget(self.btn_compact)

        self.btn_menu = QPushButton("⋯")
        self.btn_menu.setObjectName("iconBtn")
        self.btn_menu.setFixedSize(22, 22)
        self.btn_menu.setToolTip("Settings & options")
        self.btn_menu.clicked.connect(self._open_menu_from_button)
        header.addWidget(self.btn_menu)

        self.btn_hide = QPushButton("×")
        self.btn_hide.setObjectName("closeBtn")
        self.btn_hide.setFixedSize(22, 22)
        self.btn_hide.setToolTip("Hide to system tray")
        self.btn_hide.clicked.connect(self.hide_to_tray)
        header.addWidget(self.btn_hide)

        layout.addLayout(header)

        # --- Speed cards row ---
        speeds_row = QHBoxLayout()
        speeds_row.setSpacing(8)

        self.dl_box, self.dl_val_lbl, self.dl_unit_lbl, self.dl_peak_lbl = self._make_speed_box(
            "↓ DOWNLOAD", "#38bdf8"
        )
        self.ul_box, self.ul_val_lbl, self.ul_unit_lbl, self.ul_peak_lbl = self._make_speed_box(
            "↑ UPLOAD", "#a855f7"
        )
        speeds_row.addWidget(self.dl_box, 1)
        speeds_row.addWidget(self.ul_box, 1)
        layout.addLayout(speeds_row)

        # --- Real-time sparkline ---
        self.exp_sparkline = SpeedSparkline(compact=False)
        layout.addWidget(self.exp_sparkline)

        # --- Network details grid ---
        details = QFrame()
        details.setObjectName("detailsBox")
        grid = QGridLayout(details)
        grid.setContentsMargins(9, 7, 9, 7)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)

        self.lbl_iface = self._add_detail_row(grid, 0, 0, "Adapter")
        self.lbl_ping = self._add_detail_row(grid, 0, 2, "Ping")
        self.lbl_ip = self._add_detail_row(grid, 1, 0, "Local IP")
        self.lbl_link = self._add_detail_row(grid, 1, 2, "Link")
        self.lbl_session = self._add_detail_row(grid, 2, 0, "Session")
        self.lbl_conns = self._add_detail_row(grid, 2, 2, "Sockets")

        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        layout.addWidget(details)

        return page

    def _make_speed_box(self, title: str, accent: str):
        box = QFrame()
        box.setObjectName("speedBox")
        v = QVBoxLayout(box)
        v.setContentsMargins(9, 6, 9, 6)
        v.setSpacing(1)

        lbl_title = QLabel(title)
        lbl_title.setStyleSheet(f"color: {accent}; font-size: 9px; font-weight: 700; letter-spacing: 0.6px;")
        v.addWidget(lbl_title)

        val_row = QHBoxLayout()
        val_row.setContentsMargins(0, 0, 0, 0)
        val_row.setSpacing(4)

        lbl_val = QLabel("0")
        lbl_val.setObjectName("speedValue")
        lbl_val.setFont(QFont("Consolas", 15, QFont.Weight.Bold))
        val_row.addWidget(lbl_val)

        lbl_unit = QLabel("B/s")
        lbl_unit.setObjectName("speedUnit")
        lbl_unit.setAlignment(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft)
        val_row.addWidget(lbl_unit)
        val_row.addStretch(1)
        v.addLayout(val_row)

        lbl_peak = QLabel("peak 0 B/s")
        lbl_peak.setObjectName("subMeta")
        v.addWidget(lbl_peak)

        return box, lbl_val, lbl_unit, lbl_peak

    def _add_detail_row(self, grid: QGridLayout, row: int, col: int, label_text: str) -> QLabel:
        k = QLabel(label_text)
        k.setObjectName("detailKey")
        v = QLabel("—")
        v.setObjectName("detailVal")
        v.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        grid.addWidget(k, row, col)
        grid.addWidget(v, row, col + 1)
        return v

    def _build_compact_page(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(10, 6, 8, 6)
        layout.setSpacing(8)

        self.cmp_status_dot = StatusDot()
        layout.addWidget(self.cmp_status_dot)

        self.cmp_dl_lbl = QLabel("↓ 0 B/s")
        self.cmp_dl_lbl.setFont(QFont("Consolas", 10, QFont.Weight.Bold))
        self.cmp_dl_lbl.setStyleSheet("color: #38bdf8;")
        self.cmp_dl_lbl.setMinimumWidth(98)
        layout.addWidget(self.cmp_dl_lbl)

        self.cmp_ul_lbl = QLabel("↑ 0 B/s")
        self.cmp_ul_lbl.setFont(QFont("Consolas", 10, QFont.Weight.Bold))
        self.cmp_ul_lbl.setStyleSheet("color: #c084fc;")
        self.cmp_ul_lbl.setMinimumWidth(98)
        layout.addWidget(self.cmp_ul_lbl)

        self.cmp_sparkline = SpeedSparkline(compact=True)
        layout.addWidget(self.cmp_sparkline)

        self.cmp_ping_lbl = QLabel("— ms")
        self.cmp_ping_lbl.setFont(QFont("Consolas", 9, QFont.Weight.DemiBold))
        self.cmp_ping_lbl.setStyleSheet("color: #94a3b8;")
        self.cmp_ping_lbl.setMinimumWidth(52)
        self.cmp_ping_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.cmp_ping_lbl)

        btn_expand = QPushButton("▾")
        btn_expand.setObjectName("iconBtn")
        btn_expand.setFixedSize(20, 20)
        btn_expand.setToolTip("Expand HUD (or double-click)")
        btn_expand.clicked.connect(lambda: self.set_compact_mode(False))
        layout.addWidget(btn_expand)

        return page

    def _apply_styles(self) -> None:
        self.setStyleSheet(
            """
            QFrame#hudCard {
                background-color: rgba(15, 23, 42, 228);
                border: 1px solid rgba(148, 163, 184, 52);
                border-radius: 13px;
            }
            QFrame#speedBox {
                background-color: rgba(30, 41, 59, 155);
                border: 1px solid rgba(148, 163, 184, 30);
                border-radius: 9px;
            }
            QFrame#detailsBox {
                background-color: rgba(15, 23, 42, 165);
                border: 1px solid rgba(148, 163, 184, 24);
                border-radius: 8px;
            }
            QLabel#headerTitle {
                color: #f1f5f9;
                font-family: "Segoe UI";
                font-size: 11px;
                font-weight: 600;
            }
            QLabel#ghostBadge {
                color: #fbbf24;
                background-color: rgba(251, 191, 36, 35);
                border: 1px solid rgba(251, 191, 36, 95);
                border-radius: 4px;
                padding: 1px 5px;
                font-size: 8px;
                font-weight: 700;
            }
            QLabel#speedValue {
                color: #f8fafc;
            }
            QLabel#speedUnit {
                color: #94a3b8;
                font-family: "Segoe UI";
                font-size: 10px;
                font-weight: 600;
                padding-bottom: 2px;
            }
            QLabel#subMeta {
                color: #64748b;
                font-family: "Segoe UI";
                font-size: 9px;
            }
            QLabel#detailKey {
                color: #64748b;
                font-family: "Segoe UI";
                font-size: 9px;
                font-weight: 600;
            }
            QLabel#detailVal {
                color: #e2e8f0;
                font-family: "Consolas";
                font-size: 10px;
            }
            QPushButton#iconBtn, QPushButton#closeBtn {
                background-color: transparent;
                color: #94a3b8;
                border: none;
                border-radius: 5px;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton#iconBtn:hover {
                background-color: rgba(148, 163, 184, 40);
                color: #f8fafc;
            }
            QPushButton#closeBtn:hover {
                background-color: rgba(239, 68, 68, 175);
                color: #ffffff;
            }
            QMenu {
                background-color: #0f172a;
                color: #e2e8f0;
                border: 1px solid #334155;
                border-radius: 8px;
                padding: 4px;
                font-family: "Segoe UI";
                font-size: 11px;
            }
            QMenu::item {
                padding: 5px 18px 5px 12px;
                border-radius: 5px;
            }
            QMenu::item:selected {
                background-color: #1e293b;
                color: #38bdf8;
            }
            QMenu::separator {
                height: 1px;
                background: #1e293b;
                margin: 4px 8px;
            }
            """
        )

    # ------------------------------------------------------------------
    # Telemetry refresh
    # ------------------------------------------------------------------
    def _refresh_metrics(self) -> None:
        snap = self.monitor.sample()
        self._last_snapshot = snap
        use_bits = self.settings.use_bits

        # Status dot color
        if not snap.is_online:
            status_color = "#ef4444"
        elif snap.ping_ms is not None and snap.ping_ms > 120:
            status_color = "#f59e0b"
        else:
            status_color = "#22c55e"

        self.exp_status_dot.set_color(status_color)
        self.cmp_status_dot.set_color(status_color)

        # Header title
        if not snap.is_online:
            title = "Offline"
        elif snap.connection_type == "Wi-Fi" and snap.ssid:
            sig = f" ({snap.wifi_signal}%)" if snap.wifi_signal is not None else ""
            title = f"Wi-Fi · {snap.ssid}{sig}"
        else:
            title = f"{snap.connection_type} · {snap.active_interface}"
        self.exp_title_lbl.setText(self._elide(title, 30))

        # Speeds
        dl_v, dl_u = format_speed(snap.download_bps, use_bits=use_bits)
        ul_v, ul_u = format_speed(snap.upload_bps, use_bits=use_bits)
        pdl_v, pdl_u = format_speed(snap.peak_download_bps, use_bits=use_bits)
        pul_v, pul_u = format_speed(snap.peak_upload_bps, use_bits=use_bits)

        self.dl_val_lbl.setText(dl_v)
        self.dl_unit_lbl.setText(dl_u)
        self.dl_peak_lbl.setText(f"peak {pdl_v} {pdl_u}")

        self.ul_val_lbl.setText(ul_v)
        self.ul_unit_lbl.setText(ul_u)
        self.ul_peak_lbl.setText(f"peak {pul_v} {pul_u}")

        # Compact labels
        self.cmp_dl_lbl.setText(f"↓ {dl_v} {dl_u}")
        self.cmp_ul_lbl.setText(f"↑ {ul_v} {ul_u}")

        # Sparklines
        self.exp_sparkline.set_data(snap.download_history, snap.upload_history, use_bits=use_bits)
        self.cmp_sparkline.set_data(snap.download_history, snap.upload_history, use_bits=use_bits)

        # Ping display & color
        if snap.ping_ms is not None:
            ping_num = f"{snap.ping_ms:.0f}" if snap.ping_ms >= 10 else f"{snap.ping_ms:.1f}"
            jitter_txt = f" ±{snap.jitter_ms:.0f}" if snap.jitter_ms is not None else ""
            self.lbl_ping.setText(f"{ping_num} ms{jitter_txt}")
            self.cmp_ping_lbl.setText(f"{ping_num} ms")
            if snap.ping_ms < 45:
                ping_col = "#4ade80"
            elif snap.ping_ms < 100:
                ping_col = "#fbbf24"
            else:
                ping_col = "#f87171"
        else:
            self.lbl_ping.setText("Timeout" if snap.is_online else "Offline")
            self.cmp_ping_lbl.setText("— ms")
            ping_col = "#f87171"
        self.lbl_ping.setStyleSheet(f"color: {ping_col};")
        self.cmp_ping_lbl.setStyleSheet(f"color: {ping_col};")

        # Details grid
        self.lbl_iface.setText(self._elide(snap.active_interface, 14))
        self.lbl_ip.setText(snap.local_ip)
        if snap.link_speed_mbps >= 1000:
            link_str = f"{snap.link_speed_mbps / 1000:.1f} Gbps"
        elif snap.link_speed_mbps > 0:
            link_str = f"{snap.link_speed_mbps} Mbps"
        else:
            link_str = "—"
        self.lbl_link.setText(link_str)

        sess_dl = format_bytes(snap.session_download_bytes)
        sess_ul = format_bytes(snap.session_upload_bytes)
        self.lbl_session.setText(f"↓{sess_dl}")
        self.lbl_session.setToolTip(f"Session Down: {sess_dl}\nSession Up: {sess_ul}")
        self.lbl_conns.setText(f"{snap.active_connections} / ↑{sess_ul}")

        # Update tray tooltip
        if hasattr(self, "tray_icon"):
            ghost_note = " [Click-Through: Ctrl+Alt+Shift+T]" if self.settings.click_through else ""
            self.tray_icon.setToolTip(
                f"NetworkOverlap{ghost_note}\n"
                f"{title}\n"
                f"↓ {dl_v} {dl_u}  |  ↑ {ul_v} {ul_u}\n"
                f"Ping: {self.cmp_ping_lbl.text()}  |  IP: {snap.local_ip}"
            )

    @staticmethod
    def _elide(text: str, max_chars: int) -> str:
        return text if len(text) <= max_chars else text[: max_chars - 1] + "…"

    # ------------------------------------------------------------------
    # Modes, settings, tray & context menu
    # ------------------------------------------------------------------
    def _apply_view_mode(self, initial: bool = False) -> None:
        if self.settings.compact_mode:
            self.stack.setCurrentIndex(1)
            self.setFixedSize(404, 38)
        else:
            self.stack.setCurrentIndex(0)
            self.setFixedSize(356, 244)
        if not initial:
            self._clamp_to_screen()
            self.settings.save()

    def set_compact_mode(self, compact: bool) -> None:
        self.settings.compact_mode = compact
        self._apply_view_mode()

    def set_always_on_top(self, enabled: bool) -> None:
        self.settings.always_on_top = enabled
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        self.show()
        set_window_topmost(int(self.winId()), enabled)
        self.settings.save()

    def set_click_through(self, enabled: bool) -> None:
        self.settings.click_through = enabled
        self.exp_ghost_badge.setVisible(enabled)
        set_window_click_through(int(self.winId()), enabled)
        self.settings.save()
        if enabled and hasattr(self, "tray_icon"):
            self.tray_icon.showMessage(
                "Click-Through Enabled",
                "Mouse clicks now pass through the overlay. Press Ctrl+Alt+Shift+T or use the tray icon to disable.",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )

    def _toggle_windows_startup(self, enabled: bool) -> None:
        ok = set_startup_enabled(enabled)
        if hasattr(self, "tray_icon"):
            if ok:
                msg = (
                    "NetworkOverlap will launch automatically when you sign in to Windows."
                    if enabled
                    else "Removed NetworkOverlap from Windows startup."
                )
                self.tray_icon.showMessage(
                    "Windows Startup Updated",
                    msg,
                    QSystemTrayIcon.MessageIcon.Information,
                    2500,
                )
            else:
                self.tray_icon.showMessage(
                    "Windows Startup Error",
                    "Could not update the Windows startup registry entry.",
                    QSystemTrayIcon.MessageIcon.Warning,
                    3000,
                )

    def set_opacity(self, value: float) -> None:
        self.settings.opacity = max(0.35, min(1.0, value))
        self.setWindowOpacity(self.settings.opacity)
        self.settings.save()

    def set_use_bits(self, use_bits: bool) -> None:
        self.settings.use_bits = use_bits
        self.settings.save()
        self._refresh_metrics()

    def set_interface(self, iface_name: str) -> None:
        self.settings.selected_interface = iface_name
        self.monitor.set_interface(iface_name)
        self.settings.save()
        self._refresh_metrics()

    def hide_to_tray(self) -> None:
        self.hide()
        if hasattr(self, "tray_icon"):
            self.tray_icon.showMessage(
                "NetworkOverlap",
                "Overlay minimized to the system tray. Click the tray icon to restore.",
                QSystemTrayIcon.MessageIcon.Information,
                2200,
            )

    def toggle_visibility(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.show()
            if self.settings.always_on_top:
                set_window_topmost(int(self.winId()), True)

    def copy_snapshot_to_clipboard(self) -> None:
        snap = self._last_snapshot
        if snap is None:
            return
        dl_v, dl_u = format_speed(snap.download_bps, self.settings.use_bits)
        ul_v, ul_u = format_speed(snap.upload_bps, self.settings.use_bits)
        ping_txt = f"{snap.ping_ms:.1f} ms" if snap.ping_ms is not None else "N/A"
        summary = (
            f"Status: {'Online' if snap.is_online else 'Offline'} ({snap.connection_type})\n"
            f"Adapter: {snap.active_interface}"
            + (f" | SSID: {snap.ssid} ({snap.wifi_signal}%)" if snap.ssid else "")
            + f"\nLocal IP: {snap.local_ip} | Link: {snap.link_speed_mbps} Mbps\n"
            f"Speed: Down {dl_v} {dl_u} | Up {ul_v} {ul_u}\n"
            f"Ping: {ping_txt} | Session: Down {format_bytes(snap.session_download_bytes)}, "
            f"Up {format_bytes(snap.session_upload_bytes)}"
        )
        QApplication.clipboard().setText(summary)

    def _build_context_menu(self) -> QMenu:
        menu = QMenu(self)

        act_toggle_vis = QAction("Hide Overlay" if self.isVisible() else "Show Overlay", menu)
        act_toggle_vis.triggered.connect(self.toggle_visibility)
        menu.addAction(act_toggle_vis)

        act_compact = QAction("Compact Bar Mode", menu, checkable=True)
        act_compact.setChecked(self.settings.compact_mode)
        act_compact.triggered.connect(self.set_compact_mode)
        menu.addAction(act_compact)

        menu.addSeparator()

        act_top = QAction("Always On Top", menu, checkable=True)
        act_top.setChecked(self.settings.always_on_top)
        act_top.triggered.connect(self.set_always_on_top)
        menu.addAction(act_top)

        act_ghost = QAction("Click-Through (Ctrl+Alt+Shift+T)", menu, checkable=True)
        act_ghost.setChecked(self.settings.click_through)
        act_ghost.triggered.connect(self.set_click_through)
        menu.addAction(act_ghost)

        if IS_WINDOWS:
            act_startup = QAction("Run on Windows Startup", menu, checkable=True)
            act_startup.setChecked(is_startup_enabled())
            act_startup.triggered.connect(self._toggle_windows_startup)
            menu.addAction(act_startup)

        menu.addSeparator()

        # Units submenu
        unit_menu = menu.addMenu("Speed Units")
        unit_group = QActionGroup(unit_menu)
        act_bytes = QAction("Bytes/sec (KB/s, MB/s)", unit_menu, checkable=True)
        act_bits = QAction("Bits/sec (Kbps, Mbps)", unit_menu, checkable=True)
        act_bytes.setChecked(not self.settings.use_bits)
        act_bits.setChecked(self.settings.use_bits)
        act_bytes.triggered.connect(lambda: self.set_use_bits(False))
        act_bits.triggered.connect(lambda: self.set_use_bits(True))
        unit_group.addAction(act_bytes)
        unit_group.addAction(act_bits)
        unit_menu.addAction(act_bytes)
        unit_menu.addAction(act_bits)

        # Opacity submenu
        op_menu = menu.addMenu("Opacity")
        op_group = QActionGroup(op_menu)
        for pct in (100, 92, 82, 70, 55):
            val = pct / 100.0
            act = QAction(f"{pct}%", op_menu, checkable=True)
            act.setChecked(abs(self.settings.opacity - val) < 0.04)
            act.triggered.connect(lambda checked=False, v=val: self.set_opacity(v))
            op_group.addAction(act)
            op_menu.addAction(act)

        # Interface submenu
        iface_menu = menu.addMenu("Network Interface")
        iface_group = QActionGroup(iface_menu)
        choices = [("Auto (Active Connection)", "AUTO"), ("All Interfaces (Total)", "ALL")]
        if self._last_snapshot:
            choices.extend((n, n) for n in self._last_snapshot.interfaces)
        for label, key in choices:
            act = QAction(label, iface_menu, checkable=True)
            act.setChecked(self.settings.selected_interface == key)
            act.triggered.connect(lambda checked=False, k=key: self.set_interface(k))
            iface_group.addAction(act)
            iface_menu.addAction(act)

        menu.addSeparator()

        act_copy = QAction("Copy Network Info", menu)
        act_copy.triggered.connect(self.copy_snapshot_to_clipboard)
        menu.addAction(act_copy)

        act_reset = QAction("Reset Session Totals", menu)
        act_reset.triggered.connect(lambda: (self.monitor.reset_session(), self._refresh_metrics()))
        menu.addAction(act_reset)

        act_snap_tr = QAction("Move to Top-Right Corner", menu)
        act_snap_tr.triggered.connect(self._move_to_default_corner)
        menu.addAction(act_snap_tr)

        menu.addSeparator()

        act_quit = QAction("Quit NetworkOverlap", menu)
        act_quit.triggered.connect(QApplication.instance().quit)
        menu.addAction(act_quit)

        return menu

    def _open_menu_from_button(self) -> None:
        menu = self._build_context_menu()
        pos = self.btn_menu.mapToGlobal(QPoint(0, self.btn_menu.height() + 4))
        menu.exec(pos)

    def _setup_tray(self) -> None:
        self.tray_icon = QSystemTrayIcon(create_app_icon(), self)
        self.tray_icon.setToolTip("NetworkOverlap — Real-Time Network HUD")
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.toggle_visibility()
        elif reason == QSystemTrayIcon.ActivationReason.Context:
            menu = self._build_context_menu()
            menu.exec(self.cursor().pos())

    # ------------------------------------------------------------------
    # Dragging, double-click, snapping, position persistence
    # ------------------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            menu = self._build_context_menu()
            menu.exec(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            target = event.globalPosition().toPoint() - self._drag_offset
            snapped = self._snap_to_screen_edges(target)
            self.move(snapped)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            self._drag_offset = None
            self._save_position()
            self.settings.save()
            event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_compact_mode(not self.settings.compact_mode)
            event.accept()

    def _snap_to_screen_edges(self, pos: QPoint) -> QPoint:
        screen = QGuiApplication.screenAt(pos + QPoint(self.width() // 2, self.height() // 2))
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return pos
        geo: QRect = screen.availableGeometry()
        x, y = pos.x(), pos.y()
        if abs(x - geo.left()) <= SNAP_DISTANCE:
            x = geo.left() + 8
        elif abs((x + self.width()) - geo.right()) <= SNAP_DISTANCE:
            x = geo.right() - self.width() - 8
        if abs(y - geo.top()) <= SNAP_DISTANCE:
            y = geo.top() + 8
        elif abs((y + self.height()) - geo.bottom()) <= SNAP_DISTANCE:
            y = geo.bottom() - self.height() - 8
        return QPoint(x, y)

    def _move_to_default_corner(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.move(geo.right() - self.width() - 18, geo.top() + 18)
        self._save_position()
        self.settings.save()

    def _restore_position(self) -> None:
        if self.settings.x is not None and self.settings.y is not None:
            self.move(self.settings.x, self.settings.y)
            self._clamp_to_screen()
        else:
            self._move_to_default_corner()

    def _clamp_to_screen(self) -> None:
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        x = max(geo.left(), min(self.x(), geo.right() - self.width()))
        y = max(geo.top(), min(self.y(), geo.bottom() - self.height()))
        self.move(x, y)

    def _save_position(self) -> None:
        self.settings.x = self.x()
        self.settings.y = self.y()
