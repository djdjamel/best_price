"""
Tests unitaires purs et déterministes (sans accès BDD et sans aucun mock) :
- Formateurs numériques français (`fmt_price`, `fmt_amount`, `fmt_palier`, `fmt_stability`, `fmt_marge_ppa`)
- Qualification métier `classify_nature_ecart`
- Modules analytiques purs (`simulate_quantity`, `suggest_order_quantity`, `estimate_line_price`, `compute_supplier_scores`)

Usage : python tests/test_unit_pure.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(f"[UNIT FAIL] {msg}")


def run_all_unit_tests() -> None:
    with tempfile.TemporaryDirectory() as tmp_dir:
        os.environ.setdefault("BESTPRICE_DATA_DIR", tmp_dir)

        from analytics.order_calc import estimate_line_price, suggest_order_quantity
        from analytics.scoring import compute_supplier_scores, load_score_config
        from analytics.simulator import simulate_quantity
        from database.global_queries import classify_nature_ecart
        from ui.theme import fmt_amount, fmt_marge_ppa, fmt_palier, fmt_pct, fmt_price, fmt_qty, fmt_stability

        # 1. Formateurs numériques français & paliers UG
        _assert(fmt_price(353.75) == "353,75", f"fmt_price attendu '353,75', reçu '{fmt_price(353.75)}'")
        _assert(fmt_price(1234.5, with_unit=True) == "1 234,50 DA", "fmt_price avec unité")
        _assert(fmt_price(12.5, signed=True) == "+12,50", "fmt_price signé")
        _assert(fmt_amount(48320.0) == "48 320", f"fmt_amount sans ',00' attendu '48 320', reçu '{fmt_amount(48320.0)}'")
        _assert(fmt_amount(48320.67, with_unit=True) == "48 321 DA", "fmt_amount >= 1000 arrondi à l'entier")
        _assert(fmt_amount(145.5) == "145,50", "fmt_amount < 1000 conserve les centimes non nuls")
        _assert(fmt_amount(145.0) == "145", "fmt_amount < 1000 sans centimes")
        _assert(fmt_qty(1250.0) == "1 250", "fmt_qty entier")
        _assert(fmt_pct(5.25, 1, signed=True) == "+5,2 %" or fmt_pct(5.26, 1, signed=True) == "+5,3 %", "fmt_pct")

        # Notation commerciale officine : QUANTITE = Payée + UG => '10 + 2 UG' pour (12, 2)
        _assert(fmt_palier(12, 2) == "10 + 2 UG", f"fmt_palier(12, 2) attendu '10 + 2 UG', reçu '{fmt_palier(12, 2)}'")
        _assert(fmt_palier(10, 5) == "5 + 5 UG", f"fmt_palier(10, 5) attendu '5 + 5 UG', reçu '{fmt_palier(10, 5)}'")
        _assert(fmt_palier(15, 0) == "15", "fmt_palier sans UG")

        _assert(fmt_stability(2.4)[0] == "Stable", "CV 2.4% => Stable")
        _assert(fmt_stability(8.0)[0] == "Variable", "CV 8.0% => Variable")
        _assert(fmt_stability(18.0)[0] == "Instable", "CV 18.0% => Instable")
        _assert(fmt_stability(None)[0] == "—", "CV None => —")

        _assert(fmt_marge_ppa(25.0, 0.0)[0] == "—", "PPA = 0 => Hors PPA")
        _assert(fmt_marge_ppa(20.0, 500.0)[0] == "20,0 %", "Marge / PPA valide")

        # 2. Classification métier NATURE_ECART
        c_ok, l_ok, _ = classify_nature_ecart({"ECART_LAST_VS_BEST_PCT": 0.4}, 1.0)
        _assert(c_ok == "ALIGNE" and l_ok == "Aligné / N°1", "Nature écart aligné")

        c_ppa, _, _ = classify_nature_ecart({
            "ECART_LAST_VS_BEST_PCT": 12.0,
            "LAST_PPA": 450.0,
            "BEST_MAX_PPA": 380.0,
            "BEST_PCT_UG": 0.0,
            "BEST_QTE_MOY": 10.0,
            "LAST_QTE": 10.0,
            "LAST_UG": 0.0,
        }, 1.0)
        _assert(c_ppa == "HAUSSE_PPA", f"Nature écart attendu HAUSSE_PPA, reçu {c_ppa}")

        c_ug, _, _ = classify_nature_ecart({
            "ECART_LAST_VS_BEST_PCT": 15.0,
            "LAST_PPA": 300.0,
            "BEST_MAX_PPA": 300.0,
            "BEST_PCT_UG": 16.67,
            "BEST_QTE_MOY": 36.0,
            "LAST_QTE": 3.0,
            "LAST_UG": 0.0,
        }, 1.0)
        _assert(c_ug == "PALIER_UG", f"Nature écart attendu PALIER_UG, reçu {c_ug}")

        c_dir, _, _ = classify_nature_ecart({
            "ECART_LAST_VS_BEST_PCT": 9.5,
            "LAST_PPA": 300.0,
            "BEST_MAX_PPA": 300.0,
            "BEST_PCT_UG": 0.0,
            "BEST_QTE_MOY": 10.0,
            "LAST_QTE": 10.0,
            "LAST_UG": 0.0,
        }, 1.0)
        _assert(c_dir == "SURCOUT_DIRECT", f"Nature écart attendu SURCOUT_DIRECT, reçu {c_dir}")

        # 3. Simulateur & Calcul commande
        sample_hist = [
            {"CODE_TIERS": "F1", "NOM_TIERS": "GROSSISTE A", "QTE_TOTALE": 12.0, "QTE_UG": 2.0, "PRIX_EFFECTIF": 200.0, "DATE_DOC": date(2026, 3, 10), "SUSPECT": 0},
            {"CODE_TIERS": "F1", "NOM_TIERS": "GROSSISTE A", "QTE_TOTALE": 5.0, "QTE_UG": 0.0, "PRIX_EFFECTIF": 240.0, "DATE_DOC": date(2026, 2, 1), "SUSPECT": 0},
            {"CODE_TIERS": "F2", "NOM_TIERS": "GROSSISTE B", "QTE_TOTALE": 10.0, "QTE_UG": 0.0, "PRIX_EFFECTIF": 225.0, "DATE_DOC": date(2026, 3, 5), "SUSPECT": 0},
        ]
        sim_12 = simulate_quantity(12, sample_hist, exclude_suspects=True)
        _assert(sim_12[0]["CODE_TIERS"] == "F1" and sim_12[0]["PRIX_UNITAIRE"] == 200.0, "Simulateur N=12 => F1 à 200")
        _assert(suggest_order_quantity(1.5, 10.0, 30, 0.0) == 35, "suggest_order_quantity(1.5/j, stock 10, 30j) = 35")
        pu_est, src_est = estimate_line_price(15, "F1", sample_hist, 240.0, True)
        _assert(pu_est == 200.0 and src_est == "Palier 10 + 2 UG", f"estimate_line_price source attendue 'Palier 10 + 2 UG', reçu '{src_est}'")

        # 4. Score fournisseur (renormalisation sans péremption ni CV)
        cfg = load_score_config()
        sc_rows = compute_supplier_scores(
            [{"CODE_PRODUIT": "P1", "CODE_TIERS": "F1", "NOM_TIERS": "GROSSISTE A", "PMP": 100.0, "MONTANT": 5000.0, "QTE": 50.0, "UG": 5.0, "NB_ACHATS": 1, "PER_X_QTE": 0.0, "PER_QTE": 0.0, "CV": None, "NB_F": 2, "BEST_PMP": 100.0}],
            [{"CODE_TIERS": "F1", "NOM_TIERS": "GROSSISTE A", "CODE_TYPE": "F", "NB_DOCS": 4, "NB_MOIS": 6, "LAST_DATE": date(2026, 3, 25)}],
            date(2025, 4, 1),
            date(2026, 4, 1),
            cfg,
        )
        _assert(len(sc_rows) == 1 and 0.0 <= sc_rows[0]["SCORE"] <= 100.0, "Score fournisseur renormalisé dans [0, 100]")

    print("OK   Tous les tests unitaires purs (formateurs, paliers, Nature écart, simulateur, score) sont passés !", flush=True)


if __name__ == "__main__":
    run_all_unit_tests()
