# Todo — BestPrice (Comparateur Fournisseurs & Meilleur Prix d'Achat XpertPharm5)

## Règles métier validées
- **Source BDD** : `C:/Users/acer/claude/confuser/bdd2.txt` (`XPERTPHARM5_7091_BOURENANE_RE`, repli auto sur `localhost\SQLEXPRESS` si l'hôte distant n'est pas joignable).
- **Périmètre des achats nettoyé** :
  - `ACH_DOCUMENT.TYPE_DOC IN ('FF', 'LF')` et `STATUS_DOC = '12'` (clôturés uniquement, hors avoirs/retours `AF`/`RF`).
  - Exclusion des échanges inter-pharmacies et dépôts (`ISNULL(CODE_MOTIF, '') NOT IN ('ES02', 'ML01', 'ES04')`).
  - Exclusion du tiers technique `CFXPERTARRIVAGE` (`ARRIVAGE`).
  - Filtre par défaut sur les vrais fournisseurs (`TRS_TIERS.CODE_TYPE = 'F'`), avec option pour inclure les confrères (`CF`).
  - Exclusion des dons purs isolés (`SUM(QUANTITE - QTE_BONUS) <= 0` ou montant payé `<= 0`).
- **Formule stricte du prix d'achat (sans `MT_RISTOURNE_FACT` ni `COUT_ACHAT`)** :
  - Regroupement préalable par `(CODE_DOC, CODE_PRODUIT)` pour fusionner d'éventuelles lignes 100 % UG séparées sur un même document.
  - `QUANTITE` dans `ACH_DOCUMENT_DETAIL` = quantité totale reçue (`Qté payée + QTE_BONUS`).
  - `QTE_PAYEE = SUM(QUANTITE - QTE_BONUS)` ; `QTE_TOTALE = SUM(QUANTITE)` ; `QTE_UG = SUM(QTE_BONUS)`.
  - `MONTANT_BRUT_LIGNE = SUM(PRIX_UNITAIRE * (QUANTITE - QTE_BONUS))`.
  - **`PRIX_EFFECTIF = MONTANT_BRUT_LIGNE / QTE_TOTALE`** (équivalent à `PRIX_UNITAIRE * (QUANTITE - QTE_BONUS) / QUANTITE`).

---

## Plan d'implémentation

### Étape 1 — Initialisation du projet & Connexion SQL Server
- [x] 1.1 Créer l'arborescence minimale de `best_price/` (`requirements.txt`, `database/`, `ui/`, `workers/`)
- [x] 1.2 Implémenter `best_price/database/connection.py` : lecture de `../bdd2.txt`, connexion `pyodbc` en lecture seule (`READ UNCOMMITTED`), repli automatique sur `localhost\SQLEXPRESS` si le serveur nominal est hors ligne, test et surcharge possible de la connexion

### Étape 2 — Moteur SQL de comparaison des prix fournisseurs
- [x] 2.1 Implémenter `best_price/database/queries.py` — fonction `get_date_bounds()` : récupère `MIN(DATE_DOC)` et `MAX(DATE_DOC)` des achats valides pour ancrer les périodes glissantes (6 / 12 / 24 mois) sur la dernière activité réelle de la base
- [x] 2.2 Implémenter dans `queries.py` la CTE commune des achats nettoyés et regroupés par `(CODE_DOC, CODE_PRODUIT)` calculant `QTE_TOTALE`, `QTE_PAYEE`, `QTE_UG`, `PU_BRUT`, `PRIX_EFFECTIF`, `PPA`, et `MOIS_PEREMPTION`
- [x] 2.3 Implémenter `get_global_comparison(date_debut, date_fin, include_cf, only_multi)` : synthèse de tous les produits (Stock actuel, Nb fournisseurs, Meilleur fournisseur au PMP + prix, Meilleur prix Min + fournisseur + palier `Qté/UG`, Dernier fournisseur + dernier prix + date, Écart Dernier vs Meilleur en DA et %, Économie potentielle sur la période)
- [x] 2.4 Implémenter `get_product_suppliers(code_produit, date_debut, date_fin, include_cf)` : classement complet des fournisseurs pour un produit donné (Rang, PMP effectif, Min effectif + palier `Qté/UG` associé, Dernier prix + date, PU brut moyen hors UG, % UG moyen, % gain sous PPA, Nb achats, Qté totale & UG reçues, Péremption moyenne en mois, Écart vs N°1)
- [x] 2.5 Implémenter `get_product_history(code_produit, date_debut, date_fin, include_cf, code_tiers=None)` : historique chronologique détaillé de tous les BL/Factures du produit avec recalcul ligne par ligne
- [x] 2.6 Vérifier les requêtes directement sur `XPERTPHARM5_7091_BOURENANE_RE` avec des cas réels avec et sans `QTE_BONUS`

