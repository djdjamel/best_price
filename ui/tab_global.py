"""
Onglet 1 — Synthèse Globale & Opportunités d'Économies.
Conçu pour tenir sans scroll horizontal sur un écran 1600 px (11 colonnes clés visibles par défaut,
8 colonnes complémentaires activables via le menu `Colonnes`), avec qualification réelle de la
nature de l'écart (`Surcoût direct`, `Effet palier UG`, `Hausse PPA`, `Aligné / N°1`).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from PyQt6.QtCore import QModelIndex, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from database.global_queries import apply_nature_ecart
import settings
from ui.theme import (
    ACCENT,
    DANGER,
    INFO,
    KpiCard,
    SUCCESS,
    TEXT_DIM,
    WARNING,
    fmt_amount,
    fmt_date,
    fmt_marge_ppa,
    fmt_palier,
    fmt_palier_tooltip,
    fmt_pct,
    fmt_price,
    fmt_qty,
)
from ui.widgets.table_helpers import (
    ALIGN_CENTER,
    ALIGN_LEFT,
    ALIGN_RIGHT,
    ColumnChooser,
    ColumnSpec,
    SpecTableModel,
    setup_spec_table,
)


def _ecart_color(r: dict[str, Any]) -> str | None:
    ec = r["ECART_LAST_VS_BEST_PCT"]
    min_s = float(settings.get("thresholds/surcout_min_pct", 1.0))
    fort = float(settings.get("thresholds/surcout_fort_pct", 5.0))
    if ec >= fort:
        return DANGER
    if ec > min_s:
        return WARNING
    if ec <= 0.1:
        return SUCCESS
    return None


def _nature_color(r: dict[str, Any]) -> str | None:
    code = r.get("NATURE_CODE", "ALIGNE")
    if code == "SURCOUT_DIRECT":
        fort = float(settings.get("thresholds/surcout_fort_pct", 5.0))
        return DANGER if r["ECART_LAST_VS_BEST_PCT"] >= fort else WARNING
    if code == "PALIER_UG":
        return WARNING
    if code == "HAUSSE_PPA":
        return INFO
    return SUCCESS


def _couv_color(r: dict[str, Any]) -> str | None:
    cov = r.get("COUVERTURE_J")
    seuil = float(settings.get("thresholds/couverture_alerte_j", 15.0))
    if cov is not None and cov < seuil:
        return WARNING
    return None


_NATURE_ORDER = {"SURCOUT_DIRECT": 0, "PALIER_UG": 1, "HAUSSE_PPA": 2, "ALIGNE": 3}

_GLOBAL_COLUMNS: list[ColumnSpec] = [
    # ── Colonnes visibles par défaut (11 colonnes = 1 233 px => aucun scroll sur 1600 px) ──
    ColumnSpec(
        "Désignation", 255,
        display=lambda r: r["DESIGNATION"],
        sort_key=lambda r: r["DESIGNATION"].lower(),
        align=ALIGN_LEFT,
        tooltip=lambda r: (
            f"{r['DESIGNATION']}\nCode : {r['CODE_PRODUIT']} | CB : {r['CODE_BARRE'] or '—'} | "
            f"Labo : {r.get('LABO') or '—'} | Famille : {r.get('FAMILLE') or '—'}"
        ),
        locked=True,
    ),
    ColumnSpec(
        "Stock", 58,
        display=lambda r: fmt_qty(r["STOCK_ACTUEL"]),
        sort_key=lambda r: r["STOCK_ACTUEL"],
        align=ALIGN_RIGHT,
        fg=lambda r: DANGER if r["STOCK_ACTUEL"] <= 0 else None,
    ),
    ColumnSpec(
        "Couv. (j)", 64,
        display=lambda r: f"{r['COUVERTURE_J']:.0f}" if r.get("COUVERTURE_J") is not None else "—",
        sort_key=lambda r: r.get("COUVERTURE_J"),
        align=ALIGN_RIGHT,
        fg=_couv_color,
        header_tooltip="Couverture estimée du stock en jours = Stock actuel / Ventes moyennes par jour",
    ),
    ColumnSpec(
        "Fourn.", 52,
        display=lambda r: str(r["NB_FOURNISSEURS"]),
        sort_key=lambda r: r["NB_FOURNISSEURS"],
        align=ALIGN_CENTER,
        header_tooltip="Nombre de fournisseurs distincts sur la période",
    ),
    ColumnSpec(
        "Dernier Fourn.", 145,
        display=lambda r: r["LAST_NOM"],
        sort_key=lambda r: r["LAST_NOM"].lower(),
        align=ALIGN_LEFT,
        tooltip=lambda r: f"Dernier achat le {fmt_date(r['LAST_DATE'])} — lot {fmt_palier(r['LAST_QTE'], r['LAST_UG'])}",
    ),
    ColumnSpec(
        "Dernier prix (DA)", 98,
        display=lambda r: fmt_price(r["LAST_PRIX"]),
        sort_key=lambda r: r["LAST_PRIX"],
        align=ALIGN_RIGHT,
        header_tooltip="Prix unitaire net réel du dernier achat (UG et remise ligne inclus)",
    ),
    ColumnSpec(
        "Meilleur Fourn.", 145,
        display=lambda r: r["BEST_PMP_NOM"],
        sort_key=lambda r: r["BEST_PMP_NOM"].lower(),
        align=ALIGN_LEFT,
    ),
    ColumnSpec(
        "Meilleur prix moy. (DA)", 112,
        display=lambda r: fmt_price(r["BEST_PMP"]),
        sort_key=lambda r: r["BEST_PMP"],
        align=ALIGN_RIGHT,
        header_tooltip="Meilleur prix unitaire moyen net (UG et remise ligne inclus) sur la période",
    ),
    ColumnSpec(
        "Écart (%)", 76,
        display=lambda r: fmt_pct(r["ECART_LAST_VS_BEST_PCT"], 1, signed=True),
        sort_key=lambda r: r["ECART_LAST_VS_BEST_PCT"],
        align=ALIGN_RIGHT,
        fg=_ecart_color,
        header_tooltip="Écart en % entre le dernier prix payé et le meilleur prix moyen",
    ),
    ColumnSpec(
        "Nature écart", 118,
        display=lambda r: r.get("NATURE_ECART", "—"),
        sort_key=lambda r: (_NATURE_ORDER.get(r.get("NATURE_CODE", "ALIGNE"), 9), -r["ECART_LAST_VS_BEST_PCT"]),
        align=ALIGN_CENTER,
        fg=_nature_color,
        tooltip=lambda r: r.get("NATURE_DETAIL", ""),
        header_tooltip="Distingue un vrai surcoût direct d'un effet de palier UG ou d'une hausse de PPA",
    ),
    ColumnSpec(
        "Économie pot. (DA)", 110,
        display=lambda r: fmt_amount(r["ECONOMIE_POTENTIELLE"]),
        sort_key=lambda r: r["ECONOMIE_POTENTIELLE"],
        align=ALIGN_RIGHT,
        fg=lambda r: SUCCESS if r["ECONOMIE_POTENTIELLE"] > 0 else None,
        tooltip=lambda r: f"Montant exact : {fmt_price(r['ECONOMIE_POTENTIELLE'], with_unit=True)}",
        header_tooltip="Économie théorique si tous les achats de la période avaient été faits au meilleur prix moyen",
    ),
    # ── Colonnes secondaires (masquées par défaut, activables dans le menu `Colonnes`) ──
    ColumnSpec(
        "Code", 80,
        display=lambda r: r["CODE_PRODUIT"],
        sort_key=lambda r: r["CODE_PRODUIT"],
        default_visible=False,
    ),
    ColumnSpec(
        "Labo", 120,
        display=lambda r: r.get("LABO") or "—",
        sort_key=lambda r: (r.get("LABO") or "").lower(),
        default_visible=False,
    ),
    ColumnSpec(
        "Vente pér.", 74,
        display=lambda r: fmt_qty(r.get("VENTE_QTE", 0.0)),
        sort_key=lambda r: r.get("VENTE_QTE", 0.0),
        align=ALIGN_RIGHT,
        default_visible=False,
        header_tooltip="Quantité nette vendue au comptoir (VC) sur la période",
    ),
    ColumnSpec(
        "Marge / PPA dern.", 96,
        display=lambda r: fmt_marge_ppa(r.get("MARGE_DERNIER_PCT"), r.get("LAST_PPA"))[0],
        sort_key=lambda r: r.get("MARGE_DERNIER_PCT"),
        align=ALIGN_RIGHT,
        tooltip=lambda r: fmt_marge_ppa(r.get("MARGE_DERNIER_PCT"), r.get("LAST_PPA"))[1],
        default_visible=False,
        header_tooltip="(Dernier PPA − Dernier prix net) / Dernier PPA",
    ),
    ColumnSpec(
        "Marge / PPA meill.", 96,
        display=lambda r: fmt_marge_ppa(r.get("MARGE_MEILLEUR_PCT"), r.get("LAST_PPA"))[0],
        sort_key=lambda r: r.get("MARGE_MEILLEUR_PCT"),
        align=ALIGN_RIGHT,
        tooltip=lambda r: fmt_marge_ppa(r.get("MARGE_MEILLEUR_PCT"), r.get("LAST_PPA"))[1],
        default_visible=False,
        header_tooltip="(Dernier PPA − Meilleur prix moyen net) / Dernier PPA",
    ),
    ColumnSpec(
        "Record min (Palier)", 215,
        display=lambda r: f"{fmt_price(r['MIN_PRIX'])} — {r['MIN_TIERS_NOM']} ({fmt_palier(r['MIN_QTE'], r['MIN_UG'])})",
        sort_key=lambda r: r["MIN_PRIX"],
        tooltip=lambda r: (
            f"{fmt_price(r['MIN_PRIX'], with_unit=True)} chez {r['MIN_TIERS_NOM']} le {fmt_date(r['MIN_DATE'])}\n"
            f"{fmt_palier_tooltip(r['MIN_QTE'], r['MIN_UG'])}"
        ),
        default_visible=False,
    ),
    ColumnSpec(
        "Date dernier", 88,
        display=lambda r: fmt_date(r["LAST_DATE"]),
        sort_key=lambda r: r["LAST_DATE"] or date.min,
        align=ALIGN_CENTER,
        default_visible=False,
    ),
    ColumnSpec(
        "Écart unit. (DA)", 92,
        display=lambda r: fmt_price(r["ECART_LAST_VS_BEST_DA"], signed=True),
        sort_key=lambda r: r["ECART_LAST_VS_BEST_DA"],
        align=ALIGN_RIGHT,
        fg=_ecart_color,
        default_visible=False,
    ),
]


class TabGlobal(QWidget):
    """Tableau global des produits avec qualification des écarts, ventes, marges PPA et économies."""

    product_selected = pyqtSignal(str)
    add_to_order_requested = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []
        self._filtered: list[dict[str, Any]] = []
        self._model = SpecTableModel(_GLOBAL_COLUMNS, user_role_getter="CODE_PRODUIT", parent=self)
        self._col_chooser: ColumnChooser | None = None
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._apply_filters)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Rangée 1 : Recherche + Filtres principaux + Sélecteur de colonnes
        f_bar1 = QHBoxLayout()
        f_bar1.setSpacing(8)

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

        self.cmb_ecart = QComboBox()
        self.cmb_ecart.addItem("Tous les écarts", "all")
        self.cmb_ecart.addItem("Surcoûts directs uniquement", "direct")
        self.cmb_ecart.addItem("Tous les surcoûts (incl. UG / PPA)", "any")
        self.cmb_ecart.setToolTip(
            "« Surcoûts directs uniquement » écarte les écarts dus à une hausse de PPA ou à un ancien gros palier UG"
        )
        self.cmb_ecart.currentIndexChanged.connect(self._apply_filters)
        f_bar1.addWidget(self.cmb_ecart)

        self.btn_cols = QPushButton("Colonnes")
        self.btn_cols.setToolTip("Afficher ou masquer les colonnes complémentaires (Labo, Marges / PPA, Record min...)")
        f_bar1.addWidget(self.btn_cols)

        lbl_hint = QLabel("Double-clic = fiche")
        lbl_hint.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt;")
        f_bar1.addWidget(lbl_hint)
        layout.addLayout(f_bar1)

        # Rangée 2 : Filtres secondaires & actions Liste d'Achat
        f_bar2 = QHBoxLayout()
        f_bar2.setSpacing(6)

        self.cmb_labo = QComboBox()
        self.cmb_labo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_labo.setMinimumContentsLength(10)
        self.cmb_labo.setMaximumWidth(185)
        self.cmb_labo.addItem("Tous les labos", "")
        self.cmb_labo.currentIndexChanged.connect(self._apply_filters)
        f_bar2.addWidget(self.cmb_labo)

        self.cmb_famille = QComboBox()
        self.cmb_famille.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_famille.setMinimumContentsLength(12)
        self.cmb_famille.setMaximumWidth(210)
        self.cmb_famille.addItem("Toutes familles", "")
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
        self.chk_vendu.setToolTip("Uniquement les produits vendus au comptoir sur la période")
        self.chk_vendu.toggled.connect(self._apply_filters)
        f_bar2.addWidget(self.chk_vendu)

        f_bar2.addStretch()

        self.btn_add_sel = QPushButton("+ Liste")
        self.btn_add_sel.setToolTip("Ajoute le produit sélectionné à la Liste d'Achat (Ctrl+L)")
        self.btn_add_sel.clicked.connect(self.add_selected_to_order)
        f_bar2.addWidget(self.btn_add_sel)

        self.btn_add_overpaid = QPushButton("+ Surcoûts directs")
        self.btn_add_overpaid.setToolTip(
            "Ajoute à la Liste d'Achat les produits filtrés ayant un vrai surcoût direct et vendus sur la période"
        )
        self.btn_add_overpaid.clicked.connect(self._on_add_overpaid_to_order)
        f_bar2.addWidget(self.btn_add_overpaid)
        layout.addLayout(f_bar2)

        # Cartes KPI globales
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self.kpi_count = KpiCard("Produits comparés")
        self.kpi_overpaid = KpiCard("Surcoûts directs actionnables")
        self.kpi_saving = KpiCard("Économie potentielle sur la période")
        kpi_row.addWidget(self.kpi_count)
        kpi_row.addWidget(self.kpi_overpaid)
        kpi_row.addWidget(self.kpi_saving)
        layout.addLayout(kpi_row)

        # Tableau principal
        self.table = QTableView()
        setup_spec_table(self.table, self._model)
        self._col_chooser = ColumnChooser(self.btn_cols, self.table, _GLOBAL_COLUMNS, "ui/tab_global_v4")
        self.table.doubleClicked.connect(self._on_double_click)
        layout.addWidget(self.table, 1)

    # ── API publique ──

    def set_data(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows
        self._refresh_combos()
        self._apply_filters()

    def refresh_thresholds(self) -> None:
        seuil = float(settings.get("thresholds/surcout_min_pct", 1.0))
        apply_nature_ecart(self._rows, surcout_min_pct=seuil)
        self._apply_filters()

    def get_row_count(self) -> int:
        return self._model.rowCount()

    def get_first_product_code(self) -> str | None:
        first = self._model.row_at(0)
        return first["CODE_PRODUIT"] if first else None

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
        settings.set("global/surcout_mode", self.cmb_ecart.currentData() or "all")
        settings.set("global/min_achats", self.spn_min_achats.value())
        settings.set("global/only_vendu", self.chk_vendu.isChecked())
        if self._col_chooser is not None:
            self._col_chooser.save_state()

    def restore_ui_state(self) -> None:
        for w, key, dflt in (
            (self.chk_multi, "global/only_multi", True),
            (self.chk_vendu, "global/only_vendu", False),
        ):
            w.blockSignals(True)
            w.setChecked(bool(settings.get(key, dflt)))
            w.blockSignals(False)

        mode = str(settings.get("global/surcout_mode", "all") or "all")
        idx = self.cmb_ecart.findData(mode)
        if idx >= 0:
            self.cmb_ecart.blockSignals(True)
            self.cmb_ecart.setCurrentIndex(idx)
            self.cmb_ecart.blockSignals(False)

        self.spn_min_achats.blockSignals(True)
        self.spn_min_achats.setValue(int(settings.get("global/min_achats", 1)))
        self.spn_min_achats.blockSignals(False)
        if self._col_chooser is not None:
            self._col_chooser.restore_state()

    # ── Logique interne ──

    def _refresh_combos(self) -> None:
        cur_labo = self.cmb_labo.currentData()
        cur_fam = self.cmb_famille.currentData()

        labos = sorted({r["LABO"] for r in self._rows if r.get("LABO")})
        fams = sorted({r["FAMILLE"] for r in self._rows if r.get("FAMILLE")})
        fam_covered = sum(1 for r in self._rows if r.get("FAMILLE"))

        self.cmb_labo.blockSignals(True)
        self.cmb_labo.clear()
        self.cmb_labo.addItem(f"Tous les labos ({len(labos)})", "")
        for lb in labos:
            self.cmb_labo.addItem(lb, lb)
        idx = self.cmb_labo.findData(cur_labo)
        if idx >= 0:
            self.cmb_labo.setCurrentIndex(idx)
        self.cmb_labo.blockSignals(False)

        self.cmb_famille.blockSignals(True)
        self.cmb_famille.clear()
        self.cmb_famille.addItem(f"Toutes familles ({fam_covered} renseignés)", "")
        for fm in fams:
            self.cmb_famille.addItem(fm, fm)
        idx = self.cmb_famille.findData(cur_fam)
        if idx >= 0:
            self.cmb_famille.setCurrentIndex(idx)
        self.cmb_famille.blockSignals(False)
        self.cmb_famille.setVisible(len(fams) > 0)
        if len(fams) > 0:
            self.cmb_famille.setToolTip(
                f"Famille renseignée sur {fam_covered} produit(s) sur {len(self._rows)} dans la base XpertPharm5"
            )

    def _apply_filters(self) -> None:
        q = self.ed_search.text().strip().lower()
        only_multi = self.chk_multi.isChecked()
        ecart_mode = self.cmb_ecart.currentData() or "all"
        labo = self.cmb_labo.currentData() or ""
        fam = self.cmb_famille.currentData() or ""
        stk_mode = self.cmb_stock.currentData() or "all"
        min_ach = self.spn_min_achats.value()
        only_vendu = self.chk_vendu.isChecked()
        seuil_min = float(settings.get("thresholds/surcout_min_pct", 1.0))

        filtered: list[dict[str, Any]] = []
        for r in self._rows:
            if only_multi and r["NB_FOURNISSEURS"] < 2:
                continue
            if ecart_mode == "direct" and r.get("NATURE_CODE") != "SURCOUT_DIRECT":
                continue
            if ecart_mode == "any" and r["ECART_LAST_VS_BEST_PCT"] <= seuil_min:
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
                    f"{r['BEST_PMP_NOM']} {r['LAST_NOM']} {r['MIN_TIERS_NOM']} {r.get('NATURE_ECART', '')}"
                ).lower()
                if q not in hay:
                    continue
            filtered.append(r)

        self._filtered = filtered

        direct_cnt = sum(1 for r in filtered if r.get("NATURE_CODE") == "SURCOUT_DIRECT")
        ug_ppa_cnt = sum(1 for r in filtered if r.get("NATURE_CODE") in ("PALIER_UG", "HAUSSE_PPA"))
        total_eco = sum(r["ECONOMIE_POTENTIELLE"] for r in filtered)

        self.kpi_count.set_data(fmt_qty(len(filtered)), "selon filtres actifs", ACCENT)
        self.kpi_overpaid.set_data(
            fmt_qty(direct_cnt),
            f"+ {fmt_qty(ug_ppa_cnt)} liés à un palier UG ou hausse PPA",
            WARNING if direct_cnt > 0 else SUCCESS,
        )
        self.kpi_saving.set_data(
            fmt_amount(total_eco, with_unit=True),
            "si tous les achats avaient été faits au meilleur prix moyen",
            SUCCESS,
            tooltip=f"Montant exact : {fmt_price(total_eco, with_unit=True)}",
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
            if r.get("NATURE_CODE") == "SURCOUT_DIRECT" and r.get("VENTE_QTE", 0.0) > 0
        ]
        if items:
            self.add_to_order_requested.emit(items)
