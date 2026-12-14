"""
Thème sombre global, palette, widgets graphiques partagés (KpiCard, NumericTableItem)
et formateurs numériques français orientés officine (prix unitaires, montants, paliers UG, stabilité, marges PPA).
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFrame,
    QLabel,
    QSizePolicy,
    QTableWidgetItem,
    QVBoxLayout,
)

import settings

BG_MAIN = "#1e1e2e"
BG_CARD = "#2a2a3e"
BG_INPUT = "#313145"
BG_ALT = "#242436"
ACCENT = "#7c6af7"
INFO = "#4cc9f0"
TEXT_MAIN = "#e6e6fa"
TEXT_DIM = "#9898b8"
BORDER = "#3a3a55"
SUCCESS = "#6bcb77"
WARNING = "#f7c76a"
DANGER = "#f77f6a"

QSS = f"""
QWidget {{
    background-color: {BG_MAIN};
    color: {TEXT_MAIN};
    font-family: "Segoe UI";
    font-size: 9.5pt;
}}
QMainWindow, QDialog {{
    background-color: {BG_MAIN};
}}
QFrame#card {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QFrame#subbar {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QFrame#toolbar {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QLineEdit, QComboBox, QDateEdit, QSpinBox, QDoubleSpinBox {{
    background-color: {BG_INPUT};
    color: {TEXT_MAIN};
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 5px 8px;
}}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {ACCENT};
}}
QGroupBox {{
    border: 1px solid {BORDER};
    border-radius: 6px;
    margin-top: 8px;
    padding-top: 10px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: {TEXT_DIM};
}}
QPushButton {{
    background-color: {BG_INPUT};
    color: {TEXT_MAIN};
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 6px 12px;
    font-weight: 600;
}}
QPushButton:hover {{
    border-color: {ACCENT};
    background-color: #3a3a54;
}}
QPushButton#primary {{
    background-color: {ACCENT};
    color: #ffffff;
    border: none;
}}
QPushButton#primary:hover {{
    background-color: #8d7df9;
}}
QMenu {{
    background-color: {BG_CARD};
    color: {TEXT_MAIN};
    border: 1px solid {BORDER};
    padding: 4px;
}}
QMenu::item {{
    padding: 5px 22px 5px 24px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: #3a3a54;
}}
QTabWidget::pane {{
    border: 1px solid {BORDER};
    border-radius: 6px;
    background-color: {BG_MAIN};
}}
QTabBar::tab {{
    background-color: {BG_CARD};
    color: {TEXT_DIM};
    padding: 8px 18px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 600;
}}
QTabBar::tab:selected {{
    background-color: {ACCENT};
    color: #ffffff;
}}
QTableWidget, QTableView {{
    background-color: {BG_CARD};
    alternate-background-color: {BG_ALT};
    gridline-color: {BORDER};
    border: 1px solid {BORDER};
    border-radius: 6px;
    selection-background-color: #3f3b6c;
    selection-color: #ffffff;
}}
QHeaderView::section {{
    background-color: {BG_INPUT};
    color: {TEXT_MAIN};
    padding: 6px 8px;
    border: none;
    border-right: 1px solid {BORDER};
    border-bottom: 1px solid {BORDER};
    font-weight: 600;
}}
QCheckBox {{
    spacing: 6px;
}}
"""


def _fr_number(val: float, decimals: int, signed: bool = False) -> str:
    fmt = f"{val:+,.{decimals}f}" if signed else f"{val:,.{decimals}f}"
    return fmt.replace(",", " ").replace(".", ",")


def fmt_price(val: float | None, signed: bool = False, with_unit: bool = False) -> str:
    """Prix unitaire (ou petit écart unitaire) : toujours 2 décimales, virgule française, sans 'DA' par défaut."""
    if val is None:
        return "—"
    suffix = " DA" if with_unit else ""
    return f"{_fr_number(val, 2, signed=signed)}{suffix}"


def fmt_amount(val: float | None, signed: bool = False, with_unit: bool = False) -> str:
    """
    Montant agrégé (total commande, CA fournisseur, économie potentielle) :
    - 0 décimale à partir de 1 000 DA ou lorsque les centimes sont nuls (évite le bruit visuel ',00')
    - 2 décimales sous 1 000 DA s'il y a des centimes non nuls.
    """
    if val is None:
        return "—"
    has_cents = abs(val - round(val)) >= 0.005
    decimals = 0 if (abs(val) >= 1000.0 or not has_cents) else 2
    v = round(val) if decimals == 0 else val
    suffix = " DA" if with_unit else ""
    return f"{_fr_number(float(v), decimals, signed=signed)}{suffix}"


def fmt_money(val: float | None, suffix: str = " DA") -> str:
    """Raccourci pour cartes KPI et info-bulles avec devise explicite."""
    if val is None:
        return "—"
    return f"{_fr_number(val, 2)}{suffix}"


def fmt_pct(val: float | None, decimals: int = 1, signed: bool = False) -> str:
    """Pourcentage formaté en français (ex: '12,4 %' ou '+5,2 %')."""
    if val is None:
        return "—"
    return f"{_fr_number(val, decimals, signed=signed)} %"


def fmt_qty(val: float | None) -> str:
    """Quantité entière sans décimale inutile, ou jusqu'à 2 décimales avec virgule."""
    if val is None:
        return "—"
    if abs(val - round(val)) < 1e-6:
        return f"{int(round(val)):,}".replace(",", " ")
    s = f"{val:,.2f}".rstrip("0").rstrip(".")
    return s.replace(",", " ").replace(".", ",")


