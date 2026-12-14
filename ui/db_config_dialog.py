"""
Dialogue dédié à la visualisation et modification des paramètres SQL Server.
"""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from database.connection import get_active_config, set_active_config, test_connection
from ui.theme import DANGER, SUCCESS, WARNING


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
