"""
Façade publique du moteur SQL BestPrice.
Les requêtes sont découpées par domaine métier :
- `database.core` : CTE nettoyée `#AchatsDoc`, désignation complète et bornes de dates
- `database.global_queries` : synthèse globale, rotation des ventes `VC` et `NATURE_ECART`
- `database.product_queries` : fiche produit, comparatif fournisseurs et historique
- `database.alert_supplier_queries` : hausses de prix, prix suspects et statistiques fournisseurs
"""
from __future__ import annotations

from database.alert_supplier_queries import (
    get_price_hausses,
    get_supplier_activity,
    get_supplier_product_stats,
    get_suspects,
)
from database.core import get_date_bounds, months_back
from database.global_queries import (
    apply_nature_ecart,
    classify_nature_ecart,
    get_global_comparison,
    get_global_view,
    get_sales_rotation,
)
from database.product_queries import (
    get_product_history,
    get_product_info,
    get_product_suppliers,
    get_purchase_rows,
)

__all__ = [
    "apply_nature_ecart",
    "classify_nature_ecart",
    "get_date_bounds",
    "get_global_comparison",
    "get_global_view",
    "get_price_hausses",
    "get_product_history",
    "get_product_info",
    "get_product_suppliers",
    "get_purchase_rows",
    "get_sales_rotation",
    "get_supplier_activity",
    "get_supplier_product_stats",
    "get_suspects",
    "months_back",
]
