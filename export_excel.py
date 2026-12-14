"""
Export Excel (.xlsx) mis en forme pour BestPrice (vocabulaire officine harmonisé & paliers `Payée + UG`) :
- Synthèse globale multi-fournisseurs (avec `Nature écart`, labo, famille, ventes, couverture, marges / PPA)
- Fiche détaillée d'un produit (comparatif fournisseurs + score + historique)
- Alertes de prix séparées en 2 feuilles dédiées (`Hausses Fournisseurs` + `Prix Suspects`)
- Vue fournisseurs (score, régularité prix & sous-scores)
- Liste d'achat (récapitulatif + un bon de commande par fournisseur)
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

_HEADER_FILL = PatternFill(start_color="2A2A3E", end_color="2A2A3E", fill_type="solid")
_HEADER_FONT = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
_TITLE_FONT = Font(name="Segoe UI", size=13, bold=True, color="1E1E2E")
_META_FONT = Font(name="Segoe UI", size=9, italic=True, color="555555")
_BOLD_FONT = Font(name="Segoe UI", size=10, bold=True)
_BEST_FILL = PatternFill(start_color="E6F4EA", end_color="E6F4EA", fill_type="solid")
_WARN_FILL = PatternFill(start_color="FCE8E6", end_color="FCE8E6", fill_type="solid")


def _format_palier(qte_totale: float, ug: float) -> str:
    """Notation commerciale d'officine : 'Payées + Gratuites UG' (ex: '10 + 2 UG')."""
    if ug and ug > 0:
        payee = max(0.0, qte_totale - ug)
        return f"{payee:g} + {ug:g} UG" if payee > 0 else f"{ug:g} UG"
    return f"{qte_totale:g}"


def _stability_label(cv_pct: float | None) -> str:
    if cv_pct is None:
        return "—"
    if cv_pct <= 5.0:
        return "Stable"
    if cv_pct <= 12.0:
        return "Variable"
    return "Instable"


def _finalize_table_sheet(ws, header_row: int, num_cols: int, max_width: int = 44) -> None:
    for c in range(1, num_cols + 1):
        cell = ws.cell(row=header_row, column=c)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[header_row].height = 26
    ws.freeze_panes = f"A{header_row + 1}"
    if ws.max_row >= header_row:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(num_cols)}{ws.max_row}"
    _autosize_columns(ws, max_width=max_width)


def _autosize_columns(ws, max_width: int = 44) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val = cell.value
            if val is None:
                continue
            text = val.strftime("%Y-%m-%d") if isinstance(val, date) else str(val)
            if len(text) > max_len:
                max_len = len(text)
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 10), max_width)


def _safe_sheet_name(raw: str, used: set[str]) -> str:
    cleaned = re.sub(r'[:\\/?*\[\]]', '_', (raw or "Fournisseur")).strip() or "Fournisseur"
    base = cleaned[:28]
    candidate = cleaned[:31]
    i = 2
    while candidate.lower() in used:
        suffix = f"_{i}"
        candidate = f"{base[:31 - len(suffix)]}{suffix}"
        i += 1
    used.add(candidate.lower())
    return candidate


