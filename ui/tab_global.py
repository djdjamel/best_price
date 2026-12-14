"""
Onglet 2 — Synthèse Globale & Opportunités d'Économies.
Inclut : labo, famille, ventes, couverture, marges, filtres avancés et ajout à la liste d'achat.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

import settings
from ui.theme import (
    ACCENT,
    DANGER,
    KpiCard,
    SUCCESS,
    TEXT_DIM,
    WARNING,
    fmt_date,
    fmt_money,
    fmt_palier,
    fmt_qty,
)

_COLUMNS = [
    ("Code", 82),
    ("Désignation", 260),
    ("Labo", 115),
    ("Stock", 62),
    ("Vente pér.", 72),
    ("Couv. (j)", 66),
    ("Fourn.", 52),
    ("Meilleur Fourn. (PMP)", 155),
    ("Meilleur PMP", 98),
    ("Marge meill.", 82),
    ("Record Min (Fourn. / Palier)", 210),
    ("Dernier Fourn.", 155),
    ("Dernier Prix", 98),
    ("Marge dern.", 82),
    ("Date Dernier", 88),
    ("Écart Dern. (DA)", 98),
    ("Écart (%)", 72),
    ("Économie Pot. (DA)", 112),
]

_ALIGN_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
_ALIGN_CENTER = Qt.AlignmentFlag.AlignCenter
_ALIGN_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


class GlobalTableModel(QAbstractTableModel):
    """Modèle virtuel rapide pour la synthèse globale enrichie."""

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

    def row_at(self, row: int) -> dict[str, Any] | None:
        return self._rows[row] if 0 <= row < len(self._rows) else None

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
            if col in (3, 4, 5, 8, 9, 12, 13, 15, 16, 17):
                return int(_ALIGN_RIGHT)
            if col in (6, 14):
                return int(_ALIGN_CENTER)
            return int(_ALIGN_LEFT)

        if role == Qt.ItemDataRole.ForegroundRole:
            ec_pct = r["ECART_LAST_VS_BEST_PCT"]
            if col in (15, 16):
                if ec_pct >= 5.0:
                    return self._fg_bad
                if ec_pct > 1.0:
                    return self._fg_warn
                if ec_pct <= 0.1:
                    return self._fg_ok
            elif col == 17 and r["ECONOMIE_POTENTIELLE"] > 0:
                return self._fg_ok
            elif col == 5 and r.get("COUVERTURE_J") is not None and r["COUVERTURE_J"] < 15.0:
                return self._fg_warn
            elif col == 3 and r["STOCK_ACTUEL"] <= 0:
                return self._fg_bad
            return None

        if role == Qt.ItemDataRole.ToolTipRole and col in (1, 10):
            if col == 1:
                return (
                    f"{r['DESIGNATION']}\nCode : {r['CODE_PRODUIT']} | CB : {r['CODE_BARRE'] or '-'} | "
                    f"Labo : {r.get('LABO') or '-'} | Famille : {r.get('FAMILLE') or '-'}"
                )
            return f"{fmt_money(r['MIN_PRIX'])} chez {r['MIN_TIERS_NOM']} ({fmt_palier(r['MIN_QTE'], r['MIN_UG'])})"

        if role != Qt.ItemDataRole.DisplayRole:
            return None

        if col == 0:
            return r["CODE_PRODUIT"]
        if col == 1:
            return r["DESIGNATION"]
        if col == 2:
            return r.get("LABO") or "—"
        if col == 3:
            return fmt_qty(r["STOCK_ACTUEL"])
        if col == 4:
            return fmt_qty(r.get("VENTE_QTE", 0.0))
        if col == 5:
            cov = r.get("COUVERTURE_J")
            return f"{cov:.0f}" if cov is not None else "—"
        if col == 6:
            return str(r["NB_FOURNISSEURS"])
        if col == 7:
            return r["BEST_PMP_NOM"]
        if col == 8:
            return fmt_money(r["BEST_PMP"])
        if col == 9:
            mb = r.get("MARGE_MEILLEUR_PCT")
            return f"{mb:.1f}%" if mb is not None else "—"
        if col == 10:
            return f"{fmt_money(r['MIN_PRIX'], '')} — {r['MIN_TIERS_NOM']} ({fmt_palier(r['MIN_QTE'], r['MIN_UG'])})"
        if col == 11:
            return r["LAST_NOM"]
        if col == 12:
            return fmt_money(r["LAST_PRIX"])
        if col == 13:
            ml = r.get("MARGE_DERNIER_PCT")
            return f"{ml:.1f}%" if ml is not None else "—"
        if col == 14:
            return fmt_date(r["LAST_DATE"])
        if col == 15:
            return f"{r['ECART_LAST_VS_BEST_DA']:+.2f}"
        if col == 16:
            return f"{r['ECART_LAST_VS_BEST_PCT']:+.1f}%"
        if col == 17:
            return fmt_money(r["ECONOMIE_POTENTIELLE"])
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        if not self._rows:
            return
        reverse = order == Qt.SortOrder.DescendingOrder
        key_funcs = {
            0: lambda r: r["CODE_PRODUIT"],
            1: lambda r: r["DESIGNATION"].lower(),
            2: lambda r: (r.get("LABO") or "").lower(),
            3: lambda r: r["STOCK_ACTUEL"],
            4: lambda r: r.get("VENTE_QTE", 0.0),
            5: lambda r: r.get("COUVERTURE_J") if r.get("COUVERTURE_J") is not None else 9e9,
            6: lambda r: r["NB_FOURNISSEURS"],
            7: lambda r: r["BEST_PMP_NOM"].lower(),
            8: lambda r: r["BEST_PMP"],
            9: lambda r: r.get("MARGE_MEILLEUR_PCT") if r.get("MARGE_MEILLEUR_PCT") is not None else -999.0,
            10: lambda r: r["MIN_PRIX"],
            11: lambda r: r["LAST_NOM"].lower(),
            12: lambda r: r["LAST_PRIX"],
            13: lambda r: r.get("MARGE_DERNIER_PCT") if r.get("MARGE_DERNIER_PCT") is not None else -999.0,
            14: lambda r: r["LAST_DATE"] or date.min,
            15: lambda r: r["ECART_LAST_VS_BEST_DA"],
            16: lambda r: r["ECART_LAST_VS_BEST_PCT"],
            17: lambda r: r["ECONOMIE_POTENTIELLE"],
        }
        key_fn = key_funcs.get(column, lambda r: r["DESIGNATION"].lower())
        self.layoutAboutToBeChanged.emit()
        self._rows.sort(key=key_fn, reverse=reverse)
        self.layoutChanged.emit()


class TabGlobal(QWidget):
    """Tableau global des produits avec meilleur fournisseur, ventes, marges et économie potentielle."""

    product_selected = pyqtSignal(str)
    add_to_order_requested = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []
        self._filtered: list[dict[str, Any]] = []
        self._model = GlobalTableModel(self)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._apply_filters)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Rangée 1 de filtres
        f_bar1 = QHBoxLayout()
        f_bar1.setSpacing(10)

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("Filtrer : produit, code, code-barres, labo, fournisseur...")
        self.ed_search.setMinimumWidth(180)
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(lambda: self._search_timer.start())
        f_bar1.addWidget(self.ed_search, 2)

        self.chk_multi = QCheckBox("Multi-fourn. (≥ 2)")
        self.chk_multi.setChecked(True)
        self.chk_multi.toggled.connect(self._apply_filters)
        f_bar1.addWidget(self.chk_multi)

        self.chk_surcout = QCheckBox("Dernier > Meilleur PMP")
        self.chk_surcout.setChecked(False)
        self.chk_surcout.toggled.connect(self._apply_filters)
        f_bar1.addWidget(self.chk_surcout)

        lbl_hint = QLabel("Double-clic = fiche")
        lbl_hint.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt;")
        f_bar1.addWidget(lbl_hint)
        layout.addLayout(f_bar1)

        # Rangée 2 de filtres (labo, famille, stock, nb achats, vendu, actions liste d'achat)
        f_bar2 = QHBoxLayout()
        f_bar2.setSpacing(6)

        self.cmb_labo = QComboBox()
        self.cmb_labo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_labo.setMinimumContentsLength(10)
        self.cmb_labo.setMaximumWidth(180)
        self.cmb_labo.addItem("Tous les labos", "")
        self.cmb_labo.currentIndexChanged.connect(self._apply_filters)
        f_bar2.addWidget(self.cmb_labo)

        self.cmb_famille = QComboBox()
        self.cmb_famille.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_famille.setMinimumContentsLength(10)
        self.cmb_famille.setMaximumWidth(180)
        self.cmb_famille.setToolTip("La famille est renseignée pour une partie du catalogue uniquement")
        self.cmb_famille.addItem("Toutes les familles", "")
        self.cmb_famille.currentIndexChanged.connect(self._apply_filters)
        f_bar2.addWidget(self.cmb_famille)

        self.cmb_stock = QComboBox()
        self.cmb_stock.addItem("Tout stock", "all")
        self.cmb_stock.addItem("En stock", "pos")
        self.cmb_stock.addItem("Rupture", "rupt")
        self.cmb_stock.currentIndexChanged.connect(self._apply_filters)
        f_bar2.addWidget(self.cmb_stock)

        f_bar2.addWidget(QLabel("Achats ≥"))
        self.spn_min_achats = QSpinBox()
        self.spn_min_achats.setRange(1, 100)
        self.spn_min_achats.setValue(1)
        self.spn_min_achats.valueChanged.connect(self._apply_filters)
        f_bar2.addWidget(self.spn_min_achats)

        self.chk_vendu = QCheckBox("Vendus")
        self.chk_vendu.setToolTip("Uniquement les produits vendus sur la période")
        self.chk_vendu.toggled.connect(self._apply_filters)
        f_bar2.addWidget(self.chk_vendu)

        f_bar2.addStretch()

        self.btn_add_sel = QPushButton("+ Liste")
        self.btn_add_sel.setToolTip("Ajoute la ligne sélectionnée à la liste d'achat (Ctrl+L)")
        self.btn_add_sel.clicked.connect(self.add_selected_to_order)
        f_bar2.addWidget(self.btn_add_sel)

        self.btn_add_overpaid = QPushButton("+ Surcoûts")
        self.btn_add_overpaid.setToolTip("Ajoute les produits filtrés avec surcoût (> +1 %) et vendus sur la période")
        self.btn_add_overpaid.clicked.connect(self._on_add_overpaid_to_order)
        f_bar2.addWidget(self.btn_add_overpaid)

        layout.addLayout(f_bar2)

        # Cartes KPI globales
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self.kpi_count = KpiCard("Produits comparés")
        self.kpi_overpaid = KpiCard("Dernier achat en surcoût (> +1%)")
        self.kpi_saving = KpiCard("Économie potentielle sur la période")
        kpi_row.addWidget(self.kpi_count)
        kpi_row.addWidget(self.kpi_overpaid)
        kpi_row.addWidget(self.kpi_saving)
        layout.addLayout(kpi_row)

        # Tableau principal virtuel (QTableView)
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
        for col_idx, (_, width) in enumerate(_COLUMNS):
            self.table.setColumnWidth(col_idx, width)

        self.table.doubleClicked.connect(self._on_double_click)
        layout.addWidget(self.table, 1)

    def set_data(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows
        self._refresh_combos()
        self._apply_filters()

    def _refresh_combos(self) -> None:
        cur_labo = self.cmb_labo.currentData()
        cur_fam = self.cmb_famille.currentData()

        labos = sorted({r["LABO"] for r in self._rows if r.get("LABO")})
        fams = sorted({r["FAMILLE"] for r in self._rows if r.get("FAMILLE")})

        self.cmb_labo.blockSignals(True)
        self.cmb_labo.clear()
        self.cmb_labo.addItem("Tous les labos", "")
        for lb in labos:
            self.cmb_labo.addItem(lb, lb)
        idx = self.cmb_labo.findData(cur_labo)
        if idx >= 0:
            self.cmb_labo.setCurrentIndex(idx)
        self.cmb_labo.blockSignals(False)

        self.cmb_famille.blockSignals(True)
        self.cmb_famille.clear()
        self.cmb_famille.addItem("Toutes les familles", "")
        for fm in fams:
            self.cmb_famille.addItem(fm, fm)
        idx = self.cmb_famille.findData(cur_fam)
        if idx >= 0:
            self.cmb_famille.setCurrentIndex(idx)
        self.cmb_famille.blockSignals(False)

    def get_filtered_rows(self) -> list[dict[str, Any]]:
        return self._filtered

    def filter_by_supplier(self, supplier_name: str) -> None:
        self.ed_search.blockSignals(True)
        self.ed_search.setText(supplier_name)
        self.ed_search.blockSignals(False)
        self.chk_multi.blockSignals(True)
        self.chk_multi.setChecked(False)
        self.chk_multi.blockSignals(False)
        self._apply_filters()

    def focus_search(self) -> None:
        self.ed_search.setFocus()
        self.ed_search.selectAll()

    def save_ui_state(self) -> None:
        settings.set("global/only_multi", self.chk_multi.isChecked())
        settings.set("global/only_surcout", self.chk_surcout.isChecked())
        settings.set("global/min_achats", self.spn_min_achats.value())
        settings.set("global/only_vendu", self.chk_vendu.isChecked())
        settings.set_bytes("ui/tab_global_hdr_v3", self.table.horizontalHeader().saveState())

    def restore_ui_state(self) -> None:
        for w, key, dflt in (
            (self.chk_multi, "global/only_multi", True),
            (self.chk_surcout, "global/only_surcout", False),
            (self.chk_vendu, "global/only_vendu", False),
        ):
            w.blockSignals(True)
            w.setChecked(bool(settings.get(key, dflt)))
            w.blockSignals(False)
        self.spn_min_achats.blockSignals(True)
        self.spn_min_achats.setValue(int(settings.get("global/min_achats", 1)))
        self.spn_min_achats.blockSignals(False)
        data = settings.get_bytes("ui/tab_global_hdr_v3")
        if data is not None:
            self.table.horizontalHeader().restoreState(data)

    def _apply_filters(self) -> None:
        q = self.ed_search.text().strip().lower()
        only_multi = self.chk_multi.isChecked()
        only_surcout = self.chk_surcout.isChecked()
        labo = self.cmb_labo.currentData() or ""
        fam = self.cmb_famille.currentData() or ""
        stk_mode = self.cmb_stock.currentData() or "all"
        min_ach = self.spn_min_achats.value()
        only_vendu = self.chk_vendu.isChecked()

        filtered: list[dict[str, Any]] = []
        for r in self._rows:
            if only_multi and r["NB_FOURNISSEURS"] < 2:
                continue
            if only_surcout and r["ECART_LAST_VS_BEST_PCT"] <= 1.0:
                continue
            if labo and r.get("LABO") != labo:
                continue
            if fam and r.get("FAMILLE") != fam:
                continue
            if stk_mode == "pos" and r["STOCK_ACTUEL"] <= 0:
                continue
            if stk_mode == "rupt" and r["STOCK_ACTUEL"] > 0:
                continue
            if r["NB_ACHATS"] < min_ach:
                continue
            if only_vendu and r.get("VENTE_QTE", 0.0) <= 0:
                continue
            if q:
                hay = (
                    f"{r['CODE_PRODUIT']} {r['DESIGNATION']} {r['CODE_BARRE']} {r.get('LABO', '')} "
                    f"{r['BEST_PMP_NOM']} {r['LAST_NOM']} {r['MIN_TIERS_NOM']}"
                ).lower()
                if q not in hay:
                    continue
            filtered.append(r)

        self._filtered = filtered

        overpaid_cnt = sum(1 for r in filtered if r["ECART_LAST_VS_BEST_PCT"] > 1.0)
        total_eco = sum(r["ECONOMIE_POTENTIELLE"] for r in filtered)

        self.kpi_count.set_data(f"{len(filtered):,}".replace(",", " "), "selon filtres actifs", ACCENT)
        self.kpi_overpaid.set_data(
            f"{overpaid_cnt:,}".replace(",", " "),
            f"{(overpaid_cnt / len(filtered) * 100.0):.1f}% des produits affichés" if filtered else "0%",
            WARNING if overpaid_cnt > 0 else SUCCESS,
        )
        self.kpi_saving.set_data(
            fmt_money(total_eco),
            "si tous les achats avaient été faits au meilleur PMP",
            SUCCESS,
        )

        self._model.set_rows(filtered)

    def _on_double_click(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        code = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if code:
            self.product_selected.emit(code)

    def add_selected_to_order(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        row_dict = self._model.row_at(rows[0].row())
        if row_dict:
            self.add_to_order_requested.emit([row_dict])

    def _on_add_overpaid_to_order(self) -> None:
        items = [
            r for r in self._filtered
            if r["ECART_LAST_VS_BEST_PCT"] > 1.0 and r.get("VENTE_QTE", 0.0) > 0
        ]
        if items:
            self.add_to_order_requested.emit(items)
