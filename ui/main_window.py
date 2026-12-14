"""
Fenêtre principale de BestPrice :
- Ouverture directe sur `1. Synthèse Globale` (opportunités d'économies et surcoûts directs)
- Compteur dynamique en temps réel sur l'onglet `5. Liste d'Achat (N)`
- Gestion unifiée des threads SQL (`WorkerRunner`) et découplage public entre onglets.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from PyQt6.QtCore import QDate
from PyQt6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from database.connection import get_active_config
from database.queries import (
    get_date_bounds,
    get_global_view,
    get_price_hausses,
    get_supplier_activity,
    get_supplier_product_stats,
    get_suspects,
    months_back,
)
from export_excel import (
    export_alerts_excel,
    export_global_excel,
    export_order_list,
    export_product_excel,
    export_suppliers_excel,
)
import settings
from ui.db_config_dialog import DbConfigDialog
from ui.settings_dialog import SettingsDialog
from ui.tab_alerts import TabAlerts
from ui.tab_global import TabGlobal
from ui.tab_order import TabOrder
from ui.tab_product import TabProduct
from ui.tab_suppliers import TabSuppliers
from ui.theme import DANGER, SUCCESS, TEXT_DIM, WARNING, fmt_qty
from workers.query_worker import WorkerRunner


def _to_qdate(d: date) -> QDate:
    return QDate(d.year, d.month, d.day)


def _from_qdate(qd: QDate) -> date:
    return date(qd.year(), qd.month(), qd.day())


class MainWindow(QMainWindow):
    TAB_GLOBAL_IDX = 0
    TAB_PRODUCT_IDX = 1
    TAB_ALERTS_IDX = 2
    TAB_SUPPLIERS_IDX = 3
    TAB_ORDER_IDX = 4

    def __init__(self):
        super().__init__()
        self.setWindowTitle("BestPrice — Comparateur Fournisseurs & Aide à l'Achat (XpertPharm5)")
        self.resize(1340, 800)

        self._min_date: date | None = None
        self._max_date: date | None = None
        self._global_rows: list[dict[str, Any]] = []
        self._suspects_rows: list[dict[str, Any]] = []
        self._workers = WorkerRunner(self)
        self._initializing_dates: bool = False
        self._shortcuts: list[QShortcut] = []

        self._build_ui()
        self._restore_all_states()
        self._setup_shortcuts()
        self._load_bounds_and_refresh()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 6)
        root.setSpacing(8)

        # ── Barre supérieure (2 lignes compactes adaptées aux écrans 1600 px) ──
        toolbar = QFrame()
        toolbar.setObjectName("toolbar")
        tb_root = QVBoxLayout(toolbar)
        tb_root.setContentsMargins(10, 6, 10, 6)
        tb_root.setSpacing(6)

        tb1 = QHBoxLayout()
        tb1.setSpacing(8)

        self.lbl_db = QLabel("BDD : connexion...")
        self.lbl_db.setStyleSheet(f"color: {TEXT_DIM}; font-weight: 600; background: transparent;")
        self.lbl_db.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_db.setMinimumWidth(140)
        tb1.addWidget(self.lbl_db, 1)

        self.btn_db = QPushButton("BDD...")
        self.btn_db.setToolTip("Paramètres de connexion SQL Server")
        self.btn_db.clicked.connect(self._on_db_config)
        tb1.addWidget(self.btn_db)

        self.btn_settings = QPushButton("Paramètres...")
        self.btn_settings.setToolTip("Pondération du score fournisseur, seuils visuels et couverture")
        self.btn_settings.clicked.connect(self._on_open_settings)
        tb1.addWidget(self.btn_settings)

        self.btn_refresh = QPushButton("Actualiser (F5)")
        self.btn_refresh.setObjectName("primary")
        self.btn_refresh.clicked.connect(self._refresh_data)
        tb1.addWidget(self.btn_refresh)

        self.btn_export = QPushButton("Exporter Excel")
        self.btn_export.setToolTip("Exporter la vue de l'onglet actif au format .xlsx (Ctrl+E)")
        self.btn_export.clicked.connect(self._on_export_excel)
        tb1.addWidget(self.btn_export)

        tb2 = QHBoxLayout()
        tb2.setSpacing(8)

        lbl_per = QLabel("Période :")
        lbl_per.setStyleSheet("font-weight: 600; background: transparent;")
        tb2.addWidget(lbl_per)

        self.cmb_period = QComboBox()
        self.cmb_period.addItem("6 derniers mois", 6)
        self.cmb_period.addItem("12 derniers mois", 12)
        self.cmb_period.addItem("24 derniers mois", 24)
        self.cmb_period.addItem("Tout l'historique", 0)
        self.cmb_period.addItem("Personnalisée", -1)
        self.cmb_period.currentIndexChanged.connect(self._on_period_preset_changed)
        tb2.addWidget(self.cmb_period)

        self.dt_debut = QDateEdit()
        self.dt_debut.setCalendarPopup(True)
        self.dt_debut.setDisplayFormat("dd/MM/yyyy")
        self.dt_debut.dateChanged.connect(self._on_manual_date_changed)
        tb2.addWidget(self.dt_debut)

        lbl_au = QLabel("au")
        lbl_au.setStyleSheet("background: transparent;")
        tb2.addWidget(lbl_au)

        self.dt_fin = QDateEdit()
        self.dt_fin.setCalendarPopup(True)
        self.dt_fin.setDisplayFormat("dd/MM/yyyy")
        self.dt_fin.dateChanged.connect(self._on_manual_date_changed)
        tb2.addWidget(self.dt_fin)

        tb2.addSpacing(8)

        self.chk_cf = QCheckBox("Inclure CF")
        self.chk_cf.setToolTip("Inclure les confrères (CODE_TYPE='CF') en plus des grossistes ('F')")
        self.chk_cf.toggled.connect(self._on_top_option_changed)
        tb2.addWidget(self.chk_cf)

        self.chk_exclude_suspects = QCheckBox("Exclure prix suspects")
        self.chk_exclude_suspects.setToolTip(
            "Écarte des comparaisons les lignes < 1 DA, remises ligne ≥ 50 % ou prix hors norme (×5 de la médiane)"
        )
        self.chk_exclude_suspects.toggled.connect(self._on_top_option_changed)
        tb2.addWidget(self.chk_exclude_suspects)
        tb2.addStretch()

        tb_root.addLayout(tb1)
        tb_root.addLayout(tb2)
        root.addWidget(toolbar)

        # ── 5 Onglets (1. Synthèse Globale en accueil par défaut) ──
        self.tabs = QTabWidget()
        self.tab_global = TabGlobal()
        self.tab_product = TabProduct()
        self.tab_alerts = TabAlerts()
        self.tab_suppliers = TabSuppliers()
        self.tab_order = TabOrder()

        self.tabs.addTab(self.tab_global, "1. Synthèse Globale")
        self.tabs.addTab(self.tab_product, "2. Fiche Produit")
        self.tabs.addTab(self.tab_alerts, "3. Alertes Prix")
        self.tabs.addTab(self.tab_suppliers, "4. Vue Fournisseurs")
        self.tabs.addTab(self.tab_order, "5. Liste d'Achat")
        root.addWidget(self.tabs, 1)

        self.tab_global.product_selected.connect(self.open_product_detail)
        self.tab_alerts.product_selected.connect(self.open_product_detail)
        self.tab_suppliers.supplier_selected.connect(self.open_supplier_in_global)
        self.tab_suppliers.open_settings_requested.connect(self._on_open_settings)
        self.tab_alerts.threshold_changed.connect(self._on_alert_threshold_changed)
        self.tab_global.add_to_order_requested.connect(self._on_add_items_to_order)
        self.tab_product.add_to_order_requested.connect(self._on_add_product_to_order)
        self.tab_order.export_requested.connect(self._on_export_excel)
        self.tab_order.count_changed.connect(self._update_order_tab_badge)
        self._update_order_tab_badge(self.tab_order.get_active_count())

        # ── Barre de statut ──
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFixedWidth(140)
        self.progress_bar.setMaximumHeight(14)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        self.status_bar.addPermanentWidget(self.progress_bar)
        self.status_bar.showMessage("Initialisation...")

    def _update_order_tab_badge(self, count: int) -> None:
        title = f"5. Liste d'Achat ({count})" if count > 0 else "5. Liste d'Achat"
        self.tabs.setTabText(self.TAB_ORDER_IDX, title)

    def _setup_shortcuts(self) -> None:
        bindings = [
            ("F5", self._refresh_data),
            ("Ctrl+F", self._focus_current_search),
            ("Ctrl+E", self._on_export_excel),
            ("Ctrl+L", self._shortcut_add_order),
            ("Ctrl+1", lambda: self.tabs.setCurrentIndex(0)),
            ("Ctrl+2", lambda: self.tabs.setCurrentIndex(1)),
            ("Ctrl+3", lambda: self.tabs.setCurrentIndex(2)),
            ("Ctrl+4", lambda: self.tabs.setCurrentIndex(3)),
            ("Ctrl+5", lambda: self.tabs.setCurrentIndex(4)),
        ]
        for seq, fn in bindings:
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(fn)
            self._shortcuts.append(sc)

    def _focus_current_search(self) -> None:
        w = self.tabs.currentWidget()
        if hasattr(w, "focus_search"):
            w.focus_search()

    def _shortcut_add_order(self) -> None:
        w = self.tabs.currentWidget()
        if w is self.tab_global:
            self.tab_global.add_selected_to_order()
        elif w is self.tab_product:
            self.tab_product.add_default_to_order()

    # ── États & Préférences ──

    def _restore_all_states(self) -> None:
        geom = settings.get_bytes("ui/window_geometry")
        if geom is not None:
            self.restoreGeometry(geom)
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if self.width() > avail.width() or self.height() > avail.height():
                self.resize(min(self.width(), avail.width()), min(self.height(), avail.height()))

        per = int(settings.get("period_months", 12))
        s_deb = str(settings.get("period_date_debut", "") or "")
        s_fin = str(settings.get("period_date_fin", "") or "")
        qd_deb = QDate.fromString(s_deb, "yyyy-MM-dd")
        qd_fin = QDate.fromString(s_fin, "yyyy-MM-dd")
        valid_custom = qd_deb.isValid() and qd_fin.isValid() and qd_deb.year() > 2000 and qd_deb <= qd_fin

        if valid_custom:
            self._initializing_dates = True
            self.dt_debut.setDate(qd_deb)
            self.dt_fin.setDate(qd_fin)
            self._initializing_dates = False
        elif per == -1:
            per = 12
            settings.set("period_months", 12)

        idx = self.cmb_period.findData(per)
        if idx >= 0:
            self.cmb_period.blockSignals(True)
            self.cmb_period.setCurrentIndex(idx)
            self.cmb_period.blockSignals(False)

        self.chk_cf.blockSignals(True)
        self.chk_cf.setChecked(bool(settings.get("include_cf", False)))
        self.chk_cf.blockSignals(False)

        self.chk_exclude_suspects.blockSignals(True)
        self.chk_exclude_suspects.setChecked(bool(settings.get("exclude_suspects", True)))
        self.chk_exclude_suspects.blockSignals(False)

        self.tab_global.restore_ui_state()
        self.tab_product.restore_ui_state()
        self.tab_alerts.restore_ui_state()
        self.tab_suppliers.restore_ui_state()
        self.tab_order.restore_ui_state()

    def _save_all_states(self) -> None:
        settings.set_bytes("ui/window_geometry", self.saveGeometry())
        settings.set("period_months", self.cmb_period.currentData())
        settings.set("period_date_debut", self.dt_debut.date().toString("yyyy-MM-dd"))
        settings.set("period_date_fin", self.dt_fin.date().toString("yyyy-MM-dd"))
        settings.set("include_cf", self.chk_cf.isChecked())
        settings.set("exclude_suspects", self.chk_exclude_suspects.isChecked())
        self.tab_global.save_ui_state()
        self.tab_product.save_ui_state()
        self.tab_alerts.save_ui_state()
        self.tab_suppliers.save_ui_state()
        self.tab_order.save_ui_state()

    # ── Chargement asynchrone ──

    def _set_loading(self, active: bool) -> None:
        self.btn_refresh.setEnabled(not active)
        self.progress_bar.setVisible(active)

    def _load_bounds_and_refresh(self) -> None:
        self._set_loading(True)
        self.status_bar.showMessage("Connexion à SQL Server et chargement des analyses...")

        cf = self.chk_cf.isChecked()
        ex_sus = self.chk_exclude_suspects.isChecked()
        seuil_hausse = float(settings.get("alerts/seuil_hausse", 5.0))
        seuil_surcout = float(settings.get("thresholds/surcout_min_pct", 1.0))
        months = self.cmb_period.currentData()
        custom_deb = _from_qdate(self.dt_debut.date())
        custom_fin = _from_qdate(self.dt_fin.date())

        def _fetch_initial():
            bounds = get_date_bounds(cf)
            min_d = bounds.get("min_date")
            max_d = bounds.get("max_date")
            if not min_d or not max_d:
                return bounds, None, None, None, False
            d_fin = max_d
            fallback_12m = False
            if months == 0:
                d_deb = min_d
            elif months == -1:
                if custom_deb.year > 2000 and custom_deb <= custom_fin and custom_fin >= min_d:
                    d_deb, d_fin = custom_deb, custom_fin
                else:
                    d_deb = max(min_d, months_back(max_d, 12))
                    fallback_12m = True
            else:
                d_deb = max(min_d, months_back(d_fin, months or 12))
            bundle = self._fetch_bundle(d_deb, d_fin, cf, ex_sus, seuil_hausse, seuil_surcout)
            return bounds, d_deb, d_fin, bundle, fallback_12m

        self._workers.start(
            "main",
            _fetch_initial,
            on_done=lambda res: self._on_initial_loaded(res, cf, ex_sus),
            on_error=self._on_bounds_error,
        )

    @staticmethod
    def _fetch_bundle(
        d_deb: date,
        d_fin: date,
        cf: bool,
        ex_sus: bool,
        seuil_hausse: float,
        seuil_surcout: float,
    ) -> dict[str, Any]:
        gview = get_global_view(d_deb, d_fin, cf, False, ex_sus, surcout_min_pct=seuil_surcout)
        suspects = get_suspects(d_deb, d_fin, cf)
        hausses = get_price_hausses(d_deb, d_fin, cf, seuil_hausse, ex_sus)
        prod_stats = get_supplier_product_stats(d_deb, d_fin, cf, ex_sus)
        activity = get_supplier_activity(d_deb, d_fin, cf, ex_sus)
        return {
            "gview": gview,
            "suspects": suspects,
            "hausses": hausses,
            "prod_stats": prod_stats,
            "activity": activity,
        }

    def _update_db_label(self, ok: bool) -> None:
        cfg = get_active_config()
        srv = cfg.get("resolved_server") or cfg.get("server")
        db = cfg.get("database")
        if ok:
            suffix = " (repli local)" if cfg.get("is_fallback") else ""
            color = WARNING if cfg.get("is_fallback") else SUCCESS
            self.lbl_db.setStyleSheet(f"color: {color}; font-weight: 600; background: transparent;")
            self.lbl_db.setText(f"BDD : {db} @ {srv}{suffix}")
        else:
            self.lbl_db.setStyleSheet(f"color: {DANGER}; font-weight: 600; background: transparent;")
            self.lbl_db.setText(f"BDD hors ligne ({db})")

    def _on_bounds_error(self, msg: str) -> None:
        self._update_db_label(False)
        self._set_loading(False)
        self.status_bar.showMessage(f"Erreur connexion : {msg}")
        QMessageBox.critical(self, "Erreur SQL Server", msg)

    def _on_initial_loaded(self, payload: tuple[Any, Any, Any, Any, bool], cf: bool, ex_sus: bool) -> None:
        bounds, d_deb, d_fin, bundle, fallback_12m = payload
        self._update_db_label(True)
        min_d = bounds.get("min_date")
        max_d = bounds.get("max_date")
        if not min_d or not max_d or d_deb is None or d_fin is None or bundle is None:
            self._set_loading(False)
            self.status_bar.showMessage("Aucun achat valide trouvé dans la base.")
            return

        self._min_date = min_d
        self._max_date = max_d
        if fallback_12m:
            idx12 = self.cmb_period.findData(12)
            if idx12 >= 0:
                self.cmb_period.blockSignals(True)
                self.cmb_period.setCurrentIndex(idx12)
                self.cmb_period.blockSignals(False)
            settings.set("period_months", 12)
        self._initializing_dates = True
        self.dt_debut.setDate(_to_qdate(d_deb))
        self.dt_fin.setDate(_to_qdate(d_fin))
        self._initializing_dates = False
        self._on_bundle_loaded(bundle, d_deb, d_fin, cf, ex_sus)

    def _apply_preset_dates(self) -> None:
        if not self._min_date or not self._max_date:
            return
        months = self.cmb_period.currentData()
        if months == -1:
            return
        d_fin = self._max_date
        d_deb = self._min_date if months == 0 else max(self._min_date, months_back(d_fin, months))

        self._initializing_dates = True
        self.dt_debut.setDate(_to_qdate(d_deb))
        self.dt_fin.setDate(_to_qdate(d_fin))
        self._initializing_dates = False

    def _on_period_preset_changed(self) -> None:
        settings.set("period_months", self.cmb_period.currentData())
        if self.cmb_period.currentData() == -1:
            return
        self._apply_preset_dates()
        self._refresh_data()

    def _on_manual_date_changed(self) -> None:
        if self._initializing_dates:
            return
        idx_custom = self.cmb_period.findData(-1)
        if idx_custom >= 0 and self.cmb_period.currentIndex() != idx_custom:
            self.cmb_period.blockSignals(True)
            self.cmb_period.setCurrentIndex(idx_custom)
            self.cmb_period.blockSignals(False)

    def _on_top_option_changed(self) -> None:
        settings.set("include_cf", self.chk_cf.isChecked())
        settings.set("exclude_suspects", self.chk_exclude_suspects.isChecked())
        self._refresh_data()

    def _refresh_data(self) -> None:
        if self._max_date is None:
            self._load_bounds_and_refresh()
            return

        d_deb = _from_qdate(self.dt_debut.date())
        d_fin = _from_qdate(self.dt_fin.date())
        if d_deb > d_fin:
            QMessageBox.warning(self, "Période invalide", "La date de début doit être antérieure à la date de fin.")
            return

        self._set_loading(True)
        self.status_bar.showMessage(f"Chargement des achats et ventes du {d_deb:%d/%m/%Y} au {d_fin:%d/%m/%Y}...")
        cf = self.chk_cf.isChecked()
        ex_sus = self.chk_exclude_suspects.isChecked()
        seuil_hausse = float(settings.get("alerts/seuil_hausse", 5.0))
        seuil_surcout = float(settings.get("thresholds/surcout_min_pct", 1.0))

        self._workers.start(
            "main",
            self._fetch_bundle,
            d_deb,
            d_fin,
            cf,
            ex_sus,
            seuil_hausse,
            seuil_surcout,
            on_done=lambda b: self._on_bundle_loaded(b, d_deb, d_fin, cf, ex_sus),
            on_error=self._on_data_error,
        )

    def _on_data_error(self, msg: str) -> None:
        self._set_loading(False)
        self.status_bar.showMessage(f"Erreur SQL : {msg}")
        QMessageBox.critical(self, "Erreur requête", msg)

    def _on_bundle_loaded(
        self,
        bundle: dict[str, Any],
        d_deb: date,
        d_fin: date,
        cf: bool,
        ex_sus: bool,
    ) -> None:
        self._set_loading(False)
        rows = bundle["gview"]["rows"]
        suspects = bundle["suspects"]
        hausses = bundle["hausses"]
        self._global_rows = rows
        self._suspects_rows = suspects

        self.tab_global.set_data(rows)
        self.tab_product.set_context(rows, d_deb, d_fin, cf, ex_sus)
        self.tab_alerts.set_data(hausses, suspects)
        self.tab_suppliers.set_data(bundle["prod_stats"], bundle["activity"], d_deb, d_fin)

        multi_cnt = sum(1 for r in rows if r["NB_FOURNISSEURS"] >= 2)
        last_str = self._max_date.strftime("%d/%m/%Y") if self._max_date else "—"
        sus_lbl = "écartée(s)" if ex_sus else "incluse(s)"
        self.status_bar.showMessage(
            f"Période : {d_deb:%d/%m/%Y} → {d_fin:%d/%m/%Y}  |  "
            f"{fmt_qty(len(rows))} produit(s) dont {fmt_qty(multi_cnt)} multi-fournisseurs  |  "
            f"{fmt_qty(len(suspects))} ligne(s) suspecte(s) {sus_lbl}  |  "
            f"{fmt_qty(len(hausses))} hausse(s)  |  Dernier achat : {last_str}"
        )

    def _on_alert_threshold_changed(self, seuil: float) -> None:
        if self._max_date is None:
            return
        d_deb = _from_qdate(self.dt_debut.date())
        d_fin = _from_qdate(self.dt_fin.date())
        cf = self.chk_cf.isChecked()
        ex_sus = self.chk_exclude_suspects.isChecked()

        self._workers.start(
            "alerts",
            get_price_hausses,
            d_deb,
            d_fin,
            cf,
            seuil,
            ex_sus,
            on_done=lambda hausses: self.tab_alerts.set_data(hausses, self._suspects_rows),
            on_error=lambda msg: self.status_bar.showMessage(f"Erreur alertes : {msg}"),
        )

    # ── Navigation & Actions publiques ──

    def open_product_detail(self, code_produit: str) -> None:
        self.tabs.setCurrentWidget(self.tab_product)
        self.tab_product.select_product(code_produit, fill_search=True)

    def open_supplier_in_global(self, supplier_name: str) -> None:
        self.tabs.setCurrentWidget(self.tab_global)
        self.tab_global.filter_by_supplier(supplier_name)

    def _on_add_items_to_order(self, items: list[dict[str, Any]]) -> None:
        if not items or self._max_date is None:
            return
        d_deb = _from_qdate(self.dt_debut.date())
        d_fin = _from_qdate(self.dt_fin.date())
        self.tab_order.add_products(
            items, d_deb, d_fin, self.chk_cf.isChecked(), self.chk_exclude_suspects.isChecked()
        )
        self.status_bar.showMessage(
            f"✓ {fmt_qty(len(items))} produit(s) envoyé(s) dans « 5. Liste d'Achat ».", 6000
        )

    def _on_add_product_to_order(self, code_produit: str, code_tiers: str, qty: int) -> None:
        if self._max_date is None:
            return
        item = next((r for r in self._global_rows if r["CODE_PRODUIT"] == code_produit), None)
        if item is None:
            info = self.tab_product.get_current_product_info()
            if not info:
                return
            item = {
                "CODE_PRODUIT": info["CODE_PRODUIT"],
                "DESIGNATION": info["DESIGNATION"],
                "CODE_BARRE": info.get("CODE_BARRE", ""),
                "STOCK_ACTUEL": info.get("STOCK_ACTUEL", 0.0),
                "STOCK_MIN": 0.0,
                "VENTE_JOUR": 0.0,
                "COUVERTURE_J": None,
                "LAST_PRIX": 0.0,
                "BEST_PMP": 0.0,
                "BEST_PMP_TIERS": code_tiers,
                "BEST_PMP_NOM": code_tiers,
            }
        d_deb = _from_qdate(self.dt_debut.date())
        d_fin = _from_qdate(self.dt_fin.date())
        self.tab_order.add_products(
            [item],
            d_deb,
            d_fin,
            self.chk_cf.isChecked(),
            self.chk_exclude_suspects.isChecked(),
            override_tiers=code_tiers,
            override_qty=qty,
        )
        self.status_bar.showMessage(f"✓ « {item['DESIGNATION']} » ajouté à la Liste d'Achat.", 6000)

    def _on_db_config(self) -> None:
        dlg = DbConfigDialog(self)
        if dlg.exec():
            self._max_date = None
            self._load_bounds_and_refresh()

    def _on_open_settings(self) -> None:
        old_seuil = float(settings.get("alerts/seuil_hausse", 5.0))
        dlg = SettingsDialog(self)
        if dlg.exec():
            self.tab_global.refresh_thresholds()
            self.tab_suppliers.recompute_scores()
            self.tab_product.recompute_supplier_scores()
            self.tab_order.sync_couverture_from_settings()
            new_seuil = float(settings.get("alerts/seuil_hausse", 5.0))
            self.tab_alerts.sync_threshold_from_settings()
            if abs(new_seuil - old_seuil) > 1e-6:
                self._on_alert_threshold_changed(new_seuil)

    def _on_export_excel(self) -> None:
        cfg = get_active_config()
        meta = {
            "date_debut": _from_qdate(self.dt_debut.date()).strftime("%d/%m/%Y"),
            "date_fin": _from_qdate(self.dt_fin.date()).strftime("%d/%m/%Y"),
            "database": cfg.get("database", ""),
            "include_cf": self.chk_cf.isChecked(),
            "exclude_suspects": self.chk_exclude_suspects.isChecked(),
            "seuil_hausse": float(settings.get("alerts/seuil_hausse", 5.0)),
            "couverture_cible": self.tab_order.get_couverture_cible(),
        }

        cur_tab = self.tabs.currentWidget()
        if cur_tab is self.tab_global:
            rows = self.tab_global.get_filtered_rows()
            if not rows:
                QMessageBox.information(self, "Export Excel", "Aucune ligne à exporter dans la synthèse.")
                return
            path, _ = QFileDialog.getSaveFileName(
                self, "Exporter Synthèse Globale", "comparatif_fournisseurs_global.xlsx", "Fichiers Excel (*.xlsx)"
            )
            if path:
                export_global_excel(path, rows, meta)
                self.status_bar.showMessage(f"Export Excel réussi : {path}")
        elif cur_tab is self.tab_product:
            info, sups, hist = self.tab_product.get_export_payload()
            if not info:
                QMessageBox.information(self, "Export Excel", "Veuillez sélectionner un produit avant d'exporter.")
                return
            path, _ = QFileDialog.getSaveFileName(
                self, "Exporter Fiche Produit", f"comparatif_{info['CODE_PRODUIT']}.xlsx", "Fichiers Excel (*.xlsx)"
            )
            if path:
                export_product_excel(path, info, sups, hist, meta)
                self.status_bar.showMessage(f"Export Excel réussi : {path}")
        elif cur_tab is self.tab_alerts:
            hausses = self.tab_alerts.get_hausses_rows()
            suspects = self.tab_alerts.get_suspects_rows()
            if not hausses and not suspects:
                QMessageBox.information(self, "Export Excel", "Aucune alerte à exporter.")
                return
            path, _ = QFileDialog.getSaveFileName(
                self, "Exporter Alertes Prix", "alertes_prix.xlsx", "Fichiers Excel (*.xlsx)"
            )
            if path:
                export_alerts_excel(path, hausses, suspects, meta)
                self.status_bar.showMessage(f"Export Excel réussi : {path}")
        elif cur_tab is self.tab_suppliers:
            rows = self.tab_suppliers.get_filtered_rows()
            if not rows:
                QMessageBox.information(self, "Export Excel", "Aucun fournisseur à exporter.")
                return
            path, _ = QFileDialog.getSaveFileName(
                self, "Exporter Vue Fournisseurs", "scores_fournisseurs.xlsx", "Fichiers Excel (*.xlsx)"
            )
            if path:
                export_suppliers_excel(path, rows, meta)
                self.status_bar.showMessage(f"Export Excel réussi : {path}")
        elif cur_tab is self.tab_order:
            lines = self.tab_order.get_export_lines()
            if not lines:
                QMessageBox.information(self, "Export Excel", "La liste d'achat ne contient aucune ligne avec quantité > 0.")
                return
            path, _ = QFileDialog.getSaveFileName(
                self, "Exporter Bons de Commande", "bons_de_commande.xlsx", "Fichiers Excel (*.xlsx)"
            )
            if path:
                export_order_list(path, lines, meta)
                self.status_bar.showMessage(f"Bons de commande exportés : {path}")

    def closeEvent(self, event) -> None:
        self._save_all_states()
        self._workers.shutdown()
        self.tab_product.cleanup()
        self.tab_order.cleanup()
        super().closeEvent(event)
