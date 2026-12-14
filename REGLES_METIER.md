# Règles Métier & Formules de Calcul — BestPrice (XpertPharm5)

Ce document regroupe en un seul endroit toutes les conventions métier et formules SQL appliquées par **BestPrice** sur la base de données **XpertPharm5**.

---

## 1. Nettoyage du périmètre des achats (`#AchatsDoc`)

Pour ne comparer que de vrais achats commerciaux fournisseurs, la requête commune (`database/core.py`) applique les filtres suivants :

1. **Types de documents retenus** : `ACH_DOCUMENT.TYPE_DOC IN ('FF', 'LF')` (Factures Fournisseurs et Bons de Livraison Fournisseurs), excluant les avoirs et retours (`AF`, `RF`).
2. **Documents validés uniquement** : `ACH_DOCUMENT.STATUS_DOC = '12'` (clôturés).
3. **Exclusion des mouvements non commerciaux** : `ISNULL(d.CODE_MOTIF, '') NOT IN ('ES02', 'ML01', 'ES04')` (échanges inter-pharmacies et dépôts).
4. **Exclusion du tiers technique d'inventaire/migration** : `d.CODE_TIERS <> 'CFXPERTARRIVAGE'`.
5. **Filtrage du type de tiers** : `TRS_TIERS.CODE_TYPE = 'F'` (grossistes/fournisseurs) par défaut, ou `IN ('F', 'CF')` lorsque l'option **`Inclure CF`** (confrères) est cochée.
6. **Exclusion des dons isolés sans contrepartie payée** : seules les lignes regroupées dont la quantité payée `> 0` et le montant net payé `> 0` sont retenues.

---

## 2. Signification de `QUANTITE` et `QTE_BONUS` dans XpertPharm5

Dans la table `ACH_DOCUMENT_DETAIL` d'XpertPharm5 (vérifié dans le code source métier `ACH_DOCUMENT_DETAIL_BLL.cs`) :
- **`QUANTITE`** représente la **quantité totale entrée en stock** (payée + bonus gratuit), et **non** la seule quantité facturée.
- **`QTE_BONUS`** représente le nombre d'**unités gratuites (`UG`)** incluses dans `QUANTITE`.
- La quantité réellement facturée est donc :
  $$\text{Qté payée} = \text{QUANTITE} - \text{QTE\_BONUS}$$

Dans toute l'interface et les exports Excel, les paliers sont affichés selon la notation commerciale d'officine **`Payées + Gratuites UG`** (ex. **`10 + 2 UG`** pour 12 boîtes reçues dont 2 gratuites).

---

## 3. Calcul strict du Prix Unitaire Net Réel

### Exclusions volontaires
- **`MT_RISTOURNE_FACT` (remise globale en pied de facture) et `COUT_ACHAT` ne sont jamais utilisés.**  
  *Raison métier* : XpertPharm5 répartit la remise de pied de facture sur tous les produits du document, même ceux qui n'ont pas contribué à obtenir cette remise, ce qui fausserait la comparaison par produit.
- **`ACH_RECLAMATIONS*` et `ACH_MANQUANTS` ne sont pas utilisés.**

### Regroupement préalable par `(CODE_DOC, CODE_PRODUIT)`
Un fournisseur peut saisir les unités gratuites soit sur la même ligne (`QTE_BONUS > 0`), soit sur une seconde ligne séparée 100 % gratuite sur le même bon. BestPrice regroupe donc toujours d'abord par `(CODE_DOC, CODE_PRODUIT)` :

- $\text{QTE\_TOTALE} = \sum \text{QUANTITE}$
- $\text{QTE\_UG} = \sum \text{QTE\_BONUS}$
- $\text{QTE\_PAYEE} = \sum (\text{QUANTITE} - \text{QTE\_BONUS})$
- $\text{MONTANT\_BRUT} = \sum \big(\text{PRIX\_UNITAIRE} \times (\text{QUANTITE} - \text{QTE\_BONUS})\big)$
- $\text{MONTANT\_PAYE} = \text{MONTANT\_BRUT} - \sum \text{MT\_RISTOURNE}$ *(où `MT_RISTOURNE` est uniquement la remise directe à la ligne)*

Formules unitaires :
- **Prix facturé (hors UG)** : $\text{PU\_BRUT} = \dfrac{\text{MONTANT\_BRUT}}{\text{QTE\_PAYEE}}$
- **Prix net réel (UG et remise ligne inclus)** :
  $$\text{PRIX\_EFFECTIF} = \frac{\text{MONTANT\_PAYE}}{\text{QTE\_TOTALE}}$$
- **Prix moyen net d'un fournisseur sur la période** :
  $$\text{Prix moyen net} = \frac{\sum \text{MONTANT\_PAYE}}{\sum \text{QTE\_TOTALE}}$$

