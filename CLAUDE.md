# CLAUDE.md — n8n-workflows

Fork de `Zie619/n8n-workflows` : une collection de workflows n8n **et** un catalogue
(FastAPI + SQLite FTS5) pour les chercher. Langue de travail : français.
Architecture détaillée : `ARCHITECTURE.md`. Audit de sécurité : `SECURITY-AUDIT.md`.

## Mémoire permanente (à lire en premier)

La mémoire de l'utilisateur vit dans le dossier `memory/` du dépôt privé `aliniane71-max/alboraa-bot`
(`user.md`, `preferences.md`, `decisions.md`, `people.md`), pas dans ce dépôt.

1. **Début de session** : attacher ce dépôt à la session s'il manque, lire les 4 fichiers avant de répondre.
2. **Fin de session** : proposer un tableau Titre | Résumé, attendre « oui pour la mémoire », écrire au format
   `- AAAA-MM-JJ — Titre : résumé (raison)`, puis commit + push sur `main` d'alboraa-bot.
3. **Jamais de secret** dans la mémoire (clé, jeton, id Telegram, e-mail, téléphone).

## Carte du dépôt

| Chemin | Rôle |
|---|---|
| `workflows/<Intégration>/NNNN_<Service>_<Action>_<Déclencheur>.json` | 2061 workflows, 188 dossiers |
| `catalog/domain.py`, `analysis.py`, `diagram.py` | Cœur pur (règles, analyse d'un workflow, Mermaid) : aucune E/S |
| `catalog/service.py`, `ports.py`, `cache.py` | Cas d'usage + interfaces + cache mémoire versionné |
| `catalog/adapters/` | SQLite (index en lecture seule, construction atomique), fichiers |
| `catalog/api/` | FastAPI : routes, schémas, sécurité (middleware ASGI), `create_app` |
| `catalog/cli.py` | `python -m catalog index|stats|serve` |
| `api_server.py`, `run.py`, `workflow_db.py` | Façades de compatibilité (anciens points d'entrée) |
| `scripts/validate_workflows.py` | Validation de tous les JSON (à lancer après toute modif) |
| `scripts/restore_workflows.py` | Restauration des workflows depuis l'historique git (déjà appliquée) |
| `tests/` | 83 tests pytest (domaine, indexeur, service, API, validateur) |
| `Dockerfile`, `docker-compose*.yml`, `k8s/`, `helm/` | Déploiement (index construit dans l'image) |
| `ai-stack/` | n8n + Agent Zero + ComfyUI en Docker (`start.sh`, `QUICK-START.md`) |
| `src/` | Modules dormants, non branchés, non testés (voir `SECURITY-AUDIT.md`) |
| `medcards-ai/` | Projet Next.js **sans rapport** : ne pas toucher sauf demande |

## Commandes

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt               # runtime + pytest + flake8 (Python 3.11 → 3.14 ; CI : 3.11, 3.13, 3.14)

python -m catalog index            # construit database/workflows.db (~2 s, atomique)
python -m catalog serve --reload   # http://127.0.0.1:8000 (indexe si la base manque, hors production)
python -m catalog stats            # chiffres de l'index
python scripts/validate_workflows.py --quiet       # 0 erreur attendue (17 fichiers en avertissement)
python -m pytest                   # ~1 s
flake8 . --select=E9,F63,F7,F82 --exclude=.venv,medcards-ai   # règle bloquante de la CI
docker build --target runtime -t catalog .         # image de production (non testée ici : pas de Docker)
```

## Règles de travail

- **Ne jamais lire tout `workflows/`** : cibler un dossier ou passer par `/api/workflows?q=...`.
- Dépendances : `catalog/domain.py` n'importe rien du reste ; `api/` et `adapters/` dépendent du service,
  jamais l'inverse. Nouvelle source de données = nouvel adaptateur qui respecte `ports.py`.
- Modifier un workflow : `id` de nodes uniques, `connections` indexé par **nom** de node, puis validateur
  et `python -m catalog index`. Ne pas reformater les JSON existants (diffs illisibles).
- SQL : requêtes paramétrées (`?`) uniquement. Texte de recherche → `domain.build_fts_query` (jamais brut).
- Nom de fichier venant de l'extérieur → `domain.validate_filename` avant tout accès disque.
- Le conteneur est en lecture seule : aucune écriture à l'exécution. Changer les données = redéployer.
- Secrets : jamais dans git. `ai-stack/.env` est local ; le modèle est `ai-stack/.env.example`.
- Dépendances : `requirements.txt` = runtime minimal (dans l'image) ; tests → `requirements-dev.txt` ;
  `src/` → `requirements-extras.txt`.
- Branche de travail : celle de la session. Pas de PR sans demande explicite.

## Dette connue

1. **Corrigé (décembre 2026)** : 2034 workflows avaient été cassés par un commit de masse (nodes
   `error-handler-*` inexistants, liens par `id`). Restaurés depuis la révision `c4885eee` par
   `scripts/restore_workflows.py` ; 1995 workflows ont désormais des liens valides (contre 4).
   L'ancienne idée « remapper id → nom » était **fausse** : les liens pointaient vers des nodes absents.
2. **À revoir à la main** (secrets possibles dans l'ancienne version, déjà publics dans l'historique git) :
   `Code/0630_Code_Webhook_Create_Scheduled.json`, `Http/0156_HTTP_Awsrekognition_Automation_Webhook.json`,
   `Http/0901_HTTP_GoogleSheets_Automate_Webhook.json`. 17 fichiers restent en avertissement au validateur.
3. Le README annonce 4343 workflows : il y en a 2061 dans ce fork.
4. `src/` : code dormant avec des faiblesses (mots de passe en SHA-256, CORS `*`, debug) → supprimer ou
   réécrire, ne pas brancher tel quel.
5. Chart Helm incomplet (seul le Deployment est templaté) ; manifestes k8s non validés par `kubectl`.
