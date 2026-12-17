# pull-request-target-migration v1.0.0

Première version du skill qui aide Claude à migrer les workflows GitHub Actions `pull_request_target`, bloqués par défaut dans les dépôts publics depuis le 2 décembre 2026, vers une configuration sûre.

## Contenu

- `SKILL.md` : méthode en 6 étapes avec checklist, 5 recettes (A : `pull_request` ; B : fichier durci et autorisé seul ; C : `pull_request` + `workflow_run` ; D : Dependabot ; E : décision à prendre avec vous), règles impératives, format du rapport et 4 exemples.
- `scripts/scan_workflows.py` : scanner hors ligne, Python 3.8+ sans dépendance, 17 règles `PRTxxx` avec numéros de ligne, sortie Markdown ou JSON, codes de sortie 0/1/2 pour la boucle de vérification.
- `references/` : recettes avec YAML avant/après, explication des règles, faits sur le blocage du 2 décembre et autorisation d'un seul fichier.
- `assets/` : modèles prêts à adapter (split `pull_request` + `workflow_run` avec commentaire validé et mis à jour, workflow `pull_request_target` durci).
- `evals/` : 4 scénarios réalistes et leurs fichiers.

## Installer le zip

- **Claude.ai** : téléchargez `pull-request-target-migration.zip` ci-dessous, activez l'exécution de code, puis importez le zip sur la page des skills (claude.ai/customize/skills) et activez-le.
- **Claude Code** : décompressez le zip dans `~/.claude/skills/` (ou `.claude/skills/` d'un projet) pour obtenir `~/.claude/skills/pull-request-target-migration/SKILL.md`. Ou ajoutez le dépôt comme marketplace : `/plugin marketplace add JulesROGUE/pull-request-target-migration-skill` puis `/plugin install pull-request-target-migration@julesrogue-pr-target-migration`.
- **API** : envoyez le zip avec l'API Skills (`/v1/skills`) et référencez-le dans `container.skills` avec l'outil d'exécution de code.

## Tests

68 vérifications automatiques (`python3 tests/run_tests.py`) et trois essais de bout en bout par des sous-agents (recettes C, A+B et E). Conçu avec l'aide de l'IA. Projet non affilié à Anthropic ni à GitHub.
