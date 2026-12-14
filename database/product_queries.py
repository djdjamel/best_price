"""
Requêtes dédiées à la Fiche Produit et à la préparation de la Liste d'Achat :
- `get_product_info` : désignation complète, code-barres, stock actuel, dernier PPA
- `get_product_suppliers` : classement comparatif des fournisseurs d'un produit
- `get_purchase_rows` / `get_product_history` : actes d'achat détaillés par document
"""
from __future__ import annotations

from datetime import date
from typing import Any

from database.connection import execute_query
from database.core import CHUNK_SIZE, full_desig_expr, query_achats, to_date, to_float, to_float_or_none


def get_product_info(code_produit: str) -> dict[str, Any] | None:
    """Informations générales du produit (désignation complète, code-barres, stock, dernier PPA)."""
    sql = f"""
    SELECT
        p.CODE_PRODUIT,
        {full_desig_expr("p.CODE_PRODUIT")} AS DESIGNATION,
        COALESCE(
            NULLIF(LTRIM(RTRIM(p.CODE_BARRE)), ''),
            (SELECT TOP 1 NULLIF(LTRIM(RTRIM(s.CODE_BARRE_LOT)), '')
             FROM STK_STOCK s
             WHERE s.CODE_PRODUIT = p.CODE_PRODUIT AND s.CODE_BARRE_LOT IS NOT NULL AND s.CODE_BARRE_LOT <> ''
             ORDER BY s.ID_STOCK DESC),
            NULLIF(LTRIM(RTRIM(CAST(p.CODE_PRODUIT_CB AS varchar(50)))), ''),
            ''
        ) AS CODE_BARRE,
        ISNULL((SELECT SUM(CAST(s.QUANTITE AS float)) FROM STK_STOCK s WHERE s.CODE_PRODUIT = p.CODE_PRODUIT), 0.0) AS STOCK_ACTUEL,
        ISNULL((SELECT TOP 1 CAST(det.PPA AS float)
                FROM ACH_DOCUMENT_DETAIL det
                INNER JOIN ACH_DOCUMENT d ON d.CODE_DOC = det.CODE_DOC
                WHERE det.CODE_PRODUIT = p.CODE_PRODUIT AND det.PPA > 0
                ORDER BY d.DATE_DOC DESC, det.CODE_DOC DESC), 0.0) AS LAST_PPA
    FROM STK_PRODUITS p
    LEFT JOIN BSE_PRODUIT_FORMES frm ON frm.CODE = p.CODE_FORME
    WHERE p.CODE_PRODUIT = ?
    """
    rows = execute_query(sql, [code_produit])
    if not rows:
        return None
    r = rows[0]
    return {
        "CODE_PRODUIT": r["CODE_PRODUIT"],
        "DESIGNATION": r["DESIGNATION"],
        "CODE_BARRE": r["CODE_BARRE"] or "",
        "STOCK_ACTUEL": to_float(r["STOCK_ACTUEL"]),
        "LAST_PPA": to_float(r["LAST_PPA"]),
    }


