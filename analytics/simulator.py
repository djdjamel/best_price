"""
Simulateur « j'achète N unités » fondé sur les paliers (Qté totale, UG) réellement
observés dans l'historique des achats de chaque fournisseur.

Hypothèse explicite : un palier (QTE_TOTALE, QTE_UG) déjà obtenu chez un fournisseur
est considéré comme atteignable pour toute quantité souhaitée >= QTE_TOTALE.
C'est une estimation basée sur l'historique, non contractuelle.
"""
from __future__ import annotations

from datetime import date
from typing import Any


def simulate_quantity(
    qty: float,
    history_rows: list[dict[str, Any]],
    exclude_suspects: bool = True,
) -> list[dict[str, Any]]:
    """
    Pour une quantité reçue souhaitée `qty` et la liste des achats d'un produit,
    retourne un comparatif classé par fournisseur :
      - ATTEINT=True : meilleur palier atteignable (QTE_TOTALE <= qty), prix unitaire
        et coût total estimé = PRIX_EFFECTIF * qty.
      - ATTEINT=False : plus petit palier observé chez ce fournisseur.
    """
    if qty <= 0:
        return []

    by_tiers: dict[str, list[dict[str, Any]]] = {}
    for row in history_rows:
        if exclude_suspects and row.get("SUSPECT", 0):
            continue
        code_tiers = row["CODE_TIERS"]
        by_tiers.setdefault(code_tiers, []).append(row)

    results: list[dict[str, Any]] = []
    for code_tiers, rows in by_tiers.items():
        nom_tiers = rows[0]["NOM_TIERS"]
        atteignables = [r for r in rows if r["QTE_TOTALE"] <= qty]

        if atteignables:
            best = min(
                atteignables,
                key=lambda r: (
                    r["PRIX_EFFECTIF"],
                    -(r["DATE_DOC"].toordinal() if r.get("DATE_DOC") else 0),
                ),
            )
            pu = float(best["PRIX_EFFECTIF"])
            results.append({
                "CODE_TIERS": code_tiers,
                "NOM_TIERS": nom_tiers,
                "ATTEINT": True,
                "PRIX_UNITAIRE": pu,
                "COUT_TOTAL": pu * qty,
                "PALIER_QTE": float(best["QTE_TOTALE"]),
                "PALIER_UG": float(best["QTE_UG"]),
                "PALIER_DATE": best.get("DATE_DOC"),
                "NB_OFFRES_ATTEINTES": len(atteignables),
                "MIN_PALIER_QTE": float(best["QTE_TOTALE"]),
                "MIN_PALIER_UG": float(best["QTE_UG"]),
                "MIN_PALIER_PRIX": pu,
                "MIN_PALIER_DATE": best.get("DATE_DOC"),
            })
        else:
            smallest = min(
                rows,
                key=lambda r: (
                    r["QTE_TOTALE"],
                    r["PRIX_EFFECTIF"],
                    -(r["DATE_DOC"].toordinal() if r.get("DATE_DOC") else 0),
                ),
            )
            results.append({
                "CODE_TIERS": code_tiers,
                "NOM_TIERS": nom_tiers,
                "ATTEINT": False,
                "PRIX_UNITAIRE": None,
                "COUT_TOTAL": None,
                "PALIER_QTE": None,
                "PALIER_UG": None,
                "PALIER_DATE": None,
                "NB_OFFRES_ATTEINTES": 0,
                "MIN_PALIER_QTE": float(smallest["QTE_TOTALE"]),
                "MIN_PALIER_UG": float(smallest["QTE_UG"]),
                "MIN_PALIER_PRIX": float(smallest["PRIX_EFFECTIF"]),
                "MIN_PALIER_DATE": smallest.get("DATE_DOC"),
            })

    atteints = sorted(
        [r for r in results if r["ATTEINT"]],
        key=lambda r: (r["PRIX_UNITAIRE"], r["NOM_TIERS"].lower()),
    )
    non_atteints = sorted(
        [r for r in results if not r["ATTEINT"]],
        key=lambda r: (r["MIN_PALIER_QTE"], r["NOM_TIERS"].lower()),
    )

    best_total = atteints[0]["COUT_TOTAL"] if atteints else None
    for idx, r in enumerate(atteints, start=1):
        r["RANG"] = idx
        ec_da = r["COUT_TOTAL"] - best_total
        ec_pct = (ec_da / best_total * 100.0) if best_total and best_total > 0 else 0.0
        r["ECART_DA"] = ec_da
        r["ECART_PCT"] = ec_pct

    for r in non_atteints:
        r["RANG"] = None
        r["ECART_DA"] = None
        r["ECART_PCT"] = None

    return atteints + non_atteints
