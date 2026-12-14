# Méthode de calcul du Score Fournisseur — BestPrice

Le score fournisseur varie de **0 à 100** (100 = meilleur profil sur la période analysée).
Les réclamations (`ACH_RECLAMATIONS*`) et manquants (`ACH_MANQUANTS`) sont **volontairement exclus** conformément au choix métier.

---

## 1. Les 5 composantes (normalisées sur 0–100)

| Composante | Poids par défaut | Formule de calcul | Seuils par défaut |
|---|---|---|---|
| **Prix (`S_PRIX`)** | **50 %** | `100 × (1 − Écart_moyen_% / Prix_max)` où `Écart_moyen_%` est la moyenne pondérée par montant de `(PMP_fournisseur − Meilleur_PMP) / Meilleur_PMP × 100` sur les produits multi-fournisseurs (`≥ 2` fournisseurs). | `0 %` d'écart = **100**<br>`≥ 20 %` d'écart = **0** |
| **Péremption (`S_PER`)** | **20 %** | `100 × (Péremption_moy_mois − Per_min) / (Per_max − Per_min)` où `Péremption_moy_mois` est la durée de vie moyenne pondérée par la quantité à réception (`DATEDIFF(day, DATE_DOC, DATE_PEREMPTION) / 30.4375`). | `≤ 6 mois` = **0**<br>`≥ 12 mois` = **100** |
| **Bonus UG (`S_UG`)** | **10 %** | `100 × (%_UG_moyen / UG_full)` où `%_UG_moyen = SUM(QTE_UG) / SUM(QTE_TOTALE) × 100`. | `0 %` UG = **0**<br>`≥ 10 %` UG = **100** |
| **Régularité (`S_REG`)** | **10 %** | `70 × min(1, Nb_mois_actifs / Nb_mois_période) + 30 × max(0, 1 − Jours_depuis_dernier_achat / Nb_jours_période)`. | Actif chaque mois et récent = **100** |
| **Stabilité des prix (`S_STAB`)** | **10 %** | `100 × (1 − CV_moyen_% / CV_max)` où `CV_moyen_%` est la moyenne du coefficient de variation (`STDEV / AVG × 100`) des prix effectifs par produit acheté `≥ 2` fois chez ce fournisseur. | `0 %` variation = **100**<br>`≥ 15 %` = **0** |

Toutes les valeurs sont bornées dans `[0, 100]`.

---

## 2. Renormalisation en cas de donnée manquante

Lorsqu'une composante ne peut pas être calculée (par exemple :
- fournisseur n'ayant vendu que des produits mono-fournisseur → `S_PRIX` absent ;
- aucune date de péremption renseignée → `S_PER` absent ;
- un seul achat par produit → `S_STAB` absent),

elle est **exclue de la moyenne pondérée** et la somme des poids des composantes disponibles est **renormalisée à 100 %** :

$$\text{Score} = \frac{\sum_{k \text{ disponible}} w_k \times S_k}{\sum_{k \text{ disponible}} w_k}$$

Ainsi, un fournisseur sans historique de péremption ou mono-produit n'est pas artificiellement pénalisé par un zéro.

---

## 3. Paramétrage

Tous les poids (`w_prix`, `w_per`, `w_ug`, `w_reg`, `w_stab`) et seuils (`prix_max`, `per_min`, `per_max`, `ug_full`, `cv_max`) sont modifiables à tout moment via le bouton **Paramètres...** et enregistrés dans les préférences utilisateur (`settings.ini`).
