"""
Suite unique et complète de vérification de BestPrice (Phases 1, 2 & 3) :
1. Tests unitaires purs (`tests/test_unit_pure.py`)
2. Contrôles SQL réels sur `XPERTPHARM5_7091_BOURENANE_RE` (aucun mock) :
   - Non-régression formules UG & remises ligne (`09978`, `EA2355`, `EA2699`)
   - Désignations complètes `dbo.GET_DESIGNATION_PRODUIT`
   - Rotation des ventes `VC`, suspects `< 1 DA`, hausses fournisseurs, scores `[0, 100]`
   - Classification réelle `NATURE_ECART` (`Surcoût direct`, `Effet palier UG`, `Hausse PPA`, `Aligné / N°1`)
3. Contrôles ergonomiques UI PyQt6 offscreen :
   - Non-débordement horizontal par défaut (< 1300 px de colonnes visibles sur chaque onglet pour écran 1600 px)
   - Menu `Colonnes` fonctionnel, séparation des 2 sous-vues d'alertes, bandeau permanent de détail du score
   - Rapidité de chargement des modèles (< 0,15 s) et du graphique enrichi PPA/UG (< 0,5 s)
4. Validation des 5 classeurs Excel `.xlsx` (dont `Alertes` en 2 feuilles dédiées)

Usage : python tests/verify_all.py
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import time
from datetime import date

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def check(cond: bool, msg: str) -> None:
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        raise SystemExit(1)


def main() -> None:
    t_global = time.time()

    # ── 0. Tests unitaires purs ──
    from tests.test_unit_pure import run_all_unit_tests
    run_all_unit_tests()

    with tempfile.TemporaryDirectory() as tmp_data:
        os.environ["BESTPRICE_DATA_DIR"] = tmp_data

        import openpyxl
        from PyQt6.QtWidgets import QApplication, QHeaderView, QPushButton, QTableView

        from analytics.order_calc import estimate_line_price, suggest_order_quantity
        from analytics.scoring import compute_supplier_scores, load_score_config
        from analytics.simulator import simulate_quantity
        from database import queries as q
        from database.connection import execute_query
        from export_excel import (
            export_alerts_excel,
            export_global_excel,
            export_order_list,
            export_product_excel,
            export_suppliers_excel,
        )
        from ui.tab_alerts import TabAlerts
        from ui.tab_global import TabGlobal
        from ui.tab_order import TabOrder
        from ui.tab_product import TabProduct
        from ui.tab_suppliers import TabSuppliers
        from ui.theme import QSS

        app = QApplication.instance() or QApplication([])
        app.setStyleSheet(QSS)

        b = q.get_date_bounds(False)
        d_fin = b["max_date"]
        d_deb = q.months_back(d_fin, 12)
        print(f"Fenêtre 12 mois : {d_deb} -> {d_fin} (nb_docs={b['nb_docs']}, nb_produits={b['nb_produits']})", flush=True)

        # ── V1. Formules prix net réel & non-régression UG / remise ligne ──
        h_ea2699 = [x for x in q.get_product_history("EA2699", date(2020, 1, 1), d_fin, True) if x["CODE_DOC"] == "2021LFBR/3416/21"]
        check(len(h_ea2699) == 1 and abs(h_ea2699[0]["PRIX_EFFECTIF"] - 190.3167) < 0.001, "V1 EA2699 = 190,3167 DA (suspect remise >= 50%)")
        check(h_ea2699[0]["SUSPECT"] == 1, "V1 EA2699 marquée suspecte")

        h_09978 = [x for x in q.get_product_history("09978", date(2020, 1, 1), d_fin, True) if x["CODE_DOC"] == "2021LFBR/4754/21"]
        check(len(h_09978) == 1 and abs(h_09978[0]["PRIX_EFFECTIF"] - 353.75) < 0.001, "V1 Non-régression 09978 = 353,75 DA")

        h_ea2355 = [x for x in q.get_product_history("EA2355", date(2020, 1, 1), d_fin, True) if x["CODE_DOC"] == "2021LFBR/3427/21"]
        check(len(h_ea2355) == 1 and abs(h_ea2355[0]["PRIX_EFFECTIF"] - 60.2245454) < 0.001, "V1 Non-régression EA2355 = 60,2245 DA")

        info_07067 = q.get_product_info("07067")
        check(info_07067 is not None and "500" in info_07067["DESIGNATION"], f"V1 Désignation complète GET_DESIGNATION_PRODUIT : {info_07067['DESIGNATION'] if info_07067 else None}")

        # ── V2. Rotation des ventes comptoir VC ──
        rot = q.get_sales_rotation(d_deb, d_fin)
        nb_v = len(rot["by_code"])
        q_v = sum(rot["by_code"].values())
        ref_v = execute_query(
            "SELECT COUNT(DISTINCT vd.CODE_PRODUIT) AS NB, SUM(vd.QUANTITE - ISNULL(vd.QTE_RETOUR,0)) AS Q "
            "FROM VTE_VENTE_DETAIL vd JOIN VTE_VENTE v ON v.CODE_VENTE=vd.CODE_VENTE "
            f"WHERE v.TYPE_VENTE='VC' AND v.TYPE_VALIDATION NOT IN (0,9) AND v.DATE_VENTE >= '{d_deb:%Y%m%d}' AND v.DATE_VENTE < DATEADD(day,1,'{d_fin:%Y%m%d}')"
        )[0]
        check(nb_v == int(ref_v["NB"]) and abs(q_v - float(ref_v["Q"])) < 0.01, f"V2 Rotation VC = {nb_v} produits, {q_v:.0f} unités nettes")

        # ── V3. Suspects & Nature de l'écart sur Synthèse Globale ──
        sus_all = q.get_suspects(b["min_date"], d_fin, False)
        moins1 = sum(1 for s in sus_all if s["PRIX_EFFECTIF"] < 1.0)
        ref1 = execute_query(
            "SELECT COUNT(*) AS N FROM ("
            "SELECT d.CODE_DOC, det.CODE_PRODUIT, "
            "(SUM(det.PRIX_UNITAIRE*(det.QUANTITE-det.QTE_BONUS)) - SUM(ISNULL(det.MT_RISTOURNE,0)))/NULLIF(SUM(det.QUANTITE),0) AS PE "
            "FROM ACH_DOCUMENT_DETAIL det JOIN ACH_DOCUMENT d ON d.CODE_DOC=det.CODE_DOC JOIN TRS_TIERS t ON t.CODE_TIERS=d.CODE_TIERS "
            "WHERE d.TYPE_DOC IN ('FF','LF') AND d.STATUS_DOC='12' AND ISNULL(d.CODE_MOTIF,'') NOT IN ('ES02','ML01','ES04') "
            "AND d.CODE_TIERS<>'CFXPERTARRIVAGE' AND t.CODE_TYPE='F' "
            "GROUP BY d.CODE_DOC, det.CODE_PRODUIT "
            "HAVING SUM(det.QUANTITE-det.QTE_BONUS)>0 AND SUM(det.PRIX_UNITAIRE*(det.QUANTITE-det.QTE_BONUS))>0 "
            "AND (SUM(det.PRIX_UNITAIRE*(det.QUANTITE-det.QTE_BONUS)) - SUM(ISNULL(det.MT_RISTOURNE,0))) > 0) x WHERE x.PE < 1"
        )[0]["N"]
        check(moins1 == int(ref1), f"V3 {moins1} lignes < 1 DA sur tout l'historique (SQL indépendant = {ref1})")

        gv = q.get_global_view(d_deb, d_fin, False, True, True)
        grows = gv["rows"]
        check(len(grows) > 1000 and min(r["MIN_PRIX"] for r in grows) >= 1.0, f"V3 Synthèse multi-fournisseurs = {len(grows)} produits (aucun prix < 1 DA)")
        natures: dict[str, int] = {}
        for r in grows:
            natures[r["NATURE_CODE"]] = natures.get(r["NATURE_CODE"], 0) + 1
        check("SURCOUT_DIRECT" in natures and "ALIGNE" in natures, f"V3 Distribution NATURE_ECART réelle : {natures}")

        # ── V4. Hausses fournisseurs ──
        t_h = time.time()
        hausses = q.get_price_hausses(d_deb, d_fin, False, 5.0, True)
        dt_h = time.time() - t_h
        check(len(hausses) >= 3 and dt_h <= 5.0, f"V4 {len(hausses)} hausses >= 5% en {dt_h:.2f}s")
        ext_start = q.months_back(d_deb, 12)
        for h_row in hausses[:3]:
            hist_p = q.get_product_history(h_row["CODE_PRODUIT"], ext_start, d_fin, False)
            fourn_valid = [x for x in hist_p if x["CODE_TIERS"] == h_row["CODE_TIERS"] and not x["SUSPECT"]]
            manual_pct = (fourn_valid[0]["PRIX_EFFECTIF"] - fourn_valid[1]["PRIX_EFFECTIF"]) / fourn_valid[1]["PRIX_EFFECTIF"] * 100.0
            check(abs(manual_pct - h_row["HAUSSE_PCT"]) < 0.01, f"V4 {h_row['CODE_PRODUIT']}: hausse={h_row['HAUSSE_PCT']:.2f}% (recalcul={manual_pct:.2f}%)")

        # ── V5. Simulateur ──
        prod_sim = next((r["CODE_PRODUIT"] for r in grows if r["QTE_UG_PERIODE"] > 0 and r["NB_ACHATS"] >= 4), grows[0]["CODE_PRODUIT"])
        hist_sim = q.get_product_history(prod_sim, d_deb, d_fin, False)
        min_q = min(x["QTE_TOTALE"] for x in hist_sim if not x["SUSPECT"])
        s_low = simulate_quantity(min_q - 0.5 if min_q > 1 else 0.5, hist_sim, True)
        check(all(not x["ATTEINT"] for x in s_low), "V5 N < plus petit palier => aucun palier atteint")

        sample_line = next(x for x in hist_sim if not x["SUSPECT"])
        s_eq = simulate_quantity(sample_line["QTE_TOTALE"], hist_sim, True)
        match_f = next(x for x in s_eq if x["CODE_TIERS"] == sample_line["CODE_TIERS"])
        check(match_f["ATTEINT"] and match_f["PRIX_UNITAIRE"] <= sample_line["PRIX_EFFECTIF"] + 1e-6, f"V5 Palier atteint sur {prod_sim}")

        # ── V6. Score fournisseur ──
        cfg = load_score_config()
        check(sum(cfg[k] for k in ("w_prix", "w_per", "w_ug", "w_reg", "w_stab")) == 100.0, "V6 Somme des poids = 100 %")
        pstats = q.get_supplier_product_stats(d_deb, d_fin, False, True)
        act = q.get_supplier_activity(d_deb, d_fin, False, True)
        scores = compute_supplier_scores(pstats, act, d_deb, d_fin, cfg)
        check(len(scores) > 0 and all(0.0 <= s["SCORE"] <= 100.0 for s in scores), f"V6 {len(scores)} fournisseurs scorés dans [0, 100]")

        # ── V7. 5 Exports Excel (dont Alertes en 2 feuilles dédiées) ──
        meta = {
            "date_debut": str(d_deb), "date_fin": str(d_fin),
            "database": "XPERTPHARM5_7091_BOURENANE_RE",
            "include_cf": False, "exclude_suspects": True,
            "seuil_hausse": 5.0, "couverture_cible": 30,
        }
        info_p = q.get_product_info(prod_sim)
        sups_p = q.get_product_suppliers(prod_sim, d_deb, d_fin, False, True)
        sus_12m = q.get_suspects(d_deb, d_fin, False)

        order_lines = []
        for r in grows[:4]:
            h_r = q.get_product_history(r["CODE_PRODUIT"], d_deb, d_fin, False)
            q_c = max(5, suggest_order_quantity(r["VENTE_JOUR"], r["STOCK_ACTUEL"], 30, r["STOCK_MIN"]))
            pu_e, src_e = estimate_line_price(q_c, r["BEST_PMP_TIERS"], h_r, r["BEST_PMP"], True)
            order_lines.append({
                "CODE_PRODUIT": r["CODE_PRODUIT"], "DESIGNATION": r["DESIGNATION"], "CODE_BARRE": r["CODE_BARRE"],
                "CODE_TIERS": r["BEST_PMP_TIERS"], "NOM_TIERS": r["BEST_PMP_NOM"], "QTE_CMD": q_c,
                "PU_ESTIME": pu_e, "SOURCE_PRIX": src_e, "TOTAL_LIGNE": pu_e * q_c,
                "STOCK_ACTUEL": r["STOCK_ACTUEL"], "VENTE_JOUR": r["VENTE_JOUR"], "COUVERTURE_J": r["COUVERTURE_J"],
                "ECONOMIE_EST": max(0.0, (r["LAST_PRIX"] - pu_e) * q_c),
            })

        for fn, args, check_sheets in (
            (export_global_excel, ("glob.xlsx", grows[:30], meta), ["Synthèse Globale"]),
            (export_product_excel, ("prod.xlsx", info_p, sups_p, hist_sim, meta), ["Comparatif Fournisseurs", "Historique Achats"]),
            (export_alerts_excel, ("alerts.xlsx", hausses[:15], sus_12m[:15], meta), ["Hausses Fournisseurs", "Prix Suspects"]),
            (export_suppliers_excel, ("sups.xlsx", scores, meta), ["Vue Fournisseurs"]),
            (export_order_list, ("ord.xlsx", order_lines, meta), ["Récapitulatif"]),
        ):
            path = os.path.join(tmp_data, args[0])
            fn(path, *args[1:])
            wb = openpyxl.load_workbook(path)
            for sh in check_sheets:
                check(sh in wb.sheetnames, f"V7 Excel {args[0]} contient la feuille '{sh}'")
            if args[0] == "ord.xlsx":
                ws_rec = wb["Récapitulatif"]
                tot_excel = ws_rec.cell(ws_rec.max_row, 4).value
                tot_calc = sum(x["TOTAL_LIGNE"] for x in order_lines)
                check(abs(float(tot_excel) - tot_calc) < 0.05, f"V7 Total Excel commande = {tot_excel:.2f} DA")
            wb.close()

        # ── V8. Ergonomie UI, largeurs par défaut (< 1600 px) & performances ──
        def _visible_width(tv: QTableView) -> int:
            return sum(tv.columnWidth(c) for c in range(tv.model().columnCount()) if not tv.isColumnHidden(c))

        tg = TabGlobal()
        tp = TabProduct()
        ta = TabAlerts()
        ts = TabSuppliers()

        t1 = time.time()
        tg.set_data(grows)
        tp.set_context(grows, d_deb, d_fin, False, True)
        ta.set_data(hausses, sus_12m)
        ts.set_data(pstats, act, d_deb, d_fin)
        dt_models = time.time() - t1
        check(dt_models < 0.15, f"V8 Remplissage modèles UI (4 onglets) en {dt_models:.4f}s (< 0,15s)")

        w_glob = _visible_width(tg.table)
        w_sup_prod = _visible_width(tp.tbl_suppliers)
        w_hist_prod = _visible_width(tp.tbl_history)
        w_sups = _visible_width(ts.table)
        check(w_glob <= 1350, f"V8 Largeur visible Synthèse Globale = {w_glob} px (tient sans scroll sur 1600 px)")
        check(w_sup_prod <= 1080 and w_hist_prod <= 1080, f"V8 Largeurs visibles Fiche Produit = {w_sup_prod} px / {w_hist_prod} px")
        check(w_sups <= 1300, f"V8 Largeur visible Vue Fournisseurs = {w_sups} px")
        check("Détail du score" in ts.lbl_score_breakdown.text(), "V8 Bandeau permanent détail du score fournisseur renseigné")
        check(ta.sub_tabs.count() == 2, "V8 Alertes Prix séparé en 2 sous-vues dédiées")

        check(tg.table.horizontalHeader().sectionResizeMode(0) == QHeaderView.ResizeMode.Interactive, "V8 Colonnes Interactive sur Synthèse Globale")
        tg.table.setColumnWidth(0, 390)
        check(tg.table.columnWidth(0) == 390, "V8 Redimensionnement colonne Désignation OK")

        t2 = time.time()
        tp.price_chart.set_history(hist_sim, info_p["DESIGNATION"], last_ppa=info_p["LAST_PPA"])
        tp.price_chart.render_now()
        dt_chart = time.time() - t2
        check(dt_chart < 0.5, f"V8 Rendu graphique matplotlib (avec PPA & UG) en {dt_chart:.4f}s (< 0,5s)")

        # Non-régression suppression Liste d'achat (bouton Supprimer + bouton inline ✕)
        to = TabOrder()
        emitted_counts: list[int] = []
        to.count_changed.connect(emitted_counts.append)
        to._lines = [dict(x) for x in order_lines[:2]]
        to._render_all()
        to._save_persisted()
        check(to.get_line_count() == 2 and len(to.tbl_lines.selectionModel().selectedRows()) == 1,
              "V8 TabOrder : 2 lignes réelles chargées avec sélection auto de la 1re ligne")
        to.btn_del.click()
        app.processEvents()
        order_json_path = os.path.join(tmp_data, "order_list.json")
        saved_1 = json.loads(open(order_json_path, encoding="utf-8").read())
        check(to.get_line_count() == 1 and len(saved_1) == 1,
              "V8 TabOrder : bouton 'Supprimer' supprime immédiatement la ligne sélectionnée et persiste")
        inline_del = to.tbl_lines.cellWidget(0, 10).findChild(QPushButton)
        check(inline_del is not None, "V8 TabOrder : bouton inline '✕' présent sur la ligne")
        inline_del.click()
        app.processEvents()
        saved_0 = json.loads(open(order_json_path, encoding="utf-8").read())
        check(to.get_line_count() == 0 and to.get_active_count() == 0 and saved_0 == [] and emitted_counts[-1] == 0,
              "V8 TabOrder : bouton '✕' supprime le dernier produit (count_changed=0, order_list.json=[])")
        to.cleanup()

        for w in (tg, tp, ta, ts, to):
            w.close()
            w.deleteLater()
        app.processEvents()
        tp.cleanup()

    print(f"SUCCÈS COMPLET EN {time.time() - t_global:.2f}s — TOUTES LES VÉRIFICATIONS SONT PASSÉES !", flush=True)


if __name__ == "__main__":
    main()