def export_global_excel(filepath: str, rows: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    """Exporte la synthèse globale enrichie vers un fichier .xlsx."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Synthèse Globale"

    ws["A1"] = "BestPrice — Comparatif Fournisseurs & Opportunités d'Économies"
    ws["A1"].font = _TITLE_FONT
    ws["A2"] = (
        f"Période : {meta.get('date_debut')} au {meta.get('date_fin')} | "
        f"Base : {meta.get('database', '')} | "
        f"Confrères (CF) : {'Oui' if meta.get('include_cf') else 'Non'} | "
        f"Suspects exclus : {'Oui' if meta.get('exclude_suspects', True) else 'Non'} | "
        f"Produits : {len(rows)}"
    )
    ws["A2"].font = _META_FONT

    headers = [
        "Code Produit",
        "Désignation",
        "Code-barres",
        "Labo",
        "Famille",
        "Stock Actuel",
        "Vente Période",
        "Vente / jour",
        "Couverture (j)",
        "Nb Fourn.",
        "Dernier Fourn.",
        "Dernier Prix Net (DA)",
        "Marge / PPA Dernier (%)",
        "Date Dernier Achat",
        "Meilleur Fourn.",
        "Meilleur Prix Moy. Net (DA)",
        "Marge / PPA Meilleur (%)",
        "Écart Unit. (DA)",
        "Écart (%)",
        "Nature Écart",
        "Économie Potentielle (DA)",
        "Record Min (DA)",
        "Fourn. Record Min",
        "Palier Record Min (Payée + UG)",
        "Qté Période",
        "Dont UG",
    ]
    ws.append([])
    ws.append(headers)

    for r in rows:
        m_best = r.get("MARGE_MEILLEUR_PCT")
        m_last = r.get("MARGE_DERNIER_PCT")
        ws.append([
            r["CODE_PRODUIT"],
            r["DESIGNATION"],
            r["CODE_BARRE"],
            r.get("LABO", ""),
            r.get("FAMILLE", ""),
            r["STOCK_ACTUEL"],
            r.get("VENTE_QTE", 0.0),
            r.get("VENTE_JOUR", 0.0),
            round(r["COUVERTURE_J"], 1) if r.get("COUVERTURE_J") is not None else None,
            r["NB_FOURNISSEURS"],
            r["LAST_NOM"],
            r["LAST_PRIX"],
            (m_last / 100.0) if m_last is not None else None,
            r["LAST_DATE"],
            r["BEST_PMP_NOM"],
            r["BEST_PMP"],
            (m_best / 100.0) if m_best is not None else None,
            r["ECART_LAST_VS_BEST_DA"],
            r["ECART_LAST_VS_BEST_PCT"] / 100.0,
            r.get("NATURE_ECART", ""),
            r["ECONOMIE_POTENTIELLE"],
            r["MIN_PRIX"],
            r["MIN_TIERS_NOM"],
            _format_palier(r["MIN_QTE"], r["MIN_UG"]),
            r["QTE_TOTALE_PERIODE"],
            r["QTE_UG_PERIODE"],
        ])
        cur = ws.max_row
        for col_idx in (12, 16, 18, 21, 22):
            ws.cell(cur, col_idx).number_format = "#,##0.00"
        for col_idx in (6, 7, 8, 9, 25, 26):
            ws.cell(cur, col_idx).number_format = "#,##0.##"
        for col_idx in (13, 17, 19):
            ws.cell(cur, col_idx).number_format = "0.0%"
        ws.cell(cur, 14).number_format = "yyyy-mm-dd"
        if r.get("NATURE_CODE") == "SURCOUT_DIRECT":
            for col_idx in (18, 19, 20):
                ws.cell(cur, col_idx).fill = _WARN_FILL
        elif r["ECART_LAST_VS_BEST_DA"] <= 0.01:
            ws.cell(cur, 18).fill = _BEST_FILL
            ws.cell(cur, 20).fill = _BEST_FILL

    _finalize_table_sheet(ws, 4, len(headers))
    wb.save(filepath)


def export_product_excel(
    filepath: str,
    product_info: dict[str, Any],
    suppliers: list[dict[str, Any]],
    history: list[dict[str, Any]],
    meta: dict[str, Any],
) -> None:
    """Exporte la fiche comparative d'un produit (2 feuilles : Comparatif Fournisseurs + Historique Achats)."""
    wb = Workbook()

    ws1 = wb.active
    ws1.title = "Comparatif Fournisseurs"
    ws1["A1"] = f"Fiche Prix Fournisseurs — {product_info['DESIGNATION']} ({product_info['CODE_PRODUIT']})"
    ws1["A1"].font = _TITLE_FONT
    ws1["A2"] = (
        f"Code-barres : {product_info['CODE_BARRE'] or '-'} | "
        f"Stock actuel : {product_info['STOCK_ACTUEL']:g} | "
        f"Dernier PPA : {product_info['LAST_PPA']:,.2f} DA | "
        f"Période : {meta.get('date_debut')} au {meta.get('date_fin')}"
    )
    ws1["A2"].font = _META_FONT

    h1 = [
        "Rang",
        "Fournisseur",
        "Score (/100)",
        "Type",
        "Prix Moyen Net (DA)",
        "Écart vs N°1 (DA)",
        "Écart vs N°1 (%)",
        "Dernier Prix Net (DA)",
        "Date Dernier",
        "Meilleur Prix Min (DA)",
        "Palier Min (Payée + UG)",
        "Prix Facturé Moy. (DA)",
        "% UG Moy.",
        "Marge / PPA (%)",
        "Nb Achats",
        "Volume Reçu (Payée + UG)",
        "Péremp. Moy. (mois)",
    ]
    ws1.append([])
    ws1.append(h1)

    for s in suppliers:
        ws1.append([
            s["RANG"],
            s["NOM_TIERS"],
            s.get("SCORE"),
            s["CODE_TYPE"],
            s["PMP_EFFECTIF"],
            s["ECART_VS_BEST_DA"],
            s["ECART_VS_BEST_PCT"] / 100.0,
            s["LAST_PRIX"],
            s["LAST_DATE"],
            s["MIN_PRIX"],
            _format_palier(s["MIN_QTE"], s["MIN_UG"]),
            s["PU_BRUT_MOY"],
            s["PCT_UG_MOY"] / 100.0,
            (s["GAIN_PPA_PCT"] / 100.0) if s["GAIN_PPA_PCT"] is not None else None,
            s["NB_ACHATS"],
            _format_palier(s["QTE_TOTALE"], s["QTE_UG"]),
            round(s["PEREMPTION_MOY_MOIS"], 1) if s["PEREMPTION_MOY_MOIS"] is not None else None,
        ])
        cur = ws1.max_row
        ws1.cell(cur, 3).number_format = "0.0"
        for c in (5, 6, 8, 10, 12):
            ws1.cell(cur, c).number_format = "#,##0.00"
        for c in (7, 13, 14):
            ws1.cell(cur, c).number_format = "0.0%"
        ws1.cell(cur, 9).number_format = "yyyy-mm-dd"
        if s["RANG"] == 1:
            for c in range(1, len(h1) + 1):
                ws1.cell(cur, c).fill = _BEST_FILL

    _finalize_table_sheet(ws1, 4, len(h1))

    ws2 = wb.create_sheet("Historique Achats")
    ws2["A1"] = f"Historique des achats — {product_info['DESIGNATION']}"
    ws2["A1"].font = _TITLE_FONT
    h2 = [
        "Date",
        "Type",
        "N° Doc",
        "Fournisseur",
        "Qté (Payée + UG)",
        "Qté Totale Reçue",
        "Qté Payée",
        "Bonus UG",
        "% UG",
        "Prix Facturé (DA)",
        "Prix Net Réel (DA)",
        "PPA (DA)",
        "Péremption",
        "Durée Vie (mois)",
        "Tx Rist. Ligne (%)",
        "TVA (%)",
        "Statut / Motif",
    ]
    ws2.append([])
    ws2.append(h2)

    for row in history:
        ws2.append([
            row["DATE_DOC"],
            row["TYPE_DOC"],
            row["NUM_DOC"],
            row["NOM_TIERS"],
            _format_palier(row["QTE_TOTALE"], row["QTE_UG"]),
            row["QTE_TOTALE"],
            row["QTE_PAYEE"],
            row["QTE_UG"],
            row["PCT_UG"] / 100.0,
            row["PU_BRUT"],
            row["PRIX_EFFECTIF"],
            row["PPA"],
            row["DATE_PEREMPTION"],
            round(row["MOIS_PEREMPTION"], 1) if row["MOIS_PEREMPTION"] is not None else None,
            row.get("TAUX_RIST", 0.0),
            row["MAX_TAUX_TVA"],
            row.get("MOTIF_SUSPECT", "") if row.get("SUSPECT") else "Valide",
        ])
        cur = ws2.max_row
        ws2.cell(cur, 1).number_format = "yyyy-mm-dd"
        ws2.cell(cur, 13).number_format = "yyyy-mm-dd"
        ws2.cell(cur, 9).number_format = "0.0%"
        for c in (10, 11, 12):
            ws2.cell(cur, c).number_format = "#,##0.00"
        if row.get("SUSPECT"):
            ws2.cell(cur, 11).fill = _WARN_FILL
            ws2.cell(cur, 17).fill = _WARN_FILL

    _finalize_table_sheet(ws2, 3, len(h2))
    wb.save(filepath)


def export_alerts_excel(
    filepath: str,
    hausses: list[dict[str, Any]],
    suspects: list[dict[str, Any]],
    meta: dict[str, Any],
) -> None:
    """
    Exporte l'onglet Alertes Prix en 2 feuilles dédiées et sans colonnes ambiguës :
      - Feuille 1 : 'Hausses Fournisseurs'
      - Feuille 2 : 'Prix Suspects'
    """
    wb = Workbook()

    # Feuille 1 : Hausses Fournisseurs
    ws_h = wb.active
    ws_h.title = "Hausses Fournisseurs"
    ws_h["A1"] = "BestPrice — Hausses de Prix par Fournisseur"
    ws_h["A1"].font = _TITLE_FONT
    ws_h["A2"] = (
        f"Période : {meta.get('date_debut')} au {meta.get('date_fin')} | "
        f"Seuil hausse : ≥ {meta.get('seuil_hausse', 5)} % | Hausses : {len(hausses)}"
    )
    ws_h["A2"].font = _META_FONT

    h_headers = [
        "Date Dernier Achat",
        "Code Produit",
        "Désignation",
        "Fournisseur",
        "N° Doc",
        "Ancien Prix Net (DA)",
        "Date Ancien Achat",
        "Nouveau Prix Net (DA)",
        "Hausse (%)",
        "Écart Unitaire (DA)",
        "Qté Achetée (Payée + UG)",
    ]
    ws_h.append([])
    ws_h.append(h_headers)
    for r in hausses:
        ec_da = r.get("ECART_DA", r["PRIX_EFFECTIF"] - r["PRIX_PREC"])
        ws_h.append([
            r["DATE_DOC"],
            r["CODE_PRODUIT"],
            r["DESIGNATION"],
            r["NOM_TIERS"],
            r["NUM_DOC"],
            r["PRIX_PREC"],
            r["DATE_PREC"],
            r["PRIX_EFFECTIF"],
            r["HAUSSE_PCT"] / 100.0,
            ec_da,
            _format_palier(r["QTE_TOTALE"], r["QTE_UG"]),
        ])
        cur = ws_h.max_row
        ws_h.cell(cur, 1).number_format = "yyyy-mm-dd"
        ws_h.cell(cur, 7).number_format = "yyyy-mm-dd"
        for c in (6, 8, 10):
            ws_h.cell(cur, c).number_format = "#,##0.00"
        ws_h.cell(cur, 9).number_format = "+0.0%;-0.0%;0.0%"
        ws_h.cell(cur, 9).fill = _WARN_FILL
    _finalize_table_sheet(ws_h, 4, len(h_headers))

    # Feuille 2 : Prix Suspects / Anomalies
    ws_s = wb.create_sheet("Prix Suspects")
    ws_s["A1"] = "BestPrice — Anomalies de Saisie & Prix Suspects"
    ws_s["A1"].font = _TITLE_FONT
    ws_s["A2"] = (
        f"Période : {meta.get('date_debut')} au {meta.get('date_fin')} | "
        f"Anomalies détectées : {len(suspects)}"
    )
    ws_s["A2"].font = _META_FONT

    s_headers = [
        "Date",
        "Code Produit",
        "Désignation",
        "Fournisseur",
        "N° Doc",
        "Qté (Payée + UG)",
        "Prix Facturé (DA)",
        "Prix Net Réel (DA)",
        "Médiane Produit (DA)",
        "Motif de l'Anomalie",
    ]
    ws_s.append([])
    ws_s.append(s_headers)
    for r in suspects:
        ws_s.append([
            r["DATE_DOC"],
            r["CODE_PRODUIT"],
            r["DESIGNATION"],
            r["NOM_TIERS"],
            r["NUM_DOC"],
            _format_palier(r["QTE_TOTALE"], r["QTE_UG"]),
            r["PU_BRUT"],
            r["PRIX_EFFECTIF"],
            r["PRIX_MEDIAN"],
            r["MOTIF_SUSPECT"],
        ])
        cur = ws_s.max_row
        ws_s.cell(cur, 1).number_format = "yyyy-mm-dd"
        for c in (7, 8, 9):
            ws_s.cell(cur, c).number_format = "#,##0.00"
        ws_s.cell(cur, 8).fill = _WARN_FILL
        ws_s.cell(cur, 10).fill = _WARN_FILL
    _finalize_table_sheet(ws_s, 4, len(s_headers))

    wb.save(filepath)


def export_suppliers_excel(filepath: str, rows: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    """Exporte la Vue Fournisseurs & Scores vers un fichier .xlsx."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Vue Fournisseurs"

    ws["A1"] = "BestPrice — Comparatif & Score de Performance Fournisseurs"
    ws["A1"].font = _TITLE_FONT
    ws["A2"] = (
        f"Période : {meta.get('date_debut')} au {meta.get('date_fin')} | "
        f"Base : {meta.get('database', '')} | Fournisseurs : {len(rows)}"
    )
    ws["A2"].font = _META_FONT

    headers = [
        "Rang",
        "Score (/100)",
        "Code Tiers",
        "Fournisseur",
        "Type",
        "Produits",
        "Multi-fourn.",
        "Nb N°1",
        "% Moins cher",
        "Écart moy. (%)",
        "Montant Achats Nets (DA)",
        "Qté Totale Reçue",
        "Dont UG",
        "% UG moy.",
        "Péremp. moy. (mois)",
        "Régularité Prix",
        "CV Prix (%)",
        "Mois Actifs",
        "Nb Docs",
        "Dernier Achat",
        "Score Prix (/100)",
        "Score Péremp. (/100)",
        "Score UG (/100)",
        "Score Activité (/100)",
        "Score Régul. Prix (/100)",
    ]
    ws.append([])
    ws.append(headers)

    for r in rows:
        ws.append([
            r["RANG"],
            r["SCORE"],
            r["CODE_TIERS"],
            r["NOM_TIERS"],
            r["CODE_TYPE"],
            r["NB_PRODUITS"],
            r["NB_MULTI"],
            r["NB_MEILLEUR"],
            (r["PCT_MEILLEUR"] / 100.0) if r["PCT_MEILLEUR"] is not None else None,
            (r["ECART_MOY_PCT"] / 100.0) if r["ECART_MOY_PCT"] is not None else None,
            r["MONTANT_TOTAL"],
            r["QTE_TOTAL"],
            r["UG_TOTAL"],
            r["PCT_UG"] / 100.0,
            round(r["PEREMPTION_MOY"], 1) if r["PEREMPTION_MOY"] is not None else None,
            _stability_label(r["CV_MOY_PCT"]),
            round(r["CV_MOY_PCT"], 1) if r["CV_MOY_PCT"] is not None else None,
            r["NB_MOIS"],
            r["NB_DOCS"],
            r["LAST_DATE"],
            round(r["S_PRIX"], 1) if r["S_PRIX"] is not None else None,
            round(r["S_PER"], 1) if r["S_PER"] is not None else None,
            round(r["S_UG"], 1) if r["S_UG"] is not None else None,
            round(r["S_REG"], 1) if r["S_REG"] is not None else None,
            round(r["S_STAB"], 1) if r["S_STAB"] is not None else None,
        ])
        cur = ws.max_row
        ws.cell(cur, 2).number_format = "0.0"
        ws.cell(cur, 9).number_format = "0.0%"
        ws.cell(cur, 10).number_format = "0.0%"
        ws.cell(cur, 11).number_format = "#,##0.00"
        ws.cell(cur, 14).number_format = "0.0%"
        ws.cell(cur, 20).number_format = "yyyy-mm-dd"
        if r["RANG"] <= 3:
            for c in range(1, 5):
                ws.cell(cur, c).fill = _BEST_FILL

    _finalize_table_sheet(ws, 4, len(headers))
    wb.save(filepath)


def export_order_list(filepath: str, lines: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    """
    Exporte la liste d'achat en bons de commande :
      - Feuille 'Récapitulatif' (totaux par fournisseur + total général)
      - Une feuille par fournisseur avec les articles à commander
    """
    wb = Workbook()
    ws_rec = wb.active
    ws_rec.title = "Récapitulatif"

    ws_rec["A1"] = "BestPrice — Récapitulatif Liste d'Achat (Bons de Commande)"
    ws_rec["A1"].font = _TITLE_FONT
    ws_rec["A2"] = (
        f"Base : {meta.get('database', '')} | "
        f"Couverture cible : {meta.get('couverture_cible', 30)} j | "
        f"Articles : {len(lines)}"
    )
    ws_rec["A2"].font = _META_FONT

    groups: dict[str, list[dict[str, Any]]] = {}
    for ln in lines:
        key = ln["NOM_TIERS"] or ln["CODE_TIERS"]
        groups.setdefault(key, []).append(ln)

    rec_headers = [
        "Fournisseur",
        "Nb Articles",
        "Total Pièces",
        "Montant Estimé (DA)",
        "Économie vs Dernier Prix (DA)",
    ]
    ws_rec.append([])
    ws_rec.append(rec_headers)

    grand_articles = 0
    grand_qty = 0
    grand_total = 0.0
    grand_eco = 0.0

    for nom_fourn, items in sorted(groups.items(), key=lambda kv: sum(x["TOTAL_LIGNE"] for x in kv[1]), reverse=True):
        nb_art = len(items)
        tot_q = sum(x["QTE_CMD"] for x in items)
        tot_mt = sum(x["TOTAL_LIGNE"] for x in items)
        tot_eco = sum(x["ECONOMIE_EST"] for x in items)
        grand_articles += nb_art
        grand_qty += tot_q
        grand_total += tot_mt
        grand_eco += tot_eco

        ws_rec.append([nom_fourn, nb_art, tot_q, tot_mt, tot_eco])
        cur = ws_rec.max_row
        ws_rec.cell(cur, 4).number_format = "#,##0.00"
        ws_rec.cell(cur, 5).number_format = "#,##0.00"

    ws_rec.append(["TOTAL GÉNÉRAL", grand_articles, grand_qty, grand_total, grand_eco])
    tot_row = ws_rec.max_row
    for c in range(1, len(rec_headers) + 1):
        ws_rec.cell(tot_row, c).font = _BOLD_FONT
        ws_rec.cell(tot_row, c).fill = _BEST_FILL
    ws_rec.cell(tot_row, 4).number_format = "#,##0.00"
    ws_rec.cell(tot_row, 5).number_format = "#,##0.00"
    _finalize_table_sheet(ws_rec, 4, len(rec_headers))

    used_names = {"récapitulatif"}
    f_headers = [
        "Code Produit",
        "Désignation",
        "Code-barres",
        "Qté à Commander",
        "PU Net Estimé (DA)",
        "Condition / Source Prix",
        "Total Estimé (DA)",
        "Stock Actuel",
        "Vente / jour",
        "Couverture (j)",
        "Économie vs Dernier (DA)",
    ]
    for nom_fourn, items in sorted(groups.items()):
        sheet_name = _safe_sheet_name(nom_fourn, used_names)
        ws = wb.create_sheet(sheet_name)
        ws["A1"] = f"Bon de commande estimé — {nom_fourn}"
        ws["A1"].font = _TITLE_FONT
        ws["A2"] = f"Articles : {len(items)} | Total estimé : {sum(x['TOTAL_LIGNE'] for x in items):,.2f} DA"
        ws["A2"].font = _META_FONT
        ws.append([])
        ws.append(f_headers)

        for x in sorted(items, key=lambda it: it["DESIGNATION"]):
            ws.append([
                x["CODE_PRODUIT"],
                x["DESIGNATION"],
                x.get("CODE_BARRE", ""),
                x["QTE_CMD"],
                x["PU_ESTIME"],
                x["SOURCE_PRIX"],
                x["TOTAL_LIGNE"],
                x["STOCK_ACTUEL"],
                round(x["VENTE_JOUR"], 2),
                round(x["COUVERTURE_J"], 1) if x.get("COUVERTURE_J") is not None else None,
                x["ECONOMIE_EST"],
            ])
            cur = ws.max_row
            for c in (5, 7, 11):
                ws.cell(cur, c).number_format = "#,##0.00"
            ws.cell(cur, 4).number_format = "#,##0"

        ws.append([
            "TOTAL", "", "", sum(x["QTE_CMD"] for x in items), "", "",
            sum(x["TOTAL_LIGNE"] for x in items), "", "", "",
            sum(x["ECONOMIE_EST"] for x in items),
        ])
        tr = ws.max_row
        for c in range(1, len(f_headers) + 1):
            ws.cell(tr, c).font = _BOLD_FONT
            ws.cell(tr, c).fill = _BEST_FILL
        ws.cell(tr, 7).number_format = "#,##0.00"
        ws.cell(tr, 11).number_format = "#,##0.00"
        _finalize_table_sheet(ws, 4, len(f_headers))
        ws.auto_filter.ref = f"A4:{get_column_letter(len(f_headers))}{tr - 1}"

    wb.save(filepath)
