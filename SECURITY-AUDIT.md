# Audit de sécurité — n8n-workflows (décembre 2026)

Audit défensif du catalogue (API, image, déploiement, CI). Chaque constat dit **comment** il a été
établi : *lu* (lecture du code), *testé* (test automatisé dans `tests/`), *mesuré*, ou
*à vérifier* (hypothèse non confirmée). Aucun test d'intrusion sur un environnement réel.

Échelle : **Critique** (exploitation directe, impact grave) · **Élevée** · **Moyenne** · **Faible** · **Info**.

## 1. Surface d'attaque

| Point d'entrée | Exposition | Protection en place |
|---|---|---|
| API HTTP (GET uniquement, sans authentification) | Internet | Validation stricte, bornes, liste blanche de noms, erreurs génériques, en-têtes, limite de débit à l'entrée |
| Image Docker | Registre ghcr.io | Utilisateur non root 1001, FS lecture seule, aucune capacité Linux, dépendances minimales |
| Ingress / Traefik | Internet | TLS, redirection HTTPS, limite par IP, corps ≤ 1 Mo |
| CI GitHub Actions | Contributeurs, actions tierces | Jetons à permissions limitées par job (partiel, voir S14) |
| Contenu des workflows (JSON publics) | Quiconque les importe dans n8n | Revue manuelle seulement (voir S10) |

Il n'y a **ni comptes, ni écriture, ni données personnelles** côté API : les risques principaux
sont le déni de service, la fuite d'information, la chaîne d'approvisionnement et le contenu.

## 2. Constats corrigés

