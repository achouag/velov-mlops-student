# Extension : le coût de la journalisation · niveau 1

## La question

Chaque prédiction est écrite dans PostgreSQL (EX-08) **avant** que la réponse parte au client :
`predict()` appelle `_log()`, qui ouvre une transaction et fait un `INSERT`. Le client attend donc
la base en plus du modèle.

Deux choses à savoir :

1. Combien de millisecondes et de requêtes par seconde coûte cette écriture synchrone ?
2. Si l'écriture passe en tâche de fond (`BackgroundTasks` de FastAPI, exécutée après l'envoi de la
   réponse), ce coût disparaît-il de la latence vue par le client, sans perdre la traçabilité d'EX-08 ?

## La mesure

Trois configurations, même image, même modèle, même protocole :

| Config | Ce qui change | Rôle |
|---|---|---|
| A | sans `DATABASE_URL` : aucune écriture | plancher, la référence |
| B | journalisation synchrone (code actuel) | l'avant |
| C | journalisation en `BackgroundTasks` | l'après |

- **Métriques** : p50, p95 et débit de `/v1/predict` par palier, lus par `loadtest/summary.py` ;
  capacité sous le SLO du runbook (95 % des requêtes sous 200 ms, moins de 1 % d'erreurs).
- **Protocole** : `loadtest/paliers.sh`, échauffement 1 min non compté, paliers 10, 25, 50 et 100 usagers
  de 2 min chacun, commit et machine notés dans `results/<config>/protocole.txt`.
- **Coût de B** = B moins A. **Gain de C** = B moins C. Si C revient au niveau de A, l'écriture n'est plus
  sur le chemin de la réponse.
- **Traçabilité** : en C, le nombre de lignes dans `predictions` doit égaler le nombre de prédictions
  réussies de Locust (requête SQL après chaque palier). Un test pytest vérifie que la ligne est écrite.

## Où ça tourne

- **En local** (Docker Desktop) : API et PostgreSQL du `compose.yaml`, Locust depuis le même poste.
  Limite assumée : la charge et l'API partagent la machine. Pour la réduire, l'API est bornée à 1 cœur
  (`cpus: 1`), comme le worker unique de la VM. Les valeurs absolues sont donc indicatives ; la
  comparaison A, B, C reste valable car les trois subissent le même biais.
- **Sur la VM** : non nécessaire. Nous sommes en télétravail, sans accès à la VM.

## Qui fait quoi

- A (Adam) : modification de `main.py` (config C), test pytest de la journalisation, mesures B et C.
- B (Oubay) : mesure A, comptage SQL des lignes, tableau de résultats et ADR.

## Si ça ne marche pas

Périmètre réduit livré quand même : la mesure A contre B seule, sur deux paliers (10 et 50 usagers),
qui chiffre le coût de la journalisation synchrone sans modifier le code.

## Résultats (09/12/2026)

Protocole : `./loadtest/journalisation.sh` (même image `velov-api:dev`, API bornée à 1 cœur par
`--cpus 1`), échauffement de 30 s non compté, paliers de 1 min, Locust 2.47.0 depuis le même poste.
Poste : Apple M1 Pro, 10 cœurs, Docker 24.0.6. Modèle 0.1.0 (joblib). Commit `5c99751`. Chaque palier
décisif (50 et 100 usagers) est mesuré **deux fois** ; la passe 2 est dans `results/journalisation_r2_*`.

**Débit et p95 de `/v1/predict`, aucune erreur dans aucune configuration :**

| Usagers | A : sans base | B : synchrone | C : background |
|---|---|---|---|
| 10 | 8,9 req/s ; 58 ms | 9,0 req/s ; 57 ms | 8,8 req/s ; 79 ms |
| 25 | 21,7 req/s ; 60 ms | 22,0 req/s ; 74 ms | 21,7 req/s ; 57 ms |
| 50, passe 1 | 43,7 req/s ; 59 ms | 43,4 req/s ; 130 ms | 43,1 req/s ; 75 ms |
| 50, passe 2 | 43,5 req/s ; 67 ms | 42,7 req/s ; 73 ms | 42,6 req/s ; 79 ms |
| 100, passe 1 | 80,0 req/s ; 390 ms | 70,9 req/s ; 680 ms | 73,9 req/s ; 480 ms |
| 100, passe 2 | 81,7 req/s ; 320 ms | 72,0 req/s ; 700 ms | 72,3 req/s ; 590 ms |

**Capacité sous le SLO** (p95 sous 200 ms) : environ 43 req/s à 50 usagers, **identique** pour A, B et C.
À 100 usagers, les trois sont hors SLO.

**Traçabilité :** 500 prédictions réussies pour 500 lignes ajoutées, en B comme en C, dans les deux
passes (`loadtest/trace_check.py`).

**Lecture :**

1. **Sous le SLO, le coût de l'écriture synchrone n'est pas mesurable.** À 50 usagers, la passe 1
   donnait 130 ms pour B contre 59 ms pour A. La passe 2 donne 73 ms contre 67 ms. L'écart de la
   passe 1 était du bruit : à 10 usagers, le p95 varie déjà d'environ 20 ms d'une configuration à
   l'autre sans raison. Une seule passe aurait fait conclure à tort à un coût.
2. **À saturation, la journalisation coûte environ 12 % de débit** : 80,9 req/s en moyenne pour A
   contre 71,5 pour B. Le p95 double environ (355 ms contre 690 ms). L'API est limitée par son cœur, et
   chaque `INSERT` (SQLAlchemy, psycopg, transaction) consomme du CPU pris aux prédictions.
3. **`BackgroundTasks` ne rend pas ce débit** : 72,3 contre 72,0 req/s en passe 2, ce qui reste dans
   le bruit. L'écriture est déplacée après la réponse, mais elle tourne toujours dans le même
   process, sur le même cœur. Le p95 à saturation est un peu meilleur dans les deux passes (480 et
   590 ms contre 680 et 700 ms), mais le p99 ne l'est pas (1 100 ms contre 870 ms en passe 2).

**Réponse à la question :** l'écriture synchrone ne coûte rien de mesurable tant que l'API tient son
SLO, et `BackgroundTasks` ne fait pas disparaître le coût qui apparaît à saturation. Décision et
conditions de remise en cause : [ADR-0004](adr/0004-journalisation.md).

**Limites :** charge et API sur la même machine ; deux passes seulement ; p99 peu fiable sous
10 000 requêtes ; base locale sur le même réseau Docker. Un `INSERT` vers une base distante, avec
plusieurs millisecondes de réseau, changerait le résultat : c'est le cas que l'ADR garde ouvert.

## Ce que l'on sait d'avance (à vérifier par la mesure)

- `BackgroundTasks` s'exécute dans le **même process**, après l'envoi de la réponse : le client n'attend
  plus la base, mais le CPU et le pool de connexions restent partagés. Sous forte charge, le gain peut
  se réduire.
- Si le process meurt entre la réponse et l'écriture, la ligne est perdue. C'est le prix du gain de
  latence : à écrire dans l'ADR avec la décision.
