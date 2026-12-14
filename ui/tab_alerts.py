"""
Onglet 3 — Alertes de prix (hausses vs achat précédent chez le même fournisseur + prix suspects).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableView,
    QVBoxLayout,
    QWidget,
)

import settings
from ui.theme import ACCENT, DANGER, KpiCard, TEXT_DIM, WARNING, fmt_date, fmt_money

_COLUMNS = [
    ("Type", 82),
    ("Date", 88),
    ("Code", 82),
    ("Désignation", 255),
    ("Fournisseur", 170),
    ("N° Doc", 120),
    ("Prix Actuel", 96),
    ("Réf. Préc./Méd.", 105),
    ("Variation / Taux", 105),
    ("Détail / Motif", 230),
]

_ALIGN_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
_ALIGN_CENTER = Qt.AlignmentFlag.AlignCenter
_ALIGN_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


class AlertsTableModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []
        self._fg_bad = QColor(DANGER)
        self._fg_warn = QColor(WARNING)

    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(_COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return _COLUMNS[section][0]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        r = self._rows[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.UserRole:
            return r["CODE_PRODUIT"]
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (6, 7, 8):
                return int(_ALIGN_RIGHT)
            if col in (0, 1):
                return int(_ALIGN_CENTER)
            return int(_ALIGN_LEFT)
        if role == Qt.ItemDataRole.ForegroundRole:
            if col in (0, 8):
                return self._fg_bad if r["TYPE_ALERTE"] == "SUSPECT" or (r["VARIATION_PCT"] or 0) >= 15 else self._fg_warn
            return None
        if role != Qt.ItemDataRole.DisplayRole:
            return None

        if col == 0:
            return r["TYPE_ALERTE"]
        if col == 1:
            return fmt_date(r["DATE_DOC"])
        if col == 2:
            return r["CODE_PRODUIT"]
        if col == 3:
            return r["DESIGNATION"]
        if col == 4:
            return r["NOM_TIERS"]
        if col == 5:
            return r["NUM_DOC"]
        if col == 6:
            return fmt_money(r["PRIX_EFFECTIF"])
        if col == 7:
            return fmt_money(r["PRIX_REF"])
        if col == 8:
            vp = r["VARIATION_PCT"]
            return f"{vp:+.1f}%" if vp is not None else "—"
        if col == 9:
            return r["MOTIF"]
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        if not self._rows:
            return
        reverse = order == Qt.SortOrder.DescendingOrder
        key_funcs = {
            0: lambda r: r["TYPE_ALERTE"],
            1: lambda r: r["DATE_DOC"] or date.min,
            2: lambda r: r["CODE_PRODUIT"],
            3: lambda r: r["DESIGNATION"].lower(),
            4: lambda r: r["NOM_TIERS"].lower(),
            5: lambda r: r["NUM_DOC"],
            6: lambda r: r["PRIX_EFFECTIF"],
            7: lambda r: r["PRIX_REF"],
            8: lambda r: r["VARIATION_PCT"] if r["VARIATION_PCT"] is not None else -9999.0,
            9: lambda r: r["MOTIF"].lower(),
        }
        self.layoutAboutToBeChanged.emit()
        self._rows.sort(key=key_funcs.get(column, key_funcs[1]), reverse=reverse)
        self.layoutChanged.emit()


class TabAlerts(QWidget):
    """Onglet des alertes : hausses de prix par fournisseur et lignes suspectes."""

    product_selected = pyqtSignal(str)
    threshold_changed = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all_rows: list[dict[str, Any]] = []
        self._filtered: list[dict[str, Any]] = []
        self._model = AlertsTableModel(self)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._apply_filters)

        self._seuil_timer = QTimer(self)
        self._seuil_timer.setSingleShot(True)
        self._seuil_timer.setInterval(350)
        self._seuil_timer.timeout.connect(self._emit_seuil)

        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(10)

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("Filtrer par produit, code, fournisseur ou motif...")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(lambda: self._search_timer.start())
        bar.addWidget(self.ed_search, 2)

        self.cmb_type = QComboBox()
        self.cmb_type.addItem("Toutes les alertes", "ALL")
        self.cmb_type.addItem("Hausses de prix uniquement", "HAUSSE")
        self.cmb_type.addItem("Prix suspects uniquement", "SUSPECT")
        self.cmb_type.currentIndexChanged.connect(self._apply_filters)
        bar.addWidget(self.cmb_type)

        bar.addWidget(QLabel("Seuil hausse :"))
        self.spn_seuil = QDoubleSpinBox()
        self.spn_seuil.setRange(0.5, 100.0)
        self.spn_seuil.setDecimals(1)
        self.spn_seuil.setSuffix(" %")
        self.spn_seuil.setValue(float(settings.get("alerts/seuil_hausse", 5.0)))
        self.spn_seuil.valueChanged.connect(lambda: self._seuil_timer.start())
        bar.addWidget(self.spn_seuil)

        hint = QLabel("Double-clic = fiche")
        hint.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt;")
        bar.addWidget(hint)
        layout.addLayout(bar)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self.kpi_total = KpiCard("Total alertes affichées")
        self.kpi_hausses = KpiCard("Hausses de prix détectées")
        self.kpi_suspects = KpiCard("Lignes suspectes détectées")
        kpi_row.addWidget(self.kpi_total)
        kpi_row.addWidget(self.kpi_hausses)
        kpi_row.addWidget(self.kpi_suspects)
        layout.addLayout(kpi_row)

        self.table = QTableView()
        self.table.setModel(self._model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(25)
        self.table.setWordWrap(False)
        self.table.setSortingEnabled(True)

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setStretchLastSection(False)
        for idx, (_, w) in enumerate(_COLUMNS):
            self.table.setColumnWidth(idx, w)

        self.table.doubleClicked.connect(self._on_double_click)
        layout.addWidget(self.table, 1)

    def _emit_seuil(self) -> None:
        val = self.spn_seuil.value()
        settings.set("alerts/seuil_hausse", val)
        self.threshold_changed.emit(val)

    def sync_threshold_from_settings(self) -> None:
        self.spn_seuil.blockSignals(True)
        self.spn_seuil.setValue(float(settings.get("alerts/seuil_hausse", 5.0)))
        self.spn_seuil.blockSignals(False)

    def set_data(self, hausses: list[dict[str, Any]], suspects: list[dict[str, Any]]) -> None:
        unified: list[dict[str, Any]] = []
        for h in hausses:
            unified.append({
                "TYPE_ALERTE": "HAUSSE",
                "DATE_DOC": h["DATE_DOC"],
                "CODE_PRODUIT": h["CODE_PRODUIT"],
                "DESIGNATION": h["DESIGNATION"],
                "NOM_TIERS": h["NOM_TIERS"],
                "NUM_DOC": h["NUM_DOC"],
                "PRIX_EFFECTIF": h["PRIX_EFFECTIF"],
                "PRIX_REF": h["PRIX_PREC"],
                "VARIATION_PCT": h["HAUSSE_PCT"],
                "MOTIF": f"Hausse vs achat précédent du {fmt_date(h['DATE_PREC'])}",
            })
        for s in suspects:
            med = s["PRIX_MEDIAN"]
            var = ((s["PRIX_EFFECTIF"] - med) / med * 100.0) if med > 0 else None
            unified.append({
                "TYPE_ALERTE": "SUSPECT",
                "DATE_DOC": s["DATE_DOC"],
                "CODE_PRODUIT": s["CODE_PRODUIT"],
                "DESIGNATION": s["DESIGNATION"],
                "NOM_TIERS": s["NOM_TIERS"],
                "NUM_DOC": s["NUM_DOC"],
                "PRIX_EFFECTIF": s["PRIX_EFFECTIF"],
                "PRIX_REF": med,
                "VARIATION_PCT": var,
                "MOTIF": s["MOTIF_SUSPECT"],
            })
        unified.sort(key=lambda r: (r["DATE_DOC"] or date.min, r["VARIATION_PCT"] or 0.0), reverse=True)
        self._all_rows = unified
        self._apply_filters()

    def get_filtered_rows(self) -> list[dict[str, Any]]:
        return self._filtered

    def focus_search(self) -> None:
        self.ed_search.setFocus()
        self.ed_search.selectAll()

    def save_ui_state(self) -> None:
        settings.set("alerts/seuil_hausse", self.spn_seuil.value())
        settings.set_bytes("ui/tab_alerts_hdr_v1", self.table.horizontalHeader().saveState())

    def restore_ui_state(self) -> None:
        self.sync_threshold_from_settings()
        data = settings.get_bytes("ui/tab_alerts_hdr_v1")
        if data is not None:
            self.table.horizontalHeader().restoreState(data)

    def _apply_filters(self) -> None:
        q = self.ed_search.text().strip().lower()
        t_filter = self.cmb_type.currentData() or "ALL"

        filtered = []
        for r in self._all_rows:
            if t_filter != "ALL" and r["TYPE_ALERTE"] != t_filter:
                continue
            if q:
                hay = f"{r['CODE_PRODUIT']} {r['DESIGNATION']} {r['NOM_TIERS']} {r['NUM_DOC']} {r['MOTIF']}".lower()
                if q not in hay:
                    continue
            filtered.append(r)

        self._filtered = filtered
        nb_h = sum(1 for r in filtered if r["TYPE_ALERTE"] == "HAUSSE")
        nb_s = sum(1 for r in filtered if r["TYPE_ALERTE"] == "SUSPECT")
        self.kpi_total.set_data(str(len(filtered)), "selon filtres actifs", ACCENT)
        self.kpi_hausses.set_data(str(nb_h), f"seuil ≥ {self.spn_seuil.value():.1f} %", WARNING if nb_h else ACCENT)
        self.kpi_suspects.set_data(str(nb_s), "< 1 DA, remise ≥ 50 % ou hors norme", DANGER if nb_s else ACCENT)
        self._model.set_rows(filtered)

    def _on_double_click(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        code = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if code:
            self.product_selected.emit(code)
