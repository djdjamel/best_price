"""
Requêtes de Synthèse Globale, rotation des ventes comptoir (`VC`) et qualification
métier de la nature d'un écart de prix (`Surcoût direct`, `Effet palier UG`, `Hausse PPA`, `Aligné / N°1`).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from database.connection import execute_query
from database.core import full_desig_expr, query_achats, to_date, to_float


def classify_nature_ecart(row: dict[str, Any], surcout_min_pct: float = 1.0) -> tuple[str, str, str]:
    """
    Qualifie l'écart entre le dernier achat et le meilleur prix moyen de la période
    pour distinguer les vrais surcoûts actionnables des effets de palier UG ou hausses de PPA.
    Retourne `(code, libelle_court, explication_detaillee)`.
    """
    ec_pct = float(row.get("ECART_LAST_VS_BEST_PCT") or 0.0)
    if ec_pct <= surcout_min_pct:
        return (
            "ALIGNE",
            "Aligné / N°1",
            f"Dernier prix aligné sur le meilleur prix moyen (écart ≤ {surcout_min_pct:.1f} %).",
        )

    last_ppa = float(row.get("LAST_PPA") or 0.0)
    best_max_ppa = float(row.get("BEST_MAX_PPA") or 0.0)
    if last_ppa > 0.0 and best_max_ppa > 0.0 and last_ppa > best_max_ppa * 1.01:
        return (
            "HAUSSE_PPA",
            "Hausse PPA",
            f"Le PPA de référence a augmenté ({best_max_ppa:.2f} DA → {last_ppa:.2f} DA).",
        )

    best_pct_ug = float(row.get("BEST_PCT_UG") or 0.0)
    best_qte_moy = float(row.get("BEST_QTE_MOY") or 0.0)
    last_qte = float(row.get("LAST_QTE") or 0.0)
    last_ug = float(row.get("LAST_UG") or 0.0)
    last_pct_ug = (last_ug / last_qte * 100.0) if last_qte > 0.0 else 0.0

    if (
        best_pct_ug > 0.5
        and last_pct_ug < (best_pct_ug - 0.5)
        and (last_ug <= 0.0 or best_qte_moy >= 1.5 * max(last_qte, 1.0))
    ):
        return (
            "PALIER_UG",
            "Effet palier UG",
            (
                f"Meilleur prix obtenu grâce à {best_pct_ug:.1f} % d'UG (lot moyen {best_qte_moy:g} u.) "
                f"contre {last_qte:g} u. (dont {last_ug:g} UG) au dernier achat."
            ),
        )

    return (
        "SURCOUT_DIRECT",
        "Surcoût direct",
        "Surcoût réel à conditions comparables (sans hausse PPA ni gros palier UG requis).",
    )


def apply_nature_ecart(rows: list[dict[str, Any]], surcout_min_pct: float = 1.0) -> None:
    """Met à jour `NATURE_CODE`, `NATURE_ECART` et `NATURE_DETAIL` en place (utile si le seuil change)."""
    for r in rows:
        code, lbl, detail = classify_nature_ecart(r, surcout_min_pct)
        r["NATURE_CODE"] = code
        r["NATURE_ECART"] = lbl
        r["NATURE_DETAIL"] = detail


def get_sales_rotation(d_deb: date, d_fin: date) -> dict[str, Any]:
    """
    Quantités nettes vendues par produit (`VC` validées moins `QTE_RETOUR`) sur la fenêtre
    `[max(d_deb, 1ère vente), min(d_fin, dernière vente)]`.
    """
    bounds = execute_query(
        "SELECT MIN(DATE_VENTE) AS MIN_D, MAX(DATE_VENTE) AS MAX_D FROM VTE_VENTE "
        "WHERE TYPE_VENTE = 'VC' AND TYPE_VALIDATION NOT IN (0, 9)"
    )
    min_d = to_date(bounds[0]["MIN_D"]) if bounds else None
    max_d = to_date(bounds[0]["MAX_D"]) if bounds else None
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
        "by_code": {r["CODE_PRODUIT"]: to_float(r["QTE_NETTE"]) for r in rows},
        "nb_jours": (end - start).days + 1,
        "start": start,
        "end": end,
    }


def get_global_comparison(
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
    only_multi: bool = True,
    exclude_suspects: bool = True,
    surcout_min_pct: float = 1.0,
) -> list[dict[str, Any]]:
    """Synthèse comparative de tous les produits achetés sur la période (sans les ventes)."""
    multi_filter = "WHERE psum.NB_FOURNISSEURS >= 2" if only_multi else ""

    sql = f"""
    WITH FournStats AS (
        SELECT
            CODE_PRODUIT, CODE_TIERS, NOM_TIERS,
            SUM(MONTANT_PAYE) / NULLIF(SUM(QTE_TOTALE), 0.0) AS PMP_EFFECTIF,
            SUM(QTE_TOTALE) AS QTE_TOTALE_FOURN,
            (SUM(QTE_UG) / NULLIF(SUM(QTE_TOTALE), 0.0)) * 100.0 AS PCT_UG_FOURN,
            AVG(QTE_TOTALE) AS QTE_MOY_FOURN,
            MAX(PPA) AS MAX_PPA_FOURN
        FROM #AchatsDoc
        GROUP BY CODE_PRODUIT, CODE_TIERS, NOM_TIERS
    ),
    BestPmp AS (
        SELECT
            CODE_PRODUIT,
            CODE_TIERS AS BEST_PMP_TIERS,
            NOM_TIERS AS BEST_PMP_NOM,
            PMP_EFFECTIF AS BEST_PMP,
            PCT_UG_FOURN AS BEST_PCT_UG,
            QTE_MOY_FOURN AS BEST_QTE_MOY,
            MAX_PPA_FOURN AS BEST_MAX_PPA,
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
        {full_desig_expr("psum.CODE_PRODUIT")} AS DESIGNATION,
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
        bp.BEST_PCT_UG, bp.BEST_QTE_MOY, bp.BEST_MAX_PPA,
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

    rows = query_achats(include_cf, 0, exclude_suspects, [date_debut, date_fin], sql)
    result: list[dict[str, Any]] = []
    for r in rows:
        item: dict[str, Any] = {
            "CODE_PRODUIT": r["CODE_PRODUIT"],
            "DESIGNATION": r["DESIGNATION"],
            "CODE_BARRE": r["CODE_BARRE"] or "",
            "LABO": r["LABO"] or "",
            "FAMILLE": r["FAMILLE"] or "",
            "STOCK_MIN": to_float(r["STOCK_MIN"]),
            "STOCK_ACTUEL": to_float(r["STOCK_ACTUEL"]),
            "NB_FOURNISSEURS": int(r["NB_FOURNISSEURS"] or 0),
            "NB_ACHATS": int(r["NB_ACHATS"] or 0),
            "QTE_TOTALE_PERIODE": to_float(r["QTE_TOTALE_PERIODE"]),
            "QTE_UG_PERIODE": to_float(r["QTE_UG_PERIODE"]),
            "MONTANT_TOTAL_PERIODE": to_float(r["MONTANT_TOTAL_PERIODE"]),
            "BEST_PMP_TIERS": r["BEST_PMP_TIERS"],
            "BEST_PMP_NOM": r["BEST_PMP_NOM"],
            "BEST_PMP": to_float(r["BEST_PMP"]),
            "BEST_PCT_UG": to_float(r["BEST_PCT_UG"]),
            "BEST_QTE_MOY": to_float(r["BEST_QTE_MOY"]),
            "BEST_MAX_PPA": to_float(r["BEST_MAX_PPA"]),
            "MIN_TIERS": r["MIN_TIERS"],
            "MIN_TIERS_NOM": r["MIN_TIERS_NOM"],
            "MIN_PRIX": to_float(r["MIN_PRIX"]),
            "MIN_DATE": to_date(r["MIN_DATE"]),
            "MIN_QTE": to_float(r["MIN_QTE"]),
            "MIN_UG": to_float(r["MIN_UG"]),
            "LAST_TIERS": r["LAST_TIERS"],
            "LAST_NOM": r["LAST_NOM"],
            "LAST_PRIX": to_float(r["LAST_PRIX"]),
            "LAST_DATE": to_date(r["LAST_DATE"]),
            "LAST_QTE": to_float(r["LAST_QTE"]),
            "LAST_UG": to_float(r["LAST_UG"]),
            "LAST_PPA": to_float(r["LAST_PPA"]),
            "ECART_LAST_VS_BEST_DA": to_float(r["ECART_LAST_VS_BEST_DA"]),
            "ECART_LAST_VS_BEST_PCT": to_float(r["ECART_LAST_VS_BEST_PCT"]),
            "ECONOMIE_POTENTIELLE": to_float(r["ECONOMIE_POTENTIELLE"]),
        }
        code, lbl, detail = classify_nature_ecart(item, surcout_min_pct)
        item["NATURE_CODE"] = code
        item["NATURE_ECART"] = lbl
        item["NATURE_DETAIL"] = detail
        result.append(item)
    return result


def get_global_view(
    date_debut: date,
    date_fin: date,
    include_cf: bool = False,
    only_multi: bool = False,
    exclude_suspects: bool = True,
    surcout_min_pct: float = 1.0,
) -> dict[str, Any]:
    """
    Synthèse globale enrichie des ventes réelles (`VENTE_QTE`, `VENTE_JOUR`, `COUVERTURE_J`),
    des marges sur dernier PPA et de la qualification `NATURE_ECART`.
    """
    rows = get_global_comparison(
        date_debut, date_fin, include_cf, only_multi, exclude_suspects, surcout_min_pct=surcout_min_pct
    )
    rot = get_sales_rotation(date_debut, date_fin)
    by_code = rot["by_code"]
    nb_jours = rot["nb_jours"]

    for r in rows:
        qte = max(by_code.get(r["CODE_PRODUIT"], 0.0), 0.0)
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
