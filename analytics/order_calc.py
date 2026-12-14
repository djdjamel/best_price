"""
Calculs métier de la liste d'achat (bon de commande).
"""
from __future__ import annotations

import math
from typing import Any

from analytics.simulator import simulate_quantity


def _format_commercial_palier(qte_totale: float, ug: float) -> str:
    if ug > 0:
        payee = max(0.0, qte_totale - ug)
        return f"{payee:g} + {ug:g} UG" if payee > 0 else f"{ug:g} UG"
    return f"{qte_totale:g}"


def suggest_order_quantity(
    vente_jour: float,
    stock_actuel: float,
    couverture_cible: int,
    stock_min: float = 0.0,
) -> int:
    """
    Suggère une quantité entière à commander :
      max(0, ceil(vente_jour * couverture_cible - stock_actuel), ceil(stock_min - stock_actuel) si stock_min > 0).
    """
    besoin_vente = math.ceil(vente_jour * couverture_cible - stock_actuel) if vente_jour > 0 else 0
    besoin_min = math.ceil(stock_min - stock_actuel) if stock_min > 0 else 0
    return max(0, besoin_vente, besoin_min)


def estimate_line_price(
    qty: int,
    code_tiers: str,
    history_rows: list[dict[str, Any]],
    fallback_price: float,
    exclude_suspects: bool = True,
) -> tuple[float, str]:
    """
    Estime le prix unitaire net pour `qty` unités chez `code_tiers` à partir du simulateur de paliers.
    Si aucun palier <= qty n'existe, retombe sur le dernier achat non suspect de ce fournisseur
    (ou `fallback_price`).
    """
    sim = simulate_quantity(max(qty, 1), history_rows, exclude_suspects=exclude_suspects)
    match = next((s for s in sim if s["CODE_TIERS"] == code_tiers), None)
    if match and match["ATTEINT"]:
        palier_txt = _format_commercial_palier(match["PALIER_QTE"], match["PALIER_UG"])
        return float(match["PRIX_UNITAIRE"]), f"Palier {palier_txt}"

    fourn_rows = [
        r for r in history_rows
        if r["CODE_TIERS"] == code_tiers and (not exclude_suspects or not r.get("SUSPECT", 0))
    ]
    if fourn_rows:
        return float(fourn_rows[0]["PRIX_EFFECTIF"]), "Dernier achat (palier non atteint)"

    return float(fallback_price), "Prix moy. réf."
