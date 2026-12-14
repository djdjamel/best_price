"""
Requêtes SQL d'analyse et de comparaison des prix d'achat fournisseurs.

Règles métier :
- Jamais de MT_RISTOURNE_FACT ni de COUT_ACHAT.
- Périmètre : TYPE_DOC IN ('FF','LF'), STATUS_DOC = '12', CODE_MOTIF hors ('ES02','ML01','ES04'),
  CODE_TIERS <> 'CFXPERTARRIVAGE', CODE_TYPE = 'F' (ou IN ('F','CF') si include_cf).
- QUANTITE (ACH_DOCUMENT_DETAIL) = quantité totale reçue = payée + QTE_BONUS (UG).
- Agrégation par (CODE_DOC, CODE_PRODUIT) avant tout calcul de prix.
- Prix effectif = (Σ PRIX_UNITAIRE × (QUANTITE − QTE_BONUS) − Σ MT_RISTOURNE) / Σ QUANTITE
  (MT_RISTOURNE = remise de LIGNE ; la remise pied de facture n'est jamais utilisée).
- Prix « suspects » : prix effectif < 1 DA, remise ligne >= 50 %, ou prix à plus de 5x / moins de 1/5
  de la médiane du produit (règle valable à partir de 3 achats).
- Ventes : VTE_VENTE.TYPE_VENTE = 'VC', TYPE_VALIDATION NOT IN (0, 9), quantité nette = QUANTITE − QTE_RETOUR
  (les retours comptoir RC sont déjà répercutés dans QTE_RETOUR : on ne les retranche pas une 2e fois).
"""
from __future__ import annotations

import calendar
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from database.connection import execute_prepared, execute_query

_CHUNK = 500


# ───────────────────────── Utilitaires ─────────────────────────

def _tiers_filter(include_cf: bool) -> str:
    return "t.CODE_TYPE IN ('F', 'CF')" if include_cf else "t.CODE_TYPE = 'F'"


