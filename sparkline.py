"""Real-time anti-aliased dual-series network throughput sparkline widget."""

from __future__ import annotations

from typing import List

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QWidget

from network_monitor import format_speed


class SpeedSparkline(QWidget):
    """Draws real-time download (cyan) and upload (violet) throughput series with gradient fills."""

    def __init__(self, compact: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._compact = compact
        self._rx: List[float] = [0.0] * 60
        self._tx: List[float] = [0.0] * 60
        self._use_bits: bool = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        if compact:
            self.setFixedSize(64, 22)
        else:
            self.setMinimumHeight(54)

    def set_data(self, rx_history: List[float], tx_history: List[float], use_bits: bool = False) -> None:
        self._rx = rx_history[-60:] if rx_history else [0.0] * 60
        self._tx = tx_history[-60:] if tx_history else [0.0] * 60
        self._use_bits = use_bits
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        if w <= 4 or h <= 4:
            return

        pad_x = 2.0 if self._compact else 4.0
        pad_top = 3.0 if self._compact else 6.0
        pad_bot = 2.0 if self._compact else 4.0
        plot_w = max(1.0, w - 2 * pad_x)
        plot_h = max(1.0, h - pad_top - pad_bot)

        # Subtle background container for expanded chart
        if not self._compact:
            bg_path = QPainterPath()
            bg_path.addRoundedRect(0.5, 0.5, w - 1.0, h - 1.0, 8.0, 8.0)
            painter.fillPath(bg_path, QColor(12, 17, 27, 160))
            painter.setPen(QPen(QColor(255, 255, 255, 16), 1.0))
            painter.drawPath(bg_path)

            # Subtle horizontal guide lines
            grid_pen = QPen(QColor(255, 255, 255, 14), 1.0, Qt.PenStyle.DashLine)
            painter.setPen(grid_pen)
            for frac in (0.33, 0.66):
                gy = pad_top + plot_h * frac
                painter.drawLine(QPointF(pad_x, gy), QPointF(w - pad_x, gy))

        max_val = max(
            max(self._rx, default=0.0),
            max(self._tx, default=0.0),
            1024.0,  # floor at 1 KB/s so idle noise doesn't look huge
        )

        # Draw upload first, then download on top
        self._draw_series(
            painter,
            self._tx,
            max_val,
            pad_x,
            pad_top,
            plot_w,
            plot_h,
            line_color=QColor(168, 85, 247, 235),  # violet
            fill_top=QColor(168, 85, 247, 70 if not self._compact else 45),
            fill_bot=QColor(168, 85, 247, 0),
            line_width=1.4 if self._compact else 1.75,
        )
        self._draw_series(
            painter,
            self._rx,
            max_val,
            pad_x,
            pad_top,
            plot_w,
            plot_h,
            line_color=QColor(56, 189, 248, 245),  # sky/cyan
            fill_top=QColor(56, 189, 248, 85 if not self._compact else 55),
            fill_bot=QColor(56, 189, 248, 0),
            line_width=1.6 if self._compact else 2.0,
        )

        # Draw peak scale label in expanded mode
        if not self._compact:
            val_str, unit_str = format_speed(max_val, use_bits=self._use_bits)
            scale_text = f"peak {val_str} {unit_str}"
            font = QFont("Segoe UI", 7)
            painter.setFont(font)
            painter.setPen(QColor(148, 163, 184, 185))
            painter.drawText(
                int(pad_x + 4),
                int(pad_top + 9),
                scale_text,
            )

    def _draw_series(
        self,
        painter: QPainter,
        values: List[float],
        max_val: float,
        pad_x: float,
        pad_top: float,
        plot_w: float,
        plot_h: float,
        line_color: QColor,
        fill_top: QColor,
        fill_bot: QColor,
        line_width: float,
    ) -> None:
        n = len(values)
        if n < 2:
            return

        step_x = plot_w / (n - 1)
        baseline_y = pad_top + plot_h

        pts = [
            QPointF(
                pad_x + i * step_x,
                baseline_y - (max(0.0, min(v, max_val)) / max_val) * plot_h,
            )
            for i, v in enumerate(values)
        ]

        line_path = QPainterPath(pts[0])
        for i in range(1, n):
            prev = pts[i - 1]
            curr = pts[i]
            mid_x = (prev.x() + curr.x()) / 2.0
            line_path.cubicTo(
                QPointF(mid_x, prev.y()),
                QPointF(mid_x, curr.y()),
                curr,
            )

        fill_path = QPainterPath(line_path)
        fill_path.lineTo(QPointF(pts[-1].x(), baseline_y))
        fill_path.lineTo(QPointF(pts[0].x(), baseline_y))
        fill_path.closeSubpath()

        grad = QLinearGradient(0.0, pad_top, 0.0, baseline_y)
        grad.setColorAt(0.0, fill_top)
        grad.setColorAt(1.0, fill_bot)
        painter.fillPath(fill_path, grad)

        pen = QPen(line_color, line_width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(line_path)
