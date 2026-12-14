"""
Onglet 5 — Liste d'achat (préparation de bons de commande par fournisseur).
Persiste automatiquement dans AppData/BestPrice/order_list.json.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from analytics.order_calc import estimate_line_price, suggest_order_quantity
from database.queries import get_purchase_rows
from paths import app_data_dir
import settings
from ui.theme import ACCENT, KpiCard, NumericTableItem, SUCCESS, TEXT_DIM, WARNING, fmt_money, fmt_qty
from workers.query_worker import QueryWorker


def _order_file() -> Path:
    return app_data_dir() / "order_list.json"


class TabOrder(QWidget):
    """Liste d'achat interactive regroupée par fournisseur pour export bon de commande."""

    export_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lines: list[dict[str, Any]] = []
        self._history_by_code: dict[str, list[dict[str, Any]]] = {}
        self._exclude_suspects: bool = True
        self._worker: QueryWorker | None = None
        self._retired_workers: list[QueryWorker] = []
        self._build_ui()
        self._load_persisted()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("Couverture cible :"))
        self.spn_couv = QSpinBox()
        self.spn_couv.setRange(1, 180)
        self.spn_couv.setSuffix(" j")
        self.spn_couv.setValue(int(settings.get("order/couverture_cible", 30)))
        self.spn_couv.valueChanged.connect(lambda v: settings.set("order/couverture_cible", v))
        bar.addWidget(self.spn_couv)

        btn_recalc = QPushButton("Recalculer qtés")
        btn_recalc.clicked.connect(self._recalculate_quantities)
        bar.addWidget(btn_recalc)

        btn_del = QPushButton("Supprimer")
        btn_del.clicked.connect(self._remove_selected)
        bar.addWidget(btn_del)

        btn_clear = QPushButton("Vider")
        btn_clear.clicked.connect(self._clear_all)
        bar.addWidget(btn_clear)

        bar.addStretch()

        btn_exp = QPushButton("Exporter (.xlsx)")
        btn_exp.setObjectName("primary")
        btn_exp.clicked.connect(self.export_requested.emit)
        bar.addWidget(btn_exp)
        layout.addLayout(bar)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self.kpi_items = KpiCard("Articles à commander")
        self.kpi_total = KpiCard("Total commande estimé")
        self.kpi_eco = KpiCard("Économie estimée vs dernier prix")
        kpi_row.addWidget(self.kpi_items)
        kpi_row.addWidget(self.kpi_total)
        kpi_row.addWidget(self.kpi_eco)
        layout.addLayout(kpi_row)

        self.v_split = QSplitter(Qt.Orientation.Vertical)

        cols_l = [
            "Code", "Désignation", "Fournisseur", "Qté à cmd.",
            "PU estimé", "Source prix", "Total ligne", "Stock", "Vente/j", "Couv. (j)",
        ]
        self.tbl_lines = QTableWidget(0, len(cols_l))
        self.tbl_lines.setHorizontalHeaderLabels(cols_l)
        self.tbl_lines.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_lines.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl_lines.setAlternatingRowColors(True)
        self.tbl_lines.verticalHeader().setVisible(False)
        hl = self.tbl_lines.horizontalHeader()
        hl.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for idx, w in enumerate((80, 250, 195, 86, 95, 165, 105, 65, 70, 68)):
            self.tbl_lines.setColumnWidth(idx, w)
        self.v_split.addWidget(self.tbl_lines)

        rec_box = QWidget()
        rb = QVBoxLayout(rec_box)
        rb.setContentsMargins(0, 4, 0, 0)
        lbl_rec = QLabel("Récapitulatif par fournisseur")
        lbl_rec.setStyleSheet("font-weight: 700;")
        rb.addWidget(lbl_rec)

        cols_r = ["Fournisseur", "Nb articles", "Total pièces", "Montant estimé (DA)", "Économie vs dernier prix (DA)"]
        self.tbl_recap = QTableWidget(0, len(cols_r))
        self.tbl_recap.setHorizontalHeaderLabels(cols_r)
        self.tbl_recap.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_recap.setAlternatingRowColors(True)
        self.tbl_recap.verticalHeader().setVisible(False)
        hr = self.tbl_recap.horizontalHeader()
        hr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for idx, w in enumerate((240, 95, 105, 150, 185)):
            self.tbl_recap.setColumnWidth(idx, w)
        rb.addWidget(self.tbl_recap)
        self.v_split.addWidget(rec_box)

        self.v_split.setSizes([380, 200])
        layout.addWidget(self.v_split, 1)

    def sync_couverture_from_settings(self) -> None:
        self.spn_couv.blockSignals(True)
        self.spn_couv.setValue(int(settings.get("order/couverture_cible", 30)))
        self.spn_couv.blockSignals(False)

    def save_ui_state(self) -> None:
        settings.set_bytes("ui/tab_order_vsplit", self.v_split.saveState())

    def restore_ui_state(self) -> None:
        self.sync_couverture_from_settings()
        data = settings.get_bytes("ui/tab_order_vsplit")
        if data is not None:
            self.v_split.restoreState(data)

    def get_export_lines(self) -> list[dict[str, Any]]:
        return [ln for ln in self._lines if ln["QTE_CMD"] > 0]

    # ── Ajout asynchrone de produits ──

    def add_products(
        self,
        items: list[dict[str, Any]],
        d_deb: date,
        d_fin: date,
        include_cf: bool,
        exclude_suspects: bool,
        override_tiers: str = "",
        override_qty: int = 0,
    ) -> None:
        self._exclude_suspects = exclude_suspects
        codes = [it["CODE_PRODUIT"] for it in items if it.get("CODE_PRODUIT")]
        if not codes:
            return

        if self._worker is not None and self._worker.isRunning():
            w = self._worker
            w.requestInterruption()
            try:
                w.finished.disconnect()
                w.error.disconnect()
            except Exception:
                pass
            self._retired_workers.append(w)
            w.finished.connect(lambda: self._retired_workers.remove(w) if w in self._retired_workers else None)

        self._worker = QueryWorker(
            get_purchase_rows, codes, d_deb, d_fin, include_cf, False, parent=self
        )
        self._worker.finished.connect(
            lambda hist: self._on_history_ready(items, hist, override_tiers, override_qty)
        )
        self._worker.error.connect(
            lambda msg: QMessageBox.warning(self, "Liste d'achat", f"Erreur chargement tarifs : {msg}")
        )
        self._worker.start()

    def _on_history_ready(
        self,
        items: list[dict[str, Any]],
        hist_rows: list[dict[str, Any]],
        override_tiers: str,
        override_qty: int,
    ) -> None:
        for h in hist_rows:
            self._history_by_code.setdefault(h["CODE_PRODUIT"], []).append(h)
        # Reconstruire proprement par code pour éviter les doublons
        grouped: dict[str, list[dict[str, Any]]] = {}
        for h in hist_rows:
            grouped.setdefault(h["CODE_PRODUIT"], []).append(h)
        for code, rows in grouped.items():
            self._history_by_code[code] = rows

        couv = self.spn_couv.value()
        existing_map = {ln["CODE_PRODUIT"]: ln for ln in self._lines}

        for it in items:
            code = it["CODE_PRODUIT"]
            h_rows = self._history_by_code.get(code, [])
            suppliers_seen: list[tuple[str, str]] = []
            seen_ids: set[str] = set()
            for r in h_rows:
                if r["CODE_TIERS"] not in seen_ids:
                    seen_ids.add(r["CODE_TIERS"])
                    suppliers_seen.append((r["CODE_TIERS"], r["NOM_TIERS"]))

            if not suppliers_seen and it.get("BEST_PMP_TIERS"):
                suppliers_seen.append((it["BEST_PMP_TIERS"], it["BEST_PMP_NOM"]))

            chosen_tiers = override_tiers or it.get("BEST_PMP_TIERS") or (suppliers_seen[0][0] if suppliers_seen else "")
            chosen_nom = next((n for c, n in suppliers_seen if c == chosen_tiers), it.get("BEST_PMP_NOM", chosen_tiers))

            vente_j = float(it.get("VENTE_JOUR") or 0.0)
            stock = float(it.get("STOCK_ACTUEL") or 0.0)
            stk_min = float(it.get("STOCK_MIN") or 0.0)
            qty = override_qty if override_qty > 0 else suggest_order_quantity(vente_j, stock, couv, stk_min)
            if qty == 0 and override_qty == 0 and len(items) == 1:
                qty = 1

            pu, src = estimate_line_price(
                qty, chosen_tiers, h_rows, float(it.get("BEST_PMP") or 0.0), self._exclude_suspects
            )
            last_prix = float(it.get("LAST_PRIX") or pu)

            line = {
                "CODE_PRODUIT": code,
                "DESIGNATION": it["DESIGNATION"],
                "CODE_BARRE": it.get("CODE_BARRE", ""),
                "SUPPLIERS": suppliers_seen,
                "CODE_TIERS": chosen_tiers,
                "NOM_TIERS": chosen_nom,
                "QTE_CMD": qty,
                "PU_ESTIME": pu,
                "SOURCE_PRIX": src,
                "TOTAL_LIGNE": pu * qty,
                "STOCK_ACTUEL": stock,
                "STOCK_MIN": stk_min,
                "VENTE_JOUR": vente_j,
                "COUVERTURE_J": it.get("COUVERTURE_J"),
                "LAST_PRIX": last_prix,
                "BEST_PMP": float(it.get("BEST_PMP") or pu),
                "ECONOMIE_EST": max(0.0, (last_prix - pu) * qty),
            }
            if code in existing_map:
                idx = self._lines.index(existing_map[code])
                self._lines[idx] = line
            else:
                self._lines.append(line)

        self._render_all()
        self._save_persisted()

    def _recalculate_quantities(self) -> None:
        couv = self.spn_couv.value()
        for ln in self._lines:
            qty = suggest_order_quantity(ln["VENTE_JOUR"], ln["STOCK_ACTUEL"], couv, ln.get("STOCK_MIN", 0.0))
            if qty > 0:
                ln["QTE_CMD"] = qty
                h_rows = self._history_by_code.get(ln["CODE_PRODUIT"], [])
                if h_rows:
                    pu, src = estimate_line_price(qty, ln["CODE_TIERS"], h_rows, ln["BEST_PMP"], self._exclude_suspects)
                    ln["PU_ESTIME"] = pu
                    ln["SOURCE_PRIX"] = src
                ln["TOTAL_LIGNE"] = ln["PU_ESTIME"] * ln["QTE_CMD"]
                ln["ECONOMIE_EST"] = max(0.0, (ln["LAST_PRIX"] - ln["PU_ESTIME"]) * ln["QTE_CMD"])
        self._render_all()
        self._save_persisted()

    def _remove_selected(self) -> None:
        rows = self.tbl_lines.selectionModel().selectedRows()
        if not rows:
            return
        idx = rows[0].row()
        if 0 <= idx < len(self._lines):
            self._lines.pop(idx)
            self._render_all()
            self._save_persisted()

    def _clear_all(self) -> None:
        self._lines.clear()
        self._render_all()
        self._save_persisted()

    def _on_line_supplier_changed(self, row_idx: int, cmb: QComboBox) -> None:
        if not (0 <= row_idx < len(self._lines)):
            return
        ln = self._lines[row_idx]
        ct = cmb.currentData()
        ln["CODE_TIERS"] = ct
        ln["NOM_TIERS"] = cmb.currentText()
        h_rows = self._history_by_code.get(ln["CODE_PRODUIT"], [])
        if h_rows:
            pu, src = estimate_line_price(ln["QTE_CMD"], ct, h_rows, ln["BEST_PMP"], self._exclude_suspects)
            ln["PU_ESTIME"] = pu
            ln["SOURCE_PRIX"] = src
        ln["TOTAL_LIGNE"] = ln["PU_ESTIME"] * ln["QTE_CMD"]
        ln["ECONOMIE_EST"] = max(0.0, (ln["LAST_PRIX"] - ln["PU_ESTIME"]) * ln["QTE_CMD"])
        self._refresh_row_numbers(row_idx)
        self._render_recap_and_kpis()
        self._save_persisted()

    def _on_line_qty_changed(self, row_idx: int, qty: int) -> None:
        if not (0 <= row_idx < len(self._lines)):
            return
        ln = self._lines[row_idx]
        ln["QTE_CMD"] = qty
        h_rows = self._history_by_code.get(ln["CODE_PRODUIT"], [])
        if h_rows:
            pu, src = estimate_line_price(qty, ln["CODE_TIERS"], h_rows, ln["BEST_PMP"], self._exclude_suspects)
            ln["PU_ESTIME"] = pu
            ln["SOURCE_PRIX"] = src
        ln["TOTAL_LIGNE"] = ln["PU_ESTIME"] * qty
        ln["ECONOMIE_EST"] = max(0.0, (ln["LAST_PRIX"] - ln["PU_ESTIME"]) * qty)
        self._refresh_row_numbers(row_idx)
        self._render_recap_and_kpis()
        self._save_persisted()

    def _refresh_row_numbers(self, r: int) -> None:
        ln = self._lines[r]
        self.tbl_lines.item(r, 4).setText(fmt_money(ln["PU_ESTIME"]))
        self.tbl_lines.item(r, 5).setText(ln["SOURCE_PRIX"])
        self.tbl_lines.item(r, 6).setText(fmt_money(ln["TOTAL_LIGNE"]))

    def _render_all(self) -> None:
        self.tbl_lines.setRowCount(len(self._lines))
        for r, ln in enumerate(self._lines):
            self.tbl_lines.setItem(r, 0, NumericTableItem(ln["CODE_PRODUIT"], ln["CODE_PRODUIT"]))
            self.tbl_lines.setItem(r, 1, NumericTableItem(ln["DESIGNATION"], ln["DESIGNATION"].lower()))

            cmb = QComboBox()
            for ct, nom in ln.get("SUPPLIERS", []):
                cmb.addItem(nom, ct)
            idx = cmb.findData(ln["CODE_TIERS"])
            if idx >= 0:
                cmb.setCurrentIndex(idx)
            elif ln["CODE_TIERS"]:
                cmb.addItem(ln["NOM_TIERS"], ln["CODE_TIERS"])
                cmb.setCurrentIndex(cmb.count() - 1)
            cmb.currentIndexChanged.connect(lambda _i, row=r, w=cmb: self._on_line_supplier_changed(row, w))
            self.tbl_lines.setCellWidget(r, 2, cmb)

            spn = QSpinBox()
            spn.setRange(0, 100000)
            spn.setValue(int(ln["QTE_CMD"]))
            spn.valueChanged.connect(lambda val, row=r: self._on_line_qty_changed(row, val))
            self.tbl_lines.setCellWidget(r, 3, spn)

            self.tbl_lines.setItem(r, 4, NumericTableItem(fmt_money(ln["PU_ESTIME"]), ln["PU_ESTIME"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            self.tbl_lines.setItem(r, 5, NumericTableItem(ln["SOURCE_PRIX"], ln["SOURCE_PRIX"]))
            self.tbl_lines.setItem(r, 6, NumericTableItem(fmt_money(ln["TOTAL_LIGNE"]), ln["TOTAL_LIGNE"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            self.tbl_lines.setItem(r, 7, NumericTableItem(fmt_qty(ln["STOCK_ACTUEL"]), ln["STOCK_ACTUEL"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            self.tbl_lines.setItem(r, 8, NumericTableItem(f"{ln['VENTE_JOUR']:.2f}", ln["VENTE_JOUR"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            cov = ln.get("COUVERTURE_J")
            self.tbl_lines.setItem(r, 9, NumericTableItem(f"{cov:.0f}" if cov is not None else "—", cov if cov is not None else 9e9, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))

        self._render_recap_and_kpis()

    def _render_recap_and_kpis(self) -> None:
        actives = [ln for ln in self._lines if ln["QTE_CMD"] > 0]
        tot_cmd = sum(ln["TOTAL_LIGNE"] for ln in actives)
        tot_eco = sum(ln["ECONOMIE_EST"] for ln in actives)

        groups: dict[str, dict[str, Any]] = {}
        for ln in actives:
            nom = ln["NOM_TIERS"] or ln["CODE_TIERS"]
            g = groups.setdefault(nom, {"nb": 0, "qte": 0, "mt": 0.0, "eco": 0.0})
            g["nb"] += 1
            g["qte"] += ln["QTE_CMD"]
            g["mt"] += ln["TOTAL_LIGNE"]
            g["eco"] += ln["ECONOMIE_EST"]

        self.kpi_items.set_data(str(len(actives)), f"{len(groups)} fournisseur(s)", ACCENT)
        self.kpi_total.set_data(fmt_money(tot_cmd), f"{sum(ln['QTE_CMD'] for ln in actives)} pièces", ACCENT)
        self.kpi_eco.set_data(fmt_money(tot_eco), "économie estimée vs dernier prix", SUCCESS if tot_eco > 0 else TEXT_DIM)

        ordered = sorted(groups.items(), key=lambda kv: kv[1]["mt"], reverse=True)
        self.tbl_recap.setRowCount(len(ordered))
        for r, (nom, g) in enumerate(ordered):
            self.tbl_recap.setItem(r, 0, NumericTableItem(nom, nom.lower()))
            self.tbl_recap.setItem(r, 1, NumericTableItem(str(g["nb"]), g["nb"], Qt.AlignmentFlag.AlignCenter))
            self.tbl_recap.setItem(r, 2, NumericTableItem(str(g["qte"]), g["qte"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            self.tbl_recap.setItem(r, 3, NumericTableItem(fmt_money(g["mt"]), g["mt"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            self.tbl_recap.setItem(r, 4, NumericTableItem(fmt_money(g["eco"]), g["eco"], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))

    # ── Persistance JSON AppData ──

    def _save_persisted(self) -> None:
        try:
            _order_file().write_text(json.dumps(self._lines, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _load_persisted(self) -> None:
        try:
            f = _order_file()
            if f.exists():
                data = json.loads(f.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    self._lines = data
                    self._render_all()
        except Exception:
            self._lines = []

    def cleanup(self) -> None:
        for w in [self._worker, *self._retired_workers]:
            if w is not None and w.isRunning():
                w.requestInterruption()
                w.wait(1500)
