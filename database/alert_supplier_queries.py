"""
Requêtes dédiées aux Alertes Prix (hausses fournisseurs & lignes suspectes)
et aux statistiques agrégées de la Vue Fournisseurs.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from database.core import full_desig_expr, months_back, query_achats, to_date, to_float, to_float_or_none


def get_suspects(
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
) -> list[dict[str, Any]]:
    """Lignes d'achat marquées « prix suspect » sur la période (avec motif et quantités)."""
    sql = f"""
    SELECT a.CODE_PRODUIT, {full_desig_expr("a.CODE_PRODUIT")} AS DESIGNATION,
           a.CODE_TIERS, a.NOM_TIERS, a.DATE_DOC, a.NUM_DOC, a.CODE_DOC,
           a.QTE_TOTALE, a.QTE_PAYEE, a.QTE_UG, a.PU_BRUT, a.TAUX_RIST,
           a.PRIX_EFFECTIF, a.PRIX_MEDIAN, a.MOTIF_SUSPECT
    FROM #AchatsDoc a
    LEFT JOIN STK_PRODUITS p ON p.CODE_PRODUIT = a.CODE_PRODUIT
    LEFT JOIN BSE_PRODUIT_FORMES frm ON frm.CODE = p.CODE_FORME
    WHERE a.SUSPECT = 1
    ORDER BY a.DATE_DOC DESC, a.CODE_DOC DESC
    """
    rows = query_achats(include_cf, 0, False, [date_debut, date_fin], sql)
    return [{
        "CODE_PRODUIT": r["CODE_PRODUIT"],
        "DESIGNATION": r["DESIGNATION"],
        "CODE_TIERS": r["CODE_TIERS"],
        "NOM_TIERS": r["NOM_TIERS"],
        "DATE_DOC": to_date(r["DATE_DOC"]),
        "NUM_DOC": r["NUM_DOC"] or r["CODE_DOC"],
        "QTE_TOTALE": to_float(r["QTE_TOTALE"]),
        "QTE_PAYEE": to_float(r["QTE_PAYEE"]),
        "QTE_UG": to_float(r["QTE_UG"]),
        "PU_BRUT": to_float(r["PU_BRUT"]),
        "TAUX_RIST": to_float(r["TAUX_RIST"]),
        "PRIX_EFFECTIF": to_float(r["PRIX_EFFECTIF"]),
        "PRIX_MEDIAN": to_float(r["PRIX_MEDIAN"]),
        "MOTIF_SUSPECT": r["MOTIF_SUSPECT"],
    } for r in rows]


def get_price_hausses(
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
    seuil_pct: float = 5.0,
    exclude_suspects: bool = True,
) -> list[dict[str, Any]]:
    """
    Pour chaque (produit, fournisseur) : dernier achat de la période comparé à l'achat précédent
    du même fournisseur (recherché jusqu'à 12 mois avant le début de la période).
    Retourne ceux dont la hausse est >= seuil_pct.
    """
    ext_start = months_back(date_debut, 12)
    sql = f"""
    WITH Seq AS (
        SELECT
            CODE_PRODUIT, CODE_TIERS, NOM_TIERS, CODE_DOC, NUM_DOC, DATE_DOC, PRIX_EFFECTIF, QTE_TOTALE, QTE_UG,
            ROW_NUMBER() OVER (PARTITION BY CODE_PRODUIT, CODE_TIERS ORDER BY DATE_DOC DESC, CODE_DOC DESC) AS RN_D
        FROM #AchatsDoc
    )
    SELECT s.CODE_PRODUIT, {full_desig_expr("s.CODE_PRODUIT")} AS DESIGNATION,
           s.CODE_TIERS, s.NOM_TIERS, s.DATE_DOC, ISNULL(NULLIF(s.NUM_DOC, ''), s.CODE_DOC) AS NUM_DOC,
           s.PRIX_EFFECTIF, prev.PRIX_EFFECTIF AS PRIX_PREC, prev.DATE_DOC AS DATE_PREC,
           s.QTE_TOTALE, s.QTE_UG,
           (s.PRIX_EFFECTIF - prev.PRIX_EFFECTIF) AS ECART_DA,
           (s.PRIX_EFFECTIF - prev.PRIX_EFFECTIF) / prev.PRIX_EFFECTIF * 100.0 AS HAUSSE_PCT
    FROM Seq s
    INNER JOIN Seq prev ON prev.CODE_PRODUIT = s.CODE_PRODUIT AND prev.CODE_TIERS = s.CODE_TIERS AND prev.RN_D = 2
    LEFT JOIN STK_PRODUITS p ON p.CODE_PRODUIT = s.CODE_PRODUIT
    LEFT JOIN BSE_PRODUIT_FORMES frm ON frm.CODE = p.CODE_FORME
    WHERE s.RN_D = 1
      AND prev.PRIX_EFFECTIF > 0.0
      AND s.DATE_DOC >= ?
      AND (s.PRIX_EFFECTIF - prev.PRIX_EFFECTIF) / prev.PRIX_EFFECTIF * 100.0 >= ?
    ORDER BY HAUSSE_PCT DESC
    """
    rows = query_achats(include_cf, 0, exclude_suspects, [ext_start, date_fin], sql, [date_debut, float(seuil_pct)])
    return [{
        "CODE_PRODUIT": r["CODE_PRODUIT"],
        "DESIGNATION": r["DESIGNATION"],
        "CODE_TIERS": r["CODE_TIERS"],
        "NOM_TIERS": r["NOM_TIERS"],
        "DATE_DOC": to_date(r["DATE_DOC"]),
        "NUM_DOC": r["NUM_DOC"] or "",
        "PRIX_EFFECTIF": to_float(r["PRIX_EFFECTIF"]),
        "PRIX_PREC": to_float(r["PRIX_PREC"]),
        "DATE_PREC": to_date(r["DATE_PREC"]),
        "QTE_TOTALE": to_float(r["QTE_TOTALE"]),
        "QTE_UG": to_float(r["QTE_UG"]),
        "ECART_DA": to_float(r["ECART_DA"]),
        "HAUSSE_PCT": to_float(r["HAUSSE_PCT"]),
    } for r in rows]


