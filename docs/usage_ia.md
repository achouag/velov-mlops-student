# Déclaration d'usage de l'IA

Mode « IA déclarée » (TP6 et suivants). Outil : Claude (Anthropic), via Claude Code, en télétravail
le 09/12/2026.

## Ce que l'IA a fait

| Fichier | Contribution de l'IA |
|---|---|
| `src/velov/api/main.py` | instrumentation Prometheus (seaux de latence, `velov_model_info`) ; `LOG_MODE` et `_journal` pour l'extension |
| `docker/prometheus/alerts.yml`, `alerts_test.yml` | règle SLI, alertes `LatenceHorsSLO` et `Erreurs5xx`, tests promtool |
| `docker/grafana/dashboards/velov.json` | tableau de bord en quatre panneaux, écrit en JSON |
| `src/velov/monitor.py`, `tests/test_monitor.py` | module de surveillance et ses tests |
| `tests/test_api.py` | tests `/metrics` et modes de journalisation |
| `src/velov/api/storage.py`, `tests/test_storage.py` | `BatchWriter` : écriture par lots (`LOG_MODE=batch`, extension niveau 2) et ses tests |
| `docs/model_card.md` (section 8), `docs/runbook.md` (sections 3, 4, 8) | rédaction à partir des sorties mesurées |
| `docs/extension.md`, `docs/point_projet.md` | rédaction de la fiche et des notes de point projet |
| `loadtest/journalisation.sh`, `loadtest/trace_check.py` | protocole de mesure de l'extension et contrôle de traçabilité |
| `docs/adr/0004-journalisation.md` | rédaction de la décision à partir des mesures |

## Ce que le binôme a fait ou vérifié

- Choix de l'extension et de son périmètre.
- Relecture de chaque fichier ci-dessus, pour pouvoir l'expliquer à l'oral sans support.
- Les chiffres de la model card et de l'extension viennent d'exécutions réelles (`velov.replay`,
  `velov.monitor`, `loadtest/journalisation.sh`), pas de l'IA.

## Règles respectées

- Pas d'IA pendant les quiz ni pendant la première heure des TP.
- Aucun secret dans le dépôt : `.env`, `certs/` et `reports/` sont ignorés par git.
