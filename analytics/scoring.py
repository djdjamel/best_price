"""
Calcul du score de fiabilité / performance fournisseur (0 à 100).
Aucune utilisation des réclamations ni des manquants.
"""
from __future__ import annotations

from datetime import date
from typing import Any

import settings


def _clamp(val: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, val))


def load_score_config() -> dict[str, float]:
    """Lit les poids et seuils du score depuis settings.py."""
    return {
        "w_prix": float(settings.get("score/w_prix", 50)),
        "w_per": float(settings.get("score/w_per", 20)),
        "w_ug": float(settings.get("score/w_ug", 10)),
        "w_reg": float(settings.get("score/w_reg", 10)),
        "w_stab": float(settings.get("score/w_stab", 10)),
        "prix_max": float(settings.get("score/prix_max", 20.0)),
        "per_min": float(settings.get("score/per_min", 6.0)),
        "per_max": float(settings.get("score/per_max", 12.0)),
        "ug_full": float(settings.get("score/ug_full", 10.0)),
        "cv_max": float(settings.get("score/cv_max", 15.0)),
    }


def _period_span(d_deb: date, d_fin: date) -> tuple[int, int]:
    total_months = max(1, (d_fin.year - d_deb.year) * 12 + (d_fin.month - d_deb.month) + 1)
    total_days = max(1, (d_fin - d_deb).days + 1)
    return total_months, total_days


def _score_components(
    ecart_moy_pct: float | None,
    peremption_moy: float | None,
    pct_ug: float,
    nb_mois: int,
    last_date: date | None,
    cv_moy_pct: float | None,
    d_deb: date,
    d_fin: date,
    cfg: dict[str, float],
) -> tuple[float, dict[str, float | None]]:
    """Calcule les 5 sous-scores (0-100) et le score global avec renormalisation si donnée manquante."""
    total_months, total_days = _period_span(d_deb, d_fin)

    prix_max = max(0.01, cfg["prix_max"])
    s_prix: float | None = None
    if ecart_moy_pct is not None:
        s_prix = _clamp(100.0 * (1.0 - max(0.0, ecart_moy_pct) / prix_max))

    per_min = cfg["per_min"]
    per_span = max(0.1, cfg["per_max"] - per_min)
    s_per: float | None = None
    if peremption_moy is not None:
        s_per = _clamp(100.0 * (peremption_moy - per_min) / per_span)

    ug_full = max(0.01, cfg["ug_full"])
    s_ug = _clamp(100.0 * (max(0.0, pct_ug) / ug_full))

    ratio_mois = min(1.0, max(0, nb_mois) / total_months)
    if last_date is not None:
        days_since = max(0, (d_fin - last_date).days)
        recency = max(0.0, 1.0 - days_since / total_days)
    else:
        recency = 0.0
    s_reg = _clamp(70.0 * ratio_mois + 30.0 * recency)

    cv_max = max(0.01, cfg["cv_max"])
    s_stab: float | None = None
    if cv_moy_pct is not None:
        s_stab = _clamp(100.0 * (1.0 - max(0.0, cv_moy_pct) / cv_max))

    pairs = [
        (s_prix, max(0.0, cfg["w_prix"])),
        (s_per, max(0.0, cfg["w_per"])),
        (s_ug, max(0.0, cfg["w_ug"])),
        (s_reg, max(0.0, cfg["w_reg"])),
        (s_stab, max(0.0, cfg["w_stab"])),
    ]
    w_sum = sum(w for val, w in pairs if val is not None and w > 0.0)
    if w_sum > 0.0:
        score = sum(val * w for val, w in pairs if val is not None and w > 0.0) / w_sum
    else:
        avail = [val for val, _ in pairs if val is not None]
        score = sum(avail) / len(avail) if avail else 0.0

    subs = {
        "S_PRIX": s_prix,
        "S_PER": s_per,
        "S_UG": s_ug,
        "S_REG": s_reg,
        "S_STAB": s_stab,
    }
    return round(_clamp(score), 1), subs


