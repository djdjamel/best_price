"""
Onglet 4 — Vue Fournisseurs & Scores de Fiabilité.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from analytics.scoring import compute_supplier_scores
import settings
from ui.theme import ACCENT, DANGER, KpiCard, SUCCESS, TEXT_DIM, WARNING, fmt_date, fmt_money

_COLUMNS = [
    ("Rang", 48),
    ("Score /100", 82),
    ("Fournisseur", 210),
    ("Produits", 72),
    ("Multi-fourn.", 82),
    ("Moins cher", 80),
    ("% Moins cher", 92),
    ("Écart moy. %", 90),
    ("Montant (DA)", 125),
    ("% UG moy.", 78),
    ("Péremp. moy.", 92),
    ("Stab. CV %", 82),
    ("Mois actifs", 78),
    ("Dernier achat", 92),
]

_ALIGN_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
_ALIGN_CENTER = Qt.AlignmentFlag.AlignCenter
_ALIGN_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


class SuppliersTableModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []
        self._fg_ok = QColor(SUCCESS)
        self._fg_warn = QColor(WARNING)
        self._fg_bad = QColor(DANGER)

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
            return r["NOM_TIERS"]
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (6, 7, 8, 9, 10, 11):
                return int(_ALIGN_RIGHT)
            if col in (0, 1, 3, 4, 5, 12, 13):
                return int(_ALIGN_CENTER)
            return int(_ALIGN_LEFT)
        if role == Qt.ItemDataRole.ForegroundRole:
            if col == 1:
                sc = r["SCORE"]
                if sc >= 75.0:
                    return self._fg_ok
                if sc < 50.0:
                    return self._fg_bad
                return self._fg_warn
            if col == 10 and r["PEREMPTION_MOY"] is not None and r["PEREMPTION_MOY"] < 6.0:
                return self._fg_bad
            return None
        if role == Qt.ItemDataRole.ToolTipRole and col == 1:
            return "Décomposition du score :\n" + (
                (f"• Prix : {r['S_PRIX']:.1f}\n" if r["S_PRIX"] is not None else "• Prix : n/d (aucun produit multi)\n")
                + (f"• Péremption : {r['S_PER']:.1f}\n" if r["S_PER"] is not None else "• Péremption : n/d\n")
                + f"• Bonus UG : {r['S_UG']:.1f}\n"
                + f"• Régularité : {r['S_REG']:.1f}\n"
                + (f"• Stabilité : {r['S_STAB']:.1f}" if r["S_STAB"] is not None else "• Stabilité : n/d")
            )
        if role != Qt.ItemDataRole.DisplayRole:
            return None

        if col == 0:
            return str(r["RANG"])
        if col == 1:
            return f"{r['SCORE']:.1f}"
        if col == 2:
            return r["NOM_TIERS"]
        if col == 3:
            return str(r["NB_PRODUITS"])
        if col == 4:
            return str(r["NB_MULTI"])
        if col == 5:
            return str(r["NB_MEILLEUR"])
        if col == 6:
            return f"{r['PCT_MEILLEUR']:.1f}%" if r["PCT_MEILLEUR"] is not None else "—"
        if col == 7:
            return f"{r['ECART_MOY_PCT']:+.1f}%" if r["ECART_MOY_PCT"] is not None else "—"
        if col == 8:
            return fmt_money(r["MONTANT_TOTAL"], "")
        if col == 9:
            return f"{r['PCT_UG']:.1f}%"
        if col == 10:
            return f"{r['PEREMPTION_MOY']:.1f} m" if r["PEREMPTION_MOY"] is not None else "—"
        if col == 11:
            return f"{r['CV_MOY_PCT']:.1f}%" if r["CV_MOY_PCT"] is not None else "—"
        if col == 12:
            return str(r["NB_MOIS"])
        if col == 13:
            return fmt_date(r["LAST_DATE"])
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        if not self._rows:
            return
        reverse = order == Qt.SortOrder.DescendingOrder
        key_funcs = {
            0: lambda r: r["RANG"],
            1: lambda r: r["SCORE"],
            2: lambda r: r["NOM_TIERS"].lower(),
            3: lambda r: r["NB_PRODUITS"],
            4: lambda r: r["NB_MULTI"],
            5: lambda r: r["NB_MEILLEUR"],
            6: lambda r: r["PCT_MEILLEUR"] if r["PCT_MEILLEUR"] is not None else -1.0,
            7: lambda r: r["ECART_MOY_PCT"] if r["ECART_MOY_PCT"] is not None else 999.0,
            8: lambda r: r["MONTANT_TOTAL"],
            9: lambda r: r["PCT_UG"],
            10: lambda r: r["PEREMPTION_MOY"] if r["PEREMPTION_MOY"] is not None else -1.0,
            11: lambda r: r["CV_MOY_PCT"] if r["CV_MOY_PCT"] is not None else 999.0,
            12: lambda r: r["NB_MOIS"],
            13: lambda r: r["LAST_DATE"] or date.min,
        }
        self.layoutAboutToBeChanged.emit()
        self._rows.sort(key=key_funcs.get(column, key_funcs[1]), reverse=reverse)
        self.layoutChanged.emit()


class TabSuppliers(QWidget):
    """Vue agrégée et score des fournisseurs."""

    supplier_selected = pyqtSignal(str)
    open_settings_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._prod_stats: list[dict[str, Any]] = []
        self._activity: list[dict[str, Any]] = []
        self._d_deb: date | None = None
        self._d_fin: date | None = None
        self._scored: list[dict[str, Any]] = []
        self._filtered: list[dict[str, Any]] = []
        self._model = SuppliersTableModel(self)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._apply_filters)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(10)

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("Filtrer par nom ou code fournisseur...")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(lambda: self._search_timer.start())
        bar.addWidget(self.ed_search, 2)

        bar.addWidget(QLabel("Produits ≥"))
        self.spn_min_prods = QSpinBox()
        self.spn_min_prods.setRange(1, 1000)
        self.spn_min_prods.setValue(1)
        self.spn_min_prods.valueChanged.connect(self._apply_filters)
        bar.addWidget(self.spn_min_prods)

        btn_cfg = QPushButton("Réglages score...")
        btn_cfg.clicked.connect(self.open_settings_requested.emit)
        bar.addWidget(btn_cfg)

        hint = QLabel("Double-clic = voir produits")
        hint.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt;")
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hint.setMinimumWidth(80)
        bar.addWidget(hint)
        layout.addLayout(bar)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self.kpi_count = KpiCard("Fournisseurs actifs")
        self.kpi_best = KpiCard("Meilleur score global")
        self.kpi_total = KpiCard("Total achats (période)")
        kpi_row.addWidget(self.kpi_count)
        kpi_row.addWidget(self.kpi_best)
        kpi_row.addWidget(self.kpi_total)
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

    def set_data(
        self,
        prod_stats: list[dict[str, Any]],
        activity: list[dict[str, Any]],
        d_deb: date,
        d_fin: date,
    ) -> None:
        self._prod_stats = prod_stats
        self._activity = activity
        self._d_deb = d_deb
        self._d_fin = d_fin
        self.recompute_scores()

    def recompute_scores(self) -> None:
        if not self._d_deb or not self._d_fin:
            return
        self._scored = compute_supplier_scores(self._prod_stats, self._activity, self._d_deb, self._d_fin)
        self._apply_filters()

    def get_filtered_rows(self) -> list[dict[str, Any]]:
        return self._filtered

    def focus_search(self) -> None:
        self.ed_search.setFocus()
        self.ed_search.selectAll()

    def save_ui_state(self) -> None:
        settings.set("suppliers/min_prods", self.spn_min_prods.value())
        settings.set_bytes("ui/tab_suppliers_hdr_v1", self.table.horizontalHeader().saveState())

    def restore_ui_state(self) -> None:
        self.spn_min_prods.blockSignals(True)
        self.spn_min_prods.setValue(int(settings.get("suppliers/min_prods", 1)))
        self.spn_min_prods.blockSignals(False)
        data = settings.get_bytes("ui/tab_suppliers_hdr_v1")
        if data is not None:
            self.table.horizontalHeader().restoreState(data)

    def _apply_filters(self) -> None:
        q = self.ed_search.text().strip().lower()
        min_p = self.spn_min_prods.value()
        filtered = []
        for r in self._scored:
            if r["NB_PRODUITS"] < min_p:
                continue
            if q and q not in f"{r['NOM_TIERS']} {r['CODE_TIERS']}".lower():
                continue
            filtered.append(r)

        self._filtered = filtered
        tot_mt = sum(r["MONTANT_TOTAL"] for r in filtered)
        self.kpi_count.set_data(str(len(filtered)), "selon filtres actifs", ACCENT)
        if filtered:
            top = filtered[0]
            self.kpi_best.set_data(f"{top['SCORE']:.1f} / 100", f"{top['NOM_TIERS']} ({top['NB_PRODUITS']} produits)", SUCCESS)
        else:
            self.kpi_best.set_data("—", "")
        self.kpi_total.set_data(fmt_money(tot_mt), "montant net achats (hors remise pied facture)", ACCENT)
        self._model.set_rows(filtered)

    def _on_double_click(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        nom = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if nom:
            self.supplier_selected.emit(nom)
