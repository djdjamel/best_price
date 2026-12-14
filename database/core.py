"""
Socle SQL commun de BestPrice :
- Utilitaires de typage et de dates (`months_back`)
- Expression de désignation complète XpertPharm5 (`dbo.GET_DESIGNATION_PRODUIT`)
- CTE nettoyée et matérialisée `#AchatsDoc` (hors `MT_RISTOURNE_FACT` et `COUT_ACHAT`)
- Bornes temporelles du périmètre d'achats (`get_date_bounds`)
"""
from __future__ import annotations

import calendar
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from database.connection import execute_prepared, execute_query

CHUNK_SIZE = 500


def tiers_filter(include_cf: bool) -> str:
    return "t.CODE_TYPE IN ('F', 'CF')" if include_cf else "t.CODE_TYPE = 'F'"


def to_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    if isinstance(val, Decimal):
        return float(val)
    return float(val)


def to_float_or_none(val: Any) -> float | None:
    return None if val is None else float(val)


def to_date(val: Any) -> date | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    return None


def months_back(d: date, months: int) -> date:
    total = d.year * 12 + (d.month - 1) - months
    year, month = total // 12, total % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def full_desig_expr(code_expr: str) -> str:
    """Expression SQL de désignation complète XpertPharm5 (nom + dosage + unité + forme + conditionnement)."""
    return (
        "LTRIM(RTRIM(ISNULL("
        "NULLIF(LTRIM(RTRIM(dbo.GET_DESIGNATION_PRODUIT(p.DESIGNATION, p.DOSAGE, p.UNITE, p.CONDIT, frm.DESIGNATION))), ''), "
        f"ISNULL(p.DESIGNATION, {code_expr}))))"
    )


def achats_cte(
    include_cf: bool,
    has_date_filter: bool = True,
    n_codes: int = 0,
    exclude_suspects: bool = True,
) -> str:
    """
    CTE `AchatsDoc` : un enregistrement par (document, produit), avec prix net réel,
    indicateur SUSPECT / MOTIF_SUSPECT. Paramètres `?` : [date_debut, date_fin] puis codes produits.
    """
    date_cond = "AND d.DATE_DOC >= ? AND d.DATE_DOC < DATEADD(day, 1, ?)" if has_date_filter else ""
    prod_cond = ("AND det.CODE_PRODUIT IN (" + ",".join("?" * n_codes) + ")") if n_codes else ""
    tiers_cond = tiers_filter(include_cf)
    final_filter = "WHERE SUSPECT = 0" if exclude_suspects else ""

    return f"""
    WITH AchatsRaw AS (
        SELECT
            d.CODE_DOC, d.NUM_DOC, d.TYPE_DOC, d.DATE_DOC, d.CODE_TIERS,
            ISNULL(t.NOM_TIERS, d.CODE_TIERS) AS NOM_TIERS,
            ISNULL(t.CODE_TYPE, '') AS CODE_TYPE,
            det.CODE_PRODUIT,
            SUM(CAST(det.QUANTITE AS float)) AS QTE_TOTALE,
            SUM(CAST(det.QTE_BONUS AS float)) AS QTE_UG,
            SUM(CAST(det.QUANTITE - det.QTE_BONUS AS float)) AS QTE_PAYEE,
            SUM(CAST(det.PRIX_UNITAIRE AS float) * CAST(det.QUANTITE - det.QTE_BONUS AS float)) AS MONTANT_BRUT,
            SUM(CAST(ISNULL(det.MT_RISTOURNE, 0) AS float)) AS MT_RIST,
            MAX(CAST(ISNULL(det.TAUX_RISTOURNE, 0) AS float)) AS TAUX_RIST,
            MAX(CAST(det.PPA AS float)) AS PPA,
            MIN(det.DATE_PEREMPTION) AS DATE_PEREMPTION,
            MAX(CAST(ISNULL(det.TAUX_TVA, 0) AS float)) AS MAX_TAUX_TVA
        FROM ACH_DOCUMENT_DETAIL det
        INNER JOIN ACH_DOCUMENT d ON d.CODE_DOC = det.CODE_DOC
        INNER JOIN TRS_TIERS t ON t.CODE_TIERS = d.CODE_TIERS
        WHERE d.TYPE_DOC IN ('FF', 'LF')
          AND d.STATUS_DOC = '12'
          AND ISNULL(d.CODE_MOTIF, '') NOT IN ('ES02', 'ML01', 'ES04')
          AND d.CODE_TIERS <> 'CFXPERTARRIVAGE'
          AND {tiers_cond}
          {date_cond}
          {prod_cond}
        GROUP BY
            d.CODE_DOC, d.NUM_DOC, d.TYPE_DOC, d.DATE_DOC,
            d.CODE_TIERS, ISNULL(t.NOM_TIERS, d.CODE_TIERS), ISNULL(t.CODE_TYPE, ''),
            det.CODE_PRODUIT
        HAVING SUM(CAST(det.QUANTITE - det.QTE_BONUS AS float)) > 0.0
           AND SUM(CAST(det.PRIX_UNITAIRE AS float) * CAST(det.QUANTITE - det.QTE_BONUS AS float)) > 0.0
    ),
    AchatsNet AS (
        SELECT
            r.*,
            r.MONTANT_BRUT - r.MT_RIST AS MONTANT_PAYE,
            (r.MONTANT_BRUT - r.MT_RIST) / NULLIF(r.QTE_TOTALE, 0.0) AS PRIX_EFFECTIF,
            r.MONTANT_BRUT / NULLIF(r.QTE_PAYEE, 0.0) AS PU_BRUT,
            (r.QTE_UG / NULLIF(r.QTE_TOTALE, 0.0)) * 100.0 AS PCT_UG,
            CASE WHEN r.DATE_PEREMPTION IS NOT NULL
                 THEN DATEDIFF(day, r.DATE_DOC, r.DATE_PEREMPTION) / 30.4375
                 ELSE NULL END AS MOIS_PEREMPTION
        FROM AchatsRaw r
        WHERE r.MONTANT_BRUT - r.MT_RIST > 0.0
    ),
    AchatsRank AS (
        SELECT
            n.*,
            ROW_NUMBER() OVER (PARTITION BY n.CODE_PRODUIT ORDER BY n.PRIX_EFFECTIF) AS RN_P,
            COUNT(*) OVER (PARTITION BY n.CODE_PRODUIT) AS NB_ACHATS_PROD
        FROM AchatsNet n
    ),
    MedProd AS (
        SELECT CODE_PRODUIT, AVG(PRIX_EFFECTIF) AS PRIX_MEDIAN
        FROM AchatsRank
        WHERE RN_P IN ((NB_ACHATS_PROD + 1) / 2, (NB_ACHATS_PROD + 2) / 2)
        GROUP BY CODE_PRODUIT
    ),
    AchatsMed AS (
        SELECT r.*, mp.PRIX_MEDIAN
        FROM AchatsRank r
        INNER JOIN MedProd mp ON mp.CODE_PRODUIT = r.CODE_PRODUIT
    ),
    AchatsFlag AS (
        SELECT
            m.*,
            CASE
                WHEN m.PRIX_EFFECTIF < 1.0 THEN 1
                WHEN m.TAUX_RIST >= 50.0 THEN 1
                WHEN m.NB_ACHATS_PROD >= 3 AND m.PRIX_MEDIAN > 0.0
                     AND (m.PRIX_EFFECTIF > 5.0 * m.PRIX_MEDIAN OR m.PRIX_EFFECTIF < m.PRIX_MEDIAN / 5.0) THEN 1
                ELSE 0
            END AS SUSPECT,
            CASE
                WHEN m.PRIX_EFFECTIF < 1.0 THEN 'Prix < 1 DA'
                WHEN m.TAUX_RIST >= 50.0 THEN 'Remise ligne >= 50 %'
                WHEN m.NB_ACHATS_PROD >= 3 AND m.PRIX_MEDIAN > 0.0
                     AND (m.PRIX_EFFECTIF > 5.0 * m.PRIX_MEDIAN OR m.PRIX_EFFECTIF < m.PRIX_MEDIAN / 5.0)
                     THEN 'Prix hors norme (x5 de la mediane)'
                ELSE ''
            END AS MOTIF_SUSPECT
        FROM AchatsMed m
    ),
    AchatsDoc AS (
        SELECT * FROM AchatsFlag
        {final_filter}
    )"""