def compute_supplier_scores(
    prod_stats: list[dict[str, Any]],
    activity: list[dict[str, Any]],
    d_deb: date,
    d_fin: date,
    cfg: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """
    Calcule la synthèse et le score global de chaque fournisseur sur la période.
    """
    cfg = cfg or load_score_config()
    act_map = {a["CODE_TIERS"]: a for a in activity}

    agg: dict[str, dict[str, Any]] = {}
    for r in prod_stats:
        ct = r["CODE_TIERS"]
        rec = agg.get(ct)
        if rec is None:
            rec = {
                "CODE_TIERS": ct,
                "NOM_TIERS": r["NOM_TIERS"],
                "NB_PRODUITS": 0,
                "NB_MULTI": 0,
                "NB_MEILLEUR": 0,
                "MONTANT_TOTAL": 0.0,
                "QTE_TOTAL": 0.0,
                "UG_TOTAL": 0.0,
                "ECART_X_MT": 0.0,
                "MT_MULTI": 0.0,
                "PER_X_QTE": 0.0,
                "PER_QTE": 0.0,
                "CV_LIST": [],
            }
            agg[ct] = rec

        rec["NB_PRODUITS"] += 1
        rec["MONTANT_TOTAL"] += r["MONTANT"]
        rec["QTE_TOTAL"] += r["QTE"]
        rec["UG_TOTAL"] += r["UG"]
        rec["PER_X_QTE"] += r["PER_X_QTE"]
        rec["PER_QTE"] += r["PER_QTE"]
        if r["CV"] is not None:
            rec["CV_LIST"].append(r["CV"] * 100.0)

        if r["NB_F"] >= 2 and r["BEST_PMP"] > 0.0:
            rec["NB_MULTI"] += 1
            if r["PMP"] <= r["BEST_PMP"] * 1.0001:
                rec["NB_MEILLEUR"] += 1
            ec_pct = (r["PMP"] - r["BEST_PMP"]) / r["BEST_PMP"] * 100.0
            rec["ECART_X_MT"] += ec_pct * r["MONTANT"]
            rec["MT_MULTI"] += r["MONTANT"]

    rows: list[dict[str, Any]] = []
    for ct, rec in agg.items():
        act = act_map.get(ct, {})
        nb_multi = rec["NB_MULTI"]
        pct_meilleur = (rec["NB_MEILLEUR"] / nb_multi * 100.0) if nb_multi > 0 else None
        ecart_moy = (rec["ECART_X_MT"] / rec["MT_MULTI"]) if rec["MT_MULTI"] > 0.0 else None
        per_moy = (rec["PER_X_QTE"] / rec["PER_QTE"]) if rec["PER_QTE"] > 0.0 else None
        pct_ug = (rec["UG_TOTAL"] / rec["QTE_TOTAL"] * 100.0) if rec["QTE_TOTAL"] > 0.0 else 0.0
        cv_moy = (sum(rec["CV_LIST"]) / len(rec["CV_LIST"])) if rec["CV_LIST"] else None

        nb_mois = int(act.get("NB_MOIS") or 0)
        nb_docs = int(act.get("NB_DOCS") or 0)
        last_date = act.get("LAST_DATE")
        code_type = act.get("CODE_TYPE") or ""

        score, subs = _score_components(
            ecart_moy_pct=ecart_moy,
            peremption_moy=per_moy,
            pct_ug=pct_ug,
            nb_mois=nb_mois,
            last_date=last_date,
            cv_moy_pct=cv_moy,
            d_deb=d_deb,
            d_fin=d_fin,
            cfg=cfg,
        )

        rows.append({
            "CODE_TIERS": ct,
            "NOM_TIERS": act.get("NOM_TIERS") or rec["NOM_TIERS"],
            "CODE_TYPE": code_type,
            "SCORE": score,
            **subs,
            "NB_PRODUITS": rec["NB_PRODUITS"],
            "NB_MULTI": nb_multi,
            "NB_MEILLEUR": rec["NB_MEILLEUR"],
            "PCT_MEILLEUR": pct_meilleur,
            "ECART_MOY_PCT": ecart_moy,
            "MONTANT_TOTAL": rec["MONTANT_TOTAL"],
            "QTE_TOTAL": rec["QTE_TOTAL"],
            "UG_TOTAL": rec["UG_TOTAL"],
            "PCT_UG": pct_ug,
            "PEREMPTION_MOY": per_moy,
            "CV_MOY_PCT": cv_moy,
            "NB_DOCS": nb_docs,
            "NB_MOIS": nb_mois,
            "LAST_DATE": last_date,
        })

    rows.sort(key=lambda r: (r["SCORE"], r["MONTANT_TOTAL"]), reverse=True)
    for idx, r in enumerate(rows, start=1):
        r["RANG"] = idx
    return rows


def compute_product_supplier_scores(
    suppliers: list[dict[str, Any]],
    d_deb: date,
    d_fin: date,
    cfg: dict[str, float] | None = None,
) -> dict[str, tuple[float, dict[str, float | None]]]:
    """Calcule le score (0-100) et les sous-scores pour chaque fournisseur d'un produit."""
    cfg = cfg or load_score_config()
    out: dict[str, tuple[float, dict[str, float | None]]] = {}
    has_multi = len(suppliers) >= 2
    for s in suppliers:
        ecart = s["ECART_VS_BEST_PCT"] if has_multi else None
        cv_pct = (s["CV"] * 100.0) if s.get("CV") is not None else None
        score, subs = _score_components(
            ecart_moy_pct=ecart,
            peremption_moy=s.get("PEREMPTION_MOY_MOIS"),
            pct_ug=s.get("PCT_UG_MOY", 0.0),
            nb_mois=int(s.get("NB_MOIS") or 0),
            last_date=s.get("LAST_DATE"),
            cv_moy_pct=cv_pct,
            d_deb=d_deb,
            d_fin=d_fin,
            cfg=cfg,
        )
        out[s["CODE_TIERS"]] = (score, subs)
    return out
