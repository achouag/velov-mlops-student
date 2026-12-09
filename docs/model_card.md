# Model card : velov-availability

> Template à compléter par le binôme. Mettez-la à jour à chaque nouvelle version du modèle.
> Inspirée de Mitchell et al., "Model Cards for Model Reporting" (2019).

## 1. Identité
- Nom / version :
- Date d'entraînement :
- Responsables (binôme) :
- Emplacement de l'artefact (fichier, registre, image) :

## 2. Usage prévu
- Ce que le modèle prédit :
- Utilisateurs et décisions alimentées :
- Usages hors périmètre (ce qu'il ne faut PAS faire avec ce modèle) :

## 3. Données
- Source, période couverte, volume :
- Découpage entraînement / test (et pourquoi temporel) :
- Limites connues (stations absentes, événements exceptionnels, météo...) :

## 4. Performance
| Métrique | Modèle | Baseline (persistance) | Seuil d'acceptation |
|---|---|---|---|
| MAE (vélos), 14 derniers jours, version 0.1.0 | 1,339 | 1,879 | battre la persistance (EX-05) |

- Performance par segment (heure de pointe, week-end, station) :

## 5. Contrat d'entrée / sortie
- Champs d'entrée, types, bornes :
- Sortie et unité :
- Comportement sur entrée inconnue (nouvelle station...) :

## 6. Risques et limites
- Dérive attendue (saisonnalité, travaux, nouvelles stations) :
- Données personnelles : oui / non, justification :

## 7. Exploitation
- Latence cible :
- Fréquence de réentraînement prévue :
- Lien vers le runbook :

## 8. Monitoring (S6)

Mesuré avec `python -m velov.monitor`, après `python -m velov.replay` sur la semaine qui suit la référence.
Modèle 0.1.0, entraîné sur `data/velov_history.csv`. Référence : les 7 jours qui précèdent la semaine
rejouée, dans la fenêtre de test, donc jamais vus à l'entraînement. 3360 lignes de chaque côté, 3340
prédictions avec leur vérité terrain (la dernière heure de chaque station attend encore la suivante).
Mesure faite en local (API uvicorn et base SQLite), sans accès à la VM.

| Scénario | Colonnes en dérive (score, seuil 0,1) | MAE modèle | MAE persistance | Ratio | Stations pires que la persistance | Alerte |
|---|---|---|---|---|---|---|
| Entraînement (test 14 j) | | 1,339 | 1,879 | 0,71 | | |
| Semaine normale | temperature 0,387 | 1,309 | 1,821 | 0,72 | 0 (la pire : station 6, 0,98) | non |
| Froid (-15 °C) | temperature 4,438 ; predicted_bikes 0,090 sous le seuil | 1,419 | 1,821 | 0,78 | 0 | non |
| Déménagement | bikes_available 0,250 ; occupancy_rate 0,295 ; predicted_bikes 0,257 ; temperature 0,387 | 1,584 | 1,818 | 0,87 | 7 : stations 2, 5, 8, 11, 14, 17, 20 (pire : station 8, 1,18) | oui, code de sortie 1 |

1. **Quelles colonnes dérivent, et pourquoi ?**
   - Semaine normale : seule la température dérive. C'est la saisonnalité, car la référence est la
     semaine précédente. L'erreur ne bouge pas : une dérive n'est pas forcément un problème.
   - Froid : la température dérive très fort (4,4), mais le modèle s'en sert peu. Les prédictions
     bougent à peine (0,09) et l'erreur aussi (ratio de 0,72 à 0,78).
   - Déménagement : la température dérive moins que dans le scénario froid, mais ce sont les
     colonnes de disponibilité qui dérivent, celles dont le modèle dépend le plus.
2. **Ratio à la persistance comparé à l'entraînement.** Il est de 0,71 à l'entraînement et de 0,72
   sur la semaine normale : le modèle tient. Il monte à 0,78 avec le froid et à 0,87 avec le
   déménagement.
3. **Un segment qui décroche ?** Oui, avec le déménagement : les 7 stations au profil « bureaux »
   (`station_id % 3 == 2`) passent sous la persistance, avec des ratios de 1,03 à 1,18. Le ratio
   global de 0,87 cache en partie ce décrochage : c'est pourquoi l'alerte surveille aussi les
   stations une par une.
4. **Réentraîner ou non, et le seuil.**
   - Normal et froid : on ne réentraîne pas, l'erreur reste proche de celle de l'entraînement.
   - Déménagement : on réentraîne, car le comportement des stations a changé durablement et le modèle
     fait pire que la règle triviale sur un tiers des stations.
   - Le seuil d'alerte est double :
     - ratio global au-dessus de 0,85. C'est 20 % au-dessus du ratio d'entraînement, et
       au-dessus du pire scénario sans problème réel (froid, 0,78) ;
     - ou plus de 2 stations pires que la persistance. La semaine normale n'en compte aucune, la
       pire étant à 0,98 ; tolérer 2 stations absorbe le bruit d'une station isolée.
   - Les deux conditions sonnent sur le déménagement, aucune sur les semaines normale et froide.
   - Limite : le seuil est calé sur 3 semaines simulées. Il faudra le revoir sur des semaines réelles.

