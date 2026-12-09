# Extension : le coût de la journalisation · niveau 2

## La question

Chaque prédiction est écrite dans PostgreSQL (EX-08) **avant** que la réponse parte au client :
`predict()` appelle `_log()`, qui ouvre une transaction et fait un `INSERT`. Le client attend donc
la base en plus du modèle.

Trois choses à savoir :

1. Combien de millisecondes et de requêtes par seconde coûte cette écriture synchrone ?
2. Si l'écriture passe en tâche de fond (`BackgroundTasks` de FastAPI, exécutée après l'envoi de la
   réponse), ce coût disparaît-il de la latence vue par le client, sans perdre la traçabilité d'EX-08 ?
3. **Niveau 2.** Si les prédictions passent par une file et sont écrites **par lots** depuis un thread
   dédié, le débit perdu à saturation revient-il, toujours sans perdre de lignes ?

## La mesure

Quatre configurations, même image, même modèle, même protocole :

| Config | Ce qui change | Rôle |
|---|---|---|
| A | sans `DATABASE_URL` : aucune écriture | plancher, la référence |
| B | journalisation synchrone (code actuel) | l'avant |
| C | journalisation en `BackgroundTasks` | l'après, niveau 1 |
| D | file et écriture par lots (`LOG_MODE=batch`) | l'après, niveau 2 |

