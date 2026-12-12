"""Tests del puente AsyncQtBridge con unittest y PySide6.QtTest."""

from __future__ import annotations

import asyncio
import os
import threading
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

from paquetero.backend.async_bridge import AsyncQtBridge


class AsyncQtBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self) -> None:
        self.bridge = AsyncQtBridge()
        self.bridge.start()

    def tearDown(self) -> None:
        self.bridge.stop()

    def test_callbacks_run_on_qt_main_thread(self) -> None:
        main_thread = QtCore.QThread.currentThread()
        loop = QtCore.QEventLoop()
        observed: dict[str, object] = {}

        async def _work(emit_progress):
            worker_ident = threading.get_ident()
            emit_progress({"step": 1, "worker_ident": worker_ident})
            await asyncio.sleep(0.02)
            return {"ok": True, "worker_ident": worker_ident}

        def _on_progress(payload: dict) -> None:
            observed["progress_qt_thread_ok"] = QtCore.QThread.currentThread() is main_thread
            observed["progress_payload"] = payload

        def _on_success(res: dict) -> None:
            observed["success_qt_thread_ok"] = QtCore.QThread.currentThread() is main_thread
            observed["result"] = res
            loop.quit()

        def _on_error(exc: BaseException) -> None:
            observed["error"] = exc
            loop.quit()

        self.bridge.submit(
            _work,
            on_success=_on_success,
            on_error=_on_error,
            on_progress=_on_progress,
        )
        QtCore.QTimer.singleShot(2000, loop.quit)
        loop.exec()

        self.assertNotIn("error", observed)
        self.assertTrue(observed.get("progress_qt_thread_ok"))
        self.assertTrue(observed.get("success_qt_thread_ok"))
        self.assertNotEqual(observed["result"]["worker_ident"], threading.get_ident())

    def test_error_propagation_to_main_thread(self) -> None:
        main_thread = QtCore.QThread.currentThread()
        loop = QtCore.QEventLoop()
        captured: dict[str, object] = {}

        async def _failing():
            await asyncio.sleep(0.01)
            raise RuntimeError("fallo simulado")

        def _on_error(exc: BaseException) -> None:
            captured["exc"] = exc
            captured["same_thread"] = QtCore.QThread.currentThread() is main_thread
            loop.quit()

        self.bridge.submit(_failing(), on_error=_on_error)
        QtCore.QTimer.singleShot(2000, loop.quit)
        loop.exec()

        self.assertTrue(captured.get("same_thread"))
        self.assertIsInstance(captured.get("exc"), RuntimeError)
        self.assertIn("fallo simulado", str(captured["exc"]))

    def test_qt_timer_not_blocked_while_asyncio_waits(self) -> None:
        ticks = 0
        done = False

        timer = QtCore.QTimer()
        timer.setInterval(10)

        def _on_tick() -> None:
            nonlocal ticks
            ticks += 1

        timer.timeout.connect(_on_tick)
        timer.start()

        async def _slow_io():
            await asyncio.sleep(0.12)
            return "listo"

        def _on_done(_res: str) -> None:
            nonlocal done
            done = True

        self.bridge.submit(_slow_io(), on_success=_on_done)
        deadline = time.monotonic() + 2.0
        while not done and time.monotonic() < deadline:
            QtTest.QTest.qWait(10)
        timer.stop()

        self.assertTrue(done)
        self.assertGreaterEqual(ticks, 5)

    def test_future_cancellation_cancels_asyncio_task(self) -> None:
        cancelled_event = threading.Event()
        done_loop = QtCore.QEventLoop()
        captured_exc: list[BaseException] = []

        async def _long_task():
            try:
                await asyncio.sleep(5.0)
            except asyncio.CancelledError:
                cancelled_event.set()
                raise

        def _on_error(exc: BaseException) -> None:
            captured_exc.append(exc)
            done_loop.quit()

        fut = self.bridge.submit(_long_task(), on_error=_on_error)
        QtTest.QTest.qWait(20)
        fut.cancel()
        QtCore.QTimer.singleShot(1000, done_loop.quit)
        done_loop.exec()

        self.assertTrue(fut.cancelled())
        self.assertTrue(cancelled_event.wait(timeout=1.0))
        self.assertEqual(len(captured_exc), 1)


if __name__ == "__main__":
    unittest.main()
