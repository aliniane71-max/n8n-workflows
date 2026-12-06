# Architecture — catalogue n8n-workflows (v3)

## 1. Ce qu'est le système (et ce qu'il n'est pas)

Un **catalogue en lecture seule** : 2061 fichiers JSON (35 Mo), un index de recherche de 2 Mo,
une API HTTP pour chercher, lire, télécharger et dessiner un workflow. Personne n'écrit à
l'exécution : les données changent **uniquement** quand on déploie une nouvelle version.

Conséquence qui guide tout le reste : l'état vit dans l'image, pas dans une base partagée.
Chaque réplique est identique, jetable, et monte en charge sans coordination.

## 2. Vue d'ensemble

```
 Construction (CI, à chaque push)                    Exécution (N répliques identiques)
 ────────────────────────────────                    ──────────────────────────────────
 git push                                            Client
   │                                                   │  HTTPS
   ▼                                                   ▼
 validate_workflows.py ── pytest ── flake8          CDN (optionnel) ── cache via Cache-Control/ETag
   │                                                   │
   ▼                                                   ▼
 docker build --target runtime                      Ingress nginx / Traefik
   │  COPY catalog/ workflows/ context/ static/        │  TLS, limite de débit par IP
   │  RUN python -m catalog index  ──► workflows.db    ▼
   ▼                                                 Pod (uvicorn, 2 workers, uid 1001, FS lecture seule)
 image immuable (code + données + index)               │  HttpGuardMiddleware → CORS → GZip → routes
   │                                                   ▼
   ▼                                                 CatalogService ── TTLCache (clé = version d'index)
 registre ghcr.io ──► déploiement (k8s / compose)      │
                                                       ├─► SQLite (mode=ro)   métadonnées + FTS5
                                                       └─► workflows/*.json   contenu brut
```

## 3. Structure du code (architecture hexagonale)

```
catalog/
├── domain.py        Règles pures : noms de fichiers, requête FTS sûre, objets immuables, erreurs
├── analysis.py      Analyse d'un workflow (déclencheur, complexité, intégrations, description)
├── diagram.py       Génération Mermaid (labels échappés)
├── ports.py         Interfaces : WorkflowRepository, WorkflowFileStore, CategorySource
├── service.py       Cas d'usage (CatalogService) + cache versionné
├── cache.py         TTL + LRU thread-safe, borné en mémoire
├── config.py        Settings immuables lus depuis l'environnement
├── adapters/
│   ├── schema.py            Schéma SQLite (version 3)
│   ├── indexer.py           Construction atomique de l'index (fichier temporaire + os.replace)
│   ├── sqlite_repository.py Lecture seule (URI mode=ro), une connexion par appel
│   └── filesystem.py        Fichiers JSON (confinement au dossier) + catégories
├── api/
│   ├── app.py       Racine de composition : create_app(settings, service)
│   ├── routes.py    Endpoints minces : valider → appeler le service → sérialiser
│   ├── schemas.py   Modèles Pydantic de réponse (contrat public)
│   └── security.py  Middleware ASGI : ID de requête, en-têtes, limite de débit, journal
└── cli.py           python -m catalog index | stats | serve
```

**Règle de dépendance** : `domain` ← `service` ← `adapters` / `api`. Le domaine n'importe rien
d'autre ; le service ne connaît que les `ports`. Remplacer SQLite par PostgreSQL ou Meilisearch =
écrire un nouvel adaptateur, sans toucher au service ni à l'API. Les tests du service utilisent
de faux adaptateurs (pas de base, pas de HTTP).

`api_server.py`, `run.py` et `workflow_db.py` restent comme façades : les anciennes commandes et
les workflows GitHub Pages continuent de marcher.

## 4. Flux de données

| Flux | Étapes | Coût mesuré |
|---|---|---|
| **Indexation** (build) | lecture de chaque fichier une fois → sha256 → analyse → insert → FTS `rebuild` → métadonnées → `VACUUM` → `os.replace` | < 2 s pour 2061 fichiers |
| **Recherche** | middleware → validation (Pydantic, bornes) → ETag calculé **avant** tout travail → 304 si à jour, sinon cache mémoire → SQLite FTS5 (bm25) → sérialisation Pydantic native | ~0,3 ms SQL, ~1,5 ms total en processus |
| **Détail** | validation du nom (liste blanche) → métadonnées (cache) → ETag = hash du fichier → lecture du JSON | idem |
| **Revalidation (304)** | ETag identique → réponse vide, ni requête SQL ni lecture disque | quasi nul |

## 5. API

| Méthode et chemin | Rôle | Cache HTTP |
|---|---|---|
| `GET /health` | Vivacité : le processus répond (async, ne touche rien) | — |
| `GET /ready` | Disponibilité : index présent et non vide (503 sinon) | — |
| `GET /api/stats` | Chiffres globaux | ETag + 5 min |
| `GET /api/workflows?q=&trigger=&complexity=&active_only=&page=&per_page=` | Recherche (préfixe, tous les mots requis) | ETag + 5 min |
| `GET /api/workflows/category/{category}` | Workflows d'une catégorie | ETag + 5 min |
| `GET /api/workflows/{filename}` | Métadonnées + JSON brut | ETag = hash du fichier |
| `GET /api/workflows/{filename}/download` | Fichier JSON | 5 min |
| `GET /api/workflows/{filename}/diagram` | Diagramme Mermaid | ETag = hash du fichier |
| `GET /api/integrations`, `/api/categories`, `/api/category-mappings` | Référentiels | ETag + 5 min |

