# BestPrice — Comparateur Fournisseurs & Aide à l'Achat (XpertPharm5)

Application bureau interactive (`Python` / `PyQt6`) connectée en lecture seule à la base SQL Server **XpertPharm5** d'une officine.  
Elle recalcule le **prix unitaire net réel** de chaque achat (en intégrant les **bonus / unités gratuites `UG`** et les remises à la ligne, **sans** être faussée par la remise globale de pied de facture `MT_RISTOURNE_FACT` ni par `COUT_ACHAT`) afin d'identifier immédiatement **chez quel fournisseur acheter chaque produit au meilleur prix**.

---

## Aperçu des 5 onglets

1. **`1. Synthèse Globale`** *(écran d'accueil)*  
   Vue d'ensemble de tous les produits comparés, triée par opportunité d'économie.  
   - Colonnes clés visibles sans scroll horizontal sur un écran `1600 px` (colonnes complémentaires accessibles via le bouton **`Colonnes`**).
   - Qualification automatique de la **`Nature écart`** pour éviter les pièges d'interprétation : **`Surcoût direct`** (actionnable immédiatement), **`Effet palier UG`**, **`Hausse PPA`** ou **`Aligné / N°1`**.
   - Croisement avec le stock actuel et la rotation réelle des ventes comptoir (`Couv. (j)`).

2. **`2. Fiche Produit`**  
   Analyse complète d'un médicament ou produit parapharmaceutique :
   - Classement comparatif de tous ses fournisseurs (`Prix moyen net`, `Écart vs N°1`, `Dernier prix`, `Record min` en notation commerciale **`10 + 2 UG`**, `Marge / PPA`, `Score /100`).
   - Historique détaillé de tous les bons/factures (filtrable en un clic par fournisseur).
   - Graphique d'évolution des prix nets réels avec **repère pointillé du dernier PPA**, marqueurs sur les **achats avec UG** et signalement des **lignes suspectes**.
   - **Simulateur de quantité** (*« J'achète N unités reçues »*) basé sur les paliers historiques réellement obtenus.

3. **`3. Alertes Prix`**  
   Deux sous-vues séparées et sans colonnes ambiguës :
   - **`Hausses fournisseurs`** : produits dont le dernier achat chez un fournisseur a augmenté au-delà du seuil configuré (par défaut `≥ 5 %`) par rapport à l'achat précédent chez ce même fournisseur.
   - **`Anomalies / Prix suspects`** : lignes aberrantes (`< 1 DA`, remise ligne `≥ 50 %`, ou écart `×5` vs médiane du produit) pouvant être écartées automatiquement des comparatifs.

4. **`4. Vue Fournisseurs`**  
   Classement global des grossistes selon un **Score `/100` paramétrable** (Prix 50 %, Péremption 20 %, Bonus UG 10 %, Régularité d'activité 10 %, Régularité des prix 10 %) avec **bandeau permanent** affichant en clair les 5 sous-scores du fournisseur sélectionné.

5. **`5. Liste d'Achat (N)`**  
   Préparation interactive des bons de commande : suggestion de quantité selon la couverture cible (par défaut `30 jours`) et les ventes réelles, choix du fournisseur, estimation automatique du prix par palier, persistance locale automatique et export `.xlsx` multi-feuilles (un onglet récapitulatif + un bon de commande par fournisseur).

---

## Prérequis & Installation

- **OS** : Windows 10 / 11
- **Pilote ODBC SQL Server** : `ODBC Driver 17 for SQL Server` (ou `ODBC Driver 18` / `SQL Server`)
- **Python** : `3.11+`

```powershell
cd best_price
pip install -r requirements.txt
```

---

## Configuration de la base SQL Server (`bdd2.txt`)

L'application lit ses paramètres de connexion en lecture seule (`READ UNCOMMITTED`) dans un fichier `bdd2.txt` recherché dans l'ordre suivant :
1. Chemin défini dans la variable d'environnement `BESTPRICE_BDD2` ;
2. À côté de `BestPrice.exe` ou de `main.py` (et jusqu'à 3 dossiers parents au-dessus) ;
3. Dans le répertoire courant.

Format attendu pour `bdd2.txt` :

```ini
SERVER=NOM_SERVEUR\INSTANCE_SQL
DATABASE=XPERTPHARM5_XXXX
UID=sa
PWD=votre_mot_de_passe
```

- Si le serveur principal est momentanément hors ligne, BestPrice tente automatiquement un repli local (`localhost\SQLEXPRESS`, `localhost\SQLXPERT2019`) et mémorise le serveur résolu dans `%APPDATA%\BestPrice\conn_cache.json`.
- Vous pouvez aussi modifier et tester la connexion directement depuis le bouton **`BDD...`** de la barre supérieure.
- Les préférences utilisateur (période, seuils, pondération du score, colonnes affichées) et la liste d'achat sont enregistrées dans `%APPDATA%\BestPrice\`.

---

## Lancement, Vérification & Compilation `.exe`

```powershell
# Lancer l'interface graphique
python main.py

# Lancer l'auto-test complet (sans interaction, sur données réelles)
python main.py --selftest

# Exécuter toute la suite de tests (tests unitaires purs + contrôles SQL/UI/Excel)
python tests/verify_all.py

# Compiler l'exécutable autonome Windows (génère dist/BestPrice/BestPrice.exe)
python -m PyInstaller best_price.spec --noconfirm
dist\BestPrice\BestPrice.exe --selftest
```

---

## Raccourcis clavier

| Raccourci | Action |
|---|---|
| `F5` | Actualiser les données depuis SQL Server |
| `Ctrl+F` | Placer le curseur dans la barre de recherche de l'onglet actif |
| `Ctrl+E` | Exporter la vue de l'onglet actif vers Excel (`.xlsx`) |
| `Ctrl+L` | Ajouter le produit sélectionné à la Liste d'Achat |
| `Ctrl+1` … `Ctrl+5` | Basculer directement sur l'onglet 1 à 5 |

---

## Architecture du dossier

```text
best_price/
├── main.py                        # Point d'entrée & mode --selftest
├── paths.py                       # Résolution de bdd2.txt et du dossier %APPDATA%\BestPrice
├── settings.py                    # Préférences persistantes (QSettings INI) & seuils métier centralisés
├── export_excel.py                # 5 exporteurs Excel (.xlsx) mis en forme
├── best_price.spec                # Configuration de compilation PyInstaller
├── README.md                      # Guide d'installation et d'utilisation
├── REGLES_METIER.md               # Référence complète des formules SQL et règles XpertPharm5
├── METHODE_SCORE_FOURNISSEUR.md   # Détail mathématique du score fournisseur (/100)
├── analytics/                     # Calculs métier purs (sans dépendance Qt ni SQL)
│   ├── simulator.py               # Simulateur de prix par palier (Payée + UG)
│   ├── scoring.py                 # Normalisation et pondération des scores fournisseurs
│   └── order_calc.py              # Quantité suggérée & estimation tarifaire des commandes
├── database/                      # Couche SQL Server (lecture seule READ UNCOMMITTED)
│   ├── connection.py              # Lecture bdd2.txt, cache hôte et exécution par lot (#AchatsDoc)
│   ├── core.py                    # CTE #AchatsDoc, GET_DESIGNATION_PRODUIT et bornes de dates
│   ├── global_queries.py          # Synthèse globale, rotation ventes VC et Nature écart
│   ├── product_queries.py         # Fiche produit, comparatif fournisseurs et historique
│   ├── alert_supplier_queries.py  # Hausses fournisseurs, prix suspects et stats fournisseurs
│   └── queries.py                 # Façade publique ré-exportant les requêtes
├── ui/                            # Interface graphique PyQt6
│   ├── theme.py                   # Thème sombre QSS, KpiCard et formateurs français
│   ├── db_config_dialog.py        # Dialogue de configuration et test SQL Server
│   ├── settings_dialog.py         # Dialogue de réglage des poids du score et des seuils visuels
│   ├── main_window.py             # Fenêtre principale, barre de période et navigation
│   ├── tab_global.py              # Onglet 1 : Synthèse Globale
│   ├── tab_product.py             # Onglet 2 : Fiche Produit
│   ├── tab_alerts.py              # Onglet 3 : Alertes Prix (2 sous-vues séparées)
│   ├── tab_suppliers.py           # Onglet 4 : Vue Fournisseurs
│   ├── tab_order.py               # Onglet 5 : Liste d'Achat
│   └── widgets/
│       ├── table_helpers.py       # SpecTableModel déclaratif & menu interactif Colonnes
│       ├── price_chart.py         # Graphique matplotlib (prix nets, repère PPA, marqueurs UG)
│       └── simulator_panel.py     # Panneau du simulateur de quantité
├── workers/
│   └── query_worker.py            # QueryWorker (QThread) & gestionnaire WorkerRunner
└── tests/
    ├── test_unit_pure.py          # Tests unitaires purs (formateurs, paliers, analytics, Nature écart)
    └── verify_all.py              # Suite de vérification complète SQL + UI + Excel
```

Pour le détail des formules de calcul et des règles XpertPharm5, consultez :
- [REGLES_METIER.md](REGLES_METIER.md)
- [METHODE_SCORE_FOURNISSEUR.md](METHODE_SCORE_FOURNISSEUR.md)
