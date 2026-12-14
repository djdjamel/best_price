"""
Onglet 2 — Recherche & Fiche Comparative Produit.
Inclut : catalogue filtrable à gauche, 4 cartes KPI, comparatif fournisseurs avec score explicite,
historique des achats, graphique d'évolution (avec ligne PPA et marqueurs UG) et simulateur de quantité.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from analytics.scoring import compute_product_supplier_scores
from database.queries import get_product_history, get_product_info, get_product_suppliers
import settings
from ui.theme import (
    ACCENT,
    DANGER,
    KpiCard,
    SUCCESS,
    TEXT_DIM,
    TEXT_MAIN,
    WARNING,
    fmt_date,
    fmt_marge_ppa,
    fmt_palier,
    fmt_palier_tooltip,
    fmt_pct,
    fmt_price,
    fmt_qty,
)
from ui.widgets.price_chart import PriceChartWidget
from ui.widgets.simulator_panel import SimulatorPanel
from ui.widgets.table_helpers import (
    ALIGN_CENTER,
    ALIGN_LEFT,
    ALIGN_RIGHT,
    ColumnChooser,
    ColumnSpec,
    SpecTableModel,
    setup_spec_table,
)
from workers.query_worker import WorkerRunner

_CAT_COLUMNS: list[ColumnSpec] = [
    ColumnSpec(
        "Désignation", 205,
        display=lambda p: p["DESIGNATION"],
        sort_key=lambda p: p["DESIGNATION"].lower(),
        tooltip=lambda p: f"{p['DESIGNATION']}\nCode : {p['CODE_PRODUIT']} | CB : {p['CODE_BARRE'] or '—'}",
        locked=True,
    ),
    ColumnSpec(
        "Fourn.", 50,
        display=lambda p: str(p["NB_FOURNISSEURS"]),
        sort_key=lambda p: p["NB_FOURNISSEURS"],
        align=ALIGN_CENTER,
    ),
    ColumnSpec(
        "Meill. (DA)", 82,
        display=lambda p: fmt_price(p["BEST_PMP"]),
        sort_key=lambda p: p["BEST_PMP"],
        align=ALIGN_RIGHT,
    ),
]


def _sup_ecart_str(s: dict[str, Any]) -> str:
    if s["RANG"] == 1:
        return "N°1"
    return f"{fmt_price(s['ECART_VS_BEST_DA'], signed=True)} ({fmt_pct(s['ECART_VS_BEST_PCT'], 1, signed=True)})"


def _sup_ecart_fg(s: dict[str, Any]) -> str | None:
    if s["RANG"] == 1:
        return SUCCESS
    fort = float(settings.get("thresholds/surcout_fort_pct", 5.0))
    min_s = float(settings.get("thresholds/surcout_min_pct", 1.0))
    if s["ECART_VS_BEST_PCT"] >= fort:
        return DANGER
    if s["ECART_VS_BEST_PCT"] > min_s:
        return WARNING
    return None


def _sup_per_fg(s: dict[str, Any]) -> str | None:
    per = s.get("PEREMPTION_MOY_MOIS")
    seuil = float(settings.get("thresholds/peremption_alerte_mois", 6.0))
    return DANGER if (per is not None and per < seuil) else None


def _format_score_subs(subs: dict[str, float | None] | None) -> str:
    if not subs:
        return ""
    labels = (
        ("Prix", "S_PRIX"),
        ("Péremption", "S_PER"),
        ("Bonus UG", "S_UG"),
        ("Régularité", "S_REG"),
        ("Régularité prix", "S_STAB"),
    )
    return " · ".join(
        f"{lbl} : {subs[k]:.0f}/100" if subs.get(k) is not None else f"{lbl} : n/d"
        for lbl, k in labels
    )


_SUP_COLUMNS: list[ColumnSpec] = [
    # ── 10 colonnes visibles par défaut (~935 px => aucun scroll dans le panneau droit) ──
    ColumnSpec(
        "Rang", 46,
        display=lambda s: str(s["RANG"]),
        sort_key=lambda s: s["RANG"],
        align=ALIGN_CENTER,
        fg=lambda s: SUCCESS if s["RANG"] == 1 else None,
    ),
    ColumnSpec(
        "Fournisseur", 170,
        display=lambda s: s["NOM_TIERS"],
        sort_key=lambda s: s["NOM_TIERS"].lower(),
        fg=lambda s: SUCCESS if s["RANG"] == 1 else None,
        locked=True,
    ),
    ColumnSpec(
        "Score /100 ⓘ", 86,
        display=lambda s: f"{s['SCORE']:.1f}".replace(".", ",") if s.get("SCORE") is not None else "—",
        sort_key=lambda s: s.get("SCORE"),
        align=ALIGN_CENTER,
        tooltip=lambda s: _format_score_subs(s.get("SCORE_SUBS")),
        header_tooltip="Score de performance sur ce produit (0 à 100). Cliquez une ligne pour voir la décomposition.",
    ),
    ColumnSpec(
        "Prix moyen net (DA)", 114,
        display=lambda s: fmt_price(s["PMP_EFFECTIF"]),
        sort_key=lambda s: s["PMP_EFFECTIF"],
        align=ALIGN_RIGHT,
        fg=lambda s: SUCCESS if s["RANG"] == 1 else None,
        header_tooltip="Prix unitaire moyen réellement payé (bonus UG et remise ligne inclus)",
    ),
    ColumnSpec(
        "Écart vs N°1", 126,
        display=_sup_ecart_str,
        sort_key=lambda s: s["ECART_VS_BEST_DA"],
        align=ALIGN_RIGHT,
        fg=_sup_ecart_fg,
    ),
    ColumnSpec(
        "Dernier prix (DA)", 100,
        display=lambda s: fmt_price(s["LAST_PRIX"]),
        sort_key=lambda s: s["LAST_PRIX"],
        align=ALIGN_RIGHT,
    ),
    ColumnSpec(
        "Date dernier", 88,
        display=lambda s: fmt_date(s["LAST_DATE"]),
        sort_key=lambda s: s["LAST_DATE"] or date.min,
        align=ALIGN_CENTER,
    ),
    ColumnSpec(
        "Meilleur min (DA)", 102,
        display=lambda s: fmt_price(s["MIN_PRIX"]),
        sort_key=lambda s: s["MIN_PRIX"],
        align=ALIGN_RIGHT,
    ),
    ColumnSpec(
        "Palier min", 96,
        display=lambda s: fmt_palier(s["MIN_QTE"], s["MIN_UG"]),
        sort_key=lambda s: s["MIN_QTE"],
        align=ALIGN_CENTER,
        tooltip=lambda s: f"Obtenu le {fmt_date(s['MIN_DATE'])} — {fmt_palier_tooltip(s['MIN_QTE'], s['MIN_UG'])}",
    ),
    ColumnSpec(
        "Marge / PPA", 86,
        display=lambda s: fmt_marge_ppa(s.get("GAIN_PPA_PCT"), s.get("LAST_PPA"))[0],
        sort_key=lambda s: s.get("GAIN_PPA_PCT"),
        align=ALIGN_RIGHT,
        tooltip=lambda s: fmt_marge_ppa(s.get("GAIN_PPA_PCT"), s.get("LAST_PPA"))[1],
    ),
    # ── 5 colonnes secondaires via `Colonnes` ──
    ColumnSpec(
        "Prix facturé moy. (DA)", 118,
        display=lambda s: fmt_price(s["PU_BRUT_MOY"]),
        sort_key=lambda s: s["PU_BRUT_MOY"],
        align=ALIGN_RIGHT,
        default_visible=False,
        header_tooltip="Prix unitaire facturé moyen hors bonus UG",
    ),
    ColumnSpec(
        "% UG moy.", 78,
        display=lambda s: fmt_pct(s["PCT_UG_MOY"], 1),
        sort_key=lambda s: s["PCT_UG_MOY"],
        align=ALIGN_RIGHT,
        default_visible=False,
    ),
    ColumnSpec(
        "Achats", 62,
        display=lambda s: str(s["NB_ACHATS"]),
        sort_key=lambda s: s["NB_ACHATS"],
        align=ALIGN_CENTER,
        default_visible=False,
    ),
    ColumnSpec(
        "Volume reçu", 112,
        display=lambda s: fmt_palier(s["QTE_TOTALE"], s["QTE_UG"]),
        sort_key=lambda s: s["QTE_TOTALE"],
        align=ALIGN_CENTER,
        tooltip=lambda s: fmt_palier_tooltip(s["QTE_TOTALE"], s["QTE_UG"]),
        default_visible=False,
    ),
    ColumnSpec(
        "Péremp. moy.", 92,
        display=lambda s: f"{s['PEREMPTION_MOY_MOIS']:.1f} m".replace(".", ",") if s.get("PEREMPTION_MOY_MOIS") is not None else "—",
        sort_key=lambda s: s.get("PEREMPTION_MOY_MOIS"),
        align=ALIGN_CENTER,
        fg=_sup_per_fg,
        default_visible=False,
    ),
]


def _hist_rist_tva(h: dict[str, Any]) -> str:
    parts = []
    if h.get("TAUX_RIST", 0.0) > 0:
        parts.append(f"Rist {h['TAUX_RIST']:g}%")
    if h.get("MAX_TAUX_TVA", 0.0) > 0:
        parts.append(f"TVA {h['MAX_TAUX_TVA']:g}%")
    return " / ".join(parts) if parts else "—"


def _hist_per_fg(h: dict[str, Any]) -> str | None:
    per = h.get("MOIS_PEREMPTION")
    seuil = float(settings.get("thresholds/peremption_alerte_mois", 6.0))
    return DANGER if (per is not None and per < seuil) else None


_HIST_COLUMNS: list[ColumnSpec] = [
    # ── 10 colonnes visibles par défaut (~980 px) ──
    ColumnSpec(
        "Date", 84,
        display=lambda h: fmt_date(h["DATE_DOC"]),
        sort_key=lambda h: h["DATE_DOC"] or date.min,
        align=ALIGN_CENTER,
        locked=True,
    ),
    ColumnSpec(
        "N° Doc", 112,
        display=lambda h: h["NUM_DOC"],
        sort_key=lambda h: h["NUM_DOC"],
    ),
    ColumnSpec(
        "Fournisseur", 160,
        display=lambda h: h["NOM_TIERS"],
        sort_key=lambda h: h["NOM_TIERS"].lower(),
    ),
    ColumnSpec(
        "Qté (Payée + UG)", 108,
        display=lambda h: fmt_palier(h["QTE_TOTALE"], h["QTE_UG"]),
        sort_key=lambda h: h["QTE_TOTALE"],
        align=ALIGN_CENTER,
        fg=lambda h: SUCCESS if h["QTE_UG"] > 0 and not h.get("SUSPECT") else None,
        tooltip=lambda h: fmt_palier_tooltip(h["QTE_TOTALE"], h["QTE_UG"]),
    ),
    ColumnSpec(
        "% UG", 64,
        display=lambda h: fmt_pct(h["PCT_UG"], 1) if h["QTE_UG"] > 0 else "—",
        sort_key=lambda h: h["PCT_UG"],
        align=ALIGN_RIGHT,
        fg=lambda h: SUCCESS if h["QTE_UG"] > 0 and not h.get("SUSPECT") else None,
    ),
    ColumnSpec(
        "Prix facturé (DA)", 98,
        display=lambda h: fmt_price(h["PU_BRUT"]),
        sort_key=lambda h: h["PU_BRUT"],
        align=ALIGN_RIGHT,
        header_tooltip="Prix unitaire facturé hors bonus UG",
    ),
    ColumnSpec(
        "Prix net réel (DA)", 102,
        display=lambda h: fmt_price(h["PRIX_EFFECTIF"]),
        sort_key=lambda h: h["PRIX_EFFECTIF"],
        align=ALIGN_RIGHT,
        fg=lambda h: DANGER if h.get("SUSPECT") else None,
        header_tooltip="Prix unitaire réellement payé (bonus UG et remise ligne inclus)",
    ),
    ColumnSpec(
        "PPA (DA)", 82,
        display=lambda h: fmt_price(h["PPA"]) if h["PPA"] > 0 else "—",
        sort_key=lambda h: h["PPA"],
        align=ALIGN_RIGHT,
    ),
    ColumnSpec(
        "Péremption", 86,
        display=lambda h: fmt_date(h["DATE_PEREMPTION"]),
        sort_key=lambda h: h["DATE_PEREMPTION"] or date.max,
        align=ALIGN_CENTER,
        fg=_hist_per_fg,
    ),
    ColumnSpec(
        "Statut", 125,
        display=lambda h: h["MOTIF_SUSPECT"] if h.get("SUSPECT") else "Valide",
        sort_key=lambda h: (0 if h.get("SUSPECT") else 1, h.get("MOTIF_SUSPECT", "")),
        fg=lambda h: DANGER if h.get("SUSPECT") else TEXT_DIM,
    ),
    # ── 4 colonnes secondaires via `Colonnes` ──
    ColumnSpec(
        "Type", 48,
        display=lambda h: h["TYPE_DOC"],
        sort_key=lambda h: h["TYPE_DOC"],
        align=ALIGN_CENTER,
        default_visible=False,
    ),
    ColumnSpec(
        "Qté totale reçue", 95,
        display=lambda h: fmt_qty(h["QTE_TOTALE"]),
        sort_key=lambda h: h["QTE_TOTALE"],
        align=ALIGN_RIGHT,
        default_visible=False,
    ),
    ColumnSpec(
        "Durée péremp.", 92,
        display=lambda h: f"{h['MOIS_PEREMPTION']:.1f} m".replace(".", ",") if h.get("MOIS_PEREMPTION") is not None else "—",
        sort_key=lambda h: h.get("MOIS_PEREMPTION"),
        align=ALIGN_CENTER,
        fg=_hist_per_fg,
        default_visible=False,
    ),
    ColumnSpec(
        "Rist. / TVA", 94,
        display=_hist_rist_tva,
        sort_key=_hist_rist_tva,
        align=ALIGN_CENTER,
        default_visible=False,
    ),
]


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
        self._selected_tiers: str | None = None

        self._workers = WorkerRunner(self)
        self._catalog_model = SpecTableModel(_CAT_COLUMNS, user_role_getter="CODE_PRODUIT", parent=self)
        self._sup_model = SpecTableModel(
            _SUP_COLUMNS,
            user_role_getter="CODE_TIERS",
            row_bg=lambda s: "#1f3a2e" if s.get("RANG") == 1 else None,
            parent=self,
        )
        self._hist_model = SpecTableModel(
            _HIST_COLUMNS,
            row_bg=lambda h: "#3d2226" if h.get("SUSPECT") else None,
            parent=self,
        )
        self._sup_chooser: ColumnChooser | None = None
        self._hist_chooser: ColumnChooser | None = None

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

        # ── Panneau gauche : catalogue produits ──
        left = QWidget()
        l_lay = QVBoxLayout(left)
        l_lay.setContentsMargins(0, 0, 4, 0)
        l_lay.setSpacing(6)

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("Rechercher désignation, code ou CB...")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(lambda: self._search_timer.start())
        l_lay.addWidget(self.ed_search)

        self.chk_only_multi_left = QCheckBox("Multi-fournisseurs uniquement (≥ 2)")
        self.chk_only_multi_left.setChecked(False)
        self.chk_only_multi_left.toggled.connect(self._apply_product_filter)
        l_lay.addWidget(self.chk_only_multi_left)

        self.lbl_count_left = QLabel("0 produit")
        self.lbl_count_left.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt;")
        l_lay.addWidget(self.lbl_count_left)

        self.tbl_catalog = QTableView()
        setup_spec_table(self.tbl_catalog, self._catalog_model)
        self.tbl_catalog.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl_catalog.selectionModel().selectionChanged.connect(self._on_catalog_selected)
        l_lay.addWidget(self.tbl_catalog, 1)
        self.h_splitter.addWidget(left)

        # ── Panneau droit : fiche produit ──
        right = QWidget()
        r_lay = QVBoxLayout(right)
        r_lay.setContentsMargins(4, 0, 0, 0)
        r_lay.setSpacing(8)

        hdr_frame = QFrame()
        hdr_frame.setObjectName("card")
        hf_lay = QHBoxLayout(hdr_frame)
        hf_lay.setContentsMargins(12, 8, 12, 8)
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        self.lbl_prod_title = QLabel("Sélectionnez un produit")
        self.lbl_prod_title.setStyleSheet("font-size: 12pt; font-weight: 700; background: transparent;")
        self.lbl_prod_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_prod_title.setMinimumWidth(120)
        self.lbl_prod_meta = QLabel("")
        self.lbl_prod_meta.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt; background: transparent;")
        self.lbl_prod_meta.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_prod_meta.setMinimumWidth(120)
        title_box.addWidget(self.lbl_prod_title)
        title_box.addWidget(self.lbl_prod_meta)
        hf_lay.addLayout(title_box, 1)

        self.btn_add_prod_order = QPushButton("+ Liste d'achat")
        self.btn_add_prod_order.setToolTip("Ajoute ce produit chez le meilleur fournisseur (Ctrl+L)")
        self.btn_add_prod_order.clicked.connect(self.add_default_to_order)
        hf_lay.addWidget(self.btn_add_prod_order)
        r_lay.addWidget(hdr_frame)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self.kpi_best = KpiCard("Meilleur Fournisseur (prix moy. net)")
        self.kpi_min = KpiCard("Record Prix Min (Payée + UG)")
        self.kpi_last = KpiCard("Dernier Achat")
        self.kpi_stock = KpiCard("Stock Actuel & Dernier PPA")
        for k in (self.kpi_best, self.kpi_min, self.kpi_last, self.kpi_stock):
            kpi_row.addWidget(k)
        r_lay.addLayout(kpi_row)

        self.v_splitter = QSplitter(Qt.Orientation.Vertical)
        r_lay.addWidget(self.v_splitter, 1)

        # Bloc haut : Comparatif fournisseurs + bandeau score explicite
        sup_box = QWidget()
        sb_lay = QVBoxLayout(sup_box)
        sb_lay.setContentsMargins(0, 0, 0, 0)
        sb_lay.setSpacing(4)

        sup_hdr = QHBoxLayout()
        lbl_sup = QLabel("Comparatif des fournisseurs (clic = filtrer l'historique & voir détail score)")
        lbl_sup.setStyleSheet("font-weight: 700;")
        lbl_sup.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lbl_sup.setMinimumWidth(120)
        sup_hdr.addWidget(lbl_sup, 1)

        self.btn_all_tiers = QPushButton("Tous les fournisseurs")
        self.btn_all_tiers.setVisible(False)
        self.btn_all_tiers.clicked.connect(self._clear_tiers_filter)
        sup_hdr.addWidget(self.btn_all_tiers)

        self.btn_sup_cols = QPushButton("Colonnes")
        sup_hdr.addWidget(self.btn_sup_cols)
        sb_lay.addLayout(sup_hdr)

        self.tbl_suppliers = QTableView()
        setup_spec_table(self.tbl_suppliers, self._sup_model)
        self._sup_chooser = ColumnChooser(self.btn_sup_cols, self.tbl_suppliers, _SUP_COLUMNS, "ui/tab_prod_sup_v3")
        self.tbl_suppliers.selectionModel().selectionChanged.connect(self._on_supplier_selected)
        sb_lay.addWidget(self.tbl_suppliers, 1)

        self.lbl_score_detail = QLabel("")
        self.lbl_score_detail.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt; padding: 2px 4px;")
        self.lbl_score_detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        sb_lay.addWidget(self.lbl_score_detail)
        self.v_splitter.addWidget(sup_box)

        # Bloc bas : 3 sous-onglets
        self.sub_tabs = QTabWidget()

        hist_box = QWidget()
        hb_lay = QVBoxLayout(hist_box)
        hb_lay.setContentsMargins(6, 6, 6, 6)
        hb_lay.setSpacing(4)
        hist_hdr = QHBoxLayout()
        self.lbl_hist = QLabel("Historique détaillé des achats (par bon/facture)")
        self.lbl_hist.setStyleSheet("font-weight: 700;")
        self.lbl_hist.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hist_hdr.addWidget(self.lbl_hist, 1)
        self.btn_hist_cols = QPushButton("Colonnes")
        hist_hdr.addWidget(self.btn_hist_cols)
        hb_lay.addLayout(hist_hdr)

        self.tbl_history = QTableView()
        setup_spec_table(self.tbl_history, self._hist_model)
        self._hist_chooser = ColumnChooser(self.btn_hist_cols, self.tbl_history, _HIST_COLUMNS, "ui/tab_prod_hist_v3")
        hb_lay.addWidget(self.tbl_history, 1)
        self.sub_tabs.addTab(hist_box, "Historique des achats")

        self.price_chart = PriceChartWidget()
        self.sub_tabs.addTab(self.price_chart, "Évolution des prix & PPA")

        self.simulator = SimulatorPanel()
        self.simulator.add_requested.connect(self._on_simulator_add)
        self.sub_tabs.addTab(self.simulator, "Simulateur quantité")

        self.v_splitter.addWidget(self.sub_tabs)
        self.v_splitter.setSizes([250, 330])
        self.h_splitter.addWidget(right)
        self.h_splitter.setSizes([335, 945])

    # ── API publique appelée par MainWindow & Selftest ──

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
            self._clear_detail()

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

    def get_current_product_info(self) -> dict[str, Any] | None:
        return self._current_info

    def get_simulator_row_count(self) -> int:
        return self.simulator.get_row_count()

    def add_default_to_order(self) -> None:
        if not self._current_code:
            return
        code_tiers = self._current_suppliers[0]["CODE_TIERS"] if self._current_suppliers else ""
        self.add_to_order_requested.emit(self._current_code, code_tiers, 0)

    def add_from_simulator(self) -> None:
        self.simulator.emit_add_to_order()

    def recompute_supplier_scores(self) -> None:
        if self._current_suppliers:
            self._render_suppliers()
            self._render_history()
            self.simulator.recompute()

    def focus_search(self) -> None:
        self.ed_search.setFocus()
        self.ed_search.selectAll()

    def get_export_payload(self) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
        return self._current_info, self._current_suppliers, self._current_history

    def save_ui_state(self) -> None:
        settings.set_bytes("ui/tab_product_hsplit", self.h_splitter.saveState())
        settings.set_bytes("ui/tab_product_vsplit", self.v_splitter.saveState())
        settings.set("ui/tab_product_only_multi", self.chk_only_multi_left.isChecked())
        if self._sup_chooser is not None:
            self._sup_chooser.save_state()
        if self._hist_chooser is not None:
            self._hist_chooser.save_state()

    def restore_ui_state(self) -> None:
        self.chk_only_multi_left.blockSignals(True)
        self.chk_only_multi_left.setChecked(bool(settings.get("ui/tab_product_only_multi", False)))
        self.chk_only_multi_left.blockSignals(False)
        for key, fn in (
            ("ui/tab_product_hsplit", self.h_splitter.restoreState),
            ("ui/tab_product_vsplit", self.v_splitter.restoreState),
        ):
            data = settings.get_bytes(key)
            if data is not None:
                fn(data)
        if self._sup_chooser is not None:
            self._sup_chooser.restore_state()
        if self._hist_chooser is not None:
            self._hist_chooser.restore_state()

    def cleanup(self) -> None:
        self._workers.shutdown()

    # ── Logique interne ──

    def _clear_detail(self) -> None:
        self._current_code = None
        self._current_info = None
        self._current_suppliers = []
        self._current_history = []
        self.lbl_prod_title.setText("Aucun produit sur la période sélectionnée")
        self.lbl_prod_meta.setText("")
        for k in (self.kpi_best, self.kpi_min, self.kpi_last, self.kpi_stock):
            k.set_data("—", "")
        self._sup_model.set_rows([])
        self._hist_model.set_rows([])
        self.lbl_score_detail.setText("")
        self.price_chart.set_history([], "", 0.0)
        self.simulator.set_history([], self._exclude_suspects)

    def _apply_product_filter(self) -> None:
        q = self.ed_search.text().strip().lower()
        only_multi = self.chk_only_multi_left.isChecked()

        filtered = [
            p for p in self._all_products
            if (not only_multi or p["NB_FOURNISSEURS"] >= 2)
            and (not q or q in f"{p['DESIGNATION']} {p['CODE_PRODUIT']} {p['CODE_BARRE']}".lower())
        ]
        self._filtered_products = filtered
        self.lbl_count_left.setText(f"{fmt_qty(len(filtered))} produit(s) affiché(s)")

        sel_model = self.tbl_catalog.selectionModel()
        sel_model.blockSignals(True)
        self._catalog_model.set_rows(filtered)
        sel_model.blockSignals(False)

        if self._current_code:
            self._sync_catalog_selection(self._current_code)

    def _sync_catalog_selection(self, code_produit: str) -> None:
        sel_model = self.tbl_catalog.selectionModel()
        sel_model.blockSignals(True)
        for idx, r in enumerate(self._catalog_model.rows()):
            if r["CODE_PRODUIT"] == code_produit:
                self.tbl_catalog.selectRow(idx)
                self.tbl_catalog.scrollTo(self._catalog_model.index(idx, 0))
                break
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

    def _load_product_detail(self, code_produit: str) -> None:
        if self._date_debut is None or self._date_fin is None:
            return
        self.lbl_prod_title.setText("Chargement en cours...")
        d1, d2, cf, ex_sus = self._date_debut, self._date_fin, self._include_cf, self._exclude_suspects

        def _fetch():
            info = get_product_info(code_produit)
            sups = get_product_suppliers(code_produit, d1, d2, include_cf=cf, exclude_suspects=ex_sus)
            hist = get_product_history(code_produit, d1, d2, include_cf=cf)
            return info, sups, hist

        self._workers.start(
            "detail",
            _fetch,
            on_done=self._on_detail_loaded,
            on_error=lambda msg: self.lbl_prod_title.setText(f"Erreur : {msg}"),
        )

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

        ppa_txt = fmt_price(info["LAST_PPA"], with_unit=True) if info["LAST_PPA"] > 0 else "Hors PPA"
        self.kpi_stock.set_data(fmt_qty(info["STOCK_ACTUEL"]), f"Dernier PPA : {ppa_txt}", ACCENT)

        if sups:
            best = sups[0]
            self.kpi_best.set_data(
                fmt_price(best["PMP_EFFECTIF"], with_unit=True),
                f"{best['NOM_TIERS']} ({best['NB_ACHATS']} achat(s), {fmt_palier(best['QTE_TOTALE'], best['QTE_UG'])})",
                SUCCESS,
            )
            rec = min(sups, key=lambda x: x["MIN_PRIX"])
            self.kpi_min.set_data(
                fmt_price(rec["MIN_PRIX"], with_unit=True),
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
            min_s = float(settings.get("thresholds/surcout_min_pct", 1.0))
            fort = float(settings.get("thresholds/surcout_fort_pct", 5.0))
            if ecart_pct > min_s:
                color = DANGER if ecart_pct >= fort else WARNING
                badge = f"{fmt_pct(ecart_pct, 1, signed=True)} vs meilleur prix moy. ({sups[0]['NOM_TIERS']})" if sups else ""
            else:
                color = SUCCESS
                badge = "Au meilleur niveau" if ecart_pct >= -0.5 else f"{fmt_pct(ecart_pct, 1)} (sous prix moy. N°1)"
            self.kpi_last.set_data(
                fmt_price(last["PRIX_EFFECTIF"], with_unit=True),
                f"{last['NOM_TIERS']} le {fmt_date(last['DATE_DOC'])} ({fmt_palier(last['QTE_TOTALE'], last['QTE_UG'])})\n{badge}",
                color,
            )
        else:
            self.kpi_last.set_data("—", "Aucun achat")

        self._render_suppliers()
        self._render_history()
        self.price_chart.set_history(hist, info["DESIGNATION"], last_ppa=info.get("LAST_PPA", 0.0))
        self.simulator.set_history(hist, self._exclude_suspects)

    def _render_suppliers(self) -> None:
        sups = self._current_suppliers
        scores = {}
        if self._date_debut and self._date_fin and sups:
            scores = compute_product_supplier_scores(sups, self._date_debut, self._date_fin)
        for s in sups:
            sc_tuple = scores.get(s["CODE_TIERS"])
            s["SCORE"] = sc_tuple[0] if sc_tuple else None
            s["SCORE_SUBS"] = sc_tuple[1] if sc_tuple else None

        sel_model = self.tbl_suppliers.selectionModel()
        sel_model.blockSignals(True)
        self._sup_model.set_rows(sups)
        sel_model.blockSignals(False)
        self._update_score_banner(sups[0] if sups else None)

    def _update_score_banner(self, sup: dict[str, Any] | None) -> None:
        if not sup or sup.get("SCORE") is None:
            self.lbl_score_detail.setText("")
            return
        sc_txt = f"{sup['SCORE']:.1f}".replace(".", ",")
        self.lbl_score_detail.setText(
            f"Détail du score {sup['NOM_TIERS']} ({sc_txt}/100)  —  {_format_score_subs(sup.get('SCORE_SUBS'))}"
        )

    def _on_supplier_selected(self) -> None:
        rows = self.tbl_suppliers.selectionModel().selectedRows()
        if not rows:
            return
        sup = self._sup_model.row_at(rows[0].row())
        if not sup:
            return
        self._selected_tiers = sup["CODE_TIERS"]
        self.btn_all_tiers.setVisible(True)
        self._update_score_banner(sup)
        self._render_history()

    def _clear_tiers_filter(self) -> None:
        self._selected_tiers = None
        self.btn_all_tiers.setVisible(False)
        self.tbl_suppliers.clearSelection()
        self._update_score_banner(self._current_suppliers[0] if self._current_suppliers else None)
        self._render_history()

    def _render_history(self) -> None:
        hist = self._current_history
        if self._selected_tiers:
            hist = [h for h in hist if h["CODE_TIERS"] == self._selected_tiers]
            nom = hist[0]["NOM_TIERS"] if hist else self._selected_tiers
            self.lbl_hist.setText(f"Historique des achats — Filtré sur : {nom} ({len(hist)} acte(s))")
        else:
            self.lbl_hist.setText(f"Historique détaillé des achats — Tous fournisseurs ({len(hist)} acte(s))")
        self._hist_model.set_rows(hist)

    def _on_simulator_add(self, code_tiers: str, qty: int) -> None:
        if self._current_code:
            self.add_to_order_requested.emit(self._current_code, code_tiers, qty)