def _f(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    if isinstance(val, Decimal):
        return float(val)
    return float(val)


def _fn(val: Any) -> float | None:
    return None if val is None else float(val)


def _d(val: Any) -> date | None:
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


def _full_desig_expr(code_expr: str) -> str:
    """Expression SQL de désignation complète XpertPharm5 (nom + dosage + unité + forme + conditionnement)."""
    return (
        "LTRIM(RTRIM(ISNULL("
        "NULLIF(LTRIM(RTRIM(dbo.GET_DESIGNATION_PRODUIT(p.DESIGNATION, p.DOSAGE, p.UNITE, p.CONDIT, frm.DESIGNATION))), ''), "
        f"ISNULL(p.DESIGNATION, {code_expr}))))"
    )


def _query_achats(
    include_cf: bool,
    n_codes: int,
    exclude_suspects: bool,
    prep_params: list[Any],
    sql: str,
    params: list[Any] | None = None,
) -> list[dict[str, Any]]:
    """
    Matérialise une seule fois les achats nettoyés dans la table temporaire #AchatsDoc
    (même connexion), puis exécute `sql` qui la lit. Évite de recalculer la CTE à chaque référence.
    """
    prep = (
        "IF OBJECT_ID('tempdb..#AchatsDoc') IS NOT NULL DROP TABLE #AchatsDoc; "
        + _achats_cte(include_cf, True, n_codes, exclude_suspects)
        + " SELECT * INTO #AchatsDoc FROM AchatsDoc"
    )
    return execute_prepared(prep, prep_params, sql, params)


def _achats_cte(
    include_cf: bool,
    has_date_filter: bool = True,
    n_codes: int = 0,
    exclude_suspects: bool = True,
) -> str:
    """
    CTE `AchatsDoc` : un enregistrement par (document, produit), avec prix effectif net,
    indicateur SUSPECT / MOTIF_SUSPECT. Paramètres `?` : [date_debut, date_fin] puis les codes produits.
    """
    date_cond = "AND d.DATE_DOC >= ? AND d.DATE_DOC < DATEADD(day, 1, ?)" if has_date_filter else ""
    prod_cond = ("AND det.CODE_PRODUIT IN (" + ",".join("?" * n_codes) + ")") if n_codes else ""
    tiers_cond = _tiers_filter(include_cf)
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


# ───────────────────────── Bornes ─────────────────────────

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
      AND {_tiers_filter(include_cf)}
      AND (det.QUANTITE - det.QTE_BONUS) > 0
      AND det.PRIX_UNITAIRE > 0
    """
    rows = execute_query(sql)
    if not rows:
        return {"min_date": None, "max_date": None, "nb_docs": 0, "nb_produits": 0}
    r = rows[0]
    return {
        "min_date": _d(r.get("min_date")),
        "max_date": _d(r.get("max_date")),
        "nb_docs": int(r.get("nb_docs") or 0),
        "nb_produits": int(r.get("nb_produits") or 0),
    }


# ───────────────────────── Ventes (rotation) ─────────────────────────

def get_sales_rotation(d_deb: date, d_fin: date) -> dict[str, Any]:
    """
    Quantités nettes vendues par produit (VC validées moins retours) sur la fenêtre
    [max(d_deb, 1ère vente), min(d_fin, dernière vente)].
    """
    bounds = execute_query(
        "SELECT MIN(DATE_VENTE) AS MIN_D, MAX(DATE_VENTE) AS MAX_D FROM VTE_VENTE "
        "WHERE TYPE_VENTE = 'VC' AND TYPE_VALIDATION NOT IN (0, 9)"
    )
    min_d = _d(bounds[0]["MIN_D"]) if bounds else None
    max_d = _d(bounds[0]["MAX_D"]) if bounds else None
    empty = {"by_code": {}, "nb_jours": 0, "start": None, "end": None}
    if not min_d or not max_d:
        return empty

    start = max(d_deb, min_d)
    end = min(d_fin, max_d)
    if start > end:
        return empty

    sql = """
    SELECT vd.CODE_PRODUIT,
           SUM(CAST(vd.QUANTITE AS float) - CAST(ISNULL(vd.QTE_RETOUR, 0) AS float)) AS QTE_NETTE
    FROM VTE_VENTE_DETAIL vd
    INNER JOIN VTE_VENTE v ON v.CODE_VENTE = vd.CODE_VENTE
    WHERE v.TYPE_VENTE = 'VC'
      AND v.TYPE_VALIDATION NOT IN (0, 9)
      AND v.DATE_VENTE >= ? AND v.DATE_VENTE < DATEADD(day, 1, ?)
    GROUP BY vd.CODE_PRODUIT
    """
    rows = execute_query(sql, [start, end])
    return {
        "by_code": {r["CODE_PRODUIT"]: _f(r["QTE_NETTE"]) for r in rows},
        "nb_jours": (end - start).days + 1,
        "start": start,
        "end": end,
    }


# ───────────────────────── Synthèse globale ─────────────────────────

def get_global_comparison(
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
    only_multi: bool = True,
    exclude_suspects: bool = True,
) -> list[dict[str, Any]]:
    """Synthèse comparative de tous les produits achetés sur la période (sans les ventes)."""
    multi_filter = "WHERE psum.NB_FOURNISSEURS >= 2" if only_multi else ""

    sql = f"""
    WITH FournStats AS (
        SELECT
            CODE_PRODUIT, CODE_TIERS, NOM_TIERS,
            SUM(MONTANT_PAYE) / NULLIF(SUM(QTE_TOTALE), 0.0) AS PMP_EFFECTIF,
            SUM(QTE_TOTALE) AS QTE_TOTALE_FOURN
        FROM #AchatsDoc
        GROUP BY CODE_PRODUIT, CODE_TIERS, NOM_TIERS
    ),
    BestPmp AS (
        SELECT
            CODE_PRODUIT,
            CODE_TIERS AS BEST_PMP_TIERS,
            NOM_TIERS AS BEST_PMP_NOM,
            PMP_EFFECTIF AS BEST_PMP,
            ROW_NUMBER() OVER (
                PARTITION BY CODE_PRODUIT
                ORDER BY PMP_EFFECTIF ASC, QTE_TOTALE_FOURN DESC, NOM_TIERS ASC
            ) AS rn
        FROM FournStats
    ),
    MinDoc AS (
        SELECT
            CODE_PRODUIT,
            CODE_TIERS AS MIN_TIERS,
            NOM_TIERS AS MIN_TIERS_NOM,
            PRIX_EFFECTIF AS MIN_PRIX,
            DATE_DOC AS MIN_DATE,
            QTE_TOTALE AS MIN_QTE,
            QTE_UG AS MIN_UG,
            ROW_NUMBER() OVER (
                PARTITION BY CODE_PRODUIT
                ORDER BY PRIX_EFFECTIF ASC, DATE_DOC DESC, CODE_DOC DESC
            ) AS rn
        FROM #AchatsDoc
    ),
    LastDoc AS (
        SELECT
            CODE_PRODUIT,
            CODE_TIERS AS LAST_TIERS,
            NOM_TIERS AS LAST_NOM,
            PRIX_EFFECTIF AS LAST_PRIX,
            DATE_DOC AS LAST_DATE,
            QTE_TOTALE AS LAST_QTE,
            QTE_UG AS LAST_UG,
            PPA AS LAST_PPA,
            ROW_NUMBER() OVER (
                PARTITION BY CODE_PRODUIT
                ORDER BY DATE_DOC DESC, CODE_DOC DESC
            ) AS rn
        FROM #AchatsDoc
    ),
    ProdSum AS (
        SELECT
            CODE_PRODUIT,
            COUNT(DISTINCT CODE_TIERS) AS NB_FOURNISSEURS,
            COUNT(*) AS NB_ACHATS,
            SUM(QTE_TOTALE) AS QTE_TOTALE_PERIODE,
            SUM(QTE_UG) AS QTE_UG_PERIODE,
            SUM(MONTANT_PAYE) AS MONTANT_TOTAL_PERIODE
        FROM #AchatsDoc
        GROUP BY CODE_PRODUIT
    ),
    StockAgg AS (
        SELECT CODE_PRODUIT, SUM(CAST(QUANTITE AS float)) AS STOCK_ACTUEL
        FROM STK_STOCK
        GROUP BY CODE_PRODUIT
    )
    SELECT
        psum.CODE_PRODUIT,
        {_full_desig_expr("psum.CODE_PRODUIT")} AS DESIGNATION,
        COALESCE(NULLIF(LTRIM(RTRIM(p.CODE_BARRE)), ''), NULLIF(LTRIM(RTRIM(CAST(p.CODE_PRODUIT_CB AS varchar(50)))), ''), '') AS CODE_BARRE,
        ISNULL(LTRIM(RTRIM(lab.DESIGNATION)), '') AS LABO,
        ISNULL(LTRIM(RTRIM(fam.DESIGNATION)), '') AS FAMILLE,
        ISNULL(p.STOCK_MIN, 0) AS STOCK_MIN,
        ISNULL(st.STOCK_ACTUEL, 0.0) AS STOCK_ACTUEL,
        psum.NB_FOURNISSEURS,
        psum.NB_ACHATS,
        psum.QTE_TOTALE_PERIODE,
        psum.QTE_UG_PERIODE,
        psum.MONTANT_TOTAL_PERIODE,
        bp.BEST_PMP_TIERS, bp.BEST_PMP_NOM, bp.BEST_PMP,
        md.MIN_TIERS, md.MIN_TIERS_NOM, md.MIN_PRIX, md.MIN_DATE, md.MIN_QTE, md.MIN_UG,
        ld.LAST_TIERS, ld.LAST_NOM, ld.LAST_PRIX, ld.LAST_DATE, ld.LAST_QTE, ld.LAST_UG, ld.LAST_PPA,
        (ld.LAST_PRIX - bp.BEST_PMP) AS ECART_LAST_VS_BEST_DA,
        CASE WHEN bp.BEST_PMP > 0.0 THEN ((ld.LAST_PRIX - bp.BEST_PMP) / bp.BEST_PMP) * 100.0 ELSE 0.0 END AS ECART_LAST_VS_BEST_PCT,
        CASE
            WHEN (psum.MONTANT_TOTAL_PERIODE - psum.QTE_TOTALE_PERIODE * bp.BEST_PMP) > 0.0
            THEN (psum.MONTANT_TOTAL_PERIODE - psum.QTE_TOTALE_PERIODE * bp.BEST_PMP)
            ELSE 0.0
        END AS ECONOMIE_POTENTIELLE
    FROM ProdSum psum
    INNER JOIN STK_PRODUITS p ON p.CODE_PRODUIT = psum.CODE_PRODUIT
    INNER JOIN BestPmp bp ON bp.CODE_PRODUIT = psum.CODE_PRODUIT AND bp.rn = 1
    INNER JOIN MinDoc md ON md.CODE_PRODUIT = psum.CODE_PRODUIT AND md.rn = 1
    INNER JOIN LastDoc ld ON ld.CODE_PRODUIT = psum.CODE_PRODUIT AND ld.rn = 1
    LEFT JOIN StockAgg st ON st.CODE_PRODUIT = psum.CODE_PRODUIT
    LEFT JOIN BSE_PRODUIT_LABO lab ON lab.CODE = p.CODE_LABO
    LEFT JOIN BSE_PRODUIT_FAMILLE fam ON fam.CODE = p.CODE_FAMILLE
    LEFT JOIN BSE_PRODUIT_FORMES frm ON frm.CODE = p.CODE_FORME
    {multi_filter}
    ORDER BY ECONOMIE_POTENTIELLE DESC, DESIGNATION ASC
    """

    rows = _query_achats(include_cf, 0, exclude_suspects, [date_debut, date_fin], sql)
    result: list[dict[str, Any]] = []
    for r in rows:
        result.append({
            "CODE_PRODUIT": r["CODE_PRODUIT"],
            "DESIGNATION": r["DESIGNATION"],
            "CODE_BARRE": r["CODE_BARRE"] or "",
            "LABO": r["LABO"] or "",
            "FAMILLE": r["FAMILLE"] or "",
            "STOCK_MIN": _f(r["STOCK_MIN"]),
            "STOCK_ACTUEL": _f(r["STOCK_ACTUEL"]),
            "NB_FOURNISSEURS": int(r["NB_FOURNISSEURS"] or 0),
            "NB_ACHATS": int(r["NB_ACHATS"] or 0),
            "QTE_TOTALE_PERIODE": _f(r["QTE_TOTALE_PERIODE"]),
            "QTE_UG_PERIODE": _f(r["QTE_UG_PERIODE"]),
            "MONTANT_TOTAL_PERIODE": _f(r["MONTANT_TOTAL_PERIODE"]),
            "BEST_PMP_TIERS": r["BEST_PMP_TIERS"],
            "BEST_PMP_NOM": r["BEST_PMP_NOM"],
            "BEST_PMP": _f(r["BEST_PMP"]),
            "MIN_TIERS": r["MIN_TIERS"],
            "MIN_TIERS_NOM": r["MIN_TIERS_NOM"],
            "MIN_PRIX": _f(r["MIN_PRIX"]),
            "MIN_DATE": _d(r["MIN_DATE"]),
            "MIN_QTE": _f(r["MIN_QTE"]),
            "MIN_UG": _f(r["MIN_UG"]),
            "LAST_TIERS": r["LAST_TIERS"],
            "LAST_NOM": r["LAST_NOM"],
            "LAST_PRIX": _f(r["LAST_PRIX"]),
            "LAST_DATE": _d(r["LAST_DATE"]),
            "LAST_QTE": _f(r["LAST_QTE"]),
            "LAST_UG": _f(r["LAST_UG"]),
            "LAST_PPA": _f(r["LAST_PPA"]),
            "ECART_LAST_VS_BEST_DA": _f(r["ECART_LAST_VS_BEST_DA"]),
            "ECART_LAST_VS_BEST_PCT": _f(r["ECART_LAST_VS_BEST_PCT"]),
            "ECONOMIE_POTENTIELLE": _f(r["ECONOMIE_POTENTIELLE"]),
        })
    return result


def get_global_view(
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
    only_multi: bool = False,
    exclude_suspects: bool = True,
) -> dict[str, Any]:
    """
    Synthèse globale enrichie des ventes réelles : VENTE_QTE, VENTE_JOUR, COUVERTURE_J
    et marges (sur le PPA du dernier achat).
    """
    rows = get_global_comparison(date_debut, date_fin, include_cf, only_multi, exclude_suspects)
    rot = get_sales_rotation(date_debut, date_fin)
    by_code = rot["by_code"]
    nb_jours = rot["nb_jours"]

    for r in rows:
        qte = by_code.get(r["CODE_PRODUIT"], 0.0)
        qte = max(qte, 0.0)
        vente_jour = (qte / nb_jours) if nb_jours > 0 else 0.0
        r["VENTE_QTE"] = qte
        r["VENTE_JOUR"] = vente_jour
        r["COUVERTURE_J"] = (r["STOCK_ACTUEL"] / vente_jour) if vente_jour > 0 else None
        ppa = r["LAST_PPA"]
        r["MARGE_MEILLEUR_PCT"] = ((ppa - r["BEST_PMP"]) / ppa * 100.0) if ppa > 0 else None
        r["MARGE_DERNIER_PCT"] = ((ppa - r["LAST_PRIX"]) / ppa * 100.0) if ppa > 0 else None

    return {
        "rows": rows,
        "sales_days": nb_jours,
        "sales_start": rot["start"],
        "sales_end": rot["end"],
    }


# ───────────────────────── Fiche produit ─────────────────────────

def get_product_info(code_produit: str) -> dict[str, Any] | None:
    """Informations générales du produit (désignation, code-barres, stock, dernier PPA)."""
    sql = f"""
    SELECT
        p.CODE_PRODUIT,
        {_full_desig_expr("p.CODE_PRODUIT")} AS DESIGNATION,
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
        "STOCK_ACTUEL": _f(r["STOCK_ACTUEL"]),
        "LAST_PPA": _f(r["LAST_PPA"]),
    }


