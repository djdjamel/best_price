"""
Modèle de tableau virtuel déclaratif (`ColumnSpec` + `SpecTableModel`) et menu interactif
`Colonnes ▾` (`ColumnChooser`) partagés par tous les onglets de BestPrice.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PyQt6.QtGui import QAction, QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QMenu,
    QPushButton,
    QTableView,
)

import settings

ALIGN_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
ALIGN_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
ALIGN_CENTER = Qt.AlignmentFlag.AlignCenter


@dataclass(frozen=True)
class ColumnSpec:
    title: str
    width: int
    display: Callable[[dict[str, Any]], str]
    sort_key: Callable[[dict[str, Any]], Any] | None = None
    align: Qt.AlignmentFlag = ALIGN_LEFT
    fg: Callable[[dict[str, Any]], str | QColor | None] | None = None
    tooltip: Callable[[dict[str, Any]], str | None] | None = None
    default_visible: bool = True
    header_tooltip: str = ""
    locked: bool = False  # si True, ne peut pas être masquée dans le menu Colonnes


class SpecTableModel(QAbstractTableModel):
    """Modèle virtuel haute performance piloté par une liste déclarative de `ColumnSpec`."""

    def __init__(
        self,
        columns: Sequence[ColumnSpec],
        user_role_getter: Callable[[dict[str, Any]], Any] | str | None = None,
        row_bg: Callable[[dict[str, Any]], str | QColor | None] | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._columns = list(columns)
        self._rows: list[dict[str, Any]] = []
        self._color_cache: dict[str, QColor] = {}
        self._row_bg = row_bg
        if isinstance(user_role_getter, str):
            key_name = user_role_getter
            self._user_role_fn: Callable[[dict[str, Any]], Any] | None = lambda r, k=key_name: r.get(k)
        else:
            self._user_role_fn = user_role_getter

    @property
    def columns(self) -> list[ColumnSpec]:
        return self._columns

    def set_rows(self, rows: Sequence[dict[str, Any]]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def rows(self) -> list[dict[str, Any]]:
        return self._rows

    def row_at(self, row: int) -> dict[str, Any] | None:
        return self._rows[row] if 0 <= row < len(self._rows) else None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._columns)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation != Qt.Orientation.Horizontal or not (0 <= section < len(self._columns)):
            return None
        spec = self._columns[section]
        if role == Qt.ItemDataRole.DisplayRole:
            return spec.title
        if role == Qt.ItemDataRole.ToolTipRole and spec.header_tooltip:
            return spec.header_tooltip
        return None

    def _to_qcolor(self, c: str | QColor | None) -> QColor | None:
        if c is None:
            return None
        if isinstance(c, QColor):
            return c
        qc = self._color_cache.get(c)
        if qc is None:
            qc = QColor(c)
            self._color_cache[c] = qc
        return qc

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        r = self._rows[index.row()]
        spec = self._columns[index.column()]

        if role == Qt.ItemDataRole.DisplayRole:
            return spec.display(r)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(spec.align)
        if role == Qt.ItemDataRole.ForegroundRole and spec.fg is not None:
            return self._to_qcolor(spec.fg(r))
        if role == Qt.ItemDataRole.BackgroundRole and self._row_bg is not None:
            return self._to_qcolor(self._row_bg(r))
        if role == Qt.ItemDataRole.ToolTipRole and spec.tooltip is not None:
            tip = spec.tooltip(r)
            return tip if tip else None
        if role == Qt.ItemDataRole.UserRole and self._user_role_fn is not None:
            return self._user_role_fn(r)
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        if not self._rows or not (0 <= column < len(self._columns)):
            return
        spec = self._columns[column]
        key_fn = spec.sort_key or (lambda r: spec.display(r).lower())
        reverse = order == Qt.SortOrder.DescendingOrder

        def _safe_key(row: dict[str, Any]) -> tuple[int, Any]:
            val = key_fn(row)
            if val is None:
                # Toujours envoyer les valeurs absentes en bas, quel que soit le sens du tri
                return (1 if not reverse else -1, "")
            return (0, val)

        self.layoutAboutToBeChanged.emit()
        try:
            self._rows.sort(key=_safe_key, reverse=reverse)
        except TypeError:
            self._rows.sort(key=lambda r: str(key_fn(r) or ""), reverse=reverse)
        self.layoutChanged.emit()


def setup_spec_table(table: QTableView, model: SpecTableModel) -> None:
    """Configure de manière homogène une `QTableView` adossée à un `SpecTableModel`."""
    table.setModel(model)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(25)
    table.setWordWrap(False)
    table.setSortingEnabled(True)

    hdr = table.horizontalHeader()
    hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    hdr.setStretchLastSection(False)
    apply_default_columns(table, model.columns)


def apply_default_columns(table: QTableView, columns: Sequence[ColumnSpec]) -> None:
    """Applique les largeurs et la visibilité par défaut déclarées dans `columns`."""
    hdr = table.horizontalHeader()
    for idx, col in enumerate(columns):
        if hdr.visualIndex(idx) != idx:
            hdr.moveSection(hdr.visualIndex(idx), idx)
        table.setColumnHidden(idx, not col.default_visible)
        table.setColumnWidth(idx, col.width)


class ColumnChooser:
    """Menu `Colonnes ▾` permettant d'afficher/masquer les colonnes secondaires avec persistance."""

    def __init__(
        self,
        button: QPushButton,
        table: QTableView,
        columns: Sequence[ColumnSpec],
        settings_key: str,
    ):
        self.button = button
        self.table = table
        self.columns = list(columns)
        self.settings_key = settings_key
        self._menu = QMenu(button)
        self._actions: list[tuple[int, QAction]] = []

        for idx, spec in enumerate(self.columns):
            act = QAction(spec.title, self._menu)
            act.setCheckable(True)
            act.setChecked(spec.default_visible)
            if spec.locked:
                act.setEnabled(False)
            act.triggered.connect(lambda checked, c=idx: self._toggle_col(c, checked))
            self._menu.addAction(act)
            self._actions.append((idx, act))

        self._menu.addSeparator()
        act_all = QAction("Tout afficher", self._menu)
        act_all.triggered.connect(self.show_all)
        self._menu.addAction(act_all)

        act_reset = QAction("Réinitialiser les colonnes par défaut", self._menu)
        act_reset.triggered.connect(self.reset_defaults)
        self._menu.addAction(act_reset)

        self._menu.aboutToShow.connect(self._sync_checks)
        self.button.setMenu(self._menu)
        self._update_button_label()

    def _sync_checks(self) -> None:
        for idx, act in self._actions:
            act.blockSignals(True)
            act.setChecked(not self.table.isColumnHidden(idx))
            act.blockSignals(False)

    def _toggle_col(self, col_idx: int, visible: bool) -> None:
        self.table.setColumnHidden(col_idx, not visible)
        if visible and self.table.columnWidth(col_idx) < 30:
            self.table.setColumnWidth(col_idx, self.columns[col_idx].width)
        self._update_button_label()

    def show_all(self) -> None:
        for idx, col in enumerate(self.columns):
            self.table.setColumnHidden(idx, False)
            if self.table.columnWidth(idx) < 30:
                self.table.setColumnWidth(idx, col.width)
        self._update_button_label()

    def reset_defaults(self) -> None:
        apply_default_columns(self.table, self.columns)
        self._update_button_label()

    def _update_button_label(self) -> None:
        vis = sum(1 for i in range(len(self.columns)) if not self.table.isColumnHidden(i))
        self.button.setText(f"Colonnes ({vis}/{len(self.columns)})")

    def save_state(self) -> None:
        settings.set_bytes(f"{self.settings_key}_hdr", self.table.horizontalHeader().saveState())

    def restore_state(self) -> None:
        data = settings.get_bytes(f"{self.settings_key}_hdr")
        if data is not None:
            ok = self.table.horizontalHeader().restoreState(data)
            if not ok or self.table.horizontalHeader().count() != len(self.columns):
                apply_default_columns(self.table, self.columns)
        else:
            apply_default_columns(self.table, self.columns)
        self._update_button_label()
