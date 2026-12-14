"""
Préférences utilisateur persistantes (QSettings, format INI dans le dossier AppData).
Centralise également tous les seuils métier et d'affichage de BestPrice.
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
    "global/surcout_mode": "all",  # "all" | "any" | "direct"
    "global/min_achats": 1,
    "global/only_vendu": False,
    # Onglet Alertes
    "alerts/seuil_hausse": 5.0,
    # Liste d'achat
    "order/couverture_cible": 30,
    # Seuils visuels et d'interprétation métier (auparavant codés en dur)
    "thresholds/surcout_min_pct": 1.0,       # écart (%) à partir duquel un dernier achat est considéré en surcoût
    "thresholds/surcout_fort_pct": 5.0,      # écart (%) déclenchant l'alerte rouge de surcoût fort
    "thresholds/couverture_alerte_j": 15.0,  # couverture stock (jours) sous laquelle l'alerte orange s'affiche
    "thresholds/peremption_alerte_mois": 6.0,  # péremption (mois) sous laquelle l'alerte rouge s'affiche
    "thresholds/cv_stable_pct": 5.0,         # CV (%) max pour qualifier les prix d'un fournisseur de "Stable"
    "thresholds/cv_variable_pct": 12.0,      # CV (%) max pour "Variable" (au-delà => "Instable")
    # Score fournisseur : poids (somme = 100 %)
    "score/w_prix": 50,
    "score/w_per": 20,
    "score/w_ug": 10,
    "score/w_reg": 10,
    "score/w_stab": 10,
    # Score fournisseur : seuils de normalisation 0–100
    "score/prix_max": 20.0,        # écart (%) au meilleur prix moyen donnant un score prix de 0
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
    val = qs.value(key, default)
    if isinstance(default, bool):
        if isinstance(val, bool):
            return val
        return str(val).strip().lower() in ("true", "1", "yes")
    try:
        return type(default)(val)
    except (TypeError, ValueError):
        return default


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
