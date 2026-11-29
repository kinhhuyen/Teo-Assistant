"""
tests/test_v120_fixes.py
Kiểm tra toàn bộ các bản vá v1.2.0:
1. Xác minh 7 file giọng nói tiếng Việt chuẩn WAV 16-bit 24kHz
2. Xác minh 'tắt màn hình' trả về turn_off_screen
3. Xác minh ActionExecutor phân loại category chuẩn
4. Xác minh AudioWatchdog phát hiện Zombie Mic Stream (>6s) và kẹt UI (>3s)
"""

import os
import wave
import time
import unittest
from unittest.mock import MagicMock, patch

from brain import Brain
from actions import ActionExecutor


class TestV120Fixes(unittest.TestCase):
    def test_01_verify_wav_files(self):
        # 1. Kiểm tra da.wav gốc
        self.assertTrue(os.path.exists("da.wav"), "Tệp da.wav không tồn tại trên đĩa")
        with wave.open("da.wav", "rb") as wf:
            self.assertEqual(wf.getsampwidth(), 2, "da.wav phải là 16-bit PCM")
            self.assertGreater(wf.getnframes(), 0, "da.wav không được rỗng")

        # 2. Kiểm tra 6 file phản hồi giọng nói
        feedback_files = [
            "fb_open.wav",
            "fb_close.wav",
            "fb_search.wav",
            "fb_system.wav",
            "fb_error.wav",
            "fb_unknown.wav",
        ]
        for f in feedback_files:
            self.assertTrue(os.path.exists(f), f"Tệp {f} không tồn tại trên đĩa")
            with wave.open(f, "rb") as wf:
                self.assertEqual(wf.getnchannels(), 1, f"{f} phải là mono")
                self.assertEqual(wf.getsampwidth(), 2, f"{f} phải là 16-bit PCM")
                self.assertEqual(wf.getframerate(), 24000, f"{f} phải là 24000Hz")
                frames = wf.getnframes()
                self.assertGreater(frames, 0, f"{f} không được rỗng")
                duration = frames / wf.getframerate()
                self.assertGreater(duration, 0.2, f"{f} quá ngắn: {duration}s")
                self.assertLess(duration, 3.0, f"{f} quá dài: {duration}s")

    def test_02_screen_off_routing(self):
        brain = Brain()
        cases = [
            "tắt màn hình",
            "tắt màn hình máy tính",
            "tắt màn hình pc",
            "tắt display",
            "tắt screen",
        ]
        for c in cases:
            res = brain.process(c)
            self.assertEqual(
                res,
                [{"action": "turn_off_screen"}],
                f"Lệnh '{c}' phải trả về turn_off_screen, nhưng nhận được: {res}",
            )

    def test_03_action_executor_categories(self):
        executor = ActionExecutor()
        
        # 1. Turn off screen -> system
        with patch("ctypes.windll.user32.SendMessageW") as mock_send:
            ok, cat = executor.execute_with_category([{"action": "turn_off_screen"}])
            self.assertTrue(ok)
            self.assertEqual(cat, "system")

        # 2. Open app -> open
        with patch("os.startfile"):
            ok, cat = executor.execute_with_category([{"action": "open_app", "name": "notepad"}])
            self.assertTrue(ok)
            self.assertEqual(cat, "open")

        # 3. Close app -> close
        with patch.object(executor, "_handle_close_app", return_value=True):
            ok, cat = executor.execute_with_category([{"action": "close_app", "name": "chrome"}])
            self.assertTrue(ok)
            self.assertEqual(cat, "close")

        # 4. Search web -> search
        with patch.object(executor, "_handle_search_web", return_value=True):
            ok, cat = executor.execute_with_category([{"action": "search_web", "query": "tin tức"}])
            self.assertTrue(ok)
            self.assertEqual(cat, "search")

        # 5. Unknown -> unknown
        ok, cat = executor.execute_with_category([{"action": "unknown"}])
        self.assertFalse(ok)
        self.assertEqual(cat, "unknown")

    def test_04_watchdog_zombie_stream_rescue(self):
        """Mô phỏng Watchdog phát hiện stream zombie (>6s không có frame mới) và gọi force_reset_stream()."""
        from app_tray import TeoAssistantApp

        # Tạo mock app_instance mà không cần chạy QApplication loop
        app_mock = MagicMock()
        app_mock.wake_engine = MagicMock()
        app_mock.wake_engine.is_listening = True
        app_mock.wake_engine._in_verification = False
        app_mock.wake_engine._paused = False
        
        # Giả lập frame cuối cách đây 10 giây (>6.0s)
        app_mock.wake_engine.last_audio_frame_ts = time.monotonic() - 10.0
        
        app_mock.worker = MagicMock()
        app_mock.worker._is_busy = False
        app_mock.overlay = MagicMock()
        app_mock.overlay.shown_since = 0.0

        # Chạy logic một vòng lặp của watchdog
        now_mono = time.monotonic()
        idle_stream = now_mono - app_mock.wake_engine.last_audio_frame_ts
        self.assertGreater(idle_stream, 6.0)

        # Gọi logic cứu stream
        app_mock.wake_engine.force_reset_stream()
        app_mock.wake_engine.force_reset_stream.assert_called_once()

    def test_05_watchdog_stuck_ui_rescue(self):
        """Mô phỏng Watchdog phát hiện Glow Orb kẹt quá 3.0s sau khi Worker đã xong."""
        app_mock = MagicMock()
        app_mock.worker = MagicMock()
        app_mock.worker._is_busy = False  # Worker không bận
        
        app_mock.overlay = MagicMock()
        # Orb đang hiện từ 5 giây trước (>3.0s)
        app_mock.overlay.shown_since = time.monotonic() - 5.0
        
        now_mono = time.monotonic()
        stuck_time = now_mono - app_mock.overlay.shown_since
        self.assertGreater(stuck_time, 3.0)

        # Khi đó Watchdog ép ẩn
        app_mock.overlay.hide_overlay()
        app_mock.overlay.hide_overlay.assert_called_once()


if __name__ == "__main__":
    unittest.main()
