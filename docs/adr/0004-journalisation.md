# ADR-0004 : journalisation des prédictions, synchrone par défaut

- Statut : accepté
- Date : 09/12/2026
- Auteurs : Adam Chouag, Oubay Moudden

## Contexte
Chaque prédiction est écrite dans PostgreSQL (EX-08). C'est elle qui permet de mesurer l'erreur réelle
et la dérive (S6). L'écriture se fait avant la réponse : on se demandait si elle ralentit le client, et
si la déplacer après la réponse (`BackgroundTasks`) fait mieux. Mesures et protocole :
[docs/extension.md](../extension.md), section Résultats.

## Options envisagées
| Option | Avantages | Inconvénients |
|---|---|---|
| Synchrone (`LOG_MODE=sync`) | une réponse 200 garantit la ligne en base ; une erreur d'écriture se voit dans la requête qui l'a causée | le client attend l'`INSERT` |
| Après la réponse (`LOG_MODE=background`) | le client n'attend plus la base | la ligne est perdue si le process meurt entre la réponse et l'écriture ; même CPU consommé |
| File et écriture par lots (process séparé) | retire le CPU de l'écriture du chemin des prédictions | un composant de plus à exploiter et surveiller ; non mesuré ici |

## Décision
Nous gardons **`LOG_MODE=sync` par défaut**, pour trois raisons tirées des mesures :
- **Sous le SLO, rien à gagner.** À 50 usagers, environ 43 req/s, le p95 est le même avec et sans
  journalisation sur la passe répétée (67, 73 et 79 ms) ; la capacité sous le SLO est la même.
- **À saturation, le mode background ne rend pas le débit.** Il fait 72 req/s, comme le synchrone,
  contre 81 req/s sans écriture : le travail est déplacé, pas supprimé.
- **Un gain de p95 hors SLO ne vaut pas le risque.** Le mode background améliore un peu le p95
  seulement quand le service est déjà hors SLO, et il ajoute un risque de perte de traçabilité.

`LOG_MODE=background` reste disponible, testé (`test_predictions_are_logged_in_background_mode`), pour
remesurer si le contexte change.

## Conséquences
- Rien ne change pour l'exploitation : le comportement par défaut est celui d'origine.
- Le vrai levier contre la saturation reste la capacité : workers et cœurs (runbook, section 6), pas
  l'ordre d'exécution de l'`INSERT`.
- **Ce qui ferait changer d'avis :**
  - une base distante, par exemple RDS en S7 et S8, où l'`INSERT` paierait plusieurs millisecondes
    de réseau : il faudrait refaire `./loadtest/journalisation.sh` vers ce déploiement ;
  - un trafic régulièrement proche de la saturation : on mesurerait alors l'option « file et écriture
    par lots », qui retire le CPU de l'écriture du chemin des prédictions.