### Exemples réels vérifiés sur la base
1. **Bonus UG sur une même ligne** (`09978` sur `2021LFBR/4754/21`) : `QUANTITE = 10`, `QTE_BONUS = 5` (palier **`5 + 5 UG`**), `PRIX_UNITAIRE = 707,50 DA` → montant payé $= 5 \times 707,50 = 3\,537,50\text{ DA}$ pour 10 unités reçues → **Prix net réel = `353,75 DA`**.
2. **Bonus UG sur une seconde ligne séparée** (`EA2355` sur `2021LFBR/3427/21`) : ligne 1 (`62 × 64,11 DA`) + ligne 2 (`4 UG` gratuites) → palier fusionné **`62 + 4 UG`** (66 reçues) → **Prix net réel = `60,2245 DA`** (`60,22 DA`).
3. **Remise directe à la ligne** (`EA2699` sur `2021LFBR/3416/21`) : `3 × 1 141,67 DA` avec `TAUX_RISTOURNE = 83,33 %` → **Prix net réel = `190,3167 DA`** (signalé automatiquement comme *prix suspect* car remise ligne $\ge 50\text{ \%}$).

---

## 4. Désignation complète des produits

Dans `STK_PRODUITS`, la colonne `DESIGNATION` ne contient que le nom racine (ex. `MYCINAD`). BestPrice appelle la fonction SQL native d'XpertPharm5 avec jointure sur `BSE_PRODUIT_FORMES` :

```sql
dbo.GET_DESIGNATION_PRODUIT(p.DESIGNATION, p.DOSAGE, p.UNITE, p.CONDIT, frm.DESIGNATION)
```
Exemple : `07067` → `MYCINAD 500MG  COMP.PELLI.SEC BTE/03`.

---

## 5. Détection des lignes « Prix suspects »

Une ligne d'achat est marquée **`SUSPECT = 1`** si l'une des conditions suivantes est vraie :
1. **Prix net réel `< 1,00 DA`** (erreur fréquente de saisie à `0,01 DA`) ;
2. **Remise à la ligne `≥ 50 %`** ;
3. **Prix hors norme (`×5` ou `÷5` par rapport à la médiane du produit sur la période)**, appliqué uniquement lorsque le produit compte au moins 3 achats sur la période (médiane calculée via `ROW_NUMBER()` pour rester compatible avec SQL Server `compatibility_level = 100`).

Lorsque **`Exclure prix suspects`** est coché (par défaut), ces lignes sont écartées des classements et moyennes afin de ne pas créer de faux « meilleurs prix », tout en restant visibles dans l'historique du produit et dans l'onglet **`3. Alertes Prix` → `Anomalies / Prix suspects`**.

---

## 6. Qualification de la « Nature de l'écart » (`Synthèse Globale`)

Comparer brutalement le dernier prix payé au meilleur prix moyen sur 12 mois peut induire en erreur si les conditions ont changé. `database/global_queries.py` (`classify_nature_ecart`) distingue 4 cas :

| Nature affichée | Condition | Interprétation pour l'acheteur |
|---|---|---|
| **`Aligné / N°1`** | Écart $\le$ seuil de surcoût (`1,0 %` par défaut) | Dernier achat au meilleur tarif de la période |
| **`Hausse PPA`** | `LAST_PPA > BEST_MAX_PPA × 1,01` | Le PPA réglementé / tarif de référence a augmenté depuis les anciens achats |
| **`Effet palier UG`** | Le meilleur prix moyen incluait des UG (`> 0,5 %`) obtenues sur un lot moyen $\ge 1,5\times$ le dernier achat (ou dernier achat sans UG) | L'écart vient d'un réassort en petite quantité sans pack UG |
| **`Surcoût direct`** | Surcoût $>$ seuil sans hausse PPA ni gros palier UG requis | **Priorité d'action** : un fournisseur moins cher existe à conditions comparables |

---

## 7. Rotation des ventes, Couverture & Marge / PPA

- **Ventes comptoir (`VTE_VENTE`)** : `TYPE_VENTE = 'VC'` et `TYPE_VALIDATION NOT IN (0, 9)`, quantité nette $= \sum (\text{QUANTITE} - \text{QTE\_RETOUR})$ (les retours comptoir `RC` étant déjà reflétés dans `QTE_RETOUR`, ils ne sont pas déduits une seconde fois).
- **Couverture en jours** : $\text{Couv. (j)} = \dfrac{\text{Stock actuel}}{\text{Vente nette moyenne par jour}}$.
- **Marge / PPA (%)** : `STK_PRODUITS.PPA` valant `0` dans la base, BestPrice s'appuie sur le dernier `ACH_DOCUMENT_DETAIL.PPA` connu :
  $$\text{Marge / PPA (\%)} = \frac{\text{PPA} - \text{Prix net}}{\text{PPA}} \times 100$$
  Si `PPA = 0` (parapharmacie à prix libre), l'interface affiche `—` (*Hors PPA*).

---

## 8. Simulateur de quantité & Score Fournisseur

- **Simulateur de paliers (`analytics/simulator.py`)** : pour une quantité reçue souhaitée $N$, recherche chez chaque fournisseur le meilleur palier historique `(QTE_TOTALE, QTE_UG)` tel que $\text{QTE\_TOTALE} \le N$. Il s'agit d'une estimation indicative basée sur les conditions réellement obtenues par le passé.
- **Score fournisseur `/100` (`analytics/scoring.py`)** : voir le détail complet des formules et poids dans [METHODE_SCORE_FOURNISSEUR.md](METHODE_SCORE_FOURNISSEUR.md).
