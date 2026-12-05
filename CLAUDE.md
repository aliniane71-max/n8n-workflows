# CLAUDE.md — n8n-workflows

Fork de `Zie619/n8n-workflows` : une collection de workflows n8n **et** un moteur de
recherche (FastAPI + SQLite FTS5) pour les parcourir. Langue de travail : français.

## Carte du dépôt

| Chemin | Rôle |
|---|---|
| `workflows/<Intégration>/NNNN_<Service>_<Action>_<Déclencheur>.json` | 2061 workflows, 188 dossiers |
| `api_server.py` | API FastAPI (recherche, détail, téléchargement, diagramme) |
| `workflow_db.py` | Indexation SQLite FTS5 (`database/workflows.db`, ignorée par git) |
| `run.py` | Lanceur : crée la base, indexe, démarre uvicorn |
| `scripts/validate_workflows.py` | Validation de tous les JSON (à lancer après toute modif) |
| `tests/` | Tests pytest (API + validateur) |
| `ai-stack/` | n8n + Agent Zero + ComfyUI en Docker (`start.sh`, `QUICK-START.md`) |
| `src/` | Modules annexes (assistant, analytics…) non branchés sur `run.py` |
| `docs/`, `helm/`, `k8s/`, `Dockerfile` | GitHub Pages et déploiement |
| `medcards-ai/` | Projet Next.js **sans rapport** : ne pas toucher sauf demande |

## Commandes

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt pytest flake8      # versions testées Python 3.9 → 3.13

python run.py                      # http://127.0.0.1:8000 (indexe au 1er lancement, ~1 s)
python run.py --reindex            # après ajout/modif de workflows
python scripts/validate_workflows.py --quiet       # 0 erreur attendue
python -m pytest                   # ~1 s
flake8 . --select=E9,F63,F7,F82 --exclude=.venv,medcards-ai   # règle bloquante de la CI
```

## Règles de travail

- **Ne jamais lire tout `workflows/`** : cibler un dossier (`workflows/Telegram/`) ou passer par l'API
  `/api/workflows?q=...`.
- Modifier un workflow : garder les `id` de nodes uniques, mettre à jour `connections`, puis lancer
  le validateur. Ne pas reformater les JSON existants (diffs illisibles).
- Dans n8n, `connections` est indexé par **nom** de node, pas par `id`.
- SQL : toujours des requêtes paramétrées (`?`), jamais de f-string avec une saisie utilisateur.
- Secrets : jamais dans git. `ai-stack/.env` est local ; le modèle est `ai-stack/.env.example`.
- Branche de travail : celle de la session. Pas de PR sans demande explicite.

## Dette connue (à traiter dans des sessions dédiées)

1. **1363 workflows sur 2061** ont des `connections` qui utilisent les `id` de nodes au lieu des
   noms : à l'import dans n8n, les liens entre nodes sont perdus. Le validateur les signale
   (avertissement). Correction possible par script (id → nom), à valider par un import réel.
2. Le README annonce 4343 workflows : il y en a 2061 dans ce fork.
3. `api_server.py` utilise `@app.on_event` et des `class Config` Pydantic (dépréciés, non bloquants).
4. Les modules de `src/` ne sont pas testés.
