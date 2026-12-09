# Point projet : où en est le binôme (10/12/2026)

Binôme : Adam Chouag et Oubay Moudden.

Réponses aux cinq questions du message du 07/12. Rendu du projet : 10/01/2027.

## 1. Quelle extension avez-vous choisie ?

**Le coût de la journalisation, niveau 2** (fiche : [extension.md](extension.md)).
Question : combien coûte l'écriture en base de chaque prédiction ; la passer après la réponse
(`BackgroundTasks`, niveau 1) ou l'écrire par lots depuis une file (niveau 2) rend-il ce coût, sans
perdre la traçabilité d'EX-08 ?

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
1. `LOG_MODE=sync|background|batch` dans l'API (`src/velov/api/main.py`, fonction `_journal`), une seule
   image pour toutes les mesures.
2. Niveau 2 : `BatchWriter` dans `src/velov/api/storage.py`, une file et un thread qui écrivent par lots
   (200 lignes ou 0,2 s), vidage à l'arrêt propre, lignes abandonnées comptées sur `/metrics`.
3. Protocole reproductible : `./loadtest/journalisation.sh` (A sans base, B synchrone, C background,
   D par lots ; API bornée à 1 cœur), chaque palier décisif mesuré deux fois.
4. Contrôle de traçabilité exact : `loadtest/trace_check.py`.
5. Décision écrite : [ADR-0004](adr/0004-journalisation.md), et action ajoutée au runbook.

Reste d'ici le 10/01 : refaire la mesure vers le déploiement cloud (S7, S8), où la base est distante.
C'est le cas qui pourrait faire passer le mode batch en défaut.

## 4. Comment allez-vous prouver que ça fonctionne ?

Résultats complets : [extension.md](extension.md), sections Résultats niveau 1 et niveau 2.

- **À 50 usagers (environ 43 req/s)**, aucun coût mesurable, quel que soit le mode.
- **À 75 usagers (environ 63 req/s)**, le synchrone sort du SLO (p95 de 210 et 240 ms), le mode batch y
  reste (180 et 170 ms), sur deux passes.
- **À 100 usagers**, le synchrone perd 8 à 12 % de débit. Le mode background ne le rend pas (72 contre
  72 req/s) ; le mode batch le rend entièrement (82 req/s, comme sans base).
- **Traçabilité** : 500 prédictions pour 500 lignes en B, C et D, dans toutes les séries.
- **Tests** : modes background et batch, file pleine comptée, erreur de base sans plantage
  (`tests/test_api.py`, `tests/test_storage.py`).

## 5. Qu'est-ce qui vous bloque ou vous inquiète ?

- Pas de VM en télétravail : la charge et l'API tournent sur la même machine. Les valeurs absolues
  sont biaisées ; la comparaison A, B, C, D reste valable, car le biais est le même pour toutes. Le bruit
  est fort : sans la répétition, une passe isolée aurait fait conclure à tort à un coût sous le SLO.
- Compte AWS à créer pour le TP7 (vérification par carte et téléphone).
- Le niveau de l'extension (2) est annoncé sans avoir le menu de la slide S6 · 27 sous les yeux.
- La perte de lignes en cas d'arrêt brutal du mode batch (au plus 0,2 s de trafic) est raisonnée,
  pas provoquée ni mesurée.
