"""
Chemins de l'application (compatibles exécution Python et exécutable PyInstaller).
Aucun import Qt ici : ce module est utilisable par la couche base de données.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Dossier de l'application (exécutable ou dossier best_price)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def app_data_dir() -> Path:
    """Dossier utilisateur inscriptible (préférences, cache de connexion, liste d'achat)."""
    override = os.environ.get("BESTPRICE_DATA_DIR")
    base = Path(override) if override else Path(os.environ.get("APPDATA") or Path.home()) / "BestPrice"
    base.mkdir(parents=True, exist_ok=True)
    return base


def find_bdd2() -> Path | None:
    """
    Cherche bdd2.txt dans l'ordre :
    1. variable d'environnement BESTPRICE_BDD2
    2. à côté de l'exécutable / du dossier best_price
    3. dossier parent (projet confuser)
    4. dossier de travail courant
    """
    candidates: list[Path] = []
    env = os.environ.get("BESTPRICE_BDD2")
    if env:
        candidates.append(Path(env))
    base = app_dir()
    candidates += [
        base / "bdd2.txt",
        base.parent / "bdd2.txt",
        base.parent.parent / "bdd2.txt",
        base.parent.parent.parent / "bdd2.txt",
        Path.cwd() / "bdd2.txt",
        Path.cwd().parent / "bdd2.txt",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None