def get_supplier_product_stats(
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
    exclude_suspects: bool = True,
) -> list[dict[str, Any]]:
    """Une ligne par (produit, fournisseur) avec le meilleur prix moyen du produit (pour classer les fournisseurs)."""
    sql = """
    WITH FournProd AS (
        SELECT
            CODE_PRODUIT, CODE_TIERS, NOM_TIERS,
            SUM(MONTANT_PAYE) / NULLIF(SUM(QTE_TOTALE), 0.0) AS PMP,
            SUM(MONTANT_PAYE) AS MONTANT,
            SUM(QTE_TOTALE) AS QTE,
            SUM(QTE_UG) AS UG,
            COUNT(*) AS NB_ACHATS,
            SUM(CASE WHEN MOIS_PEREMPTION IS NOT NULL THEN MOIS_PEREMPTION * QTE_TOTALE ELSE 0 END) AS PER_X_QTE,
            SUM(CASE WHEN MOIS_PEREMPTION IS NOT NULL THEN QTE_TOTALE ELSE 0 END) AS PER_QTE,
            STDEV(PRIX_EFFECTIF) / NULLIF(AVG(PRIX_EFFECTIF), 0.0) AS CV
        FROM #AchatsDoc
        GROUP BY CODE_PRODUIT, CODE_TIERS, NOM_TIERS
    ),
    ProdStat AS (
        SELECT CODE_PRODUIT, COUNT(*) AS NB_F, MIN(PMP) AS BEST_PMP
        FROM FournProd
        GROUP BY CODE_PRODUIT
    )
    SELECT fp.CODE_PRODUIT, fp.CODE_TIERS, fp.NOM_TIERS, fp.PMP, fp.MONTANT, fp.QTE, fp.UG, fp.NB_ACHATS,
           fp.PER_X_QTE, fp.PER_QTE, fp.CV, ps.NB_F, ps.BEST_PMP
    FROM FournProd fp
    INNER JOIN ProdStat ps ON ps.CODE_PRODUIT = fp.CODE_PRODUIT
    """
    rows = query_achats(include_cf, 0, exclude_suspects, [date_debut, date_fin], sql)
    return [{
        "CODE_PRODUIT": r["CODE_PRODUIT"],
        "CODE_TIERS": r["CODE_TIERS"],
        "NOM_TIERS": r["NOM_TIERS"],
        "PMP": to_float(r["PMP"]),
        "MONTANT": to_float(r["MONTANT"]),
        "QTE": to_float(r["QTE"]),
        "UG": to_float(r["UG"]),
        "NB_ACHATS": int(r["NB_ACHATS"] or 0),
        "PER_X_QTE": to_float(r["PER_X_QTE"]),
        "PER_QTE": to_float(r["PER_QTE"]),
        "CV": to_float_or_none(r["CV"]),
        "NB_F": int(r["NB_F"] or 0),
        "BEST_PMP": to_float(r["BEST_PMP"]),
    } for r in rows]


def get_supplier_activity(
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
    exclude_suspects: bool = True,
) -> list[dict[str, Any]]:
    """Activité par fournisseur : documents, mois actifs, dernier achat, nom."""
    sql = """
    SELECT CODE_TIERS, MAX(NOM_TIERS) AS NOM_TIERS, MAX(CODE_TYPE) AS CODE_TYPE,
           COUNT(DISTINCT CODE_DOC) AS NB_DOCS,
           COUNT(DISTINCT CONVERT(char(7), DATE_DOC, 120)) AS NB_MOIS,
           MAX(DATE_DOC) AS LAST_DATE
    FROM #AchatsDoc
    GROUP BY CODE_TIERS
    """
    rows = query_achats(include_cf, 0, exclude_suspects, [date_debut, date_fin], sql)
    return [{
        "CODE_TIERS": r["CODE_TIERS"],
        "NOM_TIERS": r["NOM_TIERS"],
        "CODE_TYPE": r["CODE_TYPE"],
        "NB_DOCS": int(r["NB_DOCS"] or 0),
        "NB_MOIS": int(r["NB_MOIS"] or 0),
        "LAST_DATE": to_date(r["LAST_DATE"]),
    } for r in rows]
