"""
Module: ui_overlay.py
Mục đích: Giao diện Overlay hiển thị trạng thái của Trợ lý ảo Tèo Assistant.
Chức năng:
    - Cửa sổ trong suốt (translucent background), không viền (frameless), luôn trên cùng (always on top).
    - Căn chính giữa màn hình trung tâm của người dùng.
    - Vẽ hiệu ứng 'Glow Orb' (vòng tròn phát sáng ma thuật) bằng QPainter và QRadialGradient đa tầng.
    - Tuyệt đối KHÔNG vẽ chữ hay nhãn trạng thái lên màn hình — chỉ đổi màu quả cầu theo trạng thái:
        * 'listening': Tím neon Siri huyền ảo
        * 'executing': Xanh Cyan điện tử rực rỡ
        * 'success': Xanh lá neon/ngọc (#22c55e)
        * 'error': Đỏ cam (#ef4444, nhịp nháy nhanh nhẹ)
    - Tự động ẩn sau 0.9s khi nhận phản hồi success/error.
    - Theo dõi thời điểm hiển thị qua self._shown_since để Watchdog cứu kẹt UI.
    - Hỗ trợ đa luồng an toàn tuyệt đối qua PyQt6 Signal/Slot (QueuedConnection).
"""

import math
import sys
import time
from typing import Optional

from PyQt6.QtCore import QObject, QPointF, QTimer, Qt, pyqtSignal, pyqtSlot
from PyQt6.QtGui import (
    QColor,
    QGuiApplication,
    QPainter,
    QRadialGradient,
    QScreen,
)
from PyQt6.QtWidgets import QApplication, QWidget


class OverlaySignals(QObject):
    """Signals điều phối giao diện Overlay từ bất kỳ luồng (thread) nào."""
    show_requested = pyqtSignal(str)
    hide_requested = pyqtSignal()
    status_updated = pyqtSignal(str)
    feedback_requested = pyqtSignal(bool)


