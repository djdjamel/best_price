"""
Onglet 3 — Alertes Prix séparé en deux vues métier dédiées (sans colonnes à double sens) :
1. Hausses fournisseurs (dernier achat vs achat précédent chez le même fournisseur)
2. Anomalies / Prix suspects (< 1 DA, remise ligne >= 50 %, ou écart x5 vs médiane du produit)
"""
from __future__ import annotations

from datetime import date
from typing import Any

from PyQt6.QtCore import QModelIndex, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

import settings
from ui.theme import (
    ACCENT,
    DANGER,
    KpiCard,
    TEXT_DIM,
    WARNING,
    fmt_date,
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

_HAUSSES_COLUMNS: list[ColumnSpec] = [
    ColumnSpec(
        "Date", 88,
        display=lambda r: fmt_date(r["DATE_DOC"]),
        sort_key=lambda r: r["DATE_DOC"] or date.min,
        align=ALIGN_CENTER,
    ),
    ColumnSpec(
        "Désignation", 265,
        display=lambda r: r["DESIGNATION"],
        sort_key=lambda r: r["DESIGNATION"].lower(),
        tooltip=lambda r: f"{r['DESIGNATION']}\nCode : {r['CODE_PRODUIT']}",
        locked=True,
    ),
    ColumnSpec(
        "Fournisseur", 175,
        display=lambda r: r["NOM_TIERS"],
        sort_key=lambda r: r["NOM_TIERS"].lower(),
    ),
    ColumnSpec(
        "N° Doc", 118,
        display=lambda r: r["NUM_DOC"],
        sort_key=lambda r: r["NUM_DOC"],
    ),
    ColumnSpec(
        "Ancien prix net (DA)", 118,
        display=lambda r: fmt_price(r["PRIX_PREC"]),
        sort_key=lambda r: r["PRIX_PREC"],
        align=ALIGN_RIGHT,
    ),
    ColumnSpec(
        "Date ancien", 90,
        display=lambda r: fmt_date(r["DATE_PREC"]),
        sort_key=lambda r: r["DATE_PREC"] or date.min,
        align=ALIGN_CENTER,
    ),
    ColumnSpec(
        "Nouveau prix net (DA)", 124,
        display=lambda r: fmt_price(r["PRIX_EFFECTIF"]),
        sort_key=lambda r: r["PRIX_EFFECTIF"],
        align=ALIGN_RIGHT,
    ),
    ColumnSpec(
        "Hausse (%)", 88,
        display=lambda r: fmt_pct(r["HAUSSE_PCT"], 1, signed=True),
        sort_key=lambda r: r["HAUSSE_PCT"],
        align=ALIGN_RIGHT,
        fg=lambda r: DANGER if r["HAUSSE_PCT"] >= 15.0 else WARNING,
    ),
    ColumnSpec(
        "Écart unit. (DA)", 102,
        display=lambda r: fmt_price(r.get("ECART_DA", r["PRIX_EFFECTIF"] - r["PRIX_PREC"]), signed=True),
        sort_key=lambda r: r.get("ECART_DA", r["PRIX_EFFECTIF"] - r["PRIX_PREC"]),
        align=ALIGN_RIGHT,
        fg=lambda r: DANGER if r["HAUSSE_PCT"] >= 15.0 else WARNING,
    ),
    ColumnSpec(
        "Qté achetée", 100,
        display=lambda r: fmt_palier(r["QTE_TOTALE"], r["QTE_UG"]),
        sort_key=lambda r: r["QTE_TOTALE"],
        align=ALIGN_CENTER,
        tooltip=lambda r: fmt_palier_tooltip(r["QTE_TOTALE"], r["QTE_UG"]),
        default_visible=False,
    ),
    ColumnSpec(
        "Code", 80,
        display=lambda r: r["CODE_PRODUIT"],
        sort_key=lambda r: r["CODE_PRODUIT"],
        default_visible=False,
    ),
]

_SUSPECTS_COLUMNS: list[ColumnSpec] = [
    ColumnSpec(
        "Date", 88,
        display=lambda r: fmt_date(r["DATE_DOC"]),
        sort_key=lambda r: r["DATE_DOC"] or date.min,
        align=ALIGN_CENTER,
    ),
    ColumnSpec(
        "Désignation", 260,
        display=lambda r: r["DESIGNATION"],
        sort_key=lambda r: r["DESIGNATION"].lower(),
        tooltip=lambda r: f"{r['DESIGNATION']}\nCode : {r['CODE_PRODUIT']}",
        locked=True,
    ),
    ColumnSpec(
        "Fournisseur", 170,
        display=lambda r: r["NOM_TIERS"],
        sort_key=lambda r: r["NOM_TIERS"].lower(),
    ),
    ColumnSpec(
        "N° Doc", 118,
        display=lambda r: r["NUM_DOC"],
        sort_key=lambda r: r["NUM_DOC"],
    ),
    ColumnSpec(
        "Qté (Payée + UG)", 110,
        display=lambda r: fmt_palier(r["QTE_TOTALE"], r["QTE_UG"]),
        sort_key=lambda r: r["QTE_TOTALE"],
        align=ALIGN_CENTER,
        tooltip=lambda r: fmt_palier_tooltip(r["QTE_TOTALE"], r["QTE_UG"]),
    ),
    ColumnSpec(
        "Prix facturé (DA)", 106,
        display=lambda r: fmt_price(r["PU_BRUT"]),
        sort_key=lambda r: r["PU_BRUT"],
        align=ALIGN_RIGHT,
    ),
    ColumnSpec(
        "Prix net réel (DA)", 108,
        display=lambda r: fmt_price(r["PRIX_EFFECTIF"]),
        sort_key=lambda r: r["PRIX_EFFECTIF"],
        align=ALIGN_RIGHT,
        fg=lambda _r: DANGER,
    ),
    ColumnSpec(
        "Médiane produit (DA)", 118,
        display=lambda r: fmt_price(r["PRIX_MEDIAN"]),
        sort_key=lambda r: r["PRIX_MEDIAN"],
        align=ALIGN_RIGHT,
    ),
    ColumnSpec(
        "Motif de l'anomalie", 215,
        display=lambda r: r["MOTIF_SUSPECT"],
        sort_key=lambda r: r["MOTIF_SUSPECT"].lower(),
        fg=lambda _r: DANGER,
    ),
    ColumnSpec(
        "Code", 80,
        display=lambda r: r["CODE_PRODUIT"],
        sort_key=lambda r: r["CODE_PRODUIT"],
        default_visible=False,
    ),
]


class TabAlerts(QWidget):
    """Onglet des alertes avec deux vues dédiées : Hausses fournisseurs et Anomalies de saisie."""

    product_selected = pyqtSignal(str)
    threshold_changed = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hausses_all: list[dict[str, Any]] = []
        self._suspects_all: list[dict[str, Any]] = []
        self._hausses_filtered: list[dict[str, Any]] = []
        self._suspects_filtered: list[dict[str, Any]] = []

        self._hausses_model = SpecTableModel(_HAUSSES_COLUMNS, user_role_getter="CODE_PRODUIT", parent=self)
        self._suspects_model = SpecTableModel(_SUSPECTS_COLUMNS, user_role_getter="CODE_PRODUIT", parent=self)
        self._hausses_chooser: ColumnChooser | None = None
        self._suspects_chooser: ColumnChooser | None = None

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
        self.ed_search.setPlaceholderText("Filtrer par produit, code, fournisseur, N° document ou motif...")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(lambda: self._search_timer.start())
        bar.addWidget(self.ed_search, 2)

        bar.addWidget(QLabel("Seuil hausse :"))
        self.spn_seuil = QDoubleSpinBox()
        self.spn_seuil.setRange(0.5, 100.0)
        self.spn_seuil.setDecimals(1)
        self.spn_seuil.setSuffix(" %")
        self.spn_seuil.setValue(float(settings.get("alerts/seuil_hausse", 5.0)))
        self.spn_seuil.valueChanged.connect(lambda: self._seuil_timer.start())
        bar.addWidget(self.spn_seuil)

        hint = QLabel("Double-clic = fiche produit")
        hint.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt;")
        bar.addWidget(hint)
        layout.addLayout(bar)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self.kpi_hausses = KpiCard("Hausses fournisseurs détectées")
        self.kpi_max_hausse = KpiCard("Plus forte hausse")
        self.kpi_suspects = KpiCard("Anomalies / Prix suspects")
        kpi_row.addWidget(self.kpi_hausses)
        kpi_row.addWidget(self.kpi_max_hausse)
        kpi_row.addWidget(self.kpi_suspects)
        layout.addLayout(kpi_row)

        self.sub_tabs = QTabWidget()

        # Sous-vue 1 : Hausses fournisseurs
        h_page = QWidget()
        hl = QVBoxLayout(h_page)
        hl.setContentsMargins(6, 6, 6, 6)
        hl.setSpacing(4)
        h_top = QHBoxLayout()
        h_lbl = QLabel("Comparaison du dernier achat d'un fournisseur à l'achat précédent chez ce même fournisseur")
        h_lbl.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt;")
        h_top.addWidget(h_lbl, 1)
        self.btn_h_cols = QPushButton("Colonnes")
        h_top.addWidget(self.btn_h_cols)
        hl.addLayout(h_top)

        self.tbl_hausses = QTableView()
        setup_spec_table(self.tbl_hausses, self._hausses_model)
        self._hausses_chooser = ColumnChooser(self.btn_h_cols, self.tbl_hausses, _HAUSSES_COLUMNS, "ui/tab_alerts_h_v2")
        self.tbl_hausses.doubleClicked.connect(self._on_double_click)
        hl.addWidget(self.tbl_hausses, 1)
        self.sub_tabs.addTab(h_page, "Hausses fournisseurs (0)")

        # Sous-vue 2 : Anomalies / Prix suspects
        s_page = QWidget()
        sl = QVBoxLayout(s_page)
        sl.setContentsMargins(6, 6, 6, 6)
        sl.setSpacing(4)
        s_top = QHBoxLayout()
        s_lbl = QLabel("Lignes aberrantes (< 1 DA, remise ligne ≥ 50 % ou écart ×5 vs médiane) écartées des comparatifs si l'option du haut est cochée")
        s_lbl.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt;")
        s_top.addWidget(s_lbl, 1)
        self.btn_s_cols = QPushButton("Colonnes")
        s_top.addWidget(self.btn_s_cols)
        sl.addLayout(s_top)

        self.tbl_suspects = QTableView()
        setup_spec_table(self.tbl_suspects, self._suspects_model)
        self._suspects_chooser = ColumnChooser(self.btn_s_cols, self.tbl_suspects, _SUSPECTS_COLUMNS, "ui/tab_alerts_s_v2")
        self.tbl_suspects.doubleClicked.connect(self._on_double_click)
        sl.addWidget(self.tbl_suspects, 1)
        self.sub_tabs.addTab(s_page, "Anomalies / Prix suspects (0)")

        layout.addWidget(self.sub_tabs, 1)

    # ── API publique ──

    def set_data(self, hausses: list[dict[str, Any]], suspects: list[dict[str, Any]]) -> None:
        self._hausses_all = list(hausses)
        self._suspects_all = list(suspects)
        self._apply_filters()

    def sync_threshold_from_settings(self) -> None:
        self.spn_seuil.blockSignals(True)
        self.spn_seuil.setValue(float(settings.get("alerts/seuil_hausse", 5.0)))
        self.spn_seuil.blockSignals(False)

    def get_row_count(self) -> int:
        return self._hausses_model.rowCount() + self._suspects_model.rowCount()

    def get_hausses_rows(self) -> list[dict[str, Any]]:
        return self._hausses_filtered

    def get_suspects_rows(self) -> list[dict[str, Any]]:
        return self._suspects_filtered

    def focus_search(self) -> None:
        self.ed_search.setFocus()
        self.ed_search.selectAll()

    def save_ui_state(self) -> None:
        settings.set("alerts/seuil_hausse", self.spn_seuil.value())
        if self._hausses_chooser is not None:
            self._hausses_chooser.save_state()
        if self._suspects_chooser is not None:
            self._suspects_chooser.save_state()

    def restore_ui_state(self) -> None:
        self.sync_threshold_from_settings()
        if self._hausses_chooser is not None:
            self._hausses_chooser.restore_state()
        if self._suspects_chooser is not None:
            self._suspects_chooser.restore_state()

    # ── Logique interne ──

    def _emit_seuil(self) -> None:
        val = self.spn_seuil.value()
        settings.set("alerts/seuil_hausse", val)
        self.threshold_changed.emit(val)

    def _apply_filters(self) -> None:
        q = self.ed_search.text().strip().lower()

        if q:
            fh = [
                r for r in self._hausses_all
                if q in f"{r['CODE_PRODUIT']} {r['DESIGNATION']} {r['NOM_TIERS']} {r['NUM_DOC']}".lower()
            ]
            fs = [
                r for r in self._suspects_all
                if q in f"{r['CODE_PRODUIT']} {r['DESIGNATION']} {r['NOM_TIERS']} {r['NUM_DOC']} {r['MOTIF_SUSPECT']}".lower()
            ]
        else:
            fh = list(self._hausses_all)
            fs = list(self._suspects_all)

        self._hausses_filtered = fh
        self._suspects_filtered = fs
        self._hausses_model.set_rows(fh)
        self._suspects_model.set_rows(fs)

        self.sub_tabs.setTabText(0, f"Hausses fournisseurs ({fmt_qty(len(fh))})")
        self.sub_tabs.setTabText(1, f"Anomalies / Prix suspects ({fmt_qty(len(fs))})")

        seuil_txt = f"{self.spn_seuil.value():.1f}".replace(".", ",")
        self.kpi_hausses.set_data(
            fmt_qty(len(fh)),
            f"seuil ≥ {seuil_txt} % vs achat précédent",
            WARNING if fh else ACCENT,
        )
        if fh:
            top = max(fh, key=lambda r: r["HAUSSE_PCT"])
            self.kpi_max_hausse.set_data(
                fmt_pct(top["HAUSSE_PCT"], 1, signed=True),
                f"{top['DESIGNATION'][:38]} ({top['NOM_TIERS']})",
                DANGER if top["HAUSSE_PCT"] >= 15.0 else WARNING,
            )
        else:
            self.kpi_max_hausse.set_data("—", "Aucune hausse détectée")
        self.kpi_suspects.set_data(
            fmt_qty(len(fs)),
            "< 1 DA, remise ≥ 50 % ou écart ×5 vs médiane",
            DANGER if fs else ACCENT,
        )

    def _on_double_click(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        code = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if code:
            self.product_selected.emit(code)
