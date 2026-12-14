"""
Vérifications réelles (base SQL Server) — étapes A et B de la phase 2.
Usage : python tests/verify_ab.py
"""
import os
import sys
import time
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database.connection import execute_query
from database import queries as q


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        raise SystemExit(1)


t0 = time.time()
b = q.get_date_bounds(False)
d_fin = b["max_date"]
d_deb = q.months_back(d_fin, 12)
print("Bornes:", b, "| fenêtre 12m:", d_deb, "->", d_fin)

# V1 — remise ligne : EA2699 sur 2021LFBR/3416/21 => (3425.01 - 2854.06) / 3 = 190.3167 et suspect
hist = q.get_product_history("EA2699", date(2020, 1, 1), d_fin, include_cf=True)
row = [h for h in hist if h["CODE_DOC"] == "2021LFBR/3416/21"]
check(len(row) == 1, "V1 ligne EA2699 / 2021LFBR/3416/21 trouvée")
check(abs(row[0]["PRIX_EFFECTIF"] - 190.3167) < 0.001, f"V1 prix effectif net remise = {row[0]['PRIX_EFFECTIF']:.4f} (attendu 190.3167)")
check(row[0]["SUSPECT"] == 1 and "Remise" in row[0]["MOTIF_SUSPECT"], f"V1 ligne suspecte : {row[0]['MOTIF_SUSPECT']}")

# Non-régression : 09978 -> 353.75 ; EA2355 -> 60.2245
h = [x for x in q.get_product_history("09978", date(2020, 1, 1), d_fin, True) if x["CODE_DOC"] == "2021LFBR/4754/21"]
check(len(h) == 1 and abs(h[0]["PRIX_EFFECTIF"] - 353.75) < 0.001, "Non-régression 09978 = 353.75")
h = [x for x in q.get_product_history("EA2355", date(2020, 1, 1), d_fin, True) if x["CODE_DOC"] == "2021LFBR/3427/21"]
check(len(h) == 1 and abs(h[0]["PRIX_EFFECTIF"] - 60.2245454) < 0.001, "Non-régression EA2355 = 60.2245")

# V2 — rotation 12 mois : 3387 produits, 117488 unités nettes (requête SQL indépendante)
t = time.time()
rot = q.get_sales_rotation(d_deb, d_fin)
t_rot = time.time() - t
tot = sum(rot["by_code"].values())
nb = sum(1 for v in rot["by_code"].values())
ref = execute_query(
    "SELECT COUNT(DISTINCT vd.CODE_PRODUIT) AS NB, SUM(vd.QUANTITE - ISNULL(vd.QTE_RETOUR,0)) AS Q "
    "FROM VTE_VENTE_DETAIL vd JOIN VTE_VENTE v ON v.CODE_VENTE = vd.CODE_VENTE "
    "WHERE v.TYPE_VENTE='VC' AND v.TYPE_VALIDATION NOT IN (0,9) "
    f"AND v.DATE_VENTE >= '{d_deb:%Y%m%d}' AND v.DATE_VENTE < DATEADD(day,1,'{d_fin:%Y%m%d}')")[0]
check(nb == int(ref["NB"]), f"V2 produits vendus = {nb} (SQL indépendant, dates au format ISO yyyymmdd = {ref['NB']})")
check(abs(tot - float(ref["Q"])) < 0.01, f"V2 quantité nette = {tot:.0f} (SQL indépendant = {float(ref['Q']):.0f})")
# Retours : QTE_RETOUR des lignes VC vs quantités des documents RC sur la même fenêtre (pas de double comptage à retrancher)
ret = execute_query(
    "SELECT SUM(ISNULL(vd.QTE_RETOUR,0)) AS R FROM VTE_VENTE_DETAIL vd JOIN VTE_VENTE v ON v.CODE_VENTE = vd.CODE_VENTE "
    "WHERE v.TYPE_VENTE='VC' AND v.TYPE_VALIDATION NOT IN (0,9) "
    f"AND v.DATE_VENTE >= '{d_deb:%Y%m%d}' AND v.DATE_VENTE < DATEADD(day,1,'{d_fin:%Y%m%d}')")[0]["R"]
rc = execute_query(
    "SELECT SUM(vd.QUANTITE) AS R FROM VTE_VENTE_DETAIL vd JOIN VTE_VENTE v ON v.CODE_VENTE = vd.CODE_VENTE "
    "WHERE v.TYPE_VENTE='RC' AND v.TYPE_VALIDATION NOT IN (0,9) "
    f"AND v.DATE_VENTE >= '{d_deb:%Y%m%d}' AND v.DATE_VENTE < DATEADD(day,1,'{d_fin:%Y%m%d}')")[0]["R"]
print(f"     Retours : QTE_RETOUR sur VC = {float(ret):.0f} | quantités des documents RC = {float(rc):.0f} (même ordre de grandeur => les RC sont déjà reflétés dans QTE_RETOUR)")
print(f"     rotation: {rot['nb_jours']} jours ({rot['start']} -> {rot['end']}) en {t_rot:.2f}s")

