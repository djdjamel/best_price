"""
Onglet 1 — Recherche & Fiche Comparative Produit (avec graphique d'évolution et simulateur de quantité).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableView,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from analytics.scoring import compute_product_supplier_scores
from analytics.simulator import simulate_quantity
from database.queries import get_product_history, get_product_info, get_product_suppliers
import settings
from ui.theme import (
    ACCENT,
    DANGER,
    KpiCard,
    NumericTableItem,
    SUCCESS,
    TEXT_DIM,
    TEXT_MAIN,
    WARNING,
    fmt_date,
    fmt_money,
    fmt_palier,
    fmt_qty,
)
from ui.widgets.price_chart import PriceChartWidget
from workers.query_worker import QueryWorker

_CAT_COLUMNS = ("Désignation", "Fourn.", "Meill. PMP")


class CatalogTableModel(QAbstractTableModel):
    """Modèle virtuel léger pour le catalogue produits à gauche."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []

    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def row_of_code(self, code_produit: str) -> int:
        for idx, r in enumerate(self._rows):
            if r["CODE_PRODUIT"] == code_produit:
                return idx
        return -1

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(_CAT_COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return _CAT_COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        p = self._rows[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.UserRole:
            return p["CODE_PRODUIT"]
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{p['DESIGNATION']}\nCode : {p['CODE_PRODUIT']} | CB : {p['CODE_BARRE'] or '-'}"
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col == 1:
                return int(Qt.AlignmentFlag.AlignCenter)
            if col == 2:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role != Qt.ItemDataRole.DisplayRole:
            return None

        if col == 0:
            return p["DESIGNATION"]
        if col == 1:
            return str(p["NB_FOURNISSEURS"])
        if col == 2:
            return fmt_money(p["BEST_PMP"], "")
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        if not self._rows:
            return
        reverse = order == Qt.SortOrder.DescendingOrder
        key_funcs = {
            0: lambda p: p["DESIGNATION"].lower(),
            1: lambda p: p["NB_FOURNISSEURS"],
            2: lambda p: p["BEST_PMP"],
        }
        self.layoutAboutToBeChanged.emit()
        self._rows.sort(key=key_funcs.get(column, key_funcs[0]), reverse=reverse)
        self.layoutChanged.emit()


class TabProduct(QWidget):
    """Fiche détaillée d'un produit : comparatif fournisseurs, historique, graphique et simulateur."""

    add_to_order_requested = pyqtSignal(str, str, int)  # code_produit, code_tiers, qte

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all_products: list[dict[str, Any]] = []
        self._filtered_products: list[dict[str, Any]] = []
        self._date_debut: date | None = None
        self._date_fin: date | None = None
        self._include_cf: bool = False
        self._exclude_suspects: bool = True

        self._current_code: str | None = None
        self._current_info: dict[str, Any] | None = None
        self._current_suppliers: list[dict[str, Any]] = []
        self._current_history: list[dict[str, Any]] = []
        self._current_sim: list[dict[str, Any]] = []
        self._selected_tiers: str | None = None
        self._worker: QueryWorker | None = None
        self._retired_workers: list[QueryWorker] = []
        self._catalog_model = CatalogTableModel(self)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._apply_product_filter)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        self.h_splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(self.h_splitter)

        # ── Panneau gauche : recherche produits ──
        left = QFrame()
        left.setObjectName("card")
        left.setMinimumWidth(200)
        left.setMaximumWidth(440)
        l_lay = QVBoxLayout(left)
        l_lay.setContentsMargins(10, 10, 10, 10)
        l_lay.setSpacing(6)

        lbl_l = QLabel("Catalogue produits achetés")
        lbl_l.setStyleSheet("font-weight: 700; font-size: 10.5pt; background: transparent;")
        l_lay.addWidget(lbl_l)

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("Rechercher désignation, code, code-barres...")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(lambda: self._search_timer.start())
        l_lay.addWidget(self.ed_search)

        self.chk_only_multi_left = QCheckBox("Multi-fournisseurs uniquement (≥ 2)")
        self.chk_only_multi_left.toggled.connect(self._apply_product_filter)
        l_lay.addWidget(self.chk_only_multi_left)

        self.lbl_count_left = QLabel("0 produit(s)")
        self.lbl_count_left.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt; background: transparent;")
        l_lay.addWidget(self.lbl_count_left)

        self.tbl_catalog = QTableView()
        self.tbl_catalog.setModel(self._catalog_model)
        self.tbl_catalog.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_catalog.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl_catalog.setAlternatingRowColors(True)
        self.tbl_catalog.verticalHeader().setVisible(False)
        self.tbl_catalog.verticalHeader().setDefaultSectionSize(24)
        self.tbl_catalog.setWordWrap(False)
        self.tbl_catalog.setSortingEnabled(True)
        hdr_cat = self.tbl_catalog.horizontalHeader()
        hdr_cat.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr_cat.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hdr_cat.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tbl_catalog.setColumnWidth(1, 46)
        self.tbl_catalog.setColumnWidth(2, 82)
        self.tbl_catalog.selectionModel().selectionChanged.connect(self._on_catalog_selected)
        l_lay.addWidget(self.tbl_catalog)

        self.h_splitter.addWidget(left)

        # ── Panneau droit : fiche comparative ──
        right = QWidget()
        r_lay = QVBoxLayout(right)
        r_lay.setContentsMargins(8, 0, 0, 0)
        r_lay.setSpacing(8)

        # En-tête produit
        hdr_frame = QFrame()
        hdr_frame.setObjectName("card")
        hf_lay = QHBoxLayout(hdr_frame)
        hf_lay.setContentsMargins(12, 8, 12, 8)
        self.lbl_prod_title = QLabel("Sélectionnez un produit à gauche")
        self.lbl_prod_title.setStyleSheet("font-size: 11.5pt; font-weight: 700; background: transparent;")
        self.lbl_prod_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_prod_title.setMinimumWidth(120)
        self.lbl_prod_meta = QLabel("")
        self.lbl_prod_meta.setStyleSheet(f"color: {TEXT_DIM}; background: transparent;")
        self.btn_add_prod_order = QPushButton("+ Liste d'achat")
        self.btn_add_prod_order.setToolTip("Ajoute ce produit au meilleur fournisseur dans la liste d'achat")
        self.btn_add_prod_order.clicked.connect(self._on_add_default_order)
        hf_lay.addWidget(self.lbl_prod_title, 1)
        hf_lay.addWidget(self.lbl_prod_meta)
        hf_lay.addWidget(self.btn_add_prod_order)
        r_lay.addWidget(hdr_frame)

        # 4 Cartes KPI
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self.kpi_best = KpiCard("Meilleur Fournisseur (PMP)")
        self.kpi_min = KpiCard("Record Prix Min (Palier)")
        self.kpi_last = KpiCard("Dernier Achat")
        self.kpi_stock = KpiCard("Stock Actuel & Dernier PPA")
        kpi_row.addWidget(self.kpi_best)
        kpi_row.addWidget(self.kpi_min)
        kpi_row.addWidget(self.kpi_last)
        kpi_row.addWidget(self.kpi_stock)
        r_lay.addLayout(kpi_row)

        # Split vertical entre Comparatif fournisseurs et Sous-onglets bas
        self.v_splitter = QSplitter(Qt.Orientation.Vertical)
        r_lay.addWidget(self.v_splitter, 1)

        # Bloc haut : Comparatif fournisseurs
        sup_box = QWidget()
        sb_lay = QVBoxLayout(sup_box)
        sb_lay.setContentsMargins(0, 0, 0, 0)
        sb_lay.setSpacing(4)
        sup_hdr = QHBoxLayout()
        lbl_sup = QLabel("Comparatif des fournisseurs (clic = filtrer l'historique)")
        lbl_sup.setStyleSheet("font-weight: 700;")
        lbl_sup.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lbl_sup.setMinimumWidth(120)
        self.btn_all_tiers = QPushButton("Afficher tous les fournisseurs")
        self.btn_all_tiers.setVisible(False)
        self.btn_all_tiers.clicked.connect(self._clear_tiers_filter)
        sup_hdr.addWidget(lbl_sup)
        sup_hdr.addStretch()
        sup_hdr.addWidget(self.btn_all_tiers)
        sb_lay.addLayout(sup_hdr)

        cols_sup = [
            "Rang", "Fournisseur", "Score", "PMP Effectif", "Meilleur Min",
            "Palier Min (Qté / UG)", "Dernier Prix", "Date Dernier",
            "PU Brut Moy.", "% UG Moy.", "% Gain/PPA", "Achats",
            "Volume (dont UG)", "Péremp. moy.", "Écart vs N°1",
        ]
        self.tbl_suppliers = QTableWidget(0, len(cols_sup))
        self.tbl_suppliers.setHorizontalHeaderLabels(cols_sup)
        self.tbl_suppliers.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_suppliers.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl_suppliers.setAlternatingRowColors(True)
        self.tbl_suppliers.verticalHeader().setVisible(False)
        self.tbl_suppliers.setSortingEnabled(True)
        hs = self.tbl_suppliers.horizontalHeader()
        hs.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hs.setStretchLastSection(False)
        for c_idx, w in enumerate((48, 190, 64, 96, 92, 130, 92, 88, 92, 74, 82, 58, 120, 88, 120)):
            self.tbl_suppliers.setColumnWidth(c_idx, w)
        self.tbl_suppliers.itemSelectionChanged.connect(self._on_supplier_selected)
        sb_lay.addWidget(self.tbl_suppliers)
        self.v_splitter.addWidget(sup_box)

        # Bloc bas : 3 sous-onglets (Historique · Évolution des prix · Simulateur quantité)
        self.sub_tabs = QTabWidget()

        # Sous-onglet 1 : Historique
        hist_box = QWidget()
        hb_lay = QVBoxLayout(hist_box)
        hb_lay.setContentsMargins(6, 6, 6, 6)
        hb_lay.setSpacing(4)
        self.lbl_hist = QLabel("Historique détaillé des achats (par bon/facture)")
        self.lbl_hist.setStyleSheet("font-weight: 700;")
        hb_lay.addWidget(self.lbl_hist)

        cols_hist = [
            "Date", "Type", "N° Doc", "Fournisseur",
            "Qté Tot.", "Payée", "Bonus UG", "% UG",
            "PU Brut", "Prix Effectif", "PPA",
            "Péremption", "Durée (mois)", "Rist. / TVA", "Suspect",
        ]
        self.tbl_history = QTableWidget(0, len(cols_hist))
        self.tbl_history.setHorizontalHeaderLabels(cols_hist)
        self.tbl_history.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_history.setAlternatingRowColors(True)
        self.tbl_history.verticalHeader().setVisible(False)
        self.tbl_history.setSortingEnabled(True)
        hh = self.tbl_history.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(False)
        for c_idx, w in enumerate((84, 46, 118, 175, 68, 66, 72, 62, 86, 92, 86, 84, 84, 92, 150)):
            self.tbl_history.setColumnWidth(c_idx, w)
        hb_lay.addWidget(self.tbl_history)
        self.sub_tabs.addTab(hist_box, "Historique des achats")

        # Sous-onglet 2 : Évolution des prix (rendu paresseux)
        self.price_chart = PriceChartWidget()
        self.sub_tabs.addTab(self.price_chart, "Évolution des prix")

        # Sous-onglet 3 : Simulateur de quantité
        sim_box = QWidget()
        sim_lay = QVBoxLayout(sim_box)
        sim_lay.setContentsMargins(6, 6, 6, 6)
        sim_lay.setSpacing(6)

        sim_top = QHBoxLayout()
        sim_top.addWidget(QLabel("Quantité souhaitée (unités reçues) :"))
        self.spn_sim_qty = QSpinBox()
        self.spn_sim_qty.setRange(1, 100000)
        self.spn_sim_qty.setValue(10)
        self.spn_sim_qty.valueChanged.connect(self._run_simulator)
        sim_top.addWidget(self.spn_sim_qty)

        self.btn_sim_add = QPushButton("+ Ajouter à la liste d'achat")
        self.btn_sim_add.setObjectName("primary")
        self.btn_sim_add.clicked.connect(self._on_add_from_simulator)
        sim_top.addWidget(self.btn_sim_add)
        sim_top.addStretch()
        sim_lay.addLayout(sim_top)

        lbl_hyp = QLabel(
            "Estimation basée sur les paliers (Qté / UG) réellement obtenus dans l'historique — non contractuelle."
        )
        lbl_hyp.setStyleSheet(f"color: {WARNING}; font-size: 8.5pt;")
        lbl_hyp.setWordWrap(True)
        lbl_hyp.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lbl_hyp.setMinimumWidth(120)
        sim_lay.addWidget(lbl_hyp)

        cols_sim = ["Rang", "Fournisseur", "Statut / Palier", "PU estimé", "Coût total", "Écart vs N°1", "Date palier"]
        self.tbl_sim = QTableWidget(0, len(cols_sim))
        self.tbl_sim.setHorizontalHeaderLabels(cols_sim)
        self.tbl_sim.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_sim.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl_sim.setAlternatingRowColors(True)
        self.tbl_sim.verticalHeader().setVisible(False)
        self.tbl_sim.setSortingEnabled(True)
        hs_sim = self.tbl_sim.horizontalHeader()
        hs_sim.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hs_sim.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for c_idx, w in enumerate((50, 190, 230, 96, 110, 130, 90)):
            self.tbl_sim.setColumnWidth(c_idx, w)
        sim_lay.addWidget(self.tbl_sim)
        self.sub_tabs.addTab(sim_box, "Simulateur quantité")

        self.v_splitter.addWidget(self.sub_tabs)
        self.v_splitter.setSizes([240, 340])
        self.h_splitter.addWidget(right)
        self.h_splitter.setSizes([330, 940])

    # ── API appelée par MainWindow ──

    def set_context(
        self,
        products: list[dict[str, Any]],
        date_debut: date,
        date_fin: date,
        include_cf: bool,
        exclude_suspects: bool = True,
    ) -> None:
        self._all_products = products
        self._date_debut = date_debut
        self._date_fin = date_fin
        self._include_cf = include_cf
        self._exclude_suspects = exclude_suspects
        self._apply_product_filter()

        if self._current_code and any(p["CODE_PRODUIT"] == self._current_code for p in self._all_products):
            self.select_product(self._current_code, fill_search=False)
        elif self._filtered_products:
            self.tbl_catalog.selectRow(0)
        else:
            self._current_code = None
            self._current_info = None
            self._current_suppliers = []
            self._current_history = []
            self.lbl_prod_title.setText("Aucun produit sur la période sélectionnée")
            self.lbl_prod_meta.setText("")
            self.kpi_best.set_data("—", "")
            self.kpi_min.set_data("—", "")
            self.kpi_last.set_data("—", "")
            self.kpi_stock.set_data("—", "")
            self._render_suppliers()
            self._render_history()
            self.price_chart.set_history([], "")
            self._run_simulator()

    def select_product(self, code_produit: str, fill_search: bool = False) -> None:
        self._current_code = code_produit
        self._selected_tiers = None
        self.btn_all_tiers.setVisible(False)
        if fill_search:
            prod = next((p for p in self._all_products if p["CODE_PRODUIT"] == code_produit), None)
            if prod is not None:
                if self.chk_only_multi_left.isChecked() and prod["NB_FOURNISSEURS"] < 2:
                    self.chk_only_multi_left.blockSignals(True)
                    self.chk_only_multi_left.setChecked(False)
                    self.chk_only_multi_left.blockSignals(False)
                self.ed_search.blockSignals(True)
                self.ed_search.setText(prod["DESIGNATION"])
                self.ed_search.blockSignals(False)
                self._apply_product_filter()
        self._sync_catalog_selection(code_produit)
        self._load_product_detail(code_produit)

    def recompute_supplier_scores(self) -> None:
        if self._current_suppliers:
            self._render_suppliers()

    def focus_search(self) -> None:
        self.ed_search.setFocus()
        self.ed_search.selectAll()

    def get_export_payload(self) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
        return self._current_info, self._current_suppliers, self._current_history

    def save_ui_state(self) -> None:
        settings.set_bytes("ui/tab_product_hsplit", self.h_splitter.saveState())
        settings.set_bytes("ui/tab_product_vsplit", self.v_splitter.saveState())
        settings.set_bytes("ui/tab_product_sup_hdr_v2", self.tbl_suppliers.horizontalHeader().saveState())
        settings.set_bytes("ui/tab_product_hist_hdr_v2", self.tbl_history.horizontalHeader().saveState())
        settings.set("ui/tab_product_only_multi", self.chk_only_multi_left.isChecked())

    def restore_ui_state(self) -> None:
        self.chk_only_multi_left.blockSignals(True)
        self.chk_only_multi_left.setChecked(bool(settings.get("ui/tab_product_only_multi", False)))
        self.chk_only_multi_left.blockSignals(False)
        for key, fn in (
            ("ui/tab_product_hsplit", self.h_splitter.restoreState),
            ("ui/tab_product_vsplit", self.v_splitter.restoreState),
            ("ui/tab_product_sup_hdr_v2", self.tbl_suppliers.horizontalHeader().restoreState),
            ("ui/tab_product_hist_hdr_v2", self.tbl_history.horizontalHeader().restoreState),
        ):
            data = settings.get_bytes(key)
            if data is not None:
                fn(data)

    # ── Catalogue gauche ──

    def _apply_product_filter(self) -> None:
        q = self.ed_search.text().strip().lower()
        only_multi = self.chk_only_multi_left.isChecked()

        filtered = []
        for p in self._all_products:
            if only_multi and p["NB_FOURNISSEURS"] < 2:
                continue
            if q:
                hay = f"{p['DESIGNATION']} {p['CODE_PRODUIT']} {p['CODE_BARRE']}".lower()
                if q not in hay:
                    continue
            filtered.append(p)

        self._filtered_products = filtered
        self.lbl_count_left.setText(f"{len(filtered)} produit(s) affiché(s)")

        sel_model = self.tbl_catalog.selectionModel()
        sel_model.blockSignals(True)
        self._catalog_model.set_rows(filtered)
        sel_model.blockSignals(False)

        if self._current_code:
            self._sync_catalog_selection(self._current_code)

    def _sync_catalog_selection(self, code_produit: str) -> None:
        sel_model = self.tbl_catalog.selectionModel()
        sel_model.blockSignals(True)
        row = self._catalog_model.row_of_code(code_produit)
        if row >= 0:
            self.tbl_catalog.selectRow(row)
            self.tbl_catalog.scrollTo(self._catalog_model.index(row, 0))
        sel_model.blockSignals(False)

    def _on_catalog_selected(self) -> None:
        rows = self.tbl_catalog.selectionModel().selectedRows()
        if not rows:
            return
        code = rows[0].data(Qt.ItemDataRole.UserRole)
        if code and code != self._current_code:
            self._current_code = code
            self._selected_tiers = None
            self.btn_all_tiers.setVisible(False)
            self._load_product_detail(code)

    # ── Chargement asynchrone fiche produit ──

    def _retire_worker(self, w: QueryWorker | None) -> None:
        if w is not None and w.isRunning():
            w.requestInterruption()
            try:
                w.finished.disconnect()
                w.error.disconnect()
            except Exception:
                pass
            self._retired_workers.append(w)
            w.finished.connect(lambda: self._retired_workers.remove(w) if w in self._retired_workers else None)

    def _load_product_detail(self, code_produit: str) -> None:
        if self._date_debut is None or self._date_fin is None:
            return

        self._retire_worker(self._worker)
        self.lbl_prod_title.setText("Chargement en cours...")
        d1, d2, cf, ex_sus = self._date_debut, self._date_fin, self._include_cf, self._exclude_suspects

        def _fetch():
            info = get_product_info(code_produit)
            sups = get_product_suppliers(code_produit, d1, d2, include_cf=cf, exclude_suspects=ex_sus)
            hist = get_product_history(code_produit, d1, d2, include_cf=cf)
            return info, sups, hist

        self._worker = QueryWorker(_fetch, parent=self)
        self._worker.finished.connect(self._on_detail_loaded)
        self._worker.error.connect(self._on_detail_error)
        self._worker.start()

    def _on_detail_error(self, msg: str) -> None:
        self.lbl_prod_title.setText(f"Erreur : {msg}")

    def _on_detail_loaded(self, payload: tuple[Any, Any, Any]) -> None:
        info, sups, hist = payload
        self._current_info = info
        self._current_suppliers = sups
        self._current_history = hist

        if not info:
            self.lbl_prod_title.setText("Produit introuvable")
            return

        self.lbl_prod_title.setText(info["DESIGNATION"])
        self.lbl_prod_meta.setText(
            f"Code : {info['CODE_PRODUIT']}   |   Code-barres : {info['CODE_BARRE'] or '—'}"
        )

        self.kpi_stock.set_data(
            fmt_qty(info["STOCK_ACTUEL"]),
            f"Dernier PPA : {fmt_money(info['LAST_PPA'])}",
            ACCENT,
        )

        if sups:
            best = sups[0]
            self.kpi_best.set_data(
                fmt_money(best["PMP_EFFECTIF"]),
                f"{best['NOM_TIERS']} ({best['NB_ACHATS']} achat(s), {fmt_qty(best['QTE_TOTALE'])} u.)",
                SUCCESS,
            )
            rec = min(sups, key=lambda x: x["MIN_PRIX"])
            self.kpi_min.set_data(
                fmt_money(rec["MIN_PRIX"]),
                f"{rec['NOM_TIERS']} — {fmt_palier(rec['MIN_QTE'], rec['MIN_UG'])} ({fmt_date(rec['MIN_DATE'])})",
                TEXT_MAIN,
            )
        else:
            self.kpi_best.set_data("—", "Aucun achat valide sur la période")
            self.kpi_min.set_data("—", "")

        valides = [h for h in hist if not h.get("SUSPECT")] if self._exclude_suspects else hist
        last_list = valides or hist
        if last_list:
            last = last_list[0]
            best_pmp = sups[0]["PMP_EFFECTIF"] if sups else last["PRIX_EFFECTIF"]
            ecart_pct = ((last["PRIX_EFFECTIF"] - best_pmp) / best_pmp * 100.0) if best_pmp > 0 else 0.0
            if ecart_pct > 1.0:
                color = DANGER if ecart_pct >= 5.0 else WARNING
                badge = f"+{ecart_pct:.1f}% vs meilleur PMP ({sups[0]['NOM_TIERS']})" if sups else ""
            else:
                color = SUCCESS
                badge = "Au meilleur niveau" if ecart_pct >= -0.5 else f"{ecart_pct:.1f}% (sous PMP N°1)"
            self.kpi_last.set_data(
                fmt_money(last["PRIX_EFFECTIF"]),
                f"{last['NOM_TIERS']} le {fmt_date(last['DATE_DOC'])}\n{badge}",
                color,
            )
        else:
            self.kpi_last.set_data("—", "Aucun achat")

        self._render_suppliers()
        self._render_history()
        self.price_chart.set_history(hist, info["DESIGNATION"])
        self._run_simulator()

    def _render_suppliers(self) -> None:
        sups = self._current_suppliers
        scores = {}
        if self._date_debut and self._date_fin and sups:
            scores = compute_product_supplier_scores(sups, self._date_debut, self._date_fin)

        self.tbl_suppliers.setSortingEnabled(False)
        self.tbl_suppliers.blockSignals(True)
        self.tbl_suppliers.setRowCount(len(sups))

        best_bg = QColor("#1f3a2e")
        warn_fg = QColor(WARNING)
        danger_fg = QColor(DANGER)
        best_fg = QColor(SUCCESS)

        for r, s in enumerate(sups):
            sc_tuple = scores.get(s["CODE_TIERS"])
            sc_val = sc_tuple[0] if sc_tuple else None
            s["SCORE"] = sc_val

            palier = fmt_palier(s["MIN_QTE"], s["MIN_UG"])
            vol = fmt_palier(s["QTE_TOTALE"], s["QTE_UG"])
            gain_str = f"{s['GAIN_PPA_PCT']:.1f}%" if s["GAIN_PPA_PCT"] is not None else "—"
            per_val = s["PEREMPTION_MOY_MOIS"]
            per_str = f"{per_val:.1f} m" if per_val is not None else "—"
            ecart_str = (
                "N°1"
                if s["RANG"] == 1
                else f"+{fmt_money(s['ECART_VS_BEST_DA'], '')} ({s['ECART_VS_BEST_PCT']:+.1f}%)"
            )

            items = [
                NumericTableItem(str(s["RANG"]), s["RANG"], Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(s["NOM_TIERS"], s["NOM_TIERS"].lower()),
                NumericTableItem(f"{sc_val:.1f}" if sc_val is not None else "—", sc_val or 0.0, Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(fmt_money(s["PMP_EFFECTIF"]), s["PMP_EFFECTIF"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(fmt_money(s["MIN_PRIX"]), s["MIN_PRIX"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(palier, s["MIN_QTE"], Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(fmt_money(s["LAST_PRIX"]), s["LAST_PRIX"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(fmt_date(s["LAST_DATE"]), s["LAST_DATE"], Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(fmt_money(s["PU_BRUT_MOY"]), s["PU_BRUT_MOY"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(f"{s['PCT_UG_MOY']:.1f}%", s["PCT_UG_MOY"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(gain_str, s["GAIN_PPA_PCT"] if s["GAIN_PPA_PCT"] is not None else -999.0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(str(s["NB_ACHATS"]), s["NB_ACHATS"], Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(vol, s["QTE_TOTALE"], Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(per_str, per_val if per_val is not None else 999.0, Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(ecart_str, s["ECART_VS_BEST_DA"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            ]
            items[1].setData(Qt.ItemDataRole.UserRole, s["CODE_TIERS"])
            if sc_tuple:
                subs = sc_tuple[1]
                items[2].setToolTip(
                    " | ".join(
                        f"{lbl}: {subs[k]:.0f}" if subs.get(k) is not None else f"{lbl}: n/d"
                        for lbl, k in (
                            ("Prix", "S_PRIX"),
                            ("Péremp.", "S_PER"),
                            ("UG", "S_UG"),
                            ("Régul.", "S_REG"),
                            ("Stab.", "S_STAB"),
                        )
                    )
                )

            for c, it in enumerate(items):
                if s["RANG"] == 1:
                    it.setBackground(best_bg)
                    if c in (0, 1, 3, 14):
                        it.setForeground(best_fg)
                elif c == 14 and s["ECART_VS_BEST_PCT"] >= 5.0:
                    it.setForeground(danger_fg)
                elif c == 14 and s["ECART_VS_BEST_PCT"] > 0.5:
                    it.setForeground(warn_fg)

                if c == 13 and per_val is not None and per_val < 6.0:
                    it.setForeground(danger_fg)
                    it.setToolTip("Attention : péremption moyenne à réception inférieure à 6 mois")

                self.tbl_suppliers.setItem(r, c, it)

        self.tbl_suppliers.blockSignals(False)
        self.tbl_suppliers.setSortingEnabled(True)

    def _on_supplier_selected(self) -> None:
        rows = self.tbl_suppliers.selectionModel().selectedRows()
        if not rows:
            return
        it = self.tbl_suppliers.item(rows[0].row(), 1)
        if not it:
            return
        self._selected_tiers = it.data(Qt.ItemDataRole.UserRole)
        self.btn_all_tiers.setVisible(True)
        self._render_history()

    def _clear_tiers_filter(self) -> None:
        self._selected_tiers = None
        self.btn_all_tiers.setVisible(False)
        self.tbl_suppliers.clearSelection()
        self._render_history()

    def _render_history(self) -> None:
        hist = self._current_history
        if self._selected_tiers:
            hist = [h for h in hist if h["CODE_TIERS"] == self._selected_tiers]
            nom = hist[0]["NOM_TIERS"] if hist else self._selected_tiers
            self.lbl_hist.setText(f"Historique des achats — Filtré sur : {nom} ({len(hist)} acte(s))")
        else:
            self.lbl_hist.setText(f"Historique détaillé des achats — Tous fournisseurs ({len(hist)} acte(s))")

        self.tbl_history.setSortingEnabled(False)
        self.tbl_history.setRowCount(len(hist))

        ug_fg = QColor(SUCCESS)
        warn_fg = QColor(DANGER)
        sus_bg = QColor("#3d2226")

        for r, h in enumerate(hist):
            per_val = h["MOIS_PEREMPTION"]
            per_m_str = f"{per_val:.1f} m" if per_val is not None else "—"
            info_parts = []
            if h.get("TAUX_RIST", 0.0) > 0:
                info_parts.append(f"Rist {h['TAUX_RIST']:g}%")
            if h["MAX_TAUX_TVA"] > 0:
                info_parts.append(f"TVA {h['MAX_TAUX_TVA']:g}%")
            info_str = " / ".join(info_parts) if info_parts else "—"
            sus_str = h["MOTIF_SUSPECT"] if h.get("SUSPECT") else "—"

            items = [
                NumericTableItem(fmt_date(h["DATE_DOC"]), h["DATE_DOC"], Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(h["TYPE_DOC"], h["TYPE_DOC"], Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(h["NUM_DOC"], h["NUM_DOC"]),
                NumericTableItem(h["NOM_TIERS"], h["NOM_TIERS"].lower()),
                NumericTableItem(fmt_qty(h["QTE_TOTALE"]), h["QTE_TOTALE"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(fmt_qty(h["QTE_PAYEE"]), h["QTE_PAYEE"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(fmt_qty(h["QTE_UG"]), h["QTE_UG"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(f"{h['PCT_UG']:.1f}%", h["PCT_UG"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(fmt_money(h["PU_BRUT"]), h["PU_BRUT"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(fmt_money(h["PRIX_EFFECTIF"]), h["PRIX_EFFECTIF"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(fmt_money(h["PPA"]), h["PPA"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(fmt_date(h["DATE_PEREMPTION"]), h["DATE_PEREMPTION"], Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(per_m_str, per_val if per_val is not None else 999.0, Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(info_str, info_str, Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(sus_str, sus_str),
            ]
            for c, it in enumerate(items):
                if h.get("SUSPECT"):
                    it.setBackground(sus_bg)
                    if c in (9, 14):
                        it.setForeground(warn_fg)
                elif c in (6, 7) and h["QTE_UG"] > 0:
                    it.setForeground(ug_fg)
                if c == 12 and per_val is not None and per_val < 6.0:
                    it.setForeground(warn_fg)
                self.tbl_history.setItem(r, c, it)

        self.tbl_history.setSortingEnabled(True)

    # ── Simulateur de quantité ──

    def _run_simulator(self) -> None:
        qty = self.spn_sim_qty.value()
        sim = simulate_quantity(qty, self._current_history, exclude_suspects=self._exclude_suspects)
        self._current_sim = sim

        self.tbl_sim.setSortingEnabled(False)
        self.tbl_sim.setRowCount(len(sim))
        best_bg = QColor("#1f3a2e")
        ok_fg = QColor(SUCCESS)
        dim_fg = QColor(TEXT_DIM)
        bad_fg = QColor(DANGER)

        for r, item in enumerate(sim):
            if item["ATTEINT"]:
                rang_str = str(item["RANG"])
                statut = f"Palier atteint : {fmt_palier(item['PALIER_QTE'], item['PALIER_UG'])}"
                pu_str = fmt_money(item["PRIX_UNITAIRE"])
                tot_str = fmt_money(item["COUT_TOTAL"])
                ec_str = "N°1" if item["RANG"] == 1 else f"+{fmt_money(item['ECART_DA'], '')} ({item['ECART_PCT']:+.1f}%)"
                dt_str = fmt_date(item["PALIER_DATE"])
                sort_pu = item["PRIX_UNITAIRE"]
                sort_tot = item["COUT_TOTAL"]
                sort_ec = item["ECART_DA"]
                sort_dt = item["PALIER_DATE"]
            else:
                rang_str = "—"
                statut = (
                    f"Palier non atteint (plus petit observé : "
                    f"{fmt_palier(item['MIN_PALIER_QTE'], item['MIN_PALIER_UG'])} à {fmt_money(item['MIN_PALIER_PRIX'])})"
                )
                pu_str = "—"
                tot_str = "—"
                ec_str = "—"
                dt_str = fmt_date(item["MIN_PALIER_DATE"])
                sort_pu = 1e12
                sort_tot = 1e12
                sort_ec = 1e12
                sort_dt = item["MIN_PALIER_DATE"]

            cells = [
                NumericTableItem(rang_str, item["RANG"] or 9999, Qt.AlignmentFlag.AlignCenter),
                NumericTableItem(item["NOM_TIERS"], item["NOM_TIERS"].lower()),
                NumericTableItem(statut, 0 if item["ATTEINT"] else 1),
                NumericTableItem(pu_str, sort_pu, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(tot_str, sort_tot, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(ec_str, sort_ec, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                NumericTableItem(dt_str, sort_dt, Qt.AlignmentFlag.AlignCenter),
            ]
            cells[1].setData(Qt.ItemDataRole.UserRole, item["CODE_TIERS"])
            for c, it in enumerate(cells):
                if item.get("RANG") == 1:
                    it.setBackground(best_bg)
                    if c in (0, 1, 3, 4):
                        it.setForeground(ok_fg)
                elif not item["ATTEINT"]:
                    it.setForeground(dim_fg)
                elif c == 5 and (item["ECART_PCT"] or 0.0) >= 5.0:
                    it.setForeground(bad_fg)
                self.tbl_sim.setItem(r, c, it)

        self.tbl_sim.setSortingEnabled(True)

    def _on_add_default_order(self) -> None:
        if not self._current_code:
            return
        code_tiers = self._current_suppliers[0]["CODE_TIERS"] if self._current_suppliers else ""
        self.add_to_order_requested.emit(self._current_code, code_tiers, 0)

    def _on_add_from_simulator(self) -> None:
        if not self._current_code:
            return
        qty = self.spn_sim_qty.value()
        rows = self.tbl_sim.selectionModel().selectedRows()
        code_tiers = ""
        if rows:
            it = self.tbl_sim.item(rows[0].row(), 1)
            if it:
                code_tiers = it.data(Qt.ItemDataRole.UserRole) or ""
        if not code_tiers and self._current_sim:
            code_tiers = self._current_sim[0]["CODE_TIERS"]
        self.add_to_order_requested.emit(self._current_code, code_tiers, qty)

    def cleanup(self) -> None:
        for w in [self._worker, *self._retired_workers]:
            if w is not None and w.isRunning():
                w.requestInterruption()
                w.wait(1500)
