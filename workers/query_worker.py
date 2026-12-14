"""
Worker QThread léger pour exécuter les requêtes SQL sans bloquer l'interface.
"""
from __future__ import annotations

from typing import Any, Callable
from PyQt6.QtCore import QThread, pyqtSignal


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