# V3 — suspects : lignes < 1 DA identiques à la requête SQL indépendante sur tout l'historique
sus = q.get_suspects(b["min_date"], d_fin, False)
moins1 = [s for s in sus if s["PRIX_EFFECTIF"] < 1.0]
ref1 = execute_query(
    "SELECT COUNT(*) AS N FROM ("
    "SELECT d.CODE_DOC, det.CODE_PRODUIT, "
    "(SUM(det.PRIX_UNITAIRE*(det.QUANTITE-det.QTE_BONUS)) - SUM(ISNULL(det.MT_RISTOURNE,0)))/NULLIF(SUM(det.QUANTITE),0) AS PE "
    "FROM ACH_DOCUMENT_DETAIL det JOIN ACH_DOCUMENT d ON d.CODE_DOC=det.CODE_DOC JOIN TRS_TIERS t ON t.CODE_TIERS=d.CODE_TIERS "
    "WHERE d.TYPE_DOC IN ('FF','LF') AND d.STATUS_DOC='12' AND ISNULL(d.CODE_MOTIF,'') NOT IN ('ES02','ML01','ES04') "
    "AND d.CODE_TIERS<>'CFXPERTARRIVAGE' AND t.CODE_TYPE='F' "
    "GROUP BY d.CODE_DOC, det.CODE_PRODUIT "
    "HAVING SUM(det.QUANTITE-det.QTE_BONUS)>0 AND SUM(det.PRIX_UNITAIRE*(det.QUANTITE-det.QTE_BONUS))>0 "
    "AND (SUM(det.PRIX_UNITAIRE*(det.QUANTITE-det.QTE_BONUS)) - SUM(ISNULL(det.MT_RISTOURNE,0))) > 0) x WHERE x.PE < 1")[0]["N"]
check(len(moins1) == int(ref1), f"V3 lignes < 1 DA = {len(moins1)} (SQL indépendant = {ref1}) ; total suspects tout historique = {len(sus)}")

# Effet de l'exclusion sur la synthèse
t = time.time()
v_ex = q.get_global_view(d_deb, d_fin, False, False, True)
t_view = time.time() - t
v_in = q.get_global_view(d_deb, d_fin, False, False, False)
rows_ex, rows_in = v_ex["rows"], v_in["rows"]
check(len(rows_ex) > 2900, f"Synthèse 12m (suspects exclus) = {len(rows_ex)} produits en {t_view:.2f}s")
mins_ex = [r["MIN_PRIX"] for r in rows_ex]
check(min(mins_ex) >= 1.0, f"Aucun meilleur prix < 1 DA quand suspects exclus (min = {min(mins_ex):.2f})")
bogus = [r for r in rows_in if r["MIN_PRIX"] < 1.0]
print(f"     Avec suspects inclus : {len(bogus)} produits avec un 'record min' < 1 DA (faussé)")

# Contrôle enrichissements sur un produit réel
r0 = next(r for r in rows_ex if r["VENTE_QTE"] > 0 and r["LAST_PPA"] > 0)
check(r0["COUVERTURE_J"] is None or r0["COUVERTURE_J"] >= 0, "Couverture cohérente")
chk = execute_query(
    "SELECT SUM(vd.QUANTITE - ISNULL(vd.QTE_RETOUR,0)) AS Q FROM VTE_VENTE_DETAIL vd JOIN VTE_VENTE v ON v.CODE_VENTE=vd.CODE_VENTE "
    "WHERE vd.CODE_PRODUIT=? AND v.TYPE_VENTE='VC' AND v.TYPE_VALIDATION NOT IN (0,9) AND v.DATE_VENTE >= ? AND v.DATE_VENTE < DATEADD(day,1,?)",
    [r0["CODE_PRODUIT"], v_ex["sales_start"], v_ex["sales_end"]])[0]["Q"]
check(abs(float(chk) - r0["VENTE_QTE"]) < 0.01, f"VENTE_QTE {r0['CODE_PRODUIT']} = {r0['VENTE_QTE']:.0f} (SQL = {float(chk):.0f})")
check(abs(r0["VENTE_JOUR"] - r0["VENTE_QTE"] / v_ex["sales_days"]) < 1e-9, "VENTE_JOUR = qté / jours")
check(abs(r0["MARGE_MEILLEUR_PCT"] - (r0["LAST_PPA"] - r0["BEST_PMP"]) / r0["LAST_PPA"] * 100) < 1e-9, "Marge sur PPA cohérente")
lab = sum(1 for r in rows_ex if r["LABO"])
fam = sum(1 for r in rows_ex if r["FAMILLE"])
print(f"     Produits avec labo: {lab} | avec famille: {fam} / {len(rows_ex)}")

# Cohérence NB lignes entre vues
check(len(rows_in) >= len(rows_ex), "Inclure les suspects ne réduit pas le nombre de produits")
print(f"TOTAL {time.time() - t0:.1f}s — ÉTAPES A+B (SQL) VÉRIFIÉES")
