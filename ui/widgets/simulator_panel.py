"""
Sous-panneau réutilisable du Simulateur de quantité (« J'achète N unités reçues »),
extrait de `tab_product.py` pour garder des fichiers courts et lisibles.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from analytics.simulator import simulate_quantity
import settings
from ui.theme import (
    DANGER,
    SUCCESS,
    TEXT_DIM,
    WARNING,
    fmt_amount,
    fmt_date,
    fmt_palier,
    fmt_pct,
    fmt_price,
)
from ui.widgets.table_helpers import (
    ALIGN_CENTER,
    ALIGN_LEFT,
    ALIGN_RIGHT,
    ColumnSpec,
    SpecTableModel,
    setup_spec_table,
)


def _sim_statut(r: dict[str, Any]) -> str:
    if r["ATTEINT"]:
        return f"Palier atteint : {fmt_palier(r['PALIER_QTE'], r['PALIER_UG'])}"
    return (
        f"Palier non atteint (plus petit observé : "
        f"{fmt_palier(r['MIN_PALIER_QTE'], r['MIN_PALIER_UG'])} à {fmt_price(r['MIN_PALIER_PRIX'], with_unit=True)})"
    )


def _sim_ecart(r: dict[str, Any]) -> str:
    if not r["ATTEINT"]:
        return "—"
    if r["RANG"] == 1:
        return "N°1"
    return f"{fmt_amount(r['ECART_DA'], signed=True)} ({fmt_pct(r['ECART_PCT'], 1, signed=True)})"


def _sim_fg(col_key: str):
    def _fn(r: dict[str, Any]) -> str | None:
        if not r["ATTEINT"]:
            return TEXT_DIM
        if r.get("RANG") == 1 and col_key in ("rang", "nom", "pu", "tot", "ecart"):
            return SUCCESS
        if col_key == "ecart":
            fort = float(settings.get("thresholds/surcout_fort_pct", 5.0))
            min_s = float(settings.get("thresholds/surcout_min_pct", 1.0))
            ec = float(r.get("ECART_PCT") or 0.0)
            if ec >= fort:
                return DANGER
            if ec > min_s:
                return WARNING
        return None
    return _fn


_SIM_COLUMNS: list[ColumnSpec] = [
    ColumnSpec(
        "Rang", 52,
        display=lambda r: str(r["RANG"]) if r["ATTEINT"] else "—",
        sort_key=lambda r: r["RANG"] if r["ATTEINT"] else 9999,
        align=ALIGN_CENTER,
        fg=_sim_fg("rang"),
    ),
    ColumnSpec(
        "Fournisseur", 185,
        display=lambda r: r["NOM_TIERS"],
        sort_key=lambda r: r["NOM_TIERS"].lower(),
        align=ALIGN_LEFT,
        fg=_sim_fg("nom"),
        locked=True,
    ),
    ColumnSpec(
        "Condition / Palier (Payée + UG)", 250,
        display=_sim_statut,
        sort_key=lambda r: 0 if r["ATTEINT"] else 1,
        align=ALIGN_LEFT,
        fg=_sim_fg("statut"),
    ),
    ColumnSpec(
        "PU net estimé (DA)", 118,
        display=lambda r: fmt_price(r["PRIX_UNITAIRE"]) if r["ATTEINT"] else "—",
        sort_key=lambda r: r["PRIX_UNITAIRE"] if r["ATTEINT"] else None,
        align=ALIGN_RIGHT,
        fg=_sim_fg("pu"),
    ),
    ColumnSpec(
        "Coût total (DA)", 115,
        display=lambda r: fmt_amount(r["COUT_TOTAL"]) if r["ATTEINT"] else "—",
        sort_key=lambda r: r["COUT_TOTAL"] if r["ATTEINT"] else None,
        align=ALIGN_RIGHT,
        fg=_sim_fg("tot"),
        tooltip=lambda r: f"Exact : {fmt_price(r['COUT_TOTAL'], with_unit=True)}" if r["ATTEINT"] else None,
    ),
    ColumnSpec(
        "Écart vs N°1", 135,
        display=_sim_ecart,
        sort_key=lambda r: r["ECART_DA"] if r["ATTEINT"] else None,
        align=ALIGN_RIGHT,
        fg=_sim_fg("ecart"),
    ),
    ColumnSpec(
        "Date palier", 92,
        display=lambda r: fmt_date(r["PALIER_DATE"] if r["ATTEINT"] else r["MIN_PALIER_DATE"]),
        sort_key=lambda r: (r["PALIER_DATE"] if r["ATTEINT"] else r["MIN_PALIER_DATE"]) or date.min,
        align=ALIGN_CENTER,
        fg=_sim_fg("date"),
    ),
]


class SimulatorPanel(QWidget):
    """Panneau interactif de simulation de prix par quantité souhaitée."""

    add_requested = pyqtSignal(str, int)  # (code_tiers, qty)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._history: list[dict[str, Any]] = []
        self._exclude_suspects: bool = True
        self._sim_rows: list[dict[str, Any]] = []
        self._model = SpecTableModel(
            _SIM_COLUMNS,
            user_role_getter="CODE_TIERS",
            row_bg=lambda r: "#1f3a2e" if r.get("RANG") == 1 else None,
            parent=self,
        )
        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        top = QHBoxLayout()
        top.addWidget(QLabel("Quantité souhaitée (unités reçues) :"))
        self.spn_qty = QSpinBox()
        self.spn_qty.setRange(1, 100000)
        self.spn_qty.setValue(10)
        self.spn_qty.valueChanged.connect(self.recompute)
        top.addWidget(self.spn_qty)

        self.btn_add = QPushButton("+ Ajouter à la liste d'achat")
        self.btn_add.setObjectName("primary")
        self.btn_add.clicked.connect(self.emit_add_to_order)
        top.addWidget(self.btn_add)
        top.addStretch()
        lay.addLayout(top)

        lbl_hyp = QLabel(
            "Estimation fondée sur les paliers (Payées + UG) réellement obtenus dans l'historique — non contractuelle."
        )
        lbl_hyp.setStyleSheet(f"color: {WARNING}; font-size: 8.5pt;")
        lbl_hyp.setWordWrap(True)
        lbl_hyp.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lbl_hyp.setMinimumWidth(120)
        lay.addWidget(lbl_hyp)

        self.table = QTableView()
        setup_spec_table(self.table, self._model)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table, 1)

    def set_history(self, history: list[dict[str, Any]], exclude_suspects: bool) -> None:
        self._history = list(history)
        self._exclude_suspects = exclude_suspects
        self.recompute()

    def recompute(self) -> None:
        qty = self.spn_qty.value()
        self._sim_rows = simulate_quantity(qty, self._history, exclude_suspects=self._exclude_suspects)
        self._model.set_rows(self._sim_rows)

    def get_row_count(self) -> int:
        return self._model.rowCount()

    def emit_add_to_order(self) -> None:
        qty = self.spn_qty.value()
        sel = self.table.selectionModel().selectedRows()
        code_tiers = ""
        if sel:
            code_tiers = sel[0].data(Qt.ItemDataRole.UserRole) or ""
        if not code_tiers and self._sim_rows:
            code_tiers = self._sim_rows[0]["CODE_TIERS"]
        self.add_requested.emit(code_tiers, qty)
