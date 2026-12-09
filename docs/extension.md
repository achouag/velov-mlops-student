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

## Ce que l'on sait d'avance (à vérifier par la mesure)

- `BackgroundTasks` s'exécute dans le **même process**, après l'envoi de la réponse : le client n'attend
  plus la base, mais le CPU et le pool de connexions restent partagés. Sous forte charge, le gain peut
  se réduire.
- Si le process meurt entre la réponse et l'écriture, la ligne est perdue. C'est le prix du gain de
  latence : à écrire dans l'ADR avec la décision.
