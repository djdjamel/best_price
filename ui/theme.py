"""
Thème sombre global, widgets partagés (KpiCard, NumericTableItem) et dialogue BDD.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QTableWidgetItem,
    QVBoxLayout,
)

from database.connection import get_active_config, set_active_config, test_connection

BG_MAIN = "#1e1e2e"
BG_CARD = "#2a2a3e"
BG_INPUT = "#313145"
BG_ALT = "#242436"
ACCENT = "#7c6af7"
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


def fmt_money(val: float | None, suffix: str = " DA") -> str:
    if val is None:
        return "—"
    return f"{val:,.2f}{suffix}".replace(",", " ")


def fmt_qty(val: float | None) -> str:
    if val is None:
        return "—"
    return f"{val:,.2f}".rstrip("0").rstrip(".").replace(",", " ") if val % 1 else f"{int(val):,}".replace(",", " ")


def fmt_date(val: date | datetime | None) -> str:
    if val is None:
        return "—"
    return val.strftime("%d/%m/%Y")


def fmt_palier(qte: float | None, ug: float | None) -> str:
    if qte is None:
        return "—"
    if ug and ug > 0:
        return f"{fmt_qty(qte)} (dont {fmt_qty(ug)} UG)"
    return fmt_qty(qte)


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

    def set_data(self, value: str, sub: str = "", color: str = TEXT_MAIN) -> None:
        self.lbl_value.setText(value)
        self.lbl_value.setStyleSheet(f"color: {color}; font-size: 13pt; font-weight: 700; background: transparent;")
        self.lbl_sub.setText(sub)


class DbConfigDialog(QDialog):
    """Dialogue de visualisation / modification des paramètres SQL Server."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Configuration SQL Server — BestPrice")
        self.setMinimumWidth(440)
        cfg = get_active_config()

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        self.ed_server = QLineEdit(cfg.get("resolved_server") or cfg.get("server", ""))
        self.ed_db = QLineEdit(cfg.get("database", ""))
        self.ed_user = QLineEdit(cfg.get("username", ""))
        self.ed_pwd = QLineEdit(cfg.get("password", ""))
        self.ed_pwd.setEchoMode(QLineEdit.EchoMode.Password)

        form.addRow("Serveur SQL :", self.ed_server)
        form.addRow("Base de données :", self.ed_db)
        form.addRow("Utilisateur :", self.ed_user)
        form.addRow("Mot de passe :", self.ed_pwd)
        layout.addLayout(form)

        if cfg.get("is_fallback"):
            note = QLabel(
                f"Note : bdd2.txt indique '{cfg.get('server')}' (injoignable) ; "
                f"repli actif sur '{cfg.get('resolved_server')}'."
            )
            note.setWordWrap(True)
            note.setStyleSheet(f"color: {WARNING}; font-size: 8.5pt;")
            layout.addWidget(note)

        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        layout.addWidget(self.lbl_status)

        btn_row = QHBoxLayout()
        self.btn_test = QPushButton("Tester la connexion")
        self.btn_test.clicked.connect(self._on_test)
        btn_row.addWidget(self.btn_test)
        btn_row.addStretch()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        btn_row.addWidget(buttons)
        layout.addLayout(btn_row)

    def _on_test(self) -> None:
        ok, msg = test_connection(
            self.ed_server.text(),
            self.ed_db.text(),
            self.ed_user.text(),
            self.ed_pwd.text(),
        )
        color = SUCCESS if ok else DANGER
        self.lbl_status.setStyleSheet(f"color: {color};")
        self.lbl_status.setText(msg)

    def _on_accept(self) -> None:
        set_active_config({
            "server": self.ed_server.text(),
            "database": self.ed_db.text(),
            "username": self.ed_user.text(),
            "password": self.ed_pwd.text(),
        })
        self.accept()