def fmt_date(val: date | datetime | None) -> str:
    if val is None:
        return "—"
    return val.strftime("%d/%m/%Y")


def fmt_palier(qte_totale: float | None, ug: float | None) -> str:
    """
    Notation commerciale d'officine : 'Payées + Gratuites UG' (ex: '10 + 2 UG').
    Dans XpertPharm5, qte_totale = payées + ug.
    """
    if qte_totale is None:
        return "—"
    ug_v = ug or 0.0
    if ug_v > 0:
        payee = max(0.0, qte_totale - ug_v)
        if payee > 0:
            return f"{fmt_qty(payee)} + {fmt_qty(ug_v)} UG"
        return f"{fmt_qty(ug_v)} UG"
    return fmt_qty(qte_totale)


def fmt_palier_tooltip(qte_totale: float | None, ug: float | None) -> str:
    """Explication complète d'un palier au survol."""
    if qte_totale is None:
        return ""
    ug_v = ug or 0.0
    payee = max(0.0, qte_totale - ug_v)
    if ug_v > 0:
        return f"{fmt_qty(payee)} payée(s) + {fmt_qty(ug_v)} gratuite(s) UG = {fmt_qty(qte_totale)} reçue(s)"
    return f"{fmt_qty(qte_totale)} payée(s) (sans bonus UG)"


def fmt_stability(cv_pct: float | None) -> tuple[str, str, str]:
    """
    Traduit le coefficient de variation statistique (CV %) en libellé métier lisible.
    Retourne (texte_affiché, couleur_hex, info_bulle).
    """
    if cv_pct is None:
        return ("—", TEXT_DIM, "Non calculable (moins de 2 achats répétés sur un même produit)")
    seuil_stable = float(settings.get("thresholds/cv_stable_pct", 5.0))
    seuil_var = float(settings.get("thresholds/cv_variable_pct", 12.0))
    cv_txt = fmt_pct(cv_pct, 1)
    if cv_pct <= seuil_stable:
        return ("Stable", SUCCESS, f"Prix réguliers (variation CV = {cv_txt} ≤ {fmt_pct(seuil_stable, 1)})")
    if cv_pct <= seuil_var:
        return ("Variable", WARNING, f"Variation modérée des prix (CV = {cv_txt})")
    return ("Instable", DANGER, f"Forte variation des prix (CV = {cv_txt} > {fmt_pct(seuil_var, 1)})")


def fmt_marge_ppa(marge_pct: float | None, ppa: float | None = None) -> tuple[str, str]:
    """
    Affichage unifié de la Marge / PPA (%) = (PPA - Prix net) / PPA.
    Gère proprement les produits parapharmacie / hors PPA (PPA <= 0).
    """
    if marge_pct is None or (ppa is not None and ppa <= 0.0):
        return ("—", "Hors PPA / PPA non renseigné (0 DA)")
    ppa_info = f" (dernier PPA : {fmt_price(ppa, with_unit=True)})" if ppa and ppa > 0 else ""
    return (fmt_pct(marge_pct, 1), f"Marge sur PPA = (PPA − Prix net) / PPA{ppa_info}")


class NumericTableItem(QTableWidgetItem):
    """QTableWidgetItem qui trie par une clé numérique/date dédiée plutôt qu'alphabétiquement."""

    def __init__(self, text: str, sort_key: Any = None, align: Qt.AlignmentFlag | None = None):
        super().__init__(text)
        self._sort_key = sort_key if sort_key is not None else text
        if align is not None:
            self.setTextAlignment(align)
        self.setFlags(self.flags() & ~Qt.ItemFlag.ItemIsEditable)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, NumericTableItem):
            k1 = self._sort_key
            k2 = other._sort_key
            if k1 is None and k2 is None:
                return False
            if k1 is None:
                return True
            if k2 is None:
                return False
            try:
                return k1 < k2
            except TypeError:
                return str(k1) < str(k2)
        return super().__lt__(other)


class KpiCard(QFrame):
    """Carte KPI compacte (titre, valeur principale, sous-texte)."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(3)

        self.lbl_title = QLabel(title)
        self.lbl_title.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt; font-weight: 600; background: transparent;")
        self.lbl_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_title.setMinimumWidth(60)
        self.lbl_value = QLabel("—")
        self.lbl_value.setStyleSheet(f"color: {TEXT_MAIN}; font-size: 13pt; font-weight: 700; background: transparent;")
        self.lbl_value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_value.setMinimumWidth(60)
        self.lbl_sub = QLabel("")
        self.lbl_sub.setStyleSheet(f"color: {TEXT_DIM}; font-size: 8.5pt; background: transparent;")
        self.lbl_sub.setWordWrap(True)
        self.lbl_sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_sub.setMinimumWidth(60)

        layout.addWidget(self.lbl_title)
        layout.addWidget(self.lbl_value)
        layout.addWidget(self.lbl_sub)

    def set_data(self, value: str, sub: str = "", color: str = TEXT_MAIN, tooltip: str = "") -> None:
        self.lbl_value.setText(value)
        self.lbl_value.setStyleSheet(f"color: {color}; font-size: 13pt; font-weight: 700; background: transparent;")
        self.lbl_sub.setText(sub)
        self.setToolTip(tooltip)