def get_product_suppliers(
    code_produit: str,
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
    exclude_suspects: bool = True,
) -> list[dict[str, Any]]:
    """Classement comparatif de tous les fournisseurs d'un produit sur la période."""
    sql = """
    WITH AggFourn AS (
        SELECT
            CODE_TIERS, NOM_TIERS, CODE_TYPE,
            COUNT(*) AS NB_ACHATS,
            SUM(QTE_TOTALE) AS QTE_TOTALE,
            SUM(QTE_PAYEE) AS QTE_PAYEE,
            SUM(QTE_UG) AS QTE_UG,
            (SUM(QTE_UG) / NULLIF(SUM(QTE_TOTALE), 0.0)) * 100.0 AS PCT_UG_MOY,
            SUM(MONTANT_BRUT) / NULLIF(SUM(QTE_PAYEE), 0.0) AS PU_BRUT_MOY,
            SUM(MONTANT_PAYE) / NULLIF(SUM(QTE_TOTALE), 0.0) AS PMP_EFFECTIF,
            AVG(MOIS_PEREMPTION) AS PEREMPTION_MOY_MOIS,
            STDEV(PRIX_EFFECTIF) / NULLIF(AVG(PRIX_EFFECTIF), 0.0) AS CV,
            COUNT(DISTINCT CONVERT(char(7), DATE_DOC, 120)) AS NB_MOIS
        FROM #AchatsDoc
        GROUP BY CODE_TIERS, NOM_TIERS, CODE_TYPE
    ),
    MinFourn AS (
        SELECT
            CODE_TIERS,
            PRIX_EFFECTIF AS MIN_PRIX, DATE_DOC AS MIN_DATE, QTE_TOTALE AS MIN_QTE, QTE_UG AS MIN_UG,
            ROW_NUMBER() OVER (PARTITION BY CODE_TIERS ORDER BY PRIX_EFFECTIF ASC, DATE_DOC DESC, CODE_DOC DESC) AS rn
        FROM #AchatsDoc
    ),
    LastFourn AS (
        SELECT
            CODE_TIERS,
            PRIX_EFFECTIF AS LAST_PRIX, DATE_DOC AS LAST_DATE, QTE_TOTALE AS LAST_QTE, QTE_UG AS LAST_UG, PPA AS LAST_PPA,
            ROW_NUMBER() OVER (PARTITION BY CODE_TIERS ORDER BY DATE_DOC DESC, CODE_DOC DESC) AS rn
        FROM #AchatsDoc
    )
    SELECT
        a.CODE_TIERS, a.NOM_TIERS, a.CODE_TYPE, a.NB_ACHATS, a.QTE_TOTALE, a.QTE_PAYEE, a.QTE_UG,
        a.PCT_UG_MOY, a.PU_BRUT_MOY, a.PMP_EFFECTIF, a.CV, a.NB_MOIS,
        mf.MIN_PRIX, mf.MIN_DATE, mf.MIN_QTE, mf.MIN_UG,
        lf.LAST_PRIX, lf.LAST_DATE, lf.LAST_QTE, lf.LAST_UG, lf.LAST_PPA,
        CASE WHEN lf.LAST_PPA > 0.0 THEN ((lf.LAST_PPA - a.PMP_EFFECTIF) / lf.LAST_PPA) * 100.0 ELSE NULL END AS GAIN_PPA_PCT,
        a.PEREMPTION_MOY_MOIS
    FROM AggFourn a
    INNER JOIN MinFourn mf ON mf.CODE_TIERS = a.CODE_TIERS AND mf.rn = 1
    INNER JOIN LastFourn lf ON lf.CODE_TIERS = a.CODE_TIERS AND lf.rn = 1
    ORDER BY a.PMP_EFFECTIF ASC, a.QTE_TOTALE DESC
    """

    rows = query_achats(include_cf, 1, exclude_suspects, [date_debut, date_fin, code_produit], sql)
    if not rows:
        return []

    best_pmp = to_float(rows[0]["PMP_EFFECTIF"])
    result: list[dict[str, Any]] = []
    for idx, r in enumerate(rows, start=1):
        pmp = to_float(r["PMP_EFFECTIF"])
        result.append({
            "RANG": idx,
            "CODE_TIERS": r["CODE_TIERS"],
            "NOM_TIERS": r["NOM_TIERS"],
            "CODE_TYPE": r["CODE_TYPE"],
            "NB_ACHATS": int(r["NB_ACHATS"] or 0),
            "NB_MOIS": int(r["NB_MOIS"] or 0),
            "QTE_TOTALE": to_float(r["QTE_TOTALE"]),
            "QTE_PAYEE": to_float(r["QTE_PAYEE"]),
            "QTE_UG": to_float(r["QTE_UG"]),
            "PCT_UG_MOY": to_float(r["PCT_UG_MOY"]),
            "PU_BRUT_MOY": to_float(r["PU_BRUT_MOY"]),
            "PMP_EFFECTIF": pmp,
            "CV": to_float_or_none(r["CV"]),
            "MIN_PRIX": to_float(r["MIN_PRIX"]),
            "MIN_DATE": to_date(r["MIN_DATE"]),
            "MIN_QTE": to_float(r["MIN_QTE"]),
            "MIN_UG": to_float(r["MIN_UG"]),
            "LAST_PRIX": to_float(r["LAST_PRIX"]),
            "LAST_DATE": to_date(r["LAST_DATE"]),
            "LAST_QTE": to_float(r["LAST_QTE"]),
            "LAST_UG": to_float(r["LAST_UG"]),
            "LAST_PPA": to_float(r["LAST_PPA"]),
            "GAIN_PPA_PCT": to_float_or_none(r["GAIN_PPA_PCT"]),
            "PEREMPTION_MOY_MOIS": to_float_or_none(r["PEREMPTION_MOY_MOIS"]),
            "ECART_VS_BEST_DA": pmp - best_pmp,
            "ECART_VS_BEST_PCT": ((pmp - best_pmp) / best_pmp * 100.0) if best_pmp > 0 else 0.0,
        })
    return result


