"""
Worker QThread léger et gestionnaire unifié (`WorkerRunner`) pour exécuter et remplacer
les requêtes SQL asynchrones sans bloquer l'interface ni dupliquer la gestion de cycle de vie.
"""
from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtCore import QObject, QThread, pyqtSignal


class QueryWorker(QThread):
    finished = pyqtSignal(object)
    error = pyqtSignal(str)

    def __init__(self, fn: Callable[..., Any], *args: Any, parent=None, **kwargs: Any):
        super().__init__(parent)
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self) -> None:
        try:
            res = self._fn(*self._args, **self._kwargs)
            if not self.isInterruptionRequested():
                self.finished.emit(res)
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.error.emit(str(exc))


class WorkerRunner(QObject):
    """
    Gère un ou plusieurs emplacements nommés de `QueryWorker` :
    remplace proprement un worker encore en cours sans bloquer le thread UI,
    et attend la fin de tous les threads lors de la fermeture (`shutdown`).
    """

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._active: dict[str, QueryWorker] = {}
        self._retired: list[QueryWorker] = []

    def retire(self, slot: str) -> None:
        w = self._active.pop(slot, None)
        if w is not None and w.isRunning():
            w.requestInterruption()
            try:
                w.finished.disconnect()
                w.error.disconnect()
            except Exception:
                pass
            self._retired.append(w)
            w.finished.connect(lambda _=None, ref=w: self._retired.remove(ref) if ref in self._retired else None)

    def start(
        self,
        slot: str,
        fn: Callable[..., Any],
        *args: Any,
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        **kwargs: Any,
    ) -> QueryWorker:
        self.retire(slot)
        w = QueryWorker(fn, *args, parent=self, **kwargs)
        if on_done is not None:
            w.finished.connect(on_done)
        if on_error is not None:
            w.error.connect(on_error)
        self._active[slot] = w
        w.start()
        return w

    def shutdown(self, timeout_ms: int = 1500) -> None:
        all_workers = [*self._active.values(), *self._retired]
        self._active.clear()
        self._retired.clear()
        for w in all_workers:
            if w is not None and w.isRunning():
                w.requestInterruption()
                w.wait(timeout_ms)
