"""
Onglet 4 — Vue Fournisseurs & Scores de Performance.
Affiche par défaut 11 colonnes métier lisibles sans scroll horizontal, un menu `Colonnes` pour
les indicateurs techniques, et un bandeau permanent détaillant les 5 sous-scores du fournisseur sélectionné.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from PyQt6.QtCore import QModelIndex, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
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
from ui.theme import (
    ACCENT,
    DANGER,
    KpiCard,
    SUCCESS,
    TEXT_DIM,
    WARNING,
    fmt_amount,
    fmt_date,
    fmt_pct,
    fmt_price,
    fmt_qty,
    fmt_stability,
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


def _score_fg(r: dict[str, Any]) -> str:
    sc = r["SCORE"]
    if sc >= 75.0:
        return SUCCESS
    if sc < 50.0:
        return DANGER
    return WARNING


def _per_fg(r: dict[str, Any]) -> str | None:
    per = r.get("PEREMPTION_MOY")
    seuil = float(settings.get("thresholds/peremption_alerte_mois", 6.0))
    return DANGER if (per is not None and per < seuil) else None


def _ecart_moy_fg(r: dict[str, Any]) -> str | None:
    ec = r.get("ECART_MOY_PCT")
    if ec is None:
        return None
    fort = float(settings.get("thresholds/surcout_fort_pct", 5.0))
    min_s = float(settings.get("thresholds/surcout_min_pct", 1.0))
    if ec >= fort:
        return DANGER
    if ec > min_s:
        return WARNING
    if ec <= 0.2:
        return SUCCESS
    return None


def _score_tooltip(r: dict[str, Any]) -> str:
    return (
        "Décomposition du score (/100) :\n"
        + (f"• Prix : {r['S_PRIX']:.1f}\n" if r["S_PRIX"] is not None else "• Prix : n/d (aucun produit multi-fourn.)\n")
        + (f"• Péremption : {r['S_PER']:.1f}\n" if r["S_PER"] is not None else "• Péremption : n/d\n")
        + f"• Bonus UG : {r['S_UG']:.1f}\n"
        + f"• Régularité activité : {r['S_REG']:.1f}\n"
        + (f"• Régularité prix : {r['S_STAB']:.1f}" if r["S_STAB"] is not None else "• Régularité prix : n/d")
    )


_SUPPLIERS_COLUMNS: list[ColumnSpec] = [
    # ── 11 colonnes métier visibles par défaut (~1 084 px => aucun scroll horizontal) ──
    ColumnSpec(
        "Rang", 48,
        display=lambda r: str(r["RANG"]),
        sort_key=lambda r: r["RANG"],
        align=ALIGN_CENTER,
    ),
    ColumnSpec(
        "Score /100 ⓘ", 92,
        display=lambda r: f"{r['SCORE']:.1f}".replace(".", ","),
        sort_key=lambda r: r["SCORE"],
        align=ALIGN_CENTER,
        fg=_score_fg,
        tooltip=_score_tooltip,
        header_tooltip="Score global pondéré sur 100. Sélectionnez une ligne pour lire le détail des 5 critères en bas.",
    ),
    ColumnSpec(
        "Fournisseur", 205,
        display=lambda r: r["NOM_TIERS"],
        sort_key=lambda r: r["NOM_TIERS"].lower(),
        locked=True,
    ),
    ColumnSpec(
        "Produits", 72,
        display=lambda r: fmt_qty(r["NB_PRODUITS"]),
        sort_key=lambda r: r["NB_PRODUITS"],
        align=ALIGN_CENTER,
    ),
    ColumnSpec(
        "% Moins cher", 96,
        display=lambda r: fmt_pct(r["PCT_MEILLEUR"], 1) if r["PCT_MEILLEUR"] is not None else "—",
        sort_key=lambda r: r["PCT_MEILLEUR"],
        align=ALIGN_RIGHT,
        header_tooltip="Part des produits multi-fournisseurs où ce fournisseur offre le meilleur prix moyen",
    ),
    ColumnSpec(
        "Écart moy.", 88,
        display=lambda r: fmt_pct(r["ECART_MOY_PCT"], 1, signed=True) if r["ECART_MOY_PCT"] is not None else "—",
        sort_key=lambda r: r["ECART_MOY_PCT"],
        align=ALIGN_RIGHT,
        fg=_ecart_moy_fg,
        header_tooltip="Surcoût moyen pondéré par rapport au fournisseur N°1 sur les produits en commun",
    ),
    ColumnSpec(
        "Montant achats (DA)", 130,
        display=lambda r: fmt_amount(r["MONTANT_TOTAL"]),
        sort_key=lambda r: r["MONTANT_TOTAL"],
        align=ALIGN_RIGHT,
        tooltip=lambda r: f"Montant exact : {fmt_price(r['MONTANT_TOTAL'], with_unit=True)}",
    ),
    ColumnSpec(
        "% UG moy.", 80,
        display=lambda r: fmt_pct(r["PCT_UG"], 1),
        sort_key=lambda r: r["PCT_UG"],
        align=ALIGN_RIGHT,
    ),
    ColumnSpec(
        "Péremp. moy.", 92,
        display=lambda r: f"{r['PEREMPTION_MOY']:.1f} m".replace(".", ",") if r["PEREMPTION_MOY"] is not None else "—",
        sort_key=lambda r: r["PEREMPTION_MOY"],
        align=ALIGN_RIGHT,
        fg=_per_fg,
    ),
    ColumnSpec(
        "Régularité prix", 96,
        display=lambda r: fmt_stability(r["CV_MOY_PCT"])[0],
        sort_key=lambda r: r["CV_MOY_PCT"],
        align=ALIGN_CENTER,
        fg=lambda r: fmt_stability(r["CV_MOY_PCT"])[1],
        tooltip=lambda r: fmt_stability(r["CV_MOY_PCT"])[2],
        header_tooltip="Qualifie la stabilité des prix de ce fournisseur d'un achat à l'autre (Stable / Variable / Instable)",
    ),
    ColumnSpec(
        "Dernier achat", 92,
        display=lambda r: fmt_date(r["LAST_DATE"]),
        sort_key=lambda r: r["LAST_DATE"] or date.min,
        align=ALIGN_CENTER,
    ),
    # ── 4 colonnes techniques activables via `Colonnes` ──
    ColumnSpec(
        "Multi-fourn.", 84,
        display=lambda r: fmt_qty(r["NB_MULTI"]),
        sort_key=lambda r: r["NB_MULTI"],
        align=ALIGN_CENTER,
        default_visible=False,
        header_tooltip="Nombre de produits achetés chez ce fournisseur qui ont aussi été achetés ailleurs",
    ),
    ColumnSpec(
        "Nb N°1", 68,
        display=lambda r: fmt_qty(r["NB_MEILLEUR"]),
        sort_key=lambda r: r["NB_MEILLEUR"],
        align=ALIGN_CENTER,
        default_visible=False,
        header_tooltip="Nombre de produits multi-fournisseurs où ce fournisseur est N°1",
    ),
    ColumnSpec(
        "CV prix (%)", 86,
        display=lambda r: fmt_pct(r["CV_MOY_PCT"], 1) if r["CV_MOY_PCT"] is not None else "—",
        sort_key=lambda r: r["CV_MOY_PCT"],
        align=ALIGN_RIGHT,
        default_visible=False,
        header_tooltip="Coefficient de variation statistique moyen des prix unitaires",
    ),
    ColumnSpec(
        "Mois actifs", 80,
        display=lambda r: str(r["NB_MOIS"]),
        sort_key=lambda r: r["NB_MOIS"],
        align=ALIGN_CENTER,
        default_visible=False,
    ),
]


class TabSuppliers(QWidget):
    """Vue agrégée et score explicite des fournisseurs."""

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
        self._model = SpecTableModel(_SUPPLIERS_COLUMNS, user_role_getter="NOM_TIERS", parent=self)
        self._col_chooser: ColumnChooser | None = None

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
        bar.setSpacing(8)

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

        self.btn_cols = QPushButton("Colonnes")
        bar.addWidget(self.btn_cols)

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
        self.kpi_total = KpiCard("Total achats nets (période)")
        kpi_row.addWidget(self.kpi_count)
        kpi_row.addWidget(self.kpi_best)
        kpi_row.addWidget(self.kpi_total)
        layout.addLayout(kpi_row)

        self.table = QTableView()
        setup_spec_table(self.table, self._model)
        self._col_chooser = ColumnChooser(self.btn_cols, self.table, _SUPPLIERS_COLUMNS, "ui/tab_suppliers_v2")
        self.table.selectionModel().selectionChanged.connect(self._on_row_selected)
        self.table.doubleClicked.connect(self._on_double_click)
        layout.addWidget(self.table, 1)

        # Bandeau permanent de décomposition du score du fournisseur sélectionné
        score_bar = QFrame()
        score_bar.setObjectName("subbar")
        sb_lay = QHBoxLayout(score_bar)
        sb_lay.setContentsMargins(10, 6, 10, 6)
        self.lbl_score_breakdown = QLabel("Sélectionnez un fournisseur pour afficher le détail de son score /100.")
        self.lbl_score_breakdown.setStyleSheet("font-size: 9pt; background: transparent;")
        self.lbl_score_breakdown.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        sb_lay.addWidget(self.lbl_score_breakdown, 1)
        layout.addWidget(score_bar)

    # ── API publique ──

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

    def get_row_count(self) -> int:
        return self._model.rowCount()

    def get_filtered_rows(self) -> list[dict[str, Any]]:
        return self._filtered

    def focus_search(self) -> None:
        self.ed_search.setFocus()
        self.ed_search.selectAll()

    def save_ui_state(self) -> None:
        settings.set("suppliers/min_prods", self.spn_min_prods.value())
        if self._col_chooser is not None:
            self._col_chooser.save_state()

    def restore_ui_state(self) -> None:
        self.spn_min_prods.blockSignals(True)
        self.spn_min_prods.setValue(int(settings.get("suppliers/min_prods", 1)))
        self.spn_min_prods.blockSignals(False)
        if self._col_chooser is not None:
            self._col_chooser.restore_state()

    # ── Logique interne ──

    def _apply_filters(self) -> None:
        q = self.ed_search.text().strip().lower()
        min_p = self.spn_min_prods.value()
        filtered = [
            r for r in self._scored
            if r["NB_PRODUITS"] >= min_p
            and (not q or q in f"{r['NOM_TIERS']} {r['CODE_TIERS']}".lower())
        ]

        self._filtered = filtered
        tot_mt = sum(r["MONTANT_TOTAL"] for r in filtered)
        self.kpi_count.set_data(fmt_qty(len(filtered)), "selon filtres actifs", ACCENT)
        if filtered:
            top = filtered[0]
            sc_s = f"{top['SCORE']:.1f}".replace(".", ",")
            self.kpi_best.set_data(
                f"{sc_s} / 100",
                f"{top['NOM_TIERS']} ({fmt_qty(top['NB_PRODUITS'])} produits)",
                SUCCESS,
            )
        else:
            self.kpi_best.set_data("—", "")
        self.kpi_total.set_data(
            fmt_amount(tot_mt, with_unit=True),
            "montant net achats (hors remise pied de facture)",
            ACCENT,
            tooltip=f"Montant exact : {fmt_price(tot_mt, with_unit=True)}",
        )
        self._model.set_rows(filtered)
        if filtered:
            self.table.selectRow(0)
            self._update_score_banner(filtered[0])
        else:
            self._update_score_banner(None)

    def _on_row_selected(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self._update_score_banner(self._model.row_at(rows[0].row()))

    def _update_score_banner(self, r: dict[str, Any] | None) -> None:
        if not r:
            self.lbl_score_breakdown.setText("Aucun fournisseur affiché.")
            return
        w_prix = int(settings.get("score/w_prix", 50))
        w_per = int(settings.get("score/w_per", 20))
        w_ug = int(settings.get("score/w_ug", 10))
        w_reg = int(settings.get("score/w_reg", 10))
        w_stab = int(settings.get("score/w_stab", 10))

        def _fmt_sub(val: float | None, w: int) -> str:
            v_str = f"{val:.0f}/100" if val is not None else "n/d"
            return f"{v_str} (poids {w}%)"

        sc_str = f"{r['SCORE']:.1f}".replace(".", ",")
        self.lbl_score_breakdown.setText(
            f"Détail du score — {r['NOM_TIERS']} : {sc_str} / 100   |   "
            f"Prix : {_fmt_sub(r['S_PRIX'], w_prix)}  ·  "
            f"Péremption : {_fmt_sub(r['S_PER'], w_per)}  ·  "
            f"Bonus UG : {_fmt_sub(r['S_UG'], w_ug)}  ·  "
            f"Activité : {_fmt_sub(r['S_REG'], w_reg)}  ·  "
            f"Régularité prix : {_fmt_sub(r['S_STAB'], w_stab)}"
        )

    def _on_double_click(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        nom = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if nom:
            self.supplier_selected.emit(nom)