| # | Sévérité | Constat (avant) | Scénario d'attaque | Correctif | Preuve |
|---|---|---|---|---|---|
| S1 | **Élevée** | k8s et Helm déployaient `ghcr.io/sahiixx/n8n-workflows-1:latest`, image d'un **autre compte** | Le propriétaire de cette image (ou quiconque la compromet) exécute son code dans votre cluster à chaque déploiement | Image du fork (`ghcr.io/aliniane71-max/n8n-workflows:main`) | lu |
| S2 | **Élevée** | Service k8s `type: LoadBalancer` à côté de l'Ingress | Accès direct aux pods en HTTP clair, sans TLS ni limite de débit | Service `ClusterIP` + NetworkPolicy (entrée depuis l'ingress uniquement) | lu |
| S3 | **Élevée** | Traefik : `--api.insecure=true` et tableau de bord publié sur le port 8080 | Lecture de toute la configuration du proxy sans authentification | Option et port supprimés | lu |
| S4 | **Moyenne** | Messages d'erreur `f"...{str(e)}"` renvoyés au client (4 endpoints) | Révèle chemins, requêtes SQL, versions : aide à préparer une attaque | Message générique + `request_id`, détail dans les journaux | testé |
| S5 | **Moyenne** | Saisie utilisateur passée brute à `MATCH` FTS5 | `q="NEAR("`, `q='"'` → erreurs 500 en série (déni de service bon marché, bruit dans les alertes) | `build_fts_query` : mots extraits, guillemets, préfixe ; 12 mots max | testé (8 charges hostiles) |
| S6 | **Moyenne** | `POST /api/reindex` protégé par un jeton **dans l'URL** | Le jeton fuit dans les journaux des proxys/CDN ; réindexation = travail disque lourd déclenchable | Endpoint supprimé : réindexer = redéployer | testé (404/405) |
| S7 | **Moyenne** | Limiteur de débit : une clé par IP jamais supprimée | Mémoire qui grossit sans limite avec des IP variées (IPv6, proxys) | Fenêtre fixe bornée à 50 000 clés + limite à l'ingress | testé |
| S8 | **Moyenne** | Conteneur root, FS inscriptible, base sur volume | Une faille d'exécution de code donne root dans le conteneur et la persistance | uid 1001, `readOnlyRootFilesystem`, `drop: ALL`, seccomp, PSA `restricted`, index dans l'image | lu (Docker non testé ici) |
| S9 | **Faible** | Compose prod : `basicauth` avec un hash d'exemple tronqué | Fausse impression de protection ; un hash recopié tel quel serait devinable | Supprimé (API publique par conception) | lu |
| S11 | **Faible** | CORS : `POST` + en-tête `Authorization` autorisés alors que l'API est en GET | Surface inutile si un endpoint d'écriture réapparaît | `GET` seul, sans identifiants | testé |
| S12 | **Faible** | Labels Mermaid non échappés (nom de node libre) | Injection de syntaxe Mermaid ; XSS seulement si le front affiche en `securityLevel: loose` (*à vérifier*) | Échappement `# " < >` et retours ligne | testé |
| S13 | **Faible** | 7 paquets inutiles dans l'image (PyJWT, passlib, psutil, gunicorn, requests…) | Chaque paquet ajoute ses CVE au scan et à la surface | `requirements.txt` réduit à 4 paquets ; reste dans `-dev` / `-extras` | lu |
| S21 | **Élevée** | `starlette==0.49.3` : 5 CVE signalées par Trivy (2 élevées : déni de service via `request.form()`, SSRF `StaticFiles` sous Windows ; 2 moyennes ; 1 faible) | Selon la CVE : déni de service, contournement via un en-tête `Host` malformé, fuite d'information | `fastapi==0.165.2` + `starlette==1.10.0` (Python 3.11+ requis) | testé (83 tests sur 3.11, 3.13, 3.14 + serveur réel) |
| — | Info | `ai-stack/.env` suivi par git (ne contenait que des valeurs d'exemple) | Une vraie valeur ajoutée plus tard aurait été publiée | Retiré, `.env.example` fourni | lu |

## 3. Constats ouverts (à traiter)

| # | Sévérité | Constat | Risque | Action recommandée |
|---|---|---|---|---|
| S10 | **Moyenne** | 3 workflows restaurés contiennent peut-être des secrets (motifs détectés) : `Code/0630…`, `Http/0156…`, `Http/0901…` | S'ils sont réels, ils sont **déjà publics** dans l'historique git | Revue manuelle ; si réel : **révoquer chez le fournisseur** (effacer de git ne suffit pas) |
| S14 | **Moyenne** | `aquasecurity/trivy-action@master` (branche mobile) avec permission `security-events: write` | Toute modification de cette branche s'exécute dans votre CI | Épingler l'action par SHA de commit (*SHA à vérifier sur GitHub*) ; idem pour les autres actions |
| S15 | **Moyenne** | Scan Trivy en `continue-on-error` et `exit-code: 0` | Une CVE critique ne bloque jamais la publication de l'image | Rendre bloquant pour `CRITICAL` corrigeables |
| S16 | **Moyenne** | `src/` (dormant) : mots de passe hachés en SHA-256 sans sel (`user_management.py:157`), CORS `*` et `debug=True` (`enhanced_api.py`) | Dangereux si quelqu'un branche ce code | Supprimer `src/`, ou réécrire avec argon2/bcrypt avant tout usage |
| S17 | **Faible** | `FORWARDED_ALLOW_IPS=*` (compose, k8s) | Si un pod est joint sans passer par le proxy, `X-Forwarded-For` falsifiable → contournement de la limite interne | Acceptable avec la NetworkPolicy ; sinon mettre l'IP/CIDR du proxy |
| S18 | **Faible** | Image de base non épinglée par digest | Build non reproductible ; image de base modifiée à votre insu | `FROM python:3.11-slim-bookworm@sha256:…` + Dependabot |
| S19 | Info | `/docs` (Swagger) public | Aucun secret ; documente l'API | Garder (API publique) ou couper en production |
| S20 | Info | HSTS côté k8s dépend du contrôleur ingress-nginx | Sans HSTS, première visite en HTTP interceptable | Clé `hsts` dans la ConfigMap du contrôleur (*à vérifier sur le cluster*) |

## 4. Contrôles en place (défense en profondeur)

1. **Entrée** : TLS, limite par IP, taille de corps, NetworkPolicy.
2. **Application** : validation Pydantic avec bornes, liste blanche de noms, requêtes SQL paramétrées,
   base ouverte en `mode=ro` (une injection ne pourrait rien écrire : testé), confinement des chemins,
   erreurs génériques, ID de requête, en-têtes (`nosniff`, `DENY`, CSP `default-src 'none'` sur l'API).
3. **Conteneur** : non root, lecture seule, aucune capacité, pas de jeton de compte de service monté.
4. **Livraison** : validation des 2061 JSON, 83 tests, flake8, test de l'image en lecture seule dans la CI.

## 5. Priorités

1. **Cette semaine** : S10 (secrets possibles → révoquer si réels), S14 (épingler les actions).
2. **Ce mois** : S15 (scan bloquant), S16 (supprimer `src/`), S18 (digest).
3. **Quand un cluster existe** : S20, et rejouer ce rapport contre l'environnement réel (scan
   d'image, `kubectl auth can-i`, test de charge à l'ingress).
