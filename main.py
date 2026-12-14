"""
Point d'entrée de l'application interactive BestPrice.
Supporte `--selftest` pour vérifier de bout en bout (avec les vraies données SQL Server)
l'intégralité des 5 onglets, le graphique, le simulateur, le compteur de liste d'achat et l'export Excel.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _run_selftest() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    with tempfile.TemporaryDirectory() as tmp_data:
        os.environ["BESTPRICE_DATA_DIR"] = tmp_data

        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication
        import openpyxl

        from export_excel import export_order_list
        from ui.main_window import MainWindow
        from ui.theme import QSS

        app = QApplication(sys.argv)
        app.setApplicationName("BestPrice")
        app.setStyle("Fusion")
        app.setStyleSheet(QSS)

        win = MainWindow()
        win.show()

        t0 = time.time()
        state = {"stage": 0, "rc": 1}

        def _fail(msg: str) -> None:
            print(f"[SELFTEST FAIL] {msg}", file=sys.stderr, flush=True)
            state["rc"] = 1
            win.close()
            app.exit(1)

        def _tick() -> None:
            try:
                if time.time() - t0 > 35:
                    _fail(f"Timeout (status: {win.status_bar.currentMessage()})")
                    return

                if state["stage"] == 0:
                    if win.lbl_db.text().startswith("BDD hors ligne"):
                        _fail(win.status_bar.currentMessage())
                        return
                    if win.btn_refresh.isEnabled() and win.tab_global.get_row_count() > 0:
                        if win.tabs.currentIndex() != MainWindow.TAB_GLOBAL_IDX:
                            _fail(f"L'onglet d'accueil devrait être Synthèse Globale (0), reçu {win.tabs.currentIndex()}")
                            return
                        nb_glob = win.tab_global.get_row_count()
                        nb_sup = win.tab_suppliers.get_row_count()
                        nb_al = win.tab_alerts.get_row_count()
                        if nb_glob <= 0 or nb_sup <= 0:
                            _fail(f"Données vides: glob={nb_glob}, sup={nb_sup}")
                            return
                        for s in win.tab_suppliers.get_filtered_rows():
                            if not (0.0 <= s["SCORE"] <= 100.0):
                                _fail(f"Score hors [0,100]: {s}")
                                return
                        print(f"[SELFTEST] Chargé: global={nb_glob}, alerts={nb_al}, suppliers={nb_sup}", flush=True)
                        first_code = win.tab_global.get_first_product_code()
                        if not first_code:
                            _fail("Aucun code produit dans Synthèse Globale")
                            return
                        win.open_product_detail(first_code)
                        state["target_code"] = first_code
                        state["stage"] = 1

                elif state["stage"] == 1:
                    info = win.tab_product.get_current_product_info()
                    if info and info["CODE_PRODUIT"] == state["target_code"]:
                        t_chart = time.time()
                        win.tab_product.price_chart.render_now()
                        dt_chart = time.time() - t_chart
                        sim_rows = win.tab_product.get_simulator_row_count()
                        if sim_rows <= 0:
                            _fail("Simulateur vide")
                            return
                        print(
                            f"[SELFTEST] Fiche produit OK: {info['DESIGNATION']} | chart={dt_chart:.3f}s | sim={sim_rows}",
                            flush=True,
                        )
                        win.tab_product.add_from_simulator()
                        state["stage"] = 2

                elif state["stage"] == 2:
                    if win.tab_order.get_active_count() >= 1:
                        tab5_title = win.tabs.tabText(MainWindow.TAB_ORDER_IDX)
                        if "(1)" not in tab5_title:
                            _fail(f"Badge compteur Liste d'Achat absent: {tab5_title}")
                            return
                        lines = win.tab_order.get_export_lines()
                        if not lines:
                            _fail("Liste d'achat vide après ajout")
                            return
                        out_xlsx = os.path.join(tmp_data, "selftest_order.xlsx")
                        export_order_list(out_xlsx, lines, {"database": "selftest", "couverture_cible": 30})
                        wb = openpyxl.load_workbook(out_xlsx)
                        if "Récapitulatif" not in wb.sheetnames or len(wb.sheetnames) < 2:
                            _fail(f"Feuilles Excel inattendues: {wb.sheetnames}")
                            return
                        wb.close()
                        print(f"[SELFTEST] Liste d'achat ({tab5_title}) & Excel OK ({len(wb.sheetnames)} feuilles)", flush=True)
                        state["rc"] = 0
                        win.close()
                        app.quit()
            except Exception as exc:
                import traceback
                traceback.print_exc()
                _fail(str(exc))

        timer = QTimer()
        timer.timeout.connect(_tick)
        timer.start(150)
        rc = app.exec()
        return state["rc"] if state["rc"] == 0 and rc == 0 else 1


def main() -> int:
    if "--selftest" in sys.argv:
        return _run_selftest()

    from PyQt6.QtWidgets import QApplication
    from ui.main_window import MainWindow
    from ui.theme import QSS

    app = QApplication(sys.argv)
    app.setApplicationName("BestPrice")
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)

    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