Bornes : `q` ≤ 200 caractères et 12 mots, `page` ≤ 1000, `per_page` ≤ 100, nom de fichier
`^[A-Za-z0-9_-]{1,200}\.json$`. Erreurs : `{"detail": ..., "request_id": ...}`, jamais de trace
interne ni d'écho de la saisie. `/api/reindex` a été **supprimé** (réindexer = redéployer).
Contrat de réponse identique à la v2 (le site GitHub Pages n'a rien à changer).

## 6. Schéma de données (SQLite, `catalog/adapters/schema.py`)

| Table | Contenu | Pourquoi |
|---|---|---|
| `workflows` | une ligne par fichier ; `filename` et `relative_path` uniques ; contraintes `CHECK` ; `file_hash` sha256 | accès direct au fichier sans parcourir les dossiers ; ETag gratuit |
| `workflow_integrations` | (workflow, intégration), clé primaire composée, `WITHOUT ROWID` | filtre par catégorie exact et indexé (plus de `LIKE '%x%'`) |
| `workflows_fts` | FTS5 à contenu externe, `unicode61 remove_diacritics 2` | recherche plein texte classée (bm25), accents ignorés |
| `index_metadata` | version du schéma, date, nombre, `content_hash` | version d'index = clé de cache et ETag |

## 7. Stratégie de cache (4 couches)

1. **Client / CDN** : `Cache-Control: public, max-age=300, stale-while-revalidate=86400` + ETag fort.
2. **Revalidation** : l'ETag dépend de la version d'index (ou du hash du fichier), connu avant tout
   travail → un 304 ne coûte ni SQL ni sérialisation.
3. **Mémoire du processus** : `TTLCache` LRU (4096 entrées, 1 h), clés préfixées par la version
   d'index → un nouveau déploiement invalide tout, sans purge manuelle. Le JSON brut n'est pas mis
   en cache (taille), seules les métadonnées, recherches et diagrammes le sont.
4. **SQLite / OS** : base de 2 Mo, entièrement dans le cache de pages du système.

Pas de Redis : les données sont immuables par version, chaque réplique peut recalculer seule.
Un cache partagé ajouterait un service, une panne possible et un réseau, pour aucun gain.

## 8. Performances mesurées (1 processus, 32 requêtes simultanées, conteneur partagé : ±15 %)

| Scénario | Avant (v2) | Après (v3) | Commentaire |
|---|---|---|---|
| `/api/stats` | ~230 req/s, p50 135 ms | ~700–1000 req/s, p50 30 ms | ×3 à ×4 (cache + agrégats indexés) |
| Recherche variée, non mise en cache | ~800 req/s | ~650 req/s | **−20 %, choix assumé** (voir §9, décision 3) |
| Détail d'un workflow | non comparable | ~630–730 req/s, 0 erreur | l'ancien serveur limitait à 60 req/min/IP : 98 % de 429 |

Corrections faites pendant la mesure : `BaseHTTPMiddleware` → middleware ASGI pur ;
`jsonable_encoder` → `model_dump_json` (sérialiseur Rust, 0,56 ms gagnées par requête) ;
dépendance `get_service` en `async` (un passage par le pool de threads en moins).

## 9. Décisions

| # | Décision | Alternative écartée | Raison |
|---|---|---|---|
| 1 | Index construit **dans l'image** | Base sur un volume, indexée au démarrage | Démarrage instantané, répliques identiques, retour arrière = image précédente, aucun index périmé |
| 2 | SQLite en lecture seule (`mode=ro`) | PostgreSQL | 2 Mo de données immuables : un serveur de base serait un coût et une panne de plus pour rien |
| 3 | Handlers SQL en `def` (pool de threads) | `async def` (+20 % de débit mesuré) | En async, la pire requête (~5 ms) bloque tout le processus, sondes de santé comprises ; sqlite3 libère le GIL dans un thread |
| 4 | Limite de débit **à l'entrée** (ingress/CDN), interne désactivée en k8s | Limite en mémoire seule | En mémoire, la limite est par worker et par réplique : contournable et incohérente |
| 5 | Middleware ASGI pur | `BaseHTTPMiddleware` | Moins de surcoût, en-têtes ajoutés aussi aux 429 et 500 |
| 6 | Façades de compatibilité | Casser les anciens points d'entrée | Les workflows GitHub Pages et les habitudes restent valides |

## 10. Quand changer d'architecture (seuils)

| Signal | Action |
|---|---|
| Plus de ~1000 req/s soutenues **non cacheables** | Ajouter des répliques (HPA déjà prêt), puis un CDN devant |
| Plus de ~100 000 workflows ou index > 1 Go | Mesurer ; envisager Meilisearch/Typesense (adaptateur à écrire) |
| Besoin de recherche tolérante aux fautes, facettes riches | Meilisearch/Typesense |
| Utilisateurs qui écrivent (favoris, notes, comptes) | PostgreSQL pour **ces** données ; le catalogue reste en lecture seule |
| Plusieurs régions | CDN + images dans chaque région (aucun état à synchroniser) |

## 11. Ce qui n'est pas vérifié

- Construction et exécution de l'image Docker (pas de Docker dans l'environnement de travail) :
  la CI le teste (`docker build --target runtime` + exécution en lecture seule).
- Manifestes Kubernetes : syntaxe YAML vérifiée, pas leur validité face à un vrai cluster.
- Chart Helm : seul le Deployment est templaté (Service, Ingress, NetworkPolicy à ajouter ou chart à supprimer).
- Chiffres de débit : machine partagée, ordre de grandeur seulement ; à refaire sur la cible.