class GlowOrbOverlay(QWidget):
    """
    Cửa sổ hiển thị quả cầu phát sáng (Glow Orb) nằm giữa màn hình.
    """

    def __init__(self, size: int = 300, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.orb_size = size
        self.orb_state = "listening"  # "listening", "executing", "success", "error"
        self._pulse_phase = 0.0
        self._shown_since: float = 0.0

        # Timer phản hồi kết quả (0.9s tự động ẩn trên Qt Main Thread)
        self._feedback_timer = QTimer(self)
        self._feedback_timer.setSingleShot(True)
        self._feedback_timer.timeout.connect(self._on_feedback_timeout)

        # Khởi tạo signals cho giao tiếp an toàn đa luồng
        self.signals = OverlaySignals()
        self.signals.show_requested.connect(self._on_show_requested, Qt.ConnectionType.QueuedConnection)
        self.signals.hide_requested.connect(self._on_hide_requested, Qt.ConnectionType.QueuedConnection)
        self.signals.status_updated.connect(self._on_status_updated, Qt.ConnectionType.QueuedConnection)
        self.signals.feedback_requested.connect(self._on_feedback_requested, Qt.ConnectionType.QueuedConnection)

        # Cấu hình cửa sổ trong suốt, không viền, luôn trên cùng
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool  # Tránh hiện icon gây phiền toái trên thanh Taskbar
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self.setFixedSize(self.orb_size, self.orb_size)

        # Timer tạo hiệu ứng nhấp nháy / phập phồng (breathing animation) ~60 FPS
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)  # ~60 FPS (16ms)
        self._anim_timer.timeout.connect(self._advance_animation)

        # Định vị chính giữa màn hình chính
        self.center_on_screen()

    def center_on_screen(self) -> None:
        """Căn chỉnh cửa sổ overlay vào chính giữa màn hình chính."""
        screen: Optional[QScreen] = QGuiApplication.primaryScreen()
        if screen:
            screen_geo = screen.geometry()
            x = screen_geo.x() + (screen_geo.width() - self.width()) // 2
            y = screen_geo.y() + (screen_geo.height() - self.height()) // 2
            self.move(x, y)

    def _advance_animation(self) -> None:
        """Cập nhật pha dao động của hiệu ứng phập phồng."""
        step = 0.14 if self.orb_state == "error" else 0.05
        self._pulse_phase = (self._pulse_phase + step) % (2 * math.pi)
        self.update()

    def paintEvent(self, event) -> None:
        """Vẽ hiệu ứng Glow Orb thuần túy (KHÔNG vẽ chữ)."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        w = self.width()
        h = self.height()
        center_x = w / 2.0
        center_y = h / 2.0

        # Tính toán độ phập phồng (pulsing breathing effect)
        pulse = math.sin(self._pulse_phase)
        base_radius = (self.orb_size * 0.28) + (pulse * (8.0 if self.orb_state == "error" else 6.0))
        outer_glow_radius = base_radius * 1.85

        # -------------------------------------------------------------
        # 1. LỚP QUẦNG SÁNG NGOÀI (Ambient Outer Halo Gradient)
        # -------------------------------------------------------------
        outer_grad = QRadialGradient(QPointF(center_x, center_y), outer_glow_radius)

        if self.orb_state == "success":
            # Xanh lá neon / ngọc (#22c55e)
            outer_grad.setColorAt(0.0, QColor(34, 197, 94, int(130 + pulse * 25)))
            outer_grad.setColorAt(0.4, QColor(16, 185, 129, int(85 + pulse * 20)))
            outer_grad.setColorAt(0.7, QColor(5, 150, 105, int(45 + pulse * 15)))
            outer_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        elif self.orb_state == "error":
            # Đỏ cam (#ef4444)
            outer_grad.setColorAt(0.0, QColor(239, 68, 68, int(130 + pulse * 25)))
            outer_grad.setColorAt(0.4, QColor(249, 115, 22, int(85 + pulse * 20)))
            outer_grad.setColorAt(0.7, QColor(185, 28, 28, int(45 + pulse * 15)))
            outer_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        elif self.orb_state == "executing":
            # Xanh Cyan điện tử (#00e5ff)
            outer_grad.setColorAt(0.0, QColor(0, 229, 255, int(130 + pulse * 25)))
            outer_grad.setColorAt(0.4, QColor(0, 119, 255, int(85 + pulse * 20)))
            outer_grad.setColorAt(0.7, QColor(0, 34, 136, int(45 + pulse * 15)))
            outer_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        else:
            # Màu tím neon Siri mờ ảo (listening)
            outer_grad.setColorAt(0.0, QColor(138, 43, 226, int(110 + pulse * 25)))
            outer_grad.setColorAt(0.4, QColor(0, 180, 255, int(80 + pulse * 20)))
            outer_grad.setColorAt(0.7, QColor(75, 0, 130, int(40 + pulse * 15)))
            outer_grad.setColorAt(1.0, QColor(0, 0, 0, 0))

        painter.setBrush(outer_grad)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(
            QPointF(center_x, center_y),
            outer_glow_radius,
            outer_glow_radius,
        )

        # -------------------------------------------------------------
        # 2. LỚP LÕI PHÁT SÁNG CHÍNH (Core Vibrant Glow Orb)
        # -------------------------------------------------------------
        core_grad = QRadialGradient(QPointF(center_x, center_y), base_radius)

        if self.orb_state == "success":
            core_grad.setColorAt(0.0, QColor(255, 255, 255, 250))
            core_grad.setColorAt(0.25, QColor(74, 222, 128, 235))
            core_grad.setColorAt(0.55, QColor(34, 197, 94, 205))
            core_grad.setColorAt(0.85, QColor(21, 128, 61, 120))
            core_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        elif self.orb_state == "error":
            core_grad.setColorAt(0.0, QColor(255, 255, 255, 250))
            core_grad.setColorAt(0.25, QColor(252, 165, 165, 235))
            core_grad.setColorAt(0.55, QColor(239, 68, 68, 205))
            core_grad.setColorAt(0.85, QColor(185, 28, 28, 120))
            core_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        elif self.orb_state == "executing":
            core_grad.setColorAt(0.0, QColor(255, 255, 255, 250))
            core_grad.setColorAt(0.25, QColor(128, 240, 255, 235))
            core_grad.setColorAt(0.55, QColor(0, 200, 255, 205))
            core_grad.setColorAt(0.85, QColor(0, 100, 220, 120))
            core_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        else:
            core_grad.setColorAt(0.0, QColor(255, 255, 255, 245))
            core_grad.setColorAt(0.25, QColor(0, 245, 255, 230))
            core_grad.setColorAt(0.55, QColor(160, 32, 240, 200))
            core_grad.setColorAt(0.85, QColor(0, 120, 255, 120))
            core_grad.setColorAt(1.0, QColor(0, 0, 0, 0))

        painter.setBrush(core_grad)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(center_x, center_y), base_radius, base_radius)

        # -------------------------------------------------------------
        # 3. VÒNG SÁNG ĐIỆN TỬ VIỀN MỎNG (Inner Dynamic Shimmer Ring)
        # -------------------------------------------------------------
        ring_radius = base_radius * 0.75 + (math.cos(self._pulse_phase) * 3.0)
        ring_color = QColor(255, 255, 255, int(140 + pulse * 40))
        painter.setPen(ring_color)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(center_x, center_y), ring_radius, ring_radius)

    # -----------------------------------------------------------------
    # SLOTS XỬ LÝ NỘI BỘ (Chạy trên Qt Main Thread)
    # -----------------------------------------------------------------
    @pyqtSlot(str)
    def _on_show_requested(self, status: str) -> None:
        if self._feedback_timer.isActive():
            self._feedback_timer.stop()
        
        status_lower = status.lower()
        if "thực thi" in status_lower or "giải mã" in status_lower:
            self.orb_state = "executing"
        else:
            self.orb_state = "listening"

        self._shown_since = time.monotonic()
        self.center_on_screen()
        self._anim_timer.start()
        self.show()
        self.raise_()
        self.update()

    @pyqtSlot()
    def _on_hide_requested(self) -> None:
        if self._feedback_timer.isActive():
            self._feedback_timer.stop()
        self._shown_since = 0.0
        self.orb_state = "listening"
        self._anim_timer.stop()
        self.hide()

    @pyqtSlot(str)
    def _on_status_updated(self, text: str) -> None:
        text_lower = text.lower()
        if self.orb_state not in ("success", "error"):
            if "thực thi" in text_lower or "giải mã" in text_lower or "nhận diện" in text_lower:
                self.orb_state = "executing"
            else:
                self.orb_state = "listening"
            self.update()

    @pyqtSlot(bool)
    def _on_feedback_requested(self, success: bool) -> None:
        """Đổi màu orb sang success (xanh lá) hoặc error (đỏ) và giữ 0.9s."""
        if self._feedback_timer.isActive():
            self._feedback_timer.stop()
        self.orb_state = "success" if success else "error"
        self._shown_since = time.monotonic()
        self.center_on_screen()
        self._anim_timer.start()
        self.show()
        self.raise_()
        self.update()
        self._feedback_timer.start(900)  # 0.9 giây

    @pyqtSlot()
    def _on_feedback_timeout(self) -> None:
        """Hết 0.9s phản hồi -> tự động ẩn quả cầu."""
        self._shown_since = 0.0
        self.orb_state = "listening"
        self._anim_timer.stop()
        self.hide()

    # -----------------------------------------------------------------
    # CÁC HÀM CÔNG KHAI (Thread-Safe Public API)
    # Có thể gọi an toàn từ bất kỳ luồng nào (Worker, WakeWord, STT...)
    # -----------------------------------------------------------------
    def show_overlay(self, status: str = "Tèo đang lắng nghe...") -> None:
        """Hiển thị overlay (an toàn từ mọi luồng qua QueuedConnection)."""
        self.signals.show_requested.emit(status)

    def hide_overlay(self) -> None:
        """Ẩn overlay và dừng animation (an toàn từ mọi luồng qua QueuedConnection)."""
        self.signals.hide_requested.emit()

    def set_status(self, text: str) -> None:
        """Cập nhật trạng thái hiển thị của quả cầu (an toàn từ mọi luồng qua QueuedConnection)."""
        self.signals.status_updated.emit(text)

    def show_feedback(self, success: bool) -> None:
        """Hiển thị đổi màu phản hồi (success=xanh, error=đỏ) trong 0.9s (an toàn mọi luồng qua QueuedConnection)."""
        self.signals.feedback_requested.emit(success)

    @property
    def shown_since(self) -> float:
        """Thời điểm quả cầu xuất hiện (time.monotonic()), 0.0 nếu đang ẩn."""
        return self._shown_since if self.isVisible() else 0.0


# Khối chạy thử nghiệm độc lập
if __name__ == "__main__":
    app = QApplication(sys.argv)
    overlay = GlowOrbOverlay()

    print("[UI Overlay] Đang mở giao diện Glow Orb phát sáng thử nghiệm...")
    overlay.show_overlay("listening")

    # Tự động đổi trạng thái sang executing sau 2s, feedback success sau 4s
    QTimer.singleShot(2000, lambda: (print("[UI Overlay] Đổi sang executing"), overlay.set_status("Đang thực thi lệnh...")))
    QTimer.singleShot(4000, lambda: (print("[UI Overlay] Đổi sang feedback success (0.9s)"), overlay.show_feedback(True)))
    QTimer.singleShot(6000, lambda: (print("[UI Overlay] Đóng ứng dụng test."), app.quit()))

    sys.exit(app.exec())