def query_achats(
    include_cf: bool,
    n_codes: int,
    exclude_suspects: bool,
    prep_params: list[Any],
    sql: str,
    params: list[Any] | None = None,
) -> list[dict[str, Any]]:
    """
    Matérialise une seule fois les achats nettoyés dans `#AchatsDoc` (même lot SQL),
    puis exécute `sql` qui la lit.
    """
    prep = (
        "IF OBJECT_ID('tempdb..#AchatsDoc') IS NOT NULL DROP TABLE #AchatsDoc; "
        + achats_cte(include_cf, True, n_codes, exclude_suspects)
        + " SELECT * INTO #AchatsDoc FROM AchatsDoc"
    )
    return execute_prepared(prep, prep_params, sql, params)


def get_date_bounds(include_cf: bool = False) -> dict[str, Any]:
    """min_date, max_date, nb_docs, nb_produits sur le périmètre d'achats nettoyé."""
    sql = f"""
    SELECT
        MIN(d.DATE_DOC) AS min_date,
        MAX(d.DATE_DOC) AS max_date,
        COUNT(DISTINCT d.CODE_DOC) AS nb_docs,
        COUNT(DISTINCT det.CODE_PRODUIT) AS nb_produits
    FROM ACH_DOCUMENT_DETAIL det
    INNER JOIN ACH_DOCUMENT d ON d.CODE_DOC = det.CODE_DOC
    INNER JOIN TRS_TIERS t ON t.CODE_TIERS = d.CODE_TIERS
    WHERE d.TYPE_DOC IN ('FF', 'LF')
      AND d.STATUS_DOC = '12'
      AND ISNULL(d.CODE_MOTIF, '') NOT IN ('ES02', 'ML01', 'ES04')
      AND d.CODE_TIERS <> 'CFXPERTARRIVAGE'
      AND {tiers_filter(include_cf)}
      AND (det.QUANTITE - det.QTE_BONUS) > 0
      AND det.PRIX_UNITAIRE > 0
    """
    rows = execute_query(sql)
    if not rows:
        return {"min_date": None, "max_date": None, "nb_docs": 0, "nb_produits": 0}
    r = rows[0]
    return {
        "min_date": to_date(r.get("min_date")),
        "max_date": to_date(r.get("max_date")),
        "nb_docs": int(r.get("nb_docs") or 0),
        "nb_produits": int(r.get("nb_produits") or 0),
    }
