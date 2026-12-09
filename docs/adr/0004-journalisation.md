# ADR-0004 : journalisation des prédictions, synchrone par défaut, par lots en cas de saturation

- Statut : accepté
- Date : 09/12/2026
- Auteurs : Adam Chouag, Oubay Moudden

## Contexte
Chaque prédiction est écrite dans PostgreSQL (EX-08). C'est elle qui permet de mesurer l'erreur réelle
et la dérive (S6). L'écriture se fait avant la réponse : on se demandait si elle ralentit le client, et
quelle autre façon d'écrire ferait mieux. Mesures et protocole : [docs/extension.md](../extension.md),
sections Résultats niveau 1 et niveau 2.

## Options envisagées
| Option | Avantages | Inconvénients |
|---|---|---|
| Synchrone (`LOG_MODE=sync`) | une réponse 200 garantit la ligne en base ; une erreur d'écriture se voit dans la requête qui l'a causée | à saturation, une transaction par prédiction coûte 8 à 12 % de débit |
| Après la réponse (`LOG_MODE=background`) | le client n'attend plus la base | ne rend pas le débit (autant de transactions, même cœur) ; ligne perdue si le process meurt avant l'écriture |
| File et écriture par lots (`LOG_MODE=batch`) | rend le débit et le p95 perdus à saturation (82 req/s, comme sans base) ; tient le SLO à 63 req/s, où le synchrone le perd | une ligne arrive en base jusqu'à 0,2 s après la réponse ; un arrêt brutal perd ce qui est en file ; un thread et une file de plus à comprendre |

## Décision
**`LOG_MODE=sync` reste le défaut, et `LOG_MODE=batch` devient la première réponse à une saturation.**

Pourquoi garder le synchrone par défaut :
- **Loin de la limite, aucun mode ne gagne rien.** À 50 usagers, environ 43 req/s, les p95 de A, B, C
  et D sont dans le même bruit, sur deux séries. L'écart n'apparaît qu'à partir de 63 req/s.
- **Le trafic attendu en est très loin** : 20 stations, des prédictions à l'horizon d'une heure. Seul le
  test de charge atteint ces débits.
- **La garantie la plus simple gagne quand le gain est nul** : avec le synchrone, une réponse 200 veut
  dire qu'une ligne existe. EX-08 (« chaque prédiction est traçable ») est alors tenue sans condition.

Pourquoi le mode batch, et pas background, en cas de saturation :
- **Background déplace le travail, batch le réduit.** C fait autant de transactions que B : 72 req/s
  contre 72. D en fait une par lot : 82 req/s, comme sans écriture, sur deux passes.
- **Batch garde le SLO plus longtemps.** À 63 req/s, le synchrone sort du SLO (p95 de 210 et 240 ms) et
  le mode batch y reste (180 et 170 ms), sur deux passes.
- **La perte de traçabilité reste bornée et visible** : au plus 0,2 s de trafic en cas d'arrêt brutal,
  l'arrêt propre écrit tout, et une file pleine se compte dans `velov_journal_dropped_total`.
- **C'est une variable d'environnement**, sans reconstruire l'image : `LOG_MODE=batch docker compose up -d api`.

## Conséquences
- Rien ne change en fonctionnement normal : le comportement par défaut est celui d'origine.
- Runbook, section 4, alerte `LatenceHorsSLO` : passer en `LOG_MODE=batch` avant d'ajouter des cœurs,
  si la journalisation est en synchrone.
- `LOG_MODE=background` reste disponible et testé, mais n'a pas d'usage recommandé : il ne fait mieux
  que le synchrone sur aucune mesure de débit.
- **Ce qui ferait changer d'avis :**
  - une base distante, par exemple RDS en S7 et S8 : chaque `INSERT` y paierait plusieurs millisecondes
    de réseau, et le mode batch pourrait devenir rentable même sous le SLO. Il faudra refaire
    `./loadtest/journalisation.sh` vers ce déploiement ;
  - un trafic durablement proche de la saturation : on passerait `batch` en défaut, et on ajouterait une
    alerte sur `velov_journal_dropped_total`.
