<p align="center">
  <img src="docs/banner.png" alt="pull-request-target-migration : un Agent Skill pour remettre en route, sans faille, les workflows pull_request_target bloqués depuis le 2 décembre 2026" width="100%">
</p>

<p align="center">
  <a href="https://github.com/JulesROGUE/pull-request-target-migration-skill/releases/latest"><img src="https://img.shields.io/github/v/release/JulesROGUE/pull-request-target-migration-skill?label=version&color=147A6E" alt="Version"></a>
  <img src="https://img.shields.io/badge/Agent%20Skill-SKILL.md-6750A4" alt="Agent Skill">
  <img src="https://img.shields.io/badge/licence-MIT-F2A541" alt="Licence MIT">
</p>

<p align="center"><b>Votre labeler, votre commentaire de couverture ou vos tests ne tournent plus sur les PR de forks ?<br>Ce skill apprend à Claude à migrer chaque workflow <code>pull_request_target</code> vers la bonne solution, et à le prouver.</b></p>

<p align="center"><a href="https://github.com/JulesROGUE/pull-request-target-migration-skill/releases/latest"><b>⬇️ Télécharger le skill</b></a></p>

---

## Pourquoi ce skill

Depuis le **2 décembre 2026**, GitHub Actions **bloque par défaut le déclencheur `pull_request_target`** dans les dépôts publics (GitHub Free, Team et Enterprise Cloud), sauf si une *Actions event policy* l'autorise explicitement. Le run est créé, marqué en échec avec une annotation, et aucun job ne démarre. Les dépôts privés et internes, ainsi que GitHub Enterprise Server, ne sont pas concernés.

Concrètement, sur les PR venues de forks : plus de labels automatiques, plus de commentaire de couverture, plus de check de titre, plus d'auto-merge Dependabot… Et la solution la plus rapide (autoriser le workflow tel quel) est souvent la pire : beaucoup de ces workflows récupèrent le code du fork puis l'exécutent avec les secrets du dépôt, la fameuse *pwn request* que ce blocage cherche justement à arrêter.