def get_purchase_rows(
    codes: list[str],
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
    exclude_suspects: bool = False,
) -> list[dict[str, Any]]:
    """
    Actes d'achat (un par document et produit) pour une liste de produits, du plus récent au plus ancien.
    Sert à l'historique, au graphique, au simulateur et à l'estimation de la liste d'achat.
    """
    out: list[dict[str, Any]] = []
    codes = [c for c in dict.fromkeys(codes) if c]
    for i in range(0, len(codes), CHUNK_SIZE):
        chunk = codes[i:i + CHUNK_SIZE]
        sql = """
        SELECT
            a.CODE_PRODUIT, a.DATE_DOC, a.TYPE_DOC, a.NUM_DOC, a.CODE_DOC, a.CODE_TIERS, a.NOM_TIERS,
            a.QTE_TOTALE, a.QTE_PAYEE, a.QTE_UG, a.PCT_UG, a.PU_BRUT, a.PRIX_EFFECTIF, a.PPA,
            a.DATE_PEREMPTION, a.MOIS_PEREMPTION, a.TAUX_RIST, a.MAX_TAUX_TVA,
            a.SUSPECT, a.MOTIF_SUSPECT, a.PRIX_MEDIAN
        FROM #AchatsDoc a
        ORDER BY a.DATE_DOC DESC, a.CODE_DOC DESC
        """
        for r in query_achats(include_cf, len(chunk), exclude_suspects, [date_debut, date_fin, *chunk], sql):
            out.append({
                "CODE_PRODUIT": r["CODE_PRODUIT"],
                "DATE_DOC": to_date(r["DATE_DOC"]),
                "TYPE_DOC": r["TYPE_DOC"],
                "NUM_DOC": r["NUM_DOC"] or r["CODE_DOC"],
                "CODE_DOC": r["CODE_DOC"],
                "CODE_TIERS": r["CODE_TIERS"],
                "NOM_TIERS": r["NOM_TIERS"],
                "QTE_TOTALE": to_float(r["QTE_TOTALE"]),
                "QTE_PAYEE": to_float(r["QTE_PAYEE"]),
                "QTE_UG": to_float(r["QTE_UG"]),
                "PCT_UG": to_float(r["PCT_UG"]),
                "PU_BRUT": to_float(r["PU_BRUT"]),
                "PRIX_EFFECTIF": to_float(r["PRIX_EFFECTIF"]),
                "PPA": to_float(r["PPA"]),
                "DATE_PEREMPTION": to_date(r["DATE_PEREMPTION"]),
                "MOIS_PEREMPTION": to_float_or_none(r["MOIS_PEREMPTION"]),
                "TAUX_RIST": to_float(r["TAUX_RIST"]),
                "MAX_TAUX_TVA": to_float(r["MAX_TAUX_TVA"]),
                "SUSPECT": int(r["SUSPECT"] or 0),
                "MOTIF_SUSPECT": r["MOTIF_SUSPECT"] or "",
                "PRIX_MEDIAN": to_float(r["PRIX_MEDIAN"]),
            })
    out.sort(key=lambda x: (x["DATE_DOC"] or date.min, x["CODE_DOC"]), reverse=True)
    return out


def get_product_history(
    code_produit: str,
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
    code_tiers: str | None = None,
) -> list[dict[str, Any]]:
    """Historique détaillé d'un produit (toutes les lignes, y compris suspectes, avec indicateur)."""
    rows = get_purchase_rows([code_produit], date_debut, date_fin, include_cf, exclude_suspects=False)
    if code_tiers:
        rows = [r for r in rows if r["CODE_TIERS"] == code_tiers]
    return rows
