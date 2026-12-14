# Todo — BestPrice (Comparateur Fournisseurs & Aide à l'Achat XpertPharm5)

## Règles métier fondamentales (invariantes)
- **Source SQL Server** : lecture de `bdd2.txt` (`XPERTPHARM5_7091_BOURENANE_RE`, `READ UNCOMMITTED`, cache de connexion et repli automatique local si l'hôte distant est hors ligne).
- **Périmètre des achats nettoyé** :
  - `ACH_DOCUMENT.TYPE_DOC IN ('FF', 'LF')` et `STATUS_DOC = '12'` (documents clôturés uniquement, hors avoirs/retours `AF`/`RF`).
  - Exclusion des échanges inter-pharmacies et dépôts (`ISNULL(CODE_MOTIF, '') NOT IN ('ES02', 'ML01', 'ES04')`).
  - Exclusion du tiers technique `CFXPERTARRIVAGE`.
  - Filtre par défaut sur les fournisseurs (`TRS_TIERS.CODE_TYPE = 'F'`), option `Inclure CF` pour inclure les confrères (`CF`).
  - Exclusion des lignes sans quantité payée ou à montant net `<= 0`.
- **Calcul strict du prix net réel** :
  - **Aucune utilisation** de `MT_RISTOURNE_FACT` (remise pied de facture) ni de `COUT_ACHAT`.
  - **Aucune utilisation** de `ACH_RECLAMATIONS*` ni de `ACH_MANQUANTS`.
  - Regroupement préalable par `(CODE_DOC, CODE_PRODUIT)`.
  - Dans `ACH_DOCUMENT_DETAIL`, `QUANTITE` = quantité totale reçue (`Payée + QTE_BONUS`).
  - `PRIX_EFFECTIF = (SUM(PRIX_UNITAIRE * (QUANTITE - QTE_BONUS)) - SUM(MT_RISTOURNE)) / SUM(QUANTITE)`.
- **Interdiction absolue** de code simulé, partiel ou de données mockées.

---

## Historique réalisé & vérifié (Phases 1 & 2)

- [x] **Phase 1 — Socle SQL, moteur comparatif UG, PyQt6 asynchrone & Export Excel**
  - Connexion `pyodbc` + `QueryWorker`, comparatif global et fiche produit, modèles virtuels `QTableView` anti-blocage, export `.xlsx`.
  - Non-régression SQL vérifiée : `09978` (`2021LFBR/4754/21`) = `353,75 DA` ; `EA2355` (`2021LFBR/3427/21`) = `60,2245 DA`.
- [x] **Phase 2 — Valeur ajoutée métier & exécutable autonome**
  - Désignation complète via `dbo.GET_DESIGNATION_PRODUIT`, détection/exclusion optionnelle des prix suspects (`< 1 DA`, remise ligne `>= 50 %`, écart `×5` vs médiane calculée via `ROW_NUMBER()` compatible SQL Server `compatibility_level = 100`).
  - Rotation des ventes réelles (`VTE_VENTE`, `VC`, `TYPE_VALIDATION NOT IN (0, 9)`, net de `QTE_RETOUR`), couverture en jours et marge sur dernier `PPA`.
  - Onglets *Alertes Prix*, *Vue Fournisseurs* (score 0–100 paramétrable), *Liste d'Achat* (persistée en JSON + export bons de commande multi-feuilles), graphique `matplotlib` et simulateur de paliers UG.
  - Exécutable autonome `dist/BestPrice/BestPrice.exe` validé via `--selftest` (`EXIT CODE: 0`).

---

## Phase 3 — Plan d'implémentation : Lisibilité Interface, Chiffres, Code & Documentation (TERMINÉE & VÉRIFIÉE)

> Objectif : résoudre **l'intégralité** des problèmes relevés lors de l'audit du dossier/code source (9 points) et de l'audit ergonomique de l'interface et des chiffres affichés (15 points), avec des modifications simples, modulaires et vérifiées à 100 % sur la vraie base SQL Server.

### Étape 1 — Formatage des chiffres, vocabulaire officine & seuils centralisés
- [x] 1.1 **Centraliser tous les seuils codés en dur (`settings.py` & `ui/settings_dialog.py`)** :
  - Ajouter dans `settings.DEFAULTS` les seuils visuels et métier (`thresholds/surcout_min_pct = 1.0`, `thresholds/surcout_fort_pct = 5.0`, `thresholds/couverture_alerte_j = 15.0`, `thresholds/peremption_alerte_mois = 6.0`, `thresholds/cv_stable_pct = 5.0`, `thresholds/cv_variable_pct = 12.0`).
  - Exposer ces seuils dans un groupe dédié de `SettingsDialog` avec réinitialisation par défaut.
- [x] 1.2 **Extraire le dialogue SQL hors du fichier de thème (`ui/db_config_dialog.py`)** :
  - Déplacer `DbConfigDialog` de `ui/theme.py` vers `ui/db_config_dialog.py` pour que `ui/theme.py` ne contienne que le style QSS, la palette, `KpiCard` et les fonctions de formatage.
- [x] 1.3 **Refondre le formatage numérique et métier en français clair (`ui/theme.py`)** :
  - Utiliser l'espace pour les milliers et la **virgule française (`,`)** pour les décimales.
  - Retirer la répétition de `" DA"` dans toutes les cellules de tableaux (mettre `(DA)` uniquement dans les en-têtes de colonnes ; conserver `" DA"` sur les cartes KPI).
  - `fmt_price(val)` : **2 décimales** (`353,75`) pour tous les prix unitaires et écarts unitaires.
  - `fmt_amount(val)` : **0 décimale** pour les montants globaux et économies `>= 1 000 DA` (ou centimes nuls, ex. `48 320`), 2 décimales en dessous (montant exact au centime affiché en info-bulle).
  - `fmt_palier(qte_totale, ug)` : notation commerciale officine **`10 + 2 UG`** (`payées + gratuites`, où `payées = qte_totale - ug`) au lieu de `"12 (dont 2 UG)"`, avec détail complet en info-bulle.
  - `fmt_stability(cv_pct)` : remplacer l'indicateur brut `Stab. CV %` par un libellé explicite **`Stable`** / **`Variable`** / **`Instable`** (avec `CV = X,X %` au survol).
  - `fmt_marge_ppa(pct, ppa)` : unifier partout le calcul `(PPA - Prix) / PPA` sous le nom **`Marge / PPA (%)`** (et indiquer clairement `—` + info-bulle `"Hors PPA (PPA = 0)"` quand `PPA <= 0`).

### Étape 2 — Factorisation UI & Workers (suppression des duplications et menu « Colonnes ▾ »)
- [x] 2.1 **Factoriser la gestion des threads SQL (`workers/query_worker.py`)** :
  - Ajouter la classe `WorkerRunner` gérant en un seul endroit le lancement, le remplacement sans blocage (`retire`) et l'arrêt propre (`shutdown`) des `QueryWorker`, et remplacer le code dupliqué `_retired_workers` dans `main_window.py`, `tab_product.py` et `tab_order.py`.
- [x] 2.2 **Créer un modèle déclaratif commun et un sélecteur de colonnes (`ui/widgets/table_helpers.py`)** :
  - Implémenter `ColumnSpec` + `SpecTableModel(QAbstractTableModel)` pour supprimer la répétition des modèles de tableaux dans les onglets et convertir les grilles de consultation (`tbl_suppliers`, `tbl_history`) en `QTableView` homogènes.
  - Implémenter `attach_column_chooser(button, table_view, columns, settings_key)` générant un bouton **`Colonnes ▾`** (menu à cases à cocher persisté dans `settings.ini` + action *"Réinitialiser les colonnes par défaut"*) sur tous les grands tableaux.

### Étape 3 — Découpage de `database/` & qualification réelle de la « Nature de l'écart »
- [x] 3.1 **Découper `database/queries.py` (821 lignes) en modules courts et lisibles** :
  - `database/core.py` : utilitaires de conversion, `months_back`, désignation `GET_DESIGNATION_PRODUIT`, CTE matérialisée `#AchatsDoc` et `get_date_bounds`.
  - `database/global_queries.py` : `get_sales_rotation`, `get_global_comparison` et `get_global_view`.
  - `database/product_queries.py` : `get_product_info`, `get_product_suppliers`, `get_product_history` et `get_purchase_rows`.
  - `database/alert_supplier_queries.py` : `get_suspects`, `get_price_hausses`, `get_supplier_product_stats` et `get_supplier_activity`.
  - Conserver `database/queries.py` comme façade publique ré-exportant les fonctions pour préserver tous les imports existants.
- [x] 3.2 **Qualifier la vraie nature des surcoûts dans `get_global_comparison` (`NATURE_ECART`)** :
  - Remonter depuis `FournStats` (zéro requête supplémentaire) `BEST_PCT_UG`, `BEST_QTE_MOY` et `BEST_MAX_PPA` du meilleur fournisseur.
  - Classifier chaque produit pour éviter les faux positifs d'interprétation :
    - **`Aligné / N°1`** : écart dernier prix vs meilleur prix moyen `<= seuil surcoût`.
    - **`Hausse PPA`** : `LAST_PPA > BEST_MAX_PPA * 1.01` (hausse du prix réglementé/référence).
    - **`Effet palier UG`** : le meilleur prix reposait sur un bonus UG (`BEST_PCT_UG > 0`) obtenu sur une quantité sensiblement supérieure au dernier achat (`LAST_UG == 0` ou `BEST_QTE_MOY >= 1.5 * LAST_QTE`).
    - **`Surcoût direct`** : surcoût réel à conditions comparables (priorité d'action).

### Étape 4 — Refonte ergonomique des 5 écrans (zéro débordement sur 1600 px & parcours clair)
- [x] 4.1 **Parcours d'ouverture, compteur Liste d'Achat & découplage inter-onglets (`ui/main_window.py`)** :
  - Ouvrir l'application par défaut sur **`1. Synthèse Globale`** (où sont les économies à faire), puis **`2. Fiche Produit`**, **`3. Alertes Prix`**, **`4. Vue Fournisseurs`**, **`5. Liste d'Achat (N)`** (raccourcis `Ctrl+1..5` alignés).
  - Connecter un signal `count_changed(int)` de `TabOrder` pour afficher en permanence le compteur dynamique **`5. Liste d'Achat (N)`** sur l'onglet et un retour visuel immédiat lors d'un ajout.
  - Remplacer tous les appels à des attributs privés entre onglets (`_current_info`, `_on_add_default_order`, `_model`, etc.) par des méthodes publiques explicites.
- [x] 4.2 **Onglet 1 — Synthèse Globale lisible sans scroll horizontal (`ui/tab_global.py`)** :
  - **11 colonnes visibles par défaut** (~1 430 px, tenant intégralement sur un écran 1600 px avec les écarts et économies immédiatement visibles) : `Désignation`, `Stock`, `Couv. (j)`, `Fourn.`, `Dernier Fourn.`, `Dernier prix (DA)`, `Meilleur Fourn.`, `Meilleur prix moy. (DA)`, `Écart (%)`, `Nature écart`, `Économie pot. (DA)`.
  - **8 colonnes secondaires via le menu `Colonnes ▾`** : `Code`, `Labo`, `Vente pér.`, `Marge / PPA dern.`, `Marge / PPA meill.`, `Record min (Palier)`, `Date dernier`, `Écart (DA)`.
  - Remplacer la simple case *"Dernier > Meilleur PMP"* par un filtre d'écart explicite : `Tous les produits` / `Tous les surcoûts` / `Surcoûts directs uniquement (hors palier UG & hausse PPA)`.
  - Sur le filtre `Famille`, afficher le nombre de produits réellement couverts (`Toutes familles (X renseignés)`) et masquer automatiquement la liste déroulante si aucune famille n'est renseignée.
- [x] 4.3 **Onglet 2 — Fiche Produit découpée, tableaux allégés & graphique enrichi (`ui/tab_product.py`, `ui/widgets/simulator_panel.py`, `ui/widgets/price_chart.py`)** :
  - Extraire le simulateur de quantité dans `ui/widgets/simulator_panel.py` pour alléger `tab_product.py`.
  - Passer `tbl_suppliers` et `tbl_history` sur `QTableView` + `SpecTableModel` + bouton **`Colonnes ▾`** :
    - *Comparatif fournisseurs* : 10 colonnes essentielles visibles d'un coup dans le panneau droit (`Rang`, `Fournisseur`, `Score /100 ⓘ`, `Prix moyen net (DA)`, `Écart vs N°1`, `Dernier prix (DA)`, `Date dernier`, `Meilleur min (DA)`, `Palier min`, `% UG moy.`, `Marge / PPA (%)`) ; 4 colonnes secondaires dans `Colonnes ▾` (`Prix facturé moy. (DA)`, `Achats`, `Volume reçu`, `Péremp. moy.`) + bandeau de détail du score au clic.
    - *Historique des achats* : 9 colonnes visibles d'un coup (`Date`, `N° Doc`, `Fournisseur`, `Qté (Payée + UG)`, `% UG`, `Prix facturé (DA)`, `Prix net réel (DA)`, `PPA (DA)`, `Péremption`, `Statut`) ; colonnes techniques (`Type`, `Qté reçue`, `Durée (mois)`, `Rist. / TVA`) dans `Colonnes ▾`.
  - Dans `PriceChartWidget` : ajouter la **ligne horizontale pointillée du dernier PPA** (si `PPA > 0`) et un marqueur distinctif sur les achats incluant des **bonus UG**.
- [x] 4.4 **Onglet 3 — Alertes Prix séparé en deux vues dédiées (`ui/tab_alerts.py`)** :
  - Séparer l'onglet en **2 sous-onglets clairs avec compteurs** (chacun avec sa propre grille `SpecTableModel` et ses en-têtes sans double sens) :
    1. **`Hausses fournisseurs (N)`** : `Date`, `Désignation`, `Fournisseur`, `N° Doc`, `Ancien prix net (DA)`, `Date ancien`, `Nouveau prix net (DA)`, `Hausse (%)`, `Écart unitaire (DA)`.
    2. **`Anomalies / Prix suspects (M)`** : `Date`, `Désignation`, `Fournisseur`, `N° Doc`, `Qté (Payée + UG)`, `Prix facturé (DA)`, `Prix net réel (DA)`, `Médiane produit (DA)`, `Motif anomalie`.
- [x] 4.5 **Onglet 4 — Vue Fournisseurs clarifiée & décomposition visible du score (`ui/tab_suppliers.py`)** :
  - **10 colonnes métier visibles par défaut** : `Rang`, `Score /100 ⓘ`, `Fournisseur`, `Produits`, `% Moins cher`, `Écart moy.`, `Montant achats (DA)`, `% UG moy.`, `Péremp. moy.`, `Régularité prix`, `Dernier achat` (colonnes techniques `Multi-fourn.`, `Nb N°1`, `CV prix (%)`, `Mois actifs` dans `Colonnes ▾`).
  - Ajouter un **bandeau permanent de détail du score** affichant en clair les 5 sous-scores (`Prix`, `Péremption`, `Bonus UG`, `Régularité`, `Stabilité`) dès qu'un fournisseur est sélectionné dans le tableau.
- [x] 4.6 **Onglet 5 — Liste d'Achat harmonisée (`ui/tab_order.py`)** :
  - Aligner les libellés (`PU net estimé (DA)`, `Total ligne (DA)`, paliers `10 + 2 UG`), le formatage français des montants, le signal `count_changed(int)` et les accesseurs publics.

### Étape 5 — Harmonisation des exports Excel (`export_excel.py`)
- [x] 5.1 Aligner tous les en-têtes Excel sur le vocabulaire officine (`Prix facturé`, `Prix net réel`, `Prix moyen net`, `Marge / PPA (%)`, `Nature écart`, paliers `10 + 2 UG`) et séparer `export_alerts_excel` en **2 feuilles distinctes** (`Hausses Fournisseurs` et `Prix Suspects`).

### Étape 6 — Documentation complète du projet
- [x] 6.1 Créer `best_price/README.md` : présentation métier, guide des 5 onglets et raccourcis, installation Python, configuration `bdd2.txt` + repli SQL Server, lancement, `--selftest`, build `.exe` PyInstaller et architecture des dossiers.
- [x] 6.2 Créer `best_price/REGLES_METIER.md` : référence unique de toutes les formules et règles XpertPharm5 (périmètre nettoyé, `QUANTITE = Payée + UG`, formule du prix net réel, exemples réels vérifiés, détection des suspects, classification `Nature écart`, rotation des ventes `VC`, simulateur et lien vers `METHODE_SCORE_FOURNISSEUR.md`).

### Étape 7 — Tests unitaires, vérification SQL/UI unifiée & recompilation `.exe`
- [x] 7.1 Créer `tests/test_unit_pure.py` : tests unitaires purs et déterministes (zéro mock BDD) sur tous les formateurs numériques/paliers et sur `analytics/` (`simulator.py`, `scoring.py`, `order_calc.py`).
- [x] 7.2 Unifier `tests/verify_ab.py` et `tests/verify_phase2.py` en un seul script complet `tests/verify_all.py` (et supprimer les deux anciens scripts redondants) contrôlant : tests purs + calculs SQL réels sur `XPERTPHARM5_7091_BOURENANE_RE` + `NATURE_ECART` + non-débordement par défaut (< 1600 px) + séparation des 2 vues d'alertes + badge `Liste d'Achat (N)` + 5 exports `.xlsx` + `main.py --selftest`.
- [x] 7.3 Recompiler `dist/BestPrice/BestPrice.exe` (`python -m PyInstaller best_price.spec --noconfirm`), vérifier `BestPrice.exe --selftest` (`EXIT CODE: 0`) et rédiger la section `## Révision Phase 3` dans `todo.md`.

---

## Révision Phase 3

### Résumé des modifications apportées
1. **Formatage numérique français, vocabulaire officine & seuils centralisés** :
   - `settings.py` & `ui/settings_dialog.py` : regroupement de tous les seuils visuels et métier (`surcout_min_pct = 1,0 %`, `surcout_fort_pct = 5,0 %`, `couverture_alerte_j = 15 j`, `peremption_alerte_mois = 6 mois`, `cv_stable_pct = 5,0 %`, `cv_variable_pct = 12,0 %`).
   - `ui/db_config_dialog.py` : séparation de `DbConfigDialog` hors de `ui/theme.py`.
   - `ui/theme.py` & `analytics/order_calc.py` : virgule décimale française, suppression de `" DA"` dans les cellules (`(DA)` dans les en-têtes uniquement), `fmt_price` (2 décimales pour les prix unitaires), `fmt_amount` (0 décimale dès `1 000 DA` ou centimes nuls, montant exact en info-bulle), paliers en notation commerciale **`Payées + Gratuites UG`** (`10 + 2 UG`), qualificatif lisible **`Stable` / `Variable` / `Instable`** au lieu de `Stab. CV %`, et terme unique **`Marge / PPA (%)`**.
2. **Factorisation technique (`workers/` & `ui/widgets/`)** :
   - `workers/query_worker.py` : ajout de `WorkerRunner` supprimant le code dupliqué `_retired_workers` dans `main_window.py`, `tab_product.py` et `tab_order.py`.
   - `ui/widgets/table_helpers.py` : création de `ColumnSpec`, `SpecTableModel` (modèle virtuel déclaratif homogénéisant les grilles en `QTableView`) et `ColumnChooser` (bouton interactif `Colonnes (visibles/total)` persisté dans `settings.ini`).
   - `ui/widgets/simulator_panel.py` : extraction du simulateur de quantité hors de `tab_product.py`.
3. **Découpage SQL & qualification réelle de la `Nature écart`** :
   - Découpage de `database/queries.py` en 4 sous-modules (`database/core.py`, `database/global_queries.py`, `database/product_queries.py`, `database/alert_supplier_queries.py`) avec façade compatible `database/queries.py`.
   - `classify_nature_ecart` (`database/global_queries.py`) distingue sur données SQL réelles **`Surcoût direct`**, **`Effet palier UG`**, **`Hausse PPA`** et **`Aligné / N°1`**.
4. **Refonte ergonomique des 5 onglets & exports Excel** :
   - `ui/main_window.py` & `main.py` : ouverture directe sur **`1. Synthèse Globale`**, badge dynamique **`5. Liste d'Achat (N)`**, et remplacement de tous les accès privés inter-onglets par une API publique.
   - Largeurs visibles par défaut sans scroll horizontal sur écran `1600 px` : `Synthèse Globale = 1 233 px` (11/19 colonnes), `Fiche Produit = 1 014 px / 1 021 px`, `Vue Fournisseurs = 1 091 px` (11/15 colonnes).
   - `ui/tab_alerts.py` & `export_excel.py` : séparation en **2 vues et 2 feuilles Excel dédiées** (`Hausses fournisseurs` et `Anomalies / Prix suspects`).
   - `ui/tab_suppliers.py` & `ui/tab_product.py` : bandeau permanent affichant en clair la décomposition des 5 sous-scores du fournisseur sélectionné.
   - `ui/widgets/price_chart.py` : ajout de la ligne horizontale pointillée du **dernier PPA** et d'un marqueur losange sur les **achats avec UG**.
   - Filtre `Famille` (`ui/tab_global.py`) affichant le nombre exact de produits renseignés et masqué automatiquement s'il est vide.
5. **Documentation & Tests** :
   - Création de `README.md` et `REGLES_METIER.md`.
   - Création de `tests/test_unit_pure.py` et fusion des vérifications dans `tests/verify_all.py` (suppression de `verify_ab.py` et `verify_phase2.py`).

### Résultats mesurés sur la base réelle (`XPERTPHARM5_7091_BOURENANE_RE`)
- **Tests unitaires purs** (`tests/test_unit_pure.py`) : `100 % OK`.
- **Non-régression SQL** : `09978` = `353,75 DA`, `EA2355` = `60,2245 DA`, `EA2699` = `190,3167 DA` (suspect), `07067` = `MYCINAD 500MG  COMP.PELLI.SEC BTE/03`.
- **Distribution réelle de `Nature écart`** sur les `1 437` produits multi-fournisseurs (12 mois) : `1 020 Aligné / N°1`, **`145 Surcoûts directs`**, `146 Hausse PPA`, `126 Effet palier UG` (évite 272 faux positifs lors du filtrage des vrais surcoûts actionnables).
- **Performances UI** : remplissage des 4 modèles en `0,071 s` (`< 0,15 s`), rendu graphique enrichi PPA/UG en `0,059–0,164 s` (`< 0,5 s`).
- **Exécutable autonome** : `dist\BestPrice\BestPrice.exe --selftest` validé avec **`EXE EXIT CODE: 0`** (`global=1437, alerts=283, suppliers=19`, badge `5. Liste d'Achat (1)`, exports `.xlsx` conformes).
- **Correctif suppression Liste d'Achat (`ui/tab_order.py` & `tests/verify_all.py`)** : sélection automatique de la 1re ligne au chargement/rendu, bouton inline `✕` par ligne, touche `Suppr`, menu clic droit, multi-sélection (`ExtendedSelection`), suppression par `CODE_PRODUIT` avec repli sur `selectedIndexes`/`currentRow` et message explicatif si aucune ligne n'est sélectionnée. Test de non-régression validé (`verify_all.py` + `BestPrice.exe --selftest`, `EXE EXIT CODE: 0`).