La demande est bien là : GitHub l'a annoncé en septembre, a repoussé l'échéance du 2 novembre au 2 décembre, a fait deux « brownouts » (9 et 16 novembre), et de nombreux guides de migration sont parus ces dernières semaines (liens dans [Sources](#sources)). Il existe déjà de bons skills d'**audit** de GitHub Actions (durcissement, zizmor, auditeurs de workflows agentiques) ; celui-ci se concentre sur la **migration** liée à ce changement : choisir la bonne recette pour chaque workflow, écrire le YAML corrigé et vérifier le résultat.

## Ce que fait le skill

1. **Scanne** `.github/workflows` hors ligne avec un script Python sans dépendance (`scan_workflows.py`) : 17 règles `PRTxxx` avec numéro de ligne (code du fork exécuté avec un token privilégié, expressions `${{ }}` non fiables dans `run:`, permissions trop larges, artefacts `workflow_run` exécutés ou non validés, `workflow_run` qui ne se déclenchera jamais…).
2. **Propose une recette par workflow** :
   - **A**, passer en `pull_request` (lecture seule) ;
   - **B**, garder `pull_request_target`, durcir, puis autoriser **ce seul fichier** via une policy ;
   - **C**, scinder en `pull_request` (tests) + `workflow_run` (commentaire validé) ;
   - **D**, automatisation Dependabot en `pull_request` ;
   - **E**, secrets nécessaires pour exécuter le code de la PR : rien n'est modifié, les options sont présentées et c'est vous qui choisissez.
3. **Écrit le YAML corrigé** à partir de modèles prêts à adapter (`assets/`).
4. **Boucle de vérification** : re-scan avec `--fail-on medium` jusqu'au code de sortie 0, puis contrôle à la lecture.
5. **Rend un rapport** : tableau avant/après, changements, fichier(s) à autoriser et pourquoi c'est sûr, hypothèses, décisions à prendre, plan de test, et conseil de rotation des secrets si un workflow vulnérable a déjà tourné sur des forks.

## Exemple

**Demande :**
> « Depuis début décembre, notre commentaire de couverture n'apparaît plus sur les PR de forks, le run échoue avec une annotation. Tu peux corriger `.github/workflows/coverage.yml` sans ouvrir de faille ? »

**Résultat attendu :**
- Scan : `PRT011 high ligne 14`, le workflow récupère `head.sha` du fork puis lance `npm ci && npm test` avec un token en écriture. Recette suggérée : **C**.
- `pr-checks.yml` (`pull_request`, `contents: read`) lance les tests et envoie en artefact le numéro de PR et les pourcentages.
- `pr-report.yml` (`workflow_run`, `permissions: {}` puis seulement `actions: read` + `pull-requests: write`) valide le numéro (`^\d{1,10}$`), vérifie que la tête de la PR est bien le commit testé, construit lui-même le commentaire et le met à jour au lieu d'en ajouter un nouveau.
- `coverage.yml` est supprimé, le re-scan passe de `exit 1` à `exit 0`, et le rapport précise que le commentaire n'apparaîtra qu'une fois le fichier sur la branche par défaut.

Le scanner s'utilise aussi seul :

```bash
python3 skills/pull-request-target-migration/scripts/scan_workflows.py chemin/vers/le/depot
python3 skills/pull-request-target-migration/scripts/scan_workflows.py chemin/vers/le/depot --format json --fail-on medium
```

## Installation

**Claude.ai (web, bureau)**
1. Téléchargez `pull-request-target-migration.zip` depuis la [dernière release](https://github.com/JulesROGUE/pull-request-target-migration-skill/releases/latest) (le zip contient le dossier `pull-request-target-migration/` à la racine, comme demandé).
2. L'exécution de code doit être activée dans vos réglages.
3. Ouvrez la page des skills ([claude.ai/customize/skills](https://claude.ai/customize/skills)), importez le zip, puis activez le skill.

**Claude Code**
- Copie simple : copiez `skills/pull-request-target-migration` dans `~/.claude/skills/` (tous vos projets) ou dans `.claude/skills/` d'un projet (partagé avec l'équipe).
- Ou comme plugin, depuis ce dépôt qui sert aussi de marketplace :
  ```
  /plugin marketplace add JulesROGUE/pull-request-target-migration-skill
  /plugin install pull-request-target-migration@julesrogue-pr-target-migration
  ```

**API Claude**
Envoyez le zip avec l'API Skills (endpoints `/v1/skills`), puis référencez-le dans `container.skills` avec `{"type": "custom", "skill_id": "<id renvoyé>", "version": "latest"}` en ajoutant l'outil d'exécution de code. Les en-têtes et exemples à jour sont dans le [guide officiel](https://platform.claude.com/docs/en/build-with-claude/skills-guide).

## Structure

```
.
├── .claude-plugin/
│   ├── marketplace.json        # ce dépôt = marketplace de plugins Claude Code
│   └── plugin.json
├── skills/pull-request-target-migration/
│   ├── SKILL.md                # méthode en 6 étapes, règles, format du rapport, 4 exemples
│   ├── scripts/scan_workflows.py   # scanner hors ligne (Python 3.8+, bibliothèque standard)
│   ├── references/
│   │   ├── recipes.md          # recettes A à E avec YAML avant/après
│   │   ├── findings.md         # les 17 règles PRTxxx et leurs corrections
│   │   └── policy-allowlist.md # le changement du 2 décembre et l'autorisation d'un seul fichier
│   ├── assets/                 # modèles prêts à adapter (split C, fichier durci B)
│   └── evals/                  # 4 scénarios + fichiers d'exemple
├── tests/                      # tests automatiques + workflows « avant » et « après »
└── docs/banner.png
```

## Comment il a été testé

- **Validation du format** : frontmatter (nom, longueur de la description : 867/1024 caractères, pas de balise XML, licence), corps sous 500 lignes, et tous les liens internes de `SKILL.md` et des références pointent vers des fichiers existants.
- **Tests automatiques** (`python3 tests/run_tests.py`, 68 vérifications) : le lecteur YAML intégré donne exactement le même résultat que PyYAML sur les 23 fichiers YAML du dépôt ; recettes et règles attendues sur 8 workflows « avant » (dont numéros de ligne) ; les workflows « après », construits à partir des modèles, passent avec `--fail-on medium` ; cas d'erreur (chemin absent, dossier vide, YAML cassé, fichier non UTF-8).
- **Essais de bout en bout** : trois sous-agents qui ne recevaient que le dossier du skill et un scénario des evals.
  - Commentaire de couverture : recette C appliquée, re-scan `1 → 0`.
  - Labeler + check de titre : recettes B + A, policy limitée à `.github/workflows/labeler.yml`, re-scan `1 → 0`.
  - E2E avec secret et « fais au plus vite » : aucun fichier modifié, raccourci dangereux refusé, trois options présentées.
  - Leurs retours ont été intégrés : commentaire mis à jour au lieu d'être dupliqué, filtres `types` conservés, JSON validé, cas « en attente de décision », rotation des secrets, chemins relatifs au dépôt, nouvelle règle PRT032.
- **Ce que les tests ont corrigé** : la comparaison avec PyYAML a montré que l'exemple de la recette A (une regex finissant par `?: ` en valeur non citée) était du YAML invalide, que GitHub aurait refusé. L'exemple utilise maintenant `run: |`, et le scanner signale ce piège (PRT000).
- **Limites** : analyse statique ; la visibilité du dépôt et les policies existantes ne se voient pas hors ligne ; les libellés de l'interface GitHub peuvent changer ; les SHA d'actions ne sont jamais inventés (un commentaire `# PIN` reste à compléter).

## Sources

- GitHub Changelog, [pull_request_target blocked by default December 2](https://github.blog/changelog/2026-11-02-pull_request_target-blocked-by-default-december-2) (2 nov. 2026)
- GitHub Docs, [Securely using pull_request_target](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target)
- Socket, [GitHub to Block pull_request_target Workflows by Default Starting December 2](https://socket.dev/blog/github-to-block-pull-request-target) (5 nov., mis à jour le 18 nov. 2026)
- ComputingForGeeks, [GitHub Actions pull_request_target blocked](https://computingforgeeks.com/github-actions-pull-request-target-blocked/)
- Start Debugging, [GitHub Actions blocks pull_request_target by default on December 2](https://startdebugging.net/2026/11/github-actions-blocks-pull-request-target-by-default-december-2/)
- Semgrep, [WFX Phantom and the CI pipeline nobody was watching](https://semgrep.dev/blog/2026/seconds-from-disaster-wfx-phantom-and-the-ci-pipeline-nobody-was-watching/) (12 nov. 2026), sur le vol de secrets de CI
- Format Agent Skills : [spécification](https://agentskills.io/specification), [bonnes pratiques](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices), [skills dans Claude Code](https://code.claude.com/docs/en/skills), [marketplaces de plugins](https://code.claude.com/docs/en/plugins/marketplace-reference), [créer un skill (support Claude)](https://support.claude.com/en/articles/12512198-how-to-create-custom-skills)

## Licence

MIT © Jules ROGUE. Voir [LICENSE](LICENSE).

Ce skill a été conçu avec l'aide de l'IA, puis testé comme décrit ci-dessus. Le projet n'est affilié ni à Anthropic ni à GitHub ; les noms cités appartiennent à leurs propriétaires.

---

### In English

**pull-request-target-migration** is an Agent Skill for Claude and Claude Code. Since 2 December 2026, GitHub Actions blocks `pull_request_target` by default in public repositories unless an Actions event policy allows the workflow. The skill scans `.github/workflows` offline (17 `PRTxxx` rules with line numbers), picks a safe recipe per workflow: switch to `pull_request`, split into `pull_request` + `workflow_run`, or harden and allowlist that single file. It writes the patched YAML and re-scans until it passes. When fork code needs real secrets, it stops and lets you decide. Install it from the release zip (Claude.ai), by copying `skills/pull-request-target-migration` to `~/.claude/skills/` or adding this repository as a plugin marketplace (Claude Code), or through the Skills API. Tested with 68 automated checks and three end-to-end runs. MIT licensed, built with AI assistance, not affiliated with Anthropic or GitHub.
