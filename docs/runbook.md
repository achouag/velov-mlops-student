# Runbook : API velov-availability

> Template à compléter au fil des sessions. Public cible : une personne d'astreinte
> qui ne connaît pas le projet et doit rétablir le service à 3 h du matin.

## 1. Vue d'ensemble
- Ce que fait le service, en deux phrases :
- Schéma d'architecture (lien) :
- Dépendances (base de données, stockage du modèle...) :

## 2. Démarrer / arrêter
```bash
# démarrer
# arrêter
# redémarrer un seul service
```

## 3. Vérifier que tout va bien
| Vérification | Commande | Résultat attendu |
|---|---|---|
| Le process répond | `curl -s http://<hôte>:8000/health` | `{"status":"ok"}` |
| Le modèle est chargé | `curl -s http://<hôte>:8000/ready` | HTTP 200 + version |

Depuis S6, l'API n'est joignable que par le proxy, en HTTPS. Le certificat est auto-signé : le client
reçoit `certs/velov.crt`, jamais la clé. Les cinq appels de contrôle :

| Vérification | Commande | Résultat attendu |
|---|---|---|
| HTTP redirige vers HTTPS | `curl -s -o /dev/null -w '%{http_code}\n' http://<hôte>/ready` | `301` |
| Certificat inconnu refusé | `curl -s https://<hôte>/ready; echo $?` | code de sortie curl `60` |
| API en HTTPS | `curl -s -o /dev/null -w '%{http_code}\n' --cacert certs/velov.crt https://<hôte>/ready` | `200` |
| Métriques fermées au réseau | `curl -s -o /dev/null -w '%{http_code}\n' --cacert certs/velov.crt https://<hôte>/metrics` | `404` |
| API arrêtée, proxy vivant | `docker compose stop api`, puis l'appel HTTPS ci-dessus, puis `docker compose start api` | `502` |
| Port 8000 fermé | `curl -s -m 3 http://<hôte>:8000/health; echo $?` | code de sortie non nul |
| Prometheus lit l'API | `http://<hôte>:9090/targets` | `velov-api` UP |
| Règles valides et testées | `docker compose exec prometheus promtool check rules /etc/prometheus/alerts.yml` puis `promtool test rules /etc/prometheus/alerts_test.yml` | `SUCCESS` deux fois |
| Modèle sous surveillance | `python -m velov.monitor --db "$DATABASE_URL" --out reports/` | code de sortie 0 |

## 4. Incidents connus
| Symptôme | Cause probable | Diagnostic | Action |
|---|---|---|---|
| `/ready` renvoie 503 | | | |
| Le conteneur redémarre en boucle | | | |
| Latence élevée | | | |
| Alerte `ApiInjoignable` (page) | Conteneur API arrêté ou en échec ; `/metrics` absent si l'image n'a pas été reconstruite | `docker compose ps` ; page Targets : `connection refused` = API arrêtée, `404` = image sans instrumentation | `docker compose up -d --build api`, puis vérifier Targets UP |
| Alerte `LatenceHorsSLO` (ticket) | Moins de 95 % des `/v1/predict` sous 200 ms pendant 5 min : CPU saturé ou attente en file | Panneau SLI de Grafana ; comparer `X-Process-Time-Ms` et la latence client (section 6) | Si la journalisation est synchrone : `LOG_MODE=batch docker compose up -d api` (ADR-0004, environ 10 % de débit rendu). Ensuite section 6 : workers si cœurs libres ; sinon réduire la charge ou revenir à la version précédente (section 5) |
| Alerte `Erreurs5xx` (page) | Plus de 1 % de 5xx sur `/v1/predict` pendant 5 min | `docker compose logs api --since 10m` : exception de chargement, base, mémoire | Cause dans les logs ; si elle suit un déploiement, retour arrière immédiat (section 5, point 3) |

## 5. Déployer une nouvelle version du modèle (EX-18)
Stratégie : **shadow, puis bascule**. Une seule VM, un seul conteneur API : pas de répartiteur
pour un canary. Le challenger est d'abord évalué sur le trafic réel, sans servir de réponse.

1. Shadow (24 h minimum, un jour de semaine compris) : les prédictions du challenger sont journalisées
   avec sa `model_version`, à côté de celles du champion ; MAE des deux à H+1, globale et en heures de pointe.
2. Bascule si les trois critères tiennent : MAE du challenger meilleure d'au moins 2 % (règle de promotion,
   S4), p95 de l'API sous 200 ms au palier de 50 usagers, aucune erreur 5xx pendant le test de charge.
   `python -m velov.promote --apply` puis `./scripts/release.sh` sur la VM.
3. Retour arrière, sans discuter, dans l'heure qui suit la bascule si : p95 au-dessus de 200 ms pendant
   5 minutes, taux de 5xx au-dessus de 1 %, ou `/ready` en 503.
   Commande : `./scripts/release.sh previous-champion` (ou relancer l'image précédente, déjà sur la VM).

## 6. Performance et capacité (EX-16)
- **SLO** : 95 % des requêtes `/v1/predict` en moins de 200 ms, moins de 1 % d'erreurs, mesuré par
  Locust depuis un poste du réseau de l'école (`loadtest/paliers.sh`, puis `loadtest/summary.py`).
- **Capacité mesurée** (machine de préparation, 1 worker, 1 cœur) : environ 41 req/s sous le SLO en
  joblib, environ 80 req/s en ONNX. Au-delà, la latence monte avant le débit : la file d'attente grossit.
- **Quand on approche du plafond** : passer à `--workers 2` si la VM a 2 cœurs libres (un worker par cœur,
  le modèle est chargé dans chaque worker), puis remesurer. Ajouter des workers sur un seul cœur n'apporte rien.
- **Symptôme « latence élevée »** : comparer l'en-tête `X-Process-Time-Ms` (temps dans l'API) à la latence
  vue par Locust. Proches : le calcul sature le CPU. Très différents : attente avant traitement ou réseau.

## 7. Contacts et escalade
-

## 8. Dérive détectée

Déclencheur : `velov.monitor` sort avec le code 1. Une dérive seule ne déclenche rien : il faut que
l'erreur réelle se dégrade (seuils et justification : model card, section 8).

1. Lire `reports/monitor.json` : quelle condition a sonné, le ratio global ou des stations pires que la
   persistance ? Quelles colonnes dérivent ?
2. Écarter un artefact de mesure avant d'accuser le modèle :
   - pas de test de charge resté dans `predictions` :
     `SELECT model_version, min(observed_at), max(observed_at), count(*) FROM predictions GROUP BY 1;`
   - le modèle servi (`/v1/model`, champ `data.path`) a été entraîné sur les mêmes données que celles
     passées à `--data`.
3. Ratio global seul au-dessus de 0,85, sans station isolée : changement général (météo, saison).
   Réentraîner sur les données récentes avec `python -m velov.train --version <x.y.z> --register`.
4. Groupe de stations pires que la persistance : changement local (travaux, déménagement, nouvelle
   station). Vérifier avec l'exploitant avant de réentraîner. Un réentraînement sur une période qui
   mélange l'ancien et le nouveau comportement peut aussi échouer : attendre quelques jours de données
   nouvelles si besoin.
5. Le nouveau modèle ne remplace le champion que par la règle de promotion
   (`python -m velov.promote`, EX-14), puis par la stratégie de la section 5 (shadow, puis bascule).
6. Relancer `velov.monitor` la semaine suivante pour vérifier le retour sous les seuils.
