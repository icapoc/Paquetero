"""Puente entre un hilo dedicado de asyncio (dbus-fast) y el loop de Qt."""

from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
import threading
from collections.abc import Callable, Coroutine
from typing import Any

from PySide6 import QtCore


class AsyncQtBridge(QtCore.QObject):
    """Ejecuta corrutinas asyncio en un hilo propio y entrega resultados en el hilo Qt."""

    _dispatch = QtCore.Signal(object)

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._stopped = False
        self._dispatch.connect(self._invoke_on_main, QtCore.Qt.ConnectionType.QueuedConnection)

    @property
    def is_running(self) -> bool:
        """Indica si el hilo de asyncio está activo."""
        return self._loop is not None and self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Inicia el hilo dedicado con un SelectorEventLoop de asyncio."""
        with self._lock:
            if self.is_running:
                return
            self._stopped = False
            self._ready.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="paquetero-asyncio",
                daemon=True,
            )
            self._thread.start()
        self._ready.wait(timeout=5.0)
        if self._loop is None:
            raise RuntimeError("No se pudo inicializar el event loop de asyncio")

    def stop(self, timeout: float = 5.0) -> None:
        """Cancela tareas activas, detiene el loop y espera el cierre del hilo."""
        with self._lock:
            loop = self._loop
            thread = self._thread
            self._stopped = True

        if loop is not None and loop.is_running():
            def _shutdown() -> None:
                for task in asyncio.all_tasks(loop):
                    task.cancel()
                loop.stop()

            loop.call_soon_threadsafe(_shutdown)

        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)

        with self._lock:
            self._loop = None
            self._thread = None

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    @QtCore.Slot(object)
    def _invoke_on_main(self, fn: Callable[[], None]) -> None:
        fn()

    def emit_to_main(self, callback: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        """Planifica la ejecución de un callback en el hilo principal de Qt."""
        if self._stopped:
            return
        self._dispatch.emit(lambda: callback(*args, **kwargs))

    def submit(
        self,
        coro_or_factory: Coroutine[Any, Any, Any] | Callable[[Callable[[Any], None]], Coroutine[Any, Any, Any]],
        *,
        on_success: Callable[[Any], None] | None = None,
        on_error: Callable[[BaseException], None] | None = None,
        on_progress: Callable[[Any], None] | None = None,
    ) -> concurrent.futures.Future[Any]:
        """Envía una corrutina al loop asyncio y despacha callbacks en el hilo Qt."""
        if not self.is_running or self._loop is None:
            raise RuntimeError("AsyncQtBridge no está iniciado")

        def progress_cb(payload: Any) -> None:
            if on_progress is not None and not self._stopped:
                self._dispatch.emit(lambda p=payload: on_progress(p))

        if inspect.iscoroutine(coro_or_factory):
            coro = coro_or_factory
        elif callable(coro_or_factory):
            coro = coro_or_factory(progress_cb)
        else:
            raise TypeError("Se esperaba una corrutina o una función fábrica de corrutina")

        future = asyncio.run_coroutine_threadsafe(coro, self._loop)

        def _done(done_fut: concurrent.futures.Future[Any]) -> None:
            if self._stopped:
                return
            try:
                result = done_fut.result()
            except BaseException as exc:
                if on_error is not None:
                    self._dispatch.emit(lambda e=exc: on_error(e))
            else:
                if on_success is not None:
                    self._dispatch.emit(lambda r=result: on_success(r))

        future.add_done_callback(_done)
        return future

    def run_sync(self, coro: Coroutine[Any, Any, Any], timeout: float = 60.0) -> Any:
        """Ejecuta una corrutina de forma bloqueante (útil en scripts CLI o tests)."""
        if not self.is_running or self._loop is None:
            raise RuntimeError("AsyncQtBridge no está iniciado")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)