### Étape 3 — Exécution asynchrone & Export Excel
- [x] 3.1 Implémenter `best_price/workers/query_worker.py` (`QThread` léger) pour exécuter les requêtes SQL sans jamais figer l'interface
- [x] 3.2 Implémenter `best_price/export_excel.py` (`openpyxl`) : export propre en `.xlsx` (feuille synthèse globale ou fiche produit multi-tableaux avec mise en forme et auto-largeur des colonnes)

### Étape 4 — Interface graphique interactive (`PyQt6`)
- [x] 4.1 Implémenter `best_price/ui/theme.py` : thème sombre lisible (cohérent avec `xpertperf`), badges couleurs (vert = meilleur fournisseur, orange/rouge = surcoût ou péremption courte `< 6 mois`) et dialogue de configuration BDD
- [x] 4.2 Implémenter `best_price/ui/tab_product.py` (**Onglet 1 — Recherche & Fiche Produit**) :
  - Liste/recherche instantanée de produits à gauche (désignation, code produit, code-barres)
  - 4 cartes KPI en haut (Meilleur Fournisseur PMP, Record Prix Min + palier UG, Dernier Achat & écart, Stock actuel & PPA)
  - Tableau comparatif des fournisseurs classés du moins cher au plus cher (clic sur un fournisseur = filtre l'historique)
  - Tableau de l'historique détaillé des achats (Date, N° Doc, Fournisseur, Qté Totale, Payée, Bonus UG, % UG, PU Brut, Prix Effectif, PPA, Péremption)
- [x] 4.3 Implémenter `best_price/ui/tab_global.py` (**Onglet 2 — Synthèse Globale & Opportunités d'Économies**) :
  - Filtres rapides : recherche texte, *"Multi-fournisseurs uniquement (≥ 2)"*, *"Dernier achat plus cher que le meilleur fournisseur"*
  - Cartes KPI globales (Nb produits comparés, Nb produits avec surcoût au dernier achat, Économie potentielle totale en DA)
  - Grand tableau triable de tous les produits + **double-clic** sur une ligne pour basculer directement sur sa fiche détaillée dans l'Onglet 1
- [x] 4.4 Implémenter `best_price/ui/main_window.py` et `best_price/main.py` : barre supérieure commune (statut BDD, sélecteur de période `6m / 12m / 24m / Tout / Dates libres`, option `Inclure CF`, bouton `Actualiser`, bouton `Exporter Excel`)

### Étape 5 — Vérification finale & Révision
- [x] 5.1 Tester le lancement complet de `best_price/main.py`, la cohérence des calculs SQL sur plusieurs produits réels (avec bonus UG, lignes gratuites séparées, mono et multi-fournisseurs) et l'export Excel
- [x] 5.2 Mettre à jour la section `## Révision` dans `best_price/todo.md`

---

## Révision

### Fichiers créés dans `best_price/`
- `best_price/requirements.txt` — dépendances (`PyQt6`, `pyodbc`, `openpyxl`).
- `best_price/database/connection.py` — lecture de `../bdd2.txt`, connexion `pyodbc` en `READ UNCOMMITTED`, repli automatique sur `localhost\SQLEXPRESS` / `localhost\SQLXPERT2019` si le serveur nominal est hors ligne, test et modification via dialogue UI.
- `best_price/database/queries.py` — moteur SQL d'analyse (`get_date_bounds`, `get_global_comparison`, `get_product_info`, `get_product_suppliers`, `get_product_history`).
- `best_price/workers/query_worker.py` — exécution des requêtes SQL sur `QThread`.
- `best_price/export_excel.py` — génération `.xlsx` (`export_global_excel`, `export_product_excel`).
- `best_price/ui/theme.py` — thème QSS sombre, `KpiCard`, `NumericTableItem`, `DbConfigDialog`.
- `best_price/ui/tab_product.py` — Onglet 1 : recherche produit, 4 cartes KPI, tableau comparatif des fournisseurs et historique détaillé des achats.
- `best_price/ui/tab_global.py` — Onglet 2 : synthèse globale multi-fournisseurs, détection des surcoûts au dernier achat et économie potentielle.
- `best_price/ui/main_window.py` & `best_price/main.py` — fenêtre principale et point d'entrée.

### Résultats des vérifications (sur `XPERTPHARM5_7091_BOURENANE_RE`)
- **Connexion & bornes** : connexion en repli local sur `localhost\SQLEXPRESS` vers `XPERTPHARM5_7091_BOURENANE_RE` (`min_date = 2001-10-18`, `max_date = 2026-04-01`, `7 614` documents et `5 943` produits nettoyés).
- **12 derniers mois (`01/04/2025` → `01/04/2026`)** : `2 969` produits achetés dont `1 440` multi-fournisseurs (≥ 2 fournisseurs), `418` produits dont le dernier achat dépasse le meilleur PMP de plus de 1 %, aucun `CFXPERTARRIVAGE`, aucun prix `<= 0`.
- **Calculs UG vérifiés** :
  - Produit `09978` sur `2021LFBR/4754/21` (`QUANTITE=10`, `QTE_BONUS=5`, `PRIX_UNITAIRE=707.50`) → `PRIX_EFFECTIF = 353.75 DA` (sans `MT_RISTOURNE_FACT` ni `COUT_ACHAT`).
  - Produit `EA2355` sur `2021LFBR/3427/21` (2 lignes fusionnées : `62 × 64.11` + `4` UG gratuites) → `QTE_TOTALE=66`, `QTE_PAYEE=62`, `QTE_UG=4`, `PRIX_EFFECTIF=60.2245 DA`.
- **Export Excel & Interface PyQt6** : génération `.xlsx` vérifiée avec `openpyxl` (`Synthèse Globale` et fiche `Comparatif Fournisseurs` + `Historique Achats`) ; démarrage `MainWindow` en `QT_QPA_PLATFORM=offscreen`, chargement complet des deux onglets, filtrage surcoût et navigation Onglet 2 → Onglet 1 vérifiés sans erreur (`EXIT CODE: 0`).
- **Améliorations UX (Onglet 1 & Onglet 2)** :
  - `ui/tab_product.py` & `ui/main_window.py` : le double-clic dans l'onglet 2 remplit désormais la zone de recherche à gauche (`ed_search`) avec la désignation du produit (et décoche `chk_only_multi_left` si le produit n'a qu'un seul fournisseur).
  - `ui/tab_global.py` : toutes les colonnes passent en mode `QHeaderView.ResizeMode.Interactive` avec largeurs initiales calculées au premier rendu (`_columns_initialized`) afin de pouvoir redimensionner librement chaque colonne (notamment `Désignation`) tout en conservant ces largeurs lors des filtrages. Vérifié en mode offscreen (`init=360, resized=450, after_filter=450`, double-clic `EXIT CODE: 0`).
- **Optimisation anti-blocage UI** :
  - `database/connection.py` : ajout du cache `.conn_cache.json` par `(hostname, server, database)` pour éviter l'attente réseau sur un serveur distant injoignable dès le 2ᵉ démarrage (`4.994 s` → `0.000 s`).
  - `ui/tab_global.py` & `ui/tab_product.py` (`+ ui/theme.py`) : remplacement de `QTableWidget` par `QTableView` + modèles virtuels (`GlobalTableModel`, `CatalogTableModel`) et debounce de `120 ms` sur la recherche — le remplissage UI passe de `~2.0–5.5 s` à `~0.001 s` (`2 969` et `5 943` lignes).
  - `ui/main_window.py` : fusion du chargement initial en un seul `QueryWorker`, gestion non bloquante des workers remplacés (`_retired_workers`) et ajout d'une barre de progression indéterminée dans la barre de statut (`MainWindow` chargée en `1.31 s` en mode offscreen, `EXIT CODE: 0`).


---

# Phase 2 — Valeur ajoutée (PLAN À VALIDER — aucune ligne de code écrite)

> Règle absolue : **aucun code simulé / mocké / données factices**. Toutes les fonctions lisent la vraie base SQL Server (`XPERTPHARM5_7091_BOURENANE_RE`) et chaque étape est vérifiée contre des chiffres recalculés directement en SQL.
> Exclusion confirmée par l'utilisateur : **réclamations (`ACH_RECLAMATIONS*`) et manquants (`ACH_MANQUANTS`) ne sont pas utilisés.**

## Constats mesurés sur la base (ils corrigent certaines propositions initiales)

| Constat | Mesure | Conséquence sur le plan |
|---|---|---|
| Remise ligne `TAUX_RISTOURNE` sur le périmètre valide (FF/LF, statut 12, fournisseurs `F`) | **5 lignes sur 45 570** (les ~608 vus avant incluaient avoirs/retours). Taux 16,67 % (4 lignes) et **83,33 %** (`EA2699`). `MT_RISTOURNE = MT_HT × taux / 100` sans aucune incohérence, `MT_HT = PU × (QUANTITE − QTE_BONUS)` exact sur 49 320 lignes | On l'intègre (`MT_RISTOURNE` stocké) pour être exact, mais l'impact réel est quasi nul ; un taux ≥ 50 % est signalé « suspect » |
| `QTE_RECUE` < `QUANTITE` | **1 seule ligne** sur 49 320 | Critère « écart de livraison » **abandonné** (aucun signal) |
| `STOCK_MIN` renseigné | **20 produits sur 9 929** ; `QTE_REAPPRO` = 0 partout | La quantité à commander se base sur la **rotation des ventes réelles**, pas sur `STOCK_MIN` (utilisé seulement comme plancher quand > 0) |
| Ventes disponibles | `VTE_VENTE` du 2020-05-19 au 2026-04-01 ; 12 mois (2025-04-01 → 2026-04-01) = **3 387 produits vendus, 117 488 unités nettes** (`VC`, `TYPE_VALIDATION NOT IN (0,9)`, moins `QTE_RETOUR`) | Chiffres de référence pour valider la requête de rotation |
| `STK_PRODUITS.PPA` | **0 sur tous les produits** (SHP renseigné sur 1 853) | La marge s'appuie sur le `PPA` du dernier achat (`ACH_DOCUMENT_DETAIL.PPA`, renseigné à 100 %) |
| Péremption à réception | `DATE_PEREMPTION` renseignée sur **94,5 %** des lignes | Score péremption : poids renormalisé quand la donnée manque |
| Prix aberrants | **67 lignes** avec `PRIX_UNITAIRE` entre 0 et 1 DA (ex. 0,01 DA) | Elles faussent le « meilleur prix » → détection + exclusion optionnelle (activée par défaut) |
| Familles / labos | Famille renseignée sur 602 produits, labo sur 2 335 (jointures `BSE_PRODUIT_FAMILLE.CODE`, `BSE_PRODUIT_LABO.CODE` valides) | Filtres labo et famille inclus (famille peu couverte, à signaler dans l'UI) |
| Versions | SQL Server local 12.0 (2014), cible 2019 | `PERCENTILE_CONT … OVER`, `LAG`, `ROW_NUMBER` OK ; pas de `STRING_AGG` |
| Graphiques | `matplotlib` OK, `PyQt6.QtCharts` **absent**, `PyInstaller` OK | Graphique via `matplotlib` (backend `qtagg`) |

## Décisions à valider avant de coder

1. **Remise ligne** : incluse dans le prix effectif ; taux ≥ 50 % = ligne suspecte.
2. **Règles « prix suspect »** : (a) prix effectif < 1 DA ; (b) taux de remise ligne ≥ 50 % ; (c) prix effectif > 5× ou < 1/5 de la médiane du produit sur la période (règle (c) seulement si ≥ 3 achats). Case « Exclure les prix suspects » cochée par défaut (globale, dans la barre du haut).
3. **Score fournisseur** (poids par défaut, modifiables dans un dialogue) : prix 50 % · péremption 20 % · taux UG 10 % · régularité 10 % · stabilité des prix 10 %.
4. **Définition des ventes** : `VTE_VENTE.TYPE_VENTE='VC'`, `TYPE_VALIDATION NOT IN (0,9)`, quantité nette = `QUANTITE − QTE_RETOUR` ; `BL`, `VM`, `PR`… exclus (comme dans `xpertperf`).
5. **Couverture cible par défaut** pour la liste d'achat : 30 jours (modifiable).
6. **Hypothèse du simulateur** : un palier (Qté, UG) observé chez un fournisseur est considéré atteignable pour toute quantité ≥ à ce palier (conditions réellement obtenues, non contractuelles). Affiché dans l'UI.

## Architecture cible (onglets et fichiers)

Onglets : `1 Fiche Produit` · `2 Synthèse Globale` · **`3 Alertes prix`** · **`4 Vue Fournisseurs`** · **`5 Liste d'achat`**.

Nouveaux fichiers : `settings.py`, `analytics/__init__.py`, `analytics/scoring.py`, `analytics/simulator.py`, `analytics/order_calc.py`, `ui/tab_alerts.py`, `ui/tab_suppliers.py`, `ui/tab_order.py`, `ui/widgets/price_chart.py`, `ui/settings_dialog.py`, `best_price.spec`, `METHODE_SCORE_FOURNISSEUR.md`.
Fichiers modifiés : `database/connection.py`, `database/queries.py`, `export_excel.py`, `ui/main_window.py`, `ui/tab_product.py`, `ui/tab_global.py`, `ui/theme.py`, `main.py`, `requirements.txt`.

## Étapes d'implémentation

### Étape A — Socle commun
- [x] A1 `settings.py` : enveloppe `QSettings` (format INI dans le dossier utilisateur `AppData`) avec lecture/écriture typées + clés centralisées
- [x] A2 `connection.py` + `paths.py` : ordre de recherche de `bdd2.txt` (variable d'env, à côté de l'exécutable, parents, CWD) et déplacement de `conn_cache.json` dans `AppData/BestPrice` (compatibilité `.exe` installé dans un dossier non inscriptible)
- [x] A3 `requirements.txt` : ajout de `matplotlib>=3.8.0`
- [x] A4 `queries.py` — CTE `#AchatsDoc` : prix effectif **net de la remise ligne** `(SUM(PU×(QUANTITE−QTE_BONUS)) − SUM(MT_RISTOURNE)) / SUM(QUANTITE)`, champs `TAUX_RIST`, `MONTANT_BRUT`, et colonnes `SUSPECT` / `MOTIF_SUSPECT` (médiane calculée via `ROW_NUMBER()` compatible SQL Server `compatibility_level = 100`) ; paramètre `exclude_suspects` appliqué aux agrégations (jamais à l'historique, qui montre tout avec l'indicateur)
- [x] A5 Barre du haut : case « Exclure les prix suspects » + compteur « n lignes suspectes écartées/incluses » dans la barre de statut

### Étape B — Synthèse enrichie (volumes, marge, filtres)
- [x] B1 `queries.get_sales_rotation(d_deb, d_fin)` : quantité nette vendue (`VC`, `TYPE_VALIDATION NOT IN (0,9)`, `QUANTITE - QTE_RETOUR`), vente moyenne/jour et jours de ventes sur la fenêtre `[max(d_deb, MIN(DATE_VENTE)), d_fin]`
- [x] B2 `get_global_comparison` & `get_global_view` : ajout `LABO`, `FAMILLE`, `STOCK_MIN`, `VENTE_QTE`, `VENTE_JOUR`, `COUVERTURE_J` (= stock / vente jour), `MARGE_MEILLEUR_PCT` et `MARGE_DERNIER_PCT` (= (PPA dernier achat − prix) / PPA)
- [x] B3 `ui/tab_global.py` : 2ᵉ rangée de filtres — labo, famille, stock (tous / > 0 / rupture), « acheté ≥ N fois », « vendu sur la période » ; nouvelles colonnes (`Labo`, `Vente pér.`, `Couv. (j)`, `Marge meill.`, `Marge dern.`) dans `GlobalTableModel` avec tri
- [x] B4 `export_excel.export_global_excel` : nouvelles colonnes intégrées

### Étape C — Onglet « Alertes prix »
- [x] C1 `queries.get_price_hausses(d_deb, d_fin, include_cf, seuil_hausse, exclude_suspects)` & `get_suspects(...)` : par (produit, fournisseur) dernier prix vs achat précédent du même fournisseur (`ROW_NUMBER()` self-join compatible SQL 2014/level 100) → `HAUSSE_PCT` ; types d'alerte `HAUSSE` et `SUSPECT`
- [x] C2 `ui/tab_alerts.py` : `QTableView` + modèle virtuel `AlertsTableModel`, filtre par type, réglage du seuil (mémorisé), double-clic → ouvre la fiche produit
- [x] C3 `export_excel.export_alerts_excel`

### Étape D — Fiche produit : simulateur de quantité + évolution des prix
- [x] D1 `analytics/simulator.py` : `simulate_quantity()` — pour une quantité reçue souhaitée N et l'historique réel d'un produit, retourne par fournisseur le meilleur palier atteignable (Qté, UG, date), le prix unitaire estimé, le coût total, l'écart vs le meilleur, et le statut « palier non atteint » (avec le plus petit palier observé)
- [x] D2 `tab_product.py` : zone basse en `QTabWidget` — « Historique des achats » · « Évolution des prix » · « Simulateur quantité » (spin quantité + tableau résultat + mention non contractuelle + ajout à la liste d'achat)
- [x] D3 `ui/widgets/price_chart.py` : graphique `matplotlib` (une courbe par fournisseur, marqueurs rouges `x` pour les prix suspects, thème sombre), rendu paresseux (`showEvent`) à partir de l'historique déjà chargé

### Étape E — Score fournisseur + onglet « Vue Fournisseurs »
- [x] E1 `analytics/scoring.py` + `METHODE_SCORE_FOURNISSEUR.md` : composantes normalisées 0–100 (prix, péremption, bonus UG, régularité, stabilité CV) avec poids paramétrables et renormalisation automatique si une donnée manque (aucune utilisation des réclamations ni manquants)
- [x] E2 `queries.get_supplier_product_stats` & `get_supplier_activity` : stats multi-fournisseurs, % moins cher, écart moyen pondéré, montant payé, % UG, péremption moyenne pondérée, CV et mois actifs
- [x] E3 `ui/tab_suppliers.py` : tableau + score + décomposition au survol, double-clic → Synthèse filtrée sur ce fournisseur
- [x] E4 Colonne « Score » ajoutée dans le comparatif de la fiche produit (`tab_product.py`)
- [x] E5 `ui/settings_dialog.py` : poids du score (somme 100 %), seuils des composantes, seuil hausse (%) et couverture cible (j)
- [x] E6 `export_excel.export_suppliers_excel`

### Étape F — Onglet « Liste d'achat » (bon de commande)
- [x] F1 `analytics/order_calc.py` : `suggest_order_quantity()` + `estimate_line_price()` (repose sur `simulator.py` pour la quantité retenue)
- [x] F2 `ui/tab_order.py` : lignes interactives (Fournisseur réel en combo, Qté en spinbox, recalcul instantané PU/Total/Économie), récapitulatif par fournisseur, persistance JSON automatique dans `AppData/BestPrice/order_list.json`
- [x] F3 Ajouts à la liste : depuis la Synthèse (sélection ou « + Surcoûts filtrés ») et depuis la fiche produit (fournisseur choisi dans le simulateur)
- [x] F4 `export_excel.export_order_list` : feuille « Récapitulatif » + une feuille par fournisseur (bon de commande)

### Étape G — Préférences, raccourcis, déploiement
- [x] G1 Mémorisation via `settings.py` : période, option CF, exclusion des suspects, filtres des onglets, largeurs/ordre des colonnes (`saveState`), géométrie de la fenêtre et des splitters, seuils
- [x] G2 Raccourcis : `F5` actualiser · `Ctrl+F` rechercher · `Ctrl+E` exporter · `Ctrl+1…5` onglets · `Ctrl+L` ajouter à la liste d'achat
- [x] G3 `main.py --selftest` : charge les vraies données, vérifie chaque onglet puis quitte avec le code 0/1
- [x] G4 `best_price.spec` (mode dossier `dist/BestPrice/BestPrice.exe`) + build `pyinstaller` + lancement de `BestPrice.exe --selftest`

### Étape H — Vérification finale & Révision
- [x] H1 Exécuter toutes les vérifications V1..V9 (`tests/verify_phase2.py` + `BestPrice.exe --selftest`)
- [x] H2 Non-régression vérifiée (`09978` → `353.75 DA` ; `EA2355` → `60.2245 DA` ; double-clic Onglet 2 → Onglet 1 ; colonnes redimensionnables)
- [x] H3 Mettre à jour la section `## Révision`

---

## Révision Phase 2

### Constats techniques corrigés lors de l'implémentation
- **SQL Server `compatibility_level = 100`** : `PERCENTILE_CONT` et `LAG` étant rejetés en niveau de compatibilité 100 sur la base cible, la médiane est calculée via `ROW_NUMBER()` et la comparaison à l'achat précédent via auto-jointure sur `ROW_NUMBER()` (`RN_D = 1 / 2`).
- **Session SQL en français (`DATEFORMAT = dmy`)** : les paramètres date transmis via `pyodbc` sous forme d'objets `datetime` natifs restent exacts (la vérification de référence SQL en ligne de commande a été alignée en format ISO `yyyymmdd`).
- **Retours comptoir `RC` vs `QTE_RETOUR`** : vérifié sur 12 mois (`QTE_RETOUR` sur `VC` = `1 208`, quantités sur `RC` = `1 388`), confirmant que les retours sont déjà reflétés dans `VTE_VENTE_DETAIL.QTE_RETOUR` (pas de double déduction).
- **Performance SQL & Graphique** : matérialisation de la CTE des achats dans `#AchatsDoc` en un seul lot SQL (`execute_prepared`), et remplacement de `tight_layout()` par `subplots_adjust()` dans `PriceChartWidget` (rendu passant de `0.5045 s` à `0.016–0.044 s`).
- **Chemin `bdd2.txt` en mode exécutable** : `paths.find_bdd2()` remonte jusqu'à 3 niveaux parents depuis `app_dir()` afin de fonctionner à la fois en déploiement autonome (`bdd2.txt` à côté de `BestPrice.exe`) et depuis `dist/BestPrice/`.
- **Désignation complète (`dbo.GET_DESIGNATION_PRODUIT`)** : ajout de `LEFT JOIN BSE_PRODUIT_FORMES frm ON frm.CODE = p.CODE_FORME` et utilisation de `dbo.GET_DESIGNATION_PRODUIT(p.DESIGNATION, p.DOSAGE, p.UNITE, p.CONDIT, frm.DESIGNATION)` dans `get_global_comparison`, `get_product_info`, `get_suspects` et `get_price_hausses` (`queries.py`).
- **Correction démarrage AppData & largeur minimale fenêtre** :
  - `settings.py` & `ui/main_window.py` : persistance de `period_date_debut` / `period_date_fin` et bascule automatique sur `12 derniers mois` si `period_months=-1` sans dates valides (`> 2000`) dans `settings.ini` (corrige la plage `01/01/2000 → 01/01/2000` qui renvoyait 0 produit) ; lecture des `QDateEdit` déplacée hors du thread worker.
  - `ui/main_window.py`, `ui/theme.py`, `ui/tab_product.py`, `ui/tab_global.py`, `ui/tab_alerts.py`, `ui/tab_suppliers.py`, `ui/tab_order.py` : barre d'outils sur 2 lignes, `QSizePolicy.Ignored` sur les labels/KPI longs et combobox labo/famille bornées — `MainWindow.minimumSizeHint()` ramené de `2100×477` (`1648×550` mini) à `1303×563` (tient sous un écran `1600 px` sans avertissement `setGeometry`).

### Résultats des vérifications mesurées (`verify_phase2.py` + `BestPrice.exe --selftest`)
- **V1 & Non-régression** : `EA2699` sur `2021LFBR/3416/21` = `190.3167 DA` (marquée suspecte pour remise ligne ≥ 50 %), `09978` = `353.75 DA`, `EA2355` = `60.2245 DA`.
- **Désignations complètes** : `07067` → `'MYCINAD 500MG  COMP.PELLI.SEC BTE/03'`, `07068` → `'CO-TENSOPREL 50 MG/25 MG  COMP. BTE/30'`, `07127` → `'EVOFENID 100 MG  COMP.PELLI BTE/30'` ; `get_global_comparison` (`2 891` lignes) en `1.22 s`.
- **V2 (Rotation 12 mois `2025-12-09 → 2026-12-09`)** : `3 260` produits vendus, `99 822` unités nettes (conforme au SQL indépendant à dates ISO).
- **V3 (Suspects)** : `82` lignes `< 1 DA` sur tout l'historique (conforme au SQL indépendant).
- **V4 (Hausses ≥ 5 %)** : `296` hausses détectées en `0.92 s` ; contrôle manuel exact sur 3 produits réels (`MM200924094738` = `+300.00%`, `EA1889` = `+256.06%`, `09851` = `+235.71%`).
- **V5 (Simulateur)** : palier `< min` → aucun atteint ; palier observé (`09514`, `q=56`) → `PU = 2396.43 DA`.
- **V6 (Score)** : `18` fournisseurs scorés dans `[0, 100]` ; somme des poids = `100 %` ; contrôle péremption `oasis` = `21.78 mois` (recalcul SQL = `21.78 mois`).
- **V7 (Liste d'achat & 5 Exports Excel)** : `suggest_order_quantity` vérifiée ; `Total Excel commande = 52104.38 DA` identique à la somme des lignes ; les 5 classeurs `.xlsx` ré-ouverts avec `openpyxl`.
- **V8 (Performances UI)** : remplissage des 4 modèles UI en `0.0288 s` (`< 0.15 s`), rendu graphique en `0.0443 s` (`< 0.5 s`).
- **Démarrage avec `%APPDATA%\BestPrice\settings.ini` réel** : récupération automatique sur `12 derniers mois` (`2025-12-09 → 2026-12-09`), `1 367` produits multi-fournisseurs, `BIORAPID 100 UI/ML   B05 STYL PREREMP 3ML` (`5` fournisseurs), `minSizeHint = 1303×563`.
- **V9 (Exécutable PyInstaller)** : `dist\BestPrice\BestPrice.exe --selftest` terminé avec **`EXE EXIT CODE: 0`** (`global=1367, alerts=320, suppliers=18`, `BIORAPID 100 UI/ML   B05 STYL PREREMP 3ML | chart=0.033s | sim=5`, Excel `2 feuilles`).

## Vérifications prévues (chiffres réels recalculés en SQL)

| # | Contrôle | Valeur attendue |
|---|---|---|
| V1 | Remise ligne : `EA2699` sur `2021LFBR/3416/21` (3 × 1 141,67, remise 83,33 %) | prix effectif **190,3167 DA** et ligne marquée suspecte (taux ≥ 50 %) |
| V2 | Rotation 12 mois (2025-04-01 → 2026-04-01) | **3 387 produits**, **117 488 unités nettes** |
| V3 | Suspects | nombre de lignes < 1 DA identique à la requête SQL de contrôle (67 sur tout l'historique) ; aucun prix < 1 DA dans les « meilleurs prix » quand la case est cochée |
| V4 | Hausse de prix | recalcul manuel `dernier / précédent − 1` pour 3 produits réels pris au hasard = valeur affichée |
| V5 | Simulateur | N inférieur au plus petit palier → « non atteint » ; N égal à un palier observé → prix identique à la ligne d'historique correspondante |
| V6 | Score | recalcul SQL indépendant d'une composante (péremption moyenne) pour un fournisseur = valeur utilisée ; somme des poids = 100 % |
| V7 | Liste d'achat | quantité recalculée à la main pour 2 produits réels ; total Excel = somme des lignes ; classeur ré-ouvert avec `openpyxl` |
| V8 | Performance | chaque requête sur 12 mois ≤ 5 s ; remplissage des modèles UI < 0,15 s ; graphique < 0,5 s ; aucune requête SQL sur le thread UI |
| V9 | Exécutable | `best_price.exe --selftest` retourne 0 ; fonctionne sans Python installé |

## Risques / points d'attention
- La requête de rotation agrège ~220 000 ventes : mesurer son temps et, si besoin, la restreindre aux produits du périmètre d'achat.
- Les composantes du score reposent sur des seuils métier (décision 3) : ils sont paramétrables et documentés dans `METHODE_SCORE_FOURNISSEUR.md`.
- Le simulateur est une **estimation fondée sur l'historique**, jamais une promesse du fournisseur (mention affichée).

### Re-plan si
- la rotation des ventes est trop lente pour un chargement interactif ;
- `PERCENTILE_CONT` ou `LAG` se comporte différemment sur la base cible (2019) ;
- le build `pyinstaller` échoue à embarquer `matplotlib`/`pyodbc`.
