"""
Préférences utilisateur persistantes (QSettings, format INI dans le dossier AppData).
"""
from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QByteArray, QSettings

from paths import app_data_dir

DEFAULTS: dict[str, Any] = {
    # Barre commune
    "period_months": 12,           # 6 / 12 / 24 / 0 (tout) / -1 (personnalisée)
    "period_date_debut": "",
    "period_date_fin": "",
    "include_cf": False,
    "exclude_suspects": True,
    # Onglet Synthèse
    "global/only_multi": True,
    "global/only_surcout": False,
    # Onglet Alertes
    "alerts/seuil_hausse": 5.0,
    # Liste d'achat
    "order/couverture_cible": 30,
    # Score fournisseur : poids
    "score/w_prix": 50,
    "score/w_per": 20,
    "score/w_ug": 10,
    "score/w_reg": 10,
    "score/w_stab": 10,
    # Score fournisseur : seuils
    "score/prix_max": 20.0,        # écart (%) au meilleur PMP donnant un score prix de 0
    "score/per_min": 6.0,          # mois : en dessous => 0
    "score/per_max": 12.0,         # mois : au dessus => 100
    "score/ug_full": 10.0,         # % d'UG donnant 100
    "score/cv_max": 15.0,          # coefficient de variation (%) donnant un score stabilité de 0
}


def _qs() -> QSettings:
    return QSettings(str(app_data_dir() / "settings.ini"), QSettings.Format.IniFormat)


def get(key: str, default: Any = None) -> Any:
    """Lit une préférence typée selon la valeur par défaut déclarée."""
    if default is None:
        default = DEFAULTS.get(key)
    qs = _qs()
    if default is None:
        return qs.value(key)
    return qs.value(key, default, type=type(default))


def set(key: str, value: Any) -> None:  # noqa: A001 (nom volontaire)
    qs = _qs()
    qs.setValue(key, value)
    qs.sync()


def get_bytes(key: str) -> QByteArray | None:
    val = _qs().value(key)
    return val if isinstance(val, QByteArray) and not val.isEmpty() else None


def set_bytes(key: str, value: QByteArray) -> None:
    qs = _qs()
    qs.setValue(key, value)
    qs.sync()


def reset_all() -> None:
    qs = _qs()
    qs.clear()
    qs.sync()