def get_product_suppliers(
    code_produit: str,
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
    exclude_suspects: bool = True,
) -> list[dict[str, Any]]:
    """Classement comparatif de tous les fournisseurs d'un produit sur la période."""
    sql = f"""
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

    rows = _query_achats(include_cf, 1, exclude_suspects, [date_debut, date_fin, code_produit], sql)
    if not rows:
        return []

    best_pmp = _f(rows[0]["PMP_EFFECTIF"])
    result: list[dict[str, Any]] = []
    for idx, r in enumerate(rows, start=1):
        pmp = _f(r["PMP_EFFECTIF"])
        result.append({
            "RANG": idx,
            "CODE_TIERS": r["CODE_TIERS"],
            "NOM_TIERS": r["NOM_TIERS"],
            "CODE_TYPE": r["CODE_TYPE"],
            "NB_ACHATS": int(r["NB_ACHATS"] or 0),
            "NB_MOIS": int(r["NB_MOIS"] or 0),
            "QTE_TOTALE": _f(r["QTE_TOTALE"]),
            "QTE_PAYEE": _f(r["QTE_PAYEE"]),
            "QTE_UG": _f(r["QTE_UG"]),
            "PCT_UG_MOY": _f(r["PCT_UG_MOY"]),
            "PU_BRUT_MOY": _f(r["PU_BRUT_MOY"]),
            "PMP_EFFECTIF": pmp,
            "CV": _fn(r["CV"]),
            "MIN_PRIX": _f(r["MIN_PRIX"]),
            "MIN_DATE": _d(r["MIN_DATE"]),
            "MIN_QTE": _f(r["MIN_QTE"]),
            "MIN_UG": _f(r["MIN_UG"]),
            "LAST_PRIX": _f(r["LAST_PRIX"]),
            "LAST_DATE": _d(r["LAST_DATE"]),
            "LAST_QTE": _f(r["LAST_QTE"]),
            "LAST_UG": _f(r["LAST_UG"]),
            "LAST_PPA": _f(r["LAST_PPA"]),
            "GAIN_PPA_PCT": _fn(r["GAIN_PPA_PCT"]),
            "PEREMPTION_MOY_MOIS": _fn(r["PEREMPTION_MOY_MOIS"]),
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
    Sert à l'historique, au graphique et au simulateur (les lignes suspectes sont marquées SUSPECT).
    """
    out: list[dict[str, Any]] = []
    codes = [c for c in dict.fromkeys(codes) if c]
    for i in range(0, len(codes), _CHUNK):
        chunk = codes[i:i + _CHUNK]
        sql = """
        SELECT
            a.CODE_PRODUIT, a.DATE_DOC, a.TYPE_DOC, a.NUM_DOC, a.CODE_DOC, a.CODE_TIERS, a.NOM_TIERS,
            a.QTE_TOTALE, a.QTE_PAYEE, a.QTE_UG, a.PCT_UG, a.PU_BRUT, a.PRIX_EFFECTIF, a.PPA,
            a.DATE_PEREMPTION, a.MOIS_PEREMPTION, a.TAUX_RIST, a.MAX_TAUX_TVA,
            a.SUSPECT, a.MOTIF_SUSPECT, a.PRIX_MEDIAN
        FROM #AchatsDoc a
        ORDER BY a.DATE_DOC DESC, a.CODE_DOC DESC
        """
        for r in _query_achats(include_cf, len(chunk), exclude_suspects, [date_debut, date_fin, *chunk], sql):
            out.append({
                "CODE_PRODUIT": r["CODE_PRODUIT"],
                "DATE_DOC": _d(r["DATE_DOC"]),
                "TYPE_DOC": r["TYPE_DOC"],
                "NUM_DOC": r["NUM_DOC"] or r["CODE_DOC"],
                "CODE_DOC": r["CODE_DOC"],
                "CODE_TIERS": r["CODE_TIERS"],
                "NOM_TIERS": r["NOM_TIERS"],
                "QTE_TOTALE": _f(r["QTE_TOTALE"]),
                "QTE_PAYEE": _f(r["QTE_PAYEE"]),
                "QTE_UG": _f(r["QTE_UG"]),
                "PCT_UG": _f(r["PCT_UG"]),
                "PU_BRUT": _f(r["PU_BRUT"]),
                "PRIX_EFFECTIF": _f(r["PRIX_EFFECTIF"]),
                "PPA": _f(r["PPA"]),
                "DATE_PEREMPTION": _d(r["DATE_PEREMPTION"]),
                "MOIS_PEREMPTION": _fn(r["MOIS_PEREMPTION"]),
                "TAUX_RIST": _f(r["TAUX_RIST"]),
                "MAX_TAUX_TVA": _f(r["MAX_TAUX_TVA"]),
                "SUSPECT": int(r["SUSPECT"] or 0),
                "MOTIF_SUSPECT": r["MOTIF_SUSPECT"] or "",
                "PRIX_MEDIAN": _f(r["PRIX_MEDIAN"]),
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


# ───────────────────────── Alertes ─────────────────────────

def get_suspects(
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
) -> list[dict[str, Any]]:
    """Lignes d'achat marquées « prix suspect » sur la période (avec le motif)."""
    sql = f"""
    SELECT a.CODE_PRODUIT, {_full_desig_expr("a.CODE_PRODUIT")} AS DESIGNATION,
           a.CODE_TIERS, a.NOM_TIERS, a.DATE_DOC, a.NUM_DOC, a.CODE_DOC,
           a.QTE_TOTALE, a.QTE_UG, a.PU_BRUT, a.TAUX_RIST, a.PRIX_EFFECTIF, a.PRIX_MEDIAN, a.MOTIF_SUSPECT
    FROM #AchatsDoc a
    LEFT JOIN STK_PRODUITS p ON p.CODE_PRODUIT = a.CODE_PRODUIT
    LEFT JOIN BSE_PRODUIT_FORMES frm ON frm.CODE = p.CODE_FORME
    WHERE a.SUSPECT = 1
    ORDER BY a.DATE_DOC DESC, a.CODE_DOC DESC
    """
    rows = _query_achats(include_cf, 0, False, [date_debut, date_fin], sql)
    return [{
        "CODE_PRODUIT": r["CODE_PRODUIT"],
        "DESIGNATION": r["DESIGNATION"],
        "CODE_TIERS": r["CODE_TIERS"],
        "NOM_TIERS": r["NOM_TIERS"],
        "DATE_DOC": _d(r["DATE_DOC"]),
        "NUM_DOC": r["NUM_DOC"] or r["CODE_DOC"],
        "QTE_TOTALE": _f(r["QTE_TOTALE"]),
        "QTE_UG": _f(r["QTE_UG"]),
        "PU_BRUT": _f(r["PU_BRUT"]),
        "TAUX_RIST": _f(r["TAUX_RIST"]),
        "PRIX_EFFECTIF": _f(r["PRIX_EFFECTIF"]),
        "PRIX_MEDIAN": _f(r["PRIX_MEDIAN"]),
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
    SELECT s.CODE_PRODUIT, {_full_desig_expr("s.CODE_PRODUIT")} AS DESIGNATION,
           s.CODE_TIERS, s.NOM_TIERS, s.DATE_DOC, s.NUM_DOC, s.PRIX_EFFECTIF,
           prev.PRIX_EFFECTIF AS PRIX_PREC, prev.DATE_DOC AS DATE_PREC,
           s.QTE_TOTALE, s.QTE_UG,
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
    rows = _query_achats(include_cf, 0, exclude_suspects, [ext_start, date_fin], sql, [date_debut, float(seuil_pct)])
    return [{
        "CODE_PRODUIT": r["CODE_PRODUIT"],
        "DESIGNATION": r["DESIGNATION"],
        "CODE_TIERS": r["CODE_TIERS"],
        "NOM_TIERS": r["NOM_TIERS"],
        "DATE_DOC": _d(r["DATE_DOC"]),
        "NUM_DOC": r["NUM_DOC"],
        "PRIX_EFFECTIF": _f(r["PRIX_EFFECTIF"]),
        "PRIX_PREC": _f(r["PRIX_PREC"]),
        "DATE_PREC": _d(r["DATE_PREC"]),
        "QTE_TOTALE": _f(r["QTE_TOTALE"]),
        "QTE_UG": _f(r["QTE_UG"]),
        "HAUSSE_PCT": _f(r["HAUSSE_PCT"]),
    } for r in rows]


# ───────────────────────── Fournisseurs ─────────────────────────

def get_supplier_product_stats(
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
    exclude_suspects: bool = True,
) -> list[dict[str, Any]]:
    """Une ligne par (produit, fournisseur) avec le meilleur PMP du produit (pour classer les fournisseurs)."""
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
    rows = _query_achats(include_cf, 0, exclude_suspects, [date_debut, date_fin], sql)
    return [{
        "CODE_PRODUIT": r["CODE_PRODUIT"],
        "CODE_TIERS": r["CODE_TIERS"],
        "NOM_TIERS": r["NOM_TIERS"],
        "PMP": _f(r["PMP"]),
        "MONTANT": _f(r["MONTANT"]),
        "QTE": _f(r["QTE"]),
        "UG": _f(r["UG"]),
        "NB_ACHATS": int(r["NB_ACHATS"] or 0),
        "PER_X_QTE": _f(r["PER_X_QTE"]),
        "PER_QTE": _f(r["PER_QTE"]),
        "CV": _fn(r["CV"]),
        "NB_F": int(r["NB_F"] or 0),
        "BEST_PMP": _f(r["BEST_PMP"]),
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
    rows = _query_achats(include_cf, 0, exclude_suspects, [date_debut, date_fin], sql)
    return [{
        "CODE_TIERS": r["CODE_TIERS"],
        "NOM_TIERS": r["NOM_TIERS"],
        "CODE_TYPE": r["CODE_TYPE"],
        "NB_DOCS": int(r["NB_DOCS"] or 0),
        "NB_MOIS": int(r["NB_MOIS"] or 0),
        "LAST_DATE": _d(r["LAST_DATE"]),
    } for r in rows]
