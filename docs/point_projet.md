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
| S6, étapes 1 et 3 : HTTPS et Grafana | fait, vérifié sur la stack locale | 301, 60, 200, 404, 502 ; tableau revenu après suppression du volume Grafana (README, Rendu TP6) |
| S7 : AWS | non commencé | compte AWS du binôme à créer |

Contrainte : télétravail, pas d'accès à la VM. Tout se fait en local (Docker Desktop), comme le
prévoit le repli du TP6.

## 3. Que comptez-vous faire concrètement pour l'extension ?

Fait le 09/12 :
1. `LOG_MODE=sync|background` dans l'API (`src/velov/api/main.py`, fonction `_journal`), une seule image
   pour les trois mesures ; tests pytest des deux modes.
2. Protocole reproductible : `./loadtest/journalisation.sh` (A sans base, B synchrone, C background,
   API bornée à 1 cœur), paliers 10, 25, 50 et 100 usagers, paliers 50 et 100 mesurés deux fois.
3. Contrôle de traçabilité exact : `loadtest/trace_check.py`.
4. Décision écrite : [ADR-0004](adr/0004-journalisation.md).

Reste d'ici le 10/01 : refaire la mesure vers le déploiement cloud (S7, S8), où la base est distante.
C'est le cas qui pourrait changer la décision.

## 4. Comment allez-vous prouver que ça fonctionne ?

Résultats complets : [extension.md](extension.md), section Résultats.

- **Sous le SLO (50 usagers, environ 43 req/s)**, pas de coût mesurable. La passe répétée donne un
  p95 de 67, 73 et 79 ms pour A, B et C ; la capacité sous le SLO est la même.
- **À saturation (100 usagers)**, la journalisation coûte environ 12 % de débit (80,9 contre 71,5 req/s),
  et le mode background ne le rend pas (72,3 contre 72,0 req/s en passe 2).
- **Traçabilité** : 500 prédictions pour 500 lignes, en B comme en C, dans les deux passes.
- **Tests** : `test_predictions_are_logged_in_background_mode`, `test_unknown_log_mode_refuses_to_start`.

## 5. Qu'est-ce qui vous bloque ou vous inquiète ?

- Pas de VM en télétravail : la charge et l'API tournent sur la même machine. Les valeurs absolues
  sont biaisées ; la comparaison A, B, C reste valable, car le biais est le même pour les trois. Le bruit
  est fort : sans la répétition, une passe isolée aurait fait conclure à tort à un coût sous le SLO.
- Compte AWS à créer pour le TP7 (vérification par carte et téléphone).
- Le niveau de l'extension (1) est annoncé sans avoir le menu de la slide S6 · 27 sous les yeux.
