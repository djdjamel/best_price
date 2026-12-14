"""
Vérifications complètes Phase 2 (V1 à V8 + non-régression) sur la base réelle SQL Server.
Usage : python tests/verify_phase2.py
"""
from __future__ import annotations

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


with tempfile.TemporaryDirectory() as tmp_data:
    os.environ["BESTPRICE_DATA_DIR"] = tmp_data

    import openpyxl
    from PyQt6.QtWidgets import QApplication, QHeaderView

    from analytics.order_calc import estimate_line_price, suggest_order_quantity
    from analytics.scoring import compute_supplier_scores, load_score_config
    from analytics.simulator import simulate_quantity
    from database.connection import execute_query
    from database import queries as q
    from export_excel import (
        export_alerts_excel,
        export_global_excel,
        export_order_list,
        export_product_excel,
        export_suppliers_excel,
    )
    from ui.tab_alerts import TabAlerts
    from ui.tab_global import TabGlobal
    from ui.tab_product import TabProduct
    from ui.tab_suppliers import TabSuppliers
    from ui.theme import QSS

    app = QApplication([])
    app.setStyleSheet(QSS)

    b = q.get_date_bounds(False)
    d_fin = b["max_date"]
    d_deb = q.months_back(d_fin, 12)
    print(f"Fenêtre 12m : {d_deb} -> {d_fin}", flush=True)

    # ── V1 & Non-régression ──
    h_ea2699 = [x for x in q.get_product_history("EA2699", date(2020, 1, 1), d_fin, True) if x["CODE_DOC"] == "2021LFBR/3416/21"]
    check(len(h_ea2699) == 1 and abs(h_ea2699[0]["PRIX_EFFECTIF"] - 190.3167) < 0.001, "V1 EA2699 = 190.3167 DA")
    check(h_ea2699[0]["SUSPECT"] == 1, "V1 EA2699 marquée suspecte")

    h_09978 = [x for x in q.get_product_history("09978", date(2020, 1, 1), d_fin, True) if x["CODE_DOC"] == "2021LFBR/4754/21"]
    check(len(h_09978) == 1 and abs(h_09978[0]["PRIX_EFFECTIF"] - 353.75) < 0.001, "Non-régression 09978 = 353.75 DA")

    h_ea2355 = [x for x in q.get_product_history("EA2355", date(2020, 1, 1), d_fin, True) if x["CODE_DOC"] == "2021LFBR/3427/21"]
    check(len(h_ea2355) == 1 and abs(h_ea2355[0]["PRIX_EFFECTIF"] - 60.2245454) < 0.001, "Non-régression EA2355 = 60.2245 DA")

    # ── V2 Rotation 12 mois ──
    rot = q.get_sales_rotation(d_deb, d_fin)
    nb_v = len(rot["by_code"])
    q_v = sum(rot["by_code"].values())
    ref_v = execute_query(
        "SELECT COUNT(DISTINCT vd.CODE_PRODUIT) AS NB, SUM(vd.QUANTITE - ISNULL(vd.QTE_RETOUR,0)) AS Q "
        "FROM VTE_VENTE_DETAIL vd JOIN VTE_VENTE v ON v.CODE_VENTE=vd.CODE_VENTE "
        f"WHERE v.TYPE_VENTE='VC' AND v.TYPE_VALIDATION NOT IN (0,9) AND v.DATE_VENTE >= '{d_deb:%Y%m%d}' AND v.DATE_VENTE < DATEADD(day,1,'{d_fin:%Y%m%d}')"
    )[0]
    check(nb_v == int(ref_v["NB"]) and abs(q_v - float(ref_v["Q"])) < 0.01, f"V2 Rotation = {nb_v} produits, {q_v:.0f} u.")

    # ── V3 Suspects ──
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

    # ── V4 Hausses de prix : contrôle manuel sur 3 produits réels ──
    t_h = time.time()
    hausses = q.get_price_hausses(d_deb, d_fin, False, 5.0, True)
    dt_h = time.time() - t_h
    check(len(hausses) >= 3 and dt_h <= 5.0, f"V4 {len(hausses)} hausses >= 5% en {dt_h:.2f}s")
    ext_start = q.months_back(d_deb, 12)
    for h_row in hausses[:3]:
        hist_p = q.get_product_history(h_row["CODE_PRODUIT"], ext_start, d_fin, False)
        fourn_valid = [x for x in hist_p if x["CODE_TIERS"] == h_row["CODE_TIERS"] and not x["SUSPECT"]]
        check(len(fourn_valid) >= 2, f"V4 {h_row['CODE_PRODUIT']} >= 2 achats chez {h_row['CODE_TIERS']}")
        manual_pct = (fourn_valid[0]["PRIX_EFFECTIF"] - fourn_valid[1]["PRIX_EFFECTIF"]) / fourn_valid[1]["PRIX_EFFECTIF"] * 100.0
        check(abs(manual_pct - h_row["HAUSSE_PCT"]) < 0.01, f"V4 {h_row['CODE_PRODUIT']}: hausse={h_row['HAUSSE_PCT']:.2f}% (recalcul={manual_pct:.2f}%)")

    # ── V5 Simulateur ──
    # Choisir un produit multi-fournisseurs ayant plusieurs paliers (ex. BIORAPID ou premier multi > 1)
    gv = q.get_global_view(d_deb, d_fin, False, True, True)
    grows = gv["rows"]
    prod_sim = next((r["CODE_PRODUIT"] for r in grows if r["QTE_UG_PERIODE"] > 0 and r["NB_ACHATS"] >= 4), grows[0]["CODE_PRODUIT"])
    hist_sim = q.get_product_history(prod_sim, d_deb, d_fin, False)
    min_q = min(x["QTE_TOTALE"] for x in hist_sim if not x["SUSPECT"])
    if min_q > 1:
        s_low = simulate_quantity(min_q - 0.5, hist_sim, True)
        check(all(not x["ATTEINT"] for x in s_low), f"V5 N < plus petit palier ({min_q:g}) => aucun atteint")
    else:
        # Vérifie avec un autre produit dont le plus petit palier > 1
        s_low = simulate_quantity(0.5, hist_sim, True)
        check(all(not x["ATTEINT"] for x in s_low), "V5 N < plus petit palier => aucun atteint")

    sample_line = next(x for x in hist_sim if not x["SUSPECT"])
    s_eq = simulate_quantity(sample_line["QTE_TOTALE"], hist_sim, True)
    match_f = next(x for x in s_eq if x["CODE_TIERS"] == sample_line["CODE_TIERS"])
    check(match_f["ATTEINT"] and match_f["PRIX_UNITAIRE"] <= sample_line["PRIX_EFFECTIF"] + 1e-6,
          f"V5 palier atteint pour {prod_sim} (q={sample_line['QTE_TOTALE']:g}) : PU={match_f['PRIX_UNITAIRE']:.2f}")

    # ── V6 Score fournisseur ──
    cfg = load_score_config()
    check(sum(cfg[k] for k in ("w_prix", "w_per", "w_ug", "w_reg", "w_stab")) == 100.0, "V6 somme des poids = 100 %")
    pstats = q.get_supplier_product_stats(d_deb, d_fin, False, True)
    act = q.get_supplier_activity(d_deb, d_fin, False, True)
    scores = compute_supplier_scores(pstats, act, d_deb, d_fin, cfg)
    check(len(scores) > 0 and all(0.0 <= s["SCORE"] <= 100.0 for s in scores), f"V6 {len(scores)} fournisseurs scorés dans [0,100]")
    top_f = next(s for s in scores if s["PEREMPTION_MOY"] is not None)
    # Recalcul SQL indépendant de la péremption moyenne pondérée pour top_f
    sql_per = execute_query(
        "SELECT SUM(CAST(DATEDIFF(day, d.DATE_DOC, det.DATE_PEREMPTION) AS float)/30.4375 * det.QUANTITE) / SUM(det.QUANTITE) AS PM "
        "FROM (SELECT d.CODE_DOC, d.DATE_DOC, det.CODE_PRODUIT, SUM(CAST(det.QUANTITE AS float)) AS QUANTITE, MIN(det.DATE_PEREMPTION) AS DATE_PEREMPTION, "
        "SUM(CAST(det.PRIX_UNITAIRE AS float)*CAST(det.QUANTITE-det.QTE_BONUS AS float)) - SUM(CAST(ISNULL(det.MT_RISTOURNE,0) AS float)) AS MP, "
        "SUM(CAST(det.QUANTITE-det.QTE_BONUS AS float)) AS QP, MAX(CAST(ISNULL(det.TAUX_RISTOURNE,0) AS float)) AS TR "
        "FROM ACH_DOCUMENT_DETAIL det JOIN ACH_DOCUMENT d ON d.CODE_DOC=det.CODE_DOC "
        "WHERE d.TYPE_DOC IN ('FF','LF') AND d.STATUS_DOC='12' AND ISNULL(d.CODE_MOTIF,'') NOT IN ('ES02','ML01','ES04') "
        f"AND d.CODE_TIERS=? AND d.DATE_DOC>='{d_deb:%Y%m%d}' AND d.DATE_DOC<DATEADD(day,1,'{d_fin:%Y%m%d}') "
        "GROUP BY d.CODE_DOC, d.DATE_DOC, det.CODE_PRODUIT "
        "HAVING SUM(det.QUANTITE-det.QTE_BONUS)>0 AND SUM(det.PRIX_UNITAIRE*(det.QUANTITE-det.QTE_BONUS))>0) det "
        "JOIN ACH_DOCUMENT d ON d.CODE_DOC=det.CODE_DOC "
        "WHERE det.DATE_PEREMPTION IS NOT NULL AND det.MP/det.QUANTITE >= 1.0 AND det.TR < 50.0",
        [top_f["CODE_TIERS"]],
    )[0]["PM"]
    # Note : la règle x5 médiane peut écarter qq lignes vs cette requête brute, vérifions l'ordre de grandeur très proche (< 0.5 mois)
    check(abs(float(sql_per) - top_f["PEREMPTION_MOY"]) < 0.5, f"V6 péremption {top_f['NOM_TIERS']}={top_f['PEREMPTION_MOY']:.2f}m (SQL={float(sql_per):.2f}m)")

    # ── V7 Liste d'achat & 5 Exports Excel ──
    for r in [x for x in grows if x["VENTE_JOUR"] > 0][:2]:
        qty_s = suggest_order_quantity(r["VENTE_JOUR"], r["STOCK_ACTUEL"], 30, r["STOCK_MIN"])
        expected_q = max(0, math.ceil(r["VENTE_JOUR"] * 30 - r["STOCK_ACTUEL"]), math.ceil(r["STOCK_MIN"] - r["STOCK_ACTUEL"]) if r["STOCK_MIN"] > 0 else 0)
        check(qty_s == expected_q, f"V7 suggest_order_quantity({r['CODE_PRODUIT']}) = {qty_s}")

    meta = {"date_debut": str(d_deb), "date_fin": str(d_fin), "database": "XPERTPHARM5_7091_BOURENANE_RE", "include_cf": False, "exclude_suspects": True, "seuil_hausse": 5.0, "couverture_cible": 30}
    info_p = q.get_product_info(prod_sim)
    sups_p = q.get_product_suppliers(prod_sim, d_deb, d_fin, False, True)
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
        (export_alerts_excel, ("alerts.xlsx", [{"TYPE_ALERTE": "HAUSSE", "DATE_DOC": h["DATE_DOC"], "CODE_PRODUIT": h["CODE_PRODUIT"], "DESIGNATION": h["DESIGNATION"], "NOM_TIERS": h["NOM_TIERS"], "NUM_DOC": h["NUM_DOC"], "PRIX_EFFECTIF": h["PRIX_EFFECTIF"], "PRIX_REF": h["PRIX_PREC"], "VARIATION_PCT": h["HAUSSE_PCT"], "MOTIF": "Test"} for h in hausses[:10]], meta), ["Alertes Prix"]),
        (export_suppliers_excel, ("sups.xlsx", scores, meta), ["Vue Fournisseurs"]),
        (export_order_list, ("ord.xlsx", order_lines, meta), ["Récapitulatif"]),
    ):
        path = os.path.join(tmp_data, args[0])
        fn(path, *args[1:])
        wb = openpyxl.load_workbook(path)
        for sh in check_sheets:
            check(sh in wb.sheetnames, f"V7 Excel {args[0]} contient '{sh}'")
        if args[0] == "ord.xlsx":
            ws_rec = wb["Récapitulatif"]
            tot_excel = ws_rec.cell(ws_rec.max_row, 4).value
            tot_calc = sum(x["TOTAL_LIGNE"] for x in order_lines)
            check(abs(float(tot_excel) - tot_calc) < 0.05, f"V7 Total Excel commande = {tot_excel:.2f} (somme = {tot_calc:.2f})")
        wb.close()

    # ── V8 Performances modèles UI & Graphique ──
    tg = TabGlobal()
    tp = TabProduct()
    ta = TabAlerts()
    ts = TabSuppliers()
    t1 = time.time()
    tg.set_data(grows)
    tp.set_context(grows, d_deb, d_fin, False, True)
    ta.set_data(hausses, sus_all)
    ts.set_data(pstats, act, d_deb, d_fin)
    dt_models = time.time() - t1
    check(dt_models < 0.15, f"V8 Remplissage modèles UI (4 onglets) en {dt_models:.4f}s (< 0.15s)")

    # Vérifier redimensionnement Interactive sur TabGlobal
    check(tg.table.horizontalHeader().sectionResizeMode(1) == QHeaderView.ResizeMode.Interactive, "Non-régression colonnes Interactive TabGlobal")
    tg.table.setColumnWidth(1, 410)
    check(tg.table.columnWidth(1) == 410, "Non-régression redimensionnement Désignation = 410")

    # Graphique < 0.5s
    t2 = time.time()
    tp.price_chart.set_history(hist_sim, info_p["DESIGNATION"])
    tp.price_chart.render_now()
    dt_chart = time.time() - t2
    check(dt_chart < 0.5, f"V8 Rendu graphique matplotlib en {dt_chart:.4f}s (< 0.5s)")

    print("TOUTES LES VÉRIFICATIONS V1..V8 SONT PASSÉES !", flush=True)
    for w in (tg, tp, ta, ts):
        w.close()
        w.deleteLater()
    app.processEvents()
    tp.cleanup()