- **Métriques** : p50, p95 et débit de `/v1/predict` par palier, lus par `loadtest/summary.py` ;
  capacité sous le SLO du runbook (95 % des requêtes sous 200 ms, moins de 1 % d'erreurs).
- **Protocole** : `loadtest/paliers.sh`, échauffement 1 min non compté, paliers 10, 25, 50 et 100 usagers
  de 2 min chacun, commit et machine notés dans `results/<config>/protocole.txt`.
- **Coût de B** = B moins A. **Gain de C** = B moins C. Si C revient au niveau de A, l'écriture n'est plus
  sur le chemin de la réponse. **Gain de D** = B moins D : si D revient au niveau de A, le coût venait
  bien du travail fixe de chaque transaction.
- **Traçabilité** : en B, C et D, 500 prédictions envoyées doivent donner 500 lignes de plus dans
  `predictions` (`loadtest/trace_check.py`). Des tests pytest vérifient l'écriture dans chaque mode.

## Où ça tourne

- **En local** (Docker Desktop) : API et PostgreSQL du `compose.yaml`, Locust depuis le même poste.
  Limite assumée : la charge et l'API partagent la machine. Pour la réduire, l'API est bornée à 1 cœur
  (`cpus: 1`), comme le worker unique de la VM. Les valeurs absolues sont donc indicatives ; la
  comparaison A, B, C reste valable car les trois subissent le même biais.
- **Sur la VM** : non nécessaire. Nous sommes en télétravail, sans accès à la VM.

## Qui fait quoi

- A (Adam) : modification de `main.py` (configs C et D), `BatchWriter` dans `storage.py` et ses tests,
  mesures B, C et D.
- B (Oubay) : mesure A, comptage SQL des lignes, tableau de résultats et ADR.

## Si ça ne marche pas

Périmètre réduit livré quand même : la mesure A contre B seule, sur deux paliers (10 et 50 usagers),
qui chiffre le coût de la journalisation synchrone sans modifier le code.

## Résultats niveau 1 : B et C (09/12/2026)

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

## Résultats niveau 2 : D, l'écriture par lots (09/12/2026, soir)

Même protocole, commit `16dacab`. **A et B sont remesurés dans la même série que D** : la charge du
poste avait changé depuis l'après-midi, comparer D aux chiffres de l'après-midi n'aurait pas été juste.
Passe 1 : `results/journalisation_s2_*`, passe 2 : `results/journalisation_s2r2_*`. Le palier de 75 usagers,
ajouté pour situer la limite du SLO entre 50 et 100, est dans `results/journalisation_s2_75_*` et `s2r2_75_*`.

**Débit et p95 de `/v1/predict`, aucune erreur :**

| Usagers | A : sans base | B : synchrone | D : par lots |
|---|---|---|---|
| 10 | 8,8 req/s ; 55 ms | 8,8 req/s ; 60 ms | 8,9 req/s ; 59 ms |
| 25 | 21,4 req/s ; 74 ms | 21,6 req/s ; 69 ms | 21,5 req/s ; 61 ms |
| 50, passe 1 | 41,6 req/s ; 130 ms | 43,1 req/s ; 85 ms | 43,1 req/s ; 73 ms |
| 50, passe 2 | 42,6 req/s ; 69 ms | 43,1 req/s ; 84 ms | 42,8 req/s ; 73 ms |
| 75, passe 1 | 63,8 req/s ; 150 ms | 62,4 req/s ; **210 ms** | 63,4 req/s ; 180 ms |
| 75, passe 2 | 64,0 req/s ; 160 ms | 63,3 req/s ; **240 ms** | 62,7 req/s ; 170 ms |
| 100, passe 1 | 82,9 req/s ; 260 ms | 75,7 req/s ; 580 ms | 82,5 req/s ; 250 ms |
| 100, passe 2 | 82,4 req/s ; 260 ms | 75,7 req/s ; 560 ms | 81,5 req/s ; 290 ms |

**Traçabilité :** 500 prédictions pour 500 lignes en D, dans les quatre séries, comme en B.

**Lecture :**

1. **D récupère le débit perdu.** À 100 usagers, D fait 82,0 req/s en moyenne, A 82,7 et B 75,7. B perd
   8 % (12 % dans la série de l'après-midi) ; D perd moins de 1 %, ce qui est dans le bruit.
2. **Le p95 à saturation revient aussi au niveau de A** : 250 et 290 ms pour D, 260 ms pour A, 560 et
   580 ms pour B.
3. **D repousse la limite du SLO.** À 75 usagers, environ 63 req/s, B sort du SLO dans les deux passes
   (210 et 240 ms) ; D y reste (180 et 170 ms), comme A (150 et 160 ms). Le débit est le même pour les
   trois : sous la saturation, Locust en boucle fermée envoie ce que les usagers demandent, c'est la
   latence qui change. Capacité sous le SLO : pour B, entre 43 et 63 req/s ; pour D, entre 63 et 82 req/s.
   Les marges sont faibles (10 à 40 ms autour du seuil), mais les deux passes vont dans le même sens.
4. **À 50 usagers, rien à gagner** : les trois sont entre 69 et 85 ms en passe 2. Le 130 ms de A en
   passe 1 est du bruit (A n'écrit rien), même phénomène que l'après-midi pour B.
5. **Pourquoi D marche et pas C** : C fait autant de transactions que B, il les fait seulement plus tard,
   sur le même cœur. D en fait une par lot : à 80 req/s, un lot toutes les 0,2 s regroupe en théorie une
   quinzaine de lignes, donc environ 15 fois moins de transactions. C'est le coût fixe de chaque
   transaction qui coûtait du débit, pas les données écrites.

**Réponse à la question niveau 2 :** oui, l'écriture par lots rend le débit et le p95 perdus à
saturation, et repousse la limite du SLO de 43-63 à 63-82 req/s, sans perte de ligne dans nos mesures. Le prix est ailleurs : une ligne arrive en base jusqu'à
0,2 s après la réponse, et un arrêt brutal perd ce qui est en file. Décision : [ADR-0004](adr/0004-journalisation.md).

**Limites :** les mêmes qu'au niveau 1 ; en plus, la perte en cas d'arrêt brutal (SIGKILL) n'a pas été
provoquée ni mesurée, seul l'arrêt propre est testé (`test_predictions_are_logged_in_batch_mode`).

## Ce que l'on savait d'avance

- `BackgroundTasks` s'exécute dans le **même process**, après l'envoi de la réponse : le client n'attend
  plus la base, mais le CPU et le pool de connexions restent partagés. Sous forte charge, le gain peut
  se réduire. **Confirmé par la mesure.**
- Si le process meurt entre la réponse et l'écriture, la ligne est perdue. C'est le prix du gain de
  latence : écrit dans l'ADR avec la décision.

## Le mode batch (niveau 2), comment il marche

Code : `BatchWriter` dans `src/velov/api/storage.py`, démarré et arrêté par le `lifespan` de l'API.

- La requête dépose ses lignes dans une `queue.Queue` (mémoire du process) et repart sans toucher la base.
- Un thread `velov-journal` vide la file : un `INSERT` multi-lignes dès que **200 lignes** attendent, ou
  au plus tard **toutes les 0,2 s**. Une transaction par lot au lieu d'une par prédiction.
- **Arrêt propre** (`docker compose stop`, SIGTERM) : le `lifespan` appelle `stop()`, le thread écrit ce
  qui reste avant de s'arrêter. **Arrêt brutal** (SIGKILL, OOM) : les lignes en file, au plus 0,2 s de
  trafic, sont perdues.
- **File pleine** (10 000 lignes, base injoignable par exemple) : la ligne est abandonnée et comptée dans
  `velov_journal_dropped_total`, exposé sur `/metrics`. La prédiction n'attend jamais la base.
- **Erreur de base** : le lot est perdu et l'erreur est journalisée, l'API continue (même règle qu'en
  synchrone).

Le thread n'apporte pas de parallélisme : à cause du GIL, et avec un seul cœur alloué, son travail
Python est pris sur le même CPU que les prédictions. Le gain attendu vient d'ailleurs : du nombre de
transactions, divisé par la taille des lots. C'est ce qui le distingue de `BackgroundTasks`, qui fait
autant de transactions que le synchrone.
