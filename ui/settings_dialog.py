"""
Dialogue de configuration des paramètres métier :
- Poids du score fournisseur (total 100 %)
- Seuils des composantes du score
- Seuils visuels & d'interprétation (surcoût, couverture, péremption, régularité prix)
- Seuil d'alerte hausse de prix (%) et couverture cible (jours)
"""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

import settings
from ui.theme import DANGER, SUCCESS


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Paramètres Score, Seuils & Décision — BestPrice")
        self.setMinimumWidth(520)
        self._build_ui()
        self._load_values()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        cols = QHBoxLayout()
        cols.setSpacing(10)

        # Colonne gauche : Score fournisseur (poids + normalisation)
        left_col = QVBoxLayout()
        grp_w = QGroupBox("Pondération du score fournisseur (somme = 100 %)")
        fw = QFormLayout(grp_w)
        self.spn_w_prix = self._mk_int_spin(0, 100, " %")
        self.spn_w_per = self._mk_int_spin(0, 100, " %")
        self.spn_w_ug = self._mk_int_spin(0, 100, " %")
        self.spn_w_reg = self._mk_int_spin(0, 100, " %")
        self.spn_w_stab = self._mk_int_spin(0, 100, " %")
        for s in (self.spn_w_prix, self.spn_w_per, self.spn_w_ug, self.spn_w_reg, self.spn_w_stab):
            s.valueChanged.connect(self._update_sum_label)

        fw.addRow("Prix (écart au meilleur prix moy.) :", self.spn_w_prix)
        fw.addRow("Péremption moyenne :", self.spn_w_per)
        fw.addRow("Bonus UG moyen :", self.spn_w_ug)
        fw.addRow("Régularité (mois actifs / récence) :", self.spn_w_reg)
        fw.addRow("Régularité des prix (CV) :", self.spn_w_stab)
        self.lbl_sum = QLabel("Total : 100 %")
        fw.addRow("", self.lbl_sum)
        left_col.addWidget(grp_w)

        grp_s = QGroupBox("Seuils de calcul du score (0 – 100)")
        fs = QFormLayout(grp_s)
        self.spn_prix_max = self._mk_dbl_spin(1.0, 200.0, 1, " %")
        self.spn_per_min = self._mk_dbl_spin(0.0, 36.0, 1, " mois")
        self.spn_per_max = self._mk_dbl_spin(1.0, 60.0, 1, " mois")
        self.spn_ug_full = self._mk_dbl_spin(1.0, 100.0, 1, " %")
        self.spn_cv_max = self._mk_dbl_spin(1.0, 100.0, 1, " %")
        fs.addRow("Écart de prix donnant 0 :", self.spn_prix_max)
        fs.addRow("Péremption donnant 0 :", self.spn_per_min)
        fs.addRow("Péremption donnant 100 :", self.spn_per_max)
        fs.addRow("Taux UG donnant 100 :", self.spn_ug_full)
        fs.addRow("Variation CV donnant 0 :", self.spn_cv_max)
        left_col.addWidget(grp_s)
        cols.addLayout(left_col, 1)

        # Colonne droite : Alertes, Seuils visuels & Liste d'achat
        right_col = QVBoxLayout()
        grp_t = QGroupBox("Seuils d'affichage & d'interprétation")
        ft = QFormLayout(grp_t)
        self.spn_surcout_min = self._mk_dbl_spin(0.1, 50.0, 1, " %")
        self.spn_surcout_fort = self._mk_dbl_spin(0.5, 100.0, 1, " %")
        self.spn_couv_alerte = self._mk_dbl_spin(1.0, 120.0, 0, " j")
        self.spn_per_alerte = self._mk_dbl_spin(1.0, 36.0, 1, " mois")
        self.spn_cv_stable = self._mk_dbl_spin(0.5, 50.0, 1, " %")
        self.spn_cv_variable = self._mk_dbl_spin(1.0, 100.0, 1, " %")
        ft.addRow("Seuil de surcoût (orange) :", self.spn_surcout_min)
        ft.addRow("Seuil de surcoût fort (rouge) :", self.spn_surcout_fort)
        ft.addRow("Alerte couverture stock < :", self.spn_couv_alerte)
        ft.addRow("Alerte péremption courte < :", self.spn_per_alerte)
        ft.addRow("Prix « Stable » si CV ≤ :", self.spn_cv_stable)
        ft.addRow("Prix « Variable » si CV ≤ :", self.spn_cv_variable)
        right_col.addWidget(grp_t)

        grp_m = QGroupBox("Alertes hausses & Liste d'achat")
        fm = QFormLayout(grp_m)
        self.spn_hausse = self._mk_dbl_spin(0.5, 100.0, 1, " %")
        self.spn_couv = self._mk_int_spin(1, 180, " jours")
        fm.addRow("Seuil alerte hausse de prix :", self.spn_hausse)
        fm.addRow("Couverture cible par défaut :", self.spn_couv)
        right_col.addWidget(grp_m)
        right_col.addStretch()
        cols.addLayout(right_col, 1)

        root.addLayout(cols)

        btn_row = QHBoxLayout()
        btn_reset = QPushButton("Réinitialiser par défaut")
        btn_reset.clicked.connect(self._on_reset)
        btn_row.addWidget(btn_reset)
        btn_row.addStretch()
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        btn_row.addWidget(buttons)
        root.addLayout(btn_row)

    @staticmethod
    def _mk_int_spin(mn: int, mx: int, suffix: str) -> QSpinBox:
        sp = QSpinBox()
        sp.setRange(mn, mx)
        sp.setSuffix(suffix)
        return sp

    @staticmethod
    def _mk_dbl_spin(mn: float, mx: float, dec: int, suffix: str) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setRange(mn, mx)
        sp.setDecimals(dec)
        sp.setSuffix(suffix)
        return sp

    def _load_values(self, defaults_only: bool = False) -> None:
        g = (lambda k: settings.DEFAULTS[k]) if defaults_only else settings.get
        self.spn_w_prix.setValue(int(g("score/w_prix")))
        self.spn_w_per.setValue(int(g("score/w_per")))
        self.spn_w_ug.setValue(int(g("score/w_ug")))
        self.spn_w_reg.setValue(int(g("score/w_reg")))
        self.spn_w_stab.setValue(int(g("score/w_stab")))
        self.spn_prix_max.setValue(float(g("score/prix_max")))
        self.spn_per_min.setValue(float(g("score/per_min")))
        self.spn_per_max.setValue(float(g("score/per_max")))
        self.spn_ug_full.setValue(float(g("score/ug_full")))
        self.spn_cv_max.setValue(float(g("score/cv_max")))
        self.spn_surcout_min.setValue(float(g("thresholds/surcout_min_pct")))
        self.spn_surcout_fort.setValue(float(g("thresholds/surcout_fort_pct")))
        self.spn_couv_alerte.setValue(float(g("thresholds/couverture_alerte_j")))
        self.spn_per_alerte.setValue(float(g("thresholds/peremption_alerte_mois")))
        self.spn_cv_stable.setValue(float(g("thresholds/cv_stable_pct")))
        self.spn_cv_variable.setValue(float(g("thresholds/cv_variable_pct")))
        self.spn_hausse.setValue(float(g("alerts/seuil_hausse")))
        self.spn_couv.setValue(int(g("order/couverture_cible")))
        self._update_sum_label()

    def _weight_sum(self) -> int:
        return (
            self.spn_w_prix.value()
            + self.spn_w_per.value()
            + self.spn_w_ug.value()
            + self.spn_w_reg.value()
            + self.spn_w_stab.value()
        )

    def _update_sum_label(self) -> None:
        tot = self._weight_sum()
        color = SUCCESS if tot == 100 else DANGER
        self.lbl_sum.setStyleSheet(f"color: {color}; font-weight: 700;")
        self.lbl_sum.setText(f"Total des poids : {tot} %" + ("" if tot == 100 else " (doit faire 100 %)"))

    def _on_reset(self) -> None:
        self._load_values(defaults_only=True)

    def _on_accept(self) -> None:
        if self._weight_sum() != 100:
            QMessageBox.warning(self, "Pondération invalide", "La somme des 5 poids doit être égale à 100 %.")
            return
        if self.spn_per_max.value() <= self.spn_per_min.value():
            QMessageBox.warning(self, "Seuils péremption invalides", "La péremption max doit être supérieure à la péremption min.")
            return
        if self.spn_surcout_fort.value() <= self.spn_surcout_min.value():
            QMessageBox.warning(self, "Seuils surcoût invalides", "Le seuil de surcoût fort doit être supérieur au seuil de surcoût.")
            return
        if self.spn_cv_variable.value() <= self.spn_cv_stable.value():
            QMessageBox.warning(self, "Seuils CV invalides", "Le seuil CV « Variable » doit être supérieur au seuil « Stable ».")
            return

        settings.set("score/w_prix", self.spn_w_prix.value())
        settings.set("score/w_per", self.spn_w_per.value())
        settings.set("score/w_ug", self.spn_w_ug.value())
        settings.set("score/w_reg", self.spn_w_reg.value())
        settings.set("score/w_stab", self.spn_w_stab.value())
        settings.set("score/prix_max", self.spn_prix_max.value())
        settings.set("score/per_min", self.spn_per_min.value())
        settings.set("score/per_max", self.spn_per_max.value())
        settings.set("score/ug_full", self.spn_ug_full.value())
        settings.set("score/cv_max", self.spn_cv_max.value())
        settings.set("thresholds/surcout_min_pct", self.spn_surcout_min.value())
        settings.set("thresholds/surcout_fort_pct", self.spn_surcout_fort.value())
        settings.set("thresholds/couverture_alerte_j", self.spn_couv_alerte.value())
        settings.set("thresholds/peremption_alerte_mois", self.spn_per_alerte.value())
        settings.set("thresholds/cv_stable_pct", self.spn_cv_stable.value())
        settings.set("thresholds/cv_variable_pct", self.spn_cv_variable.value())
        settings.set("alerts/seuil_hausse", self.spn_hausse.value())
        settings.set("order/couverture_cible", self.spn_couv.value())
        self.accept()
