# Point projet : où en est le binôme (10/12/2026)

Binôme : Adam Chouag et Oubay Moudden.

Réponses aux cinq questions du message du 07/12. Rendu du projet : 10/01/2027.

## 1. Quelle extension avez-vous choisie ?

**Le coût de la journalisation** (fiche : [extension.md](extension.md)).
Question : combien coûte l'écriture en base de chaque prédiction, et la passer après la réponse
(`BackgroundTasks`) la retire-t-elle de la latence client sans perdre la traçabilité d'EX-08 ?

## 2. Où en êtes-vous sur le socle ?

| Session | État | Preuve |
|---|---|---|
| S1 à S4 | fait par le binôme | tags `tp1` à `tp4` sur le fork |
| S5 | repris du corrigé `s5-end` | la branche `tp6` part de `s5-end` |
| S6, étape 2 : métriques et alertes | fait, testé en local | `pytest` (test `/metrics`), `promtool check rules` et `promtool test rules` au vert |
| S6, étape 4 : `velov.monitor` | fait, testé en local sur les 3 scénarios | sorties chiffrées dans la model card, section 8 ; `tests/test_monitor.py` |
| S6, étapes 1 et 3 : HTTPS et Grafana | configuration écrite (certificat, tableau en JSON) | à lancer en local avec Docker, pas encore vérifié |
| S7 : AWS | non commencé | compte AWS du binôme à créer |

Contrainte : télétravail, pas d'accès à la VM. Tout se fait en local (Docker Desktop), comme le
prévoit le repli du TP6.

## 3. Que comptez-vous faire concrètement pour l'extension ?

1. Fait : `LOG_MODE=sync|background` dans l'API (`src/velov/api/main.py`, fonction `_journal`),
   une seule image pour les trois mesures ; tests pytest des deux modes.
2. Mesurer A (sans base), B (synchrone), C (background) avec `loadtest/paliers.sh` sur la stack
   locale, API bornée à 1 cœur (`docker update --cpus 1`).
3. Compter les lignes de `predictions` après chaque palier de C contre les succès de Locust.
4. Livrer : tableau des paliers dans le README, ADR de décision (`docs/adr/0004-journalisation.md`) avec
   le compromis latence contre risque de perte d'une ligne.

## 4. Comment allez-vous prouver que ça fonctionne ?

- **Métriques** : p95 et débit de `/v1/predict` par palier, A contre B contre C, même protocole
  (`results/<config>/protocole.txt`). Le coût de B est l'écart B moins A ; le gain de C est l'écart
  B moins C.
- **Tests** : `test_predictions_are_logged_in_background_mode` (la ligne est bien écrite en mode
  background), `test_unknown_log_mode_refuses_to_start`.
- **Traçabilité** : nombre de lignes en base égal au nombre de prédictions réussies.

## 5. Qu'est-ce qui vous bloque ou vous inquiète ?

- Pas de VM en télétravail : la charge et l'API tournent sur la même machine. Les valeurs absolues
  sont biaisées ; la comparaison A, B, C reste valable, car le biais est le même pour les trois.
- Compte AWS à créer pour le TP7 (vérification par carte et téléphone).
- Le niveau de l'extension (1) est annoncé sans avoir le menu de la slide S6 · 27 sous les yeux.
