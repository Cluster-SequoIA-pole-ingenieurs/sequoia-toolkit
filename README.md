# sequoia-toolkit

Boîte à outils réutilisable de l'équipe ingénierie du
[Cluster SequoIA](https://cluster-sequoia.univ-rennes.fr/) : un seul paquet
pour ne plus réécrire, projet après projet, les mêmes scripts de job (Slurm ou PBS), la même
gestion de configuration ou les mêmes utilitaires de données.

## Installation

```bash
# Installation de base (légère : seule dépendance, pyyaml)
pip install "sequoia-toolkit @ git+https://github.com/Cluster-SequoIA-pole-ingenieurs/sequoia-toolkit.git"

# Version figée (recommandé dans un projet de recherche, pour la reproductibilité)
pip install "sequoia-toolkit @ git+https://github.com/Cluster-SequoIA-pole-ingenieurs/sequoia-toolkit.git@v0.2.0"

# Avec les dépendances optionnelles d'un domaine
pip install "sequoia-toolkit[tracking] @ git+https://github.com/Cluster-SequoIA-pole-ingenieurs/sequoia-toolkit.git"
```

| Extra | Apporte | Pour qui |
|---|---|---|
| *(aucun)* | `core`, `hpc`, `data`, `ml` avec backend de logging simple | tout le monde |
| `tracking` | mlflow | projets qui suivent leurs expériences dans mlflow |
| `gpu` | (à définir, ex. torch) | entraînement sur GPU |
| `object-storage` | (à définir, ex. boto3) | stockage S3-compatible |
| `all` | tout ce qui précède | postes de développement |

## Ce qu'il y a dedans

| Module | Pour faire quoi | Fonctions principales |
|---|---|---|
| `sequoia_toolkit.core` | Socle commun | `get_logger`, `load_settings`, `retry`, `timeit`, `SequoiaError` |
| `sequoia_toolkit.hpc` | Jobs **Slurm et PBS** (Pro/OpenPBS, Torque) | `JobSpec`, `submit_job`, `wait_for_job`, `get_job_status`, `cancel_job`, `current_job` |
| `sequoia_toolkit.ml` | Suivi d'expériences | `start_run` |
| `sequoia_toolkit.data` | Données sur le cluster | `resolve_data_paths`, `verify_checksum`, `atomic_write` |

## En 20 lignes

```python
from sequoia_toolkit.core import get_logger, load_settings
from sequoia_toolkit.data import resolve_data_paths
from sequoia_toolkit.hpc import JobSpec, submit_job, wait_for_job
from sequoia_toolkit.ml import start_run

log = get_logger(__name__)
settings = load_settings()  # ./sequoia.yaml + variables SEQUOIA_*
paths = resolve_data_paths("mon-projet")  # scratch / work / home

# Même code sous Slurm et sous PBS : l'ordonnanceur est détecté automatiquement.
job_id = submit_job(
    JobSpec(
        job_name="entrainement",
        command="python train.py",
        queue="gpu",
        gpus=1,
        memory="32G",
        time_limit="04:00:00",
    )
)
log.info("Statut : %s", wait_for_job(job_id).value)

with start_run("baseline") as run:  # dans train.py
    run.log_param("lr", 1e-3)
    run.log_metric("val_accuracy", 0.87, step=10)
```

## En ligne de commande : un seul fichier de job pour Slurm et PBS

Plus besoin de maintenir un `.sbatch` et un `.pbs` : un `job.yaml` suffit
(modèle commenté : [`examples/job.yaml`](examples/job.yaml)).

```bash
sequoia-job detect                                  # slurm, pbs ou torque
sequoia-job render job.yaml                         # voir le script généré
sequoia-job --scheduler pbs render job.yaml         # ... pour un autre cluster
sequoia-job submit job.yaml --set gpus=2 --wait --timeout 3600
sequoia-job status <id>
sequoia-job cancel <id>
```

Correspondance détaillée des options et des états entre ordonnanceurs,
limites connues : [docs/hpc.md](docs/hpc.md).

Exemple Python complet et commenté : [`examples/entrainement.py`](examples/entrainement.py).
Configuration d'exemple : [`sequoia.yaml.example`](sequoia.yaml.example).

## ⚠️ À adapter selon l'infrastructure utilisée

- Noms des variables d'environnement de stockage (`SCRATCH`, `WORK`) utilisées
  par `resolve_data_paths` : conventions HPC courantes, pas forcément celles du cluster.
- Ordonnanceur(s) réellement utilisé(s) sur chaque cluster visé, et variante PBS (Pro/OpenPBS ou Torque).
- Noms des files/partitions et des modules à renseigner dans les `JobSpec` (aucune valeur imposée par défaut).
- Premier passage des tests d'intégration sur une machine PBS : `pytest -m integration --no-cov`.

---

## Agents IA : Compétences (Skills)

Les **skills** (compétences IA) de ce dépôt sont des fichiers `SKILL.md`
standardisés ([Agent Skills spec](https://agentskills.io/specification)) que
les agents IA chargent à la demande — sans surcharger le contexte permanent.

Ils sont **indépendants de tout agent** : le même `SKILL.md` fonctionne avec
Pi, Claude Code, ou tout autre agent compatible. Chaque fichier ne contient
que des instructions en Markdown, aucun code ni dépendance.

Voir [`skills/`](skills/) pour les fichiers sources et le guide complet
d'installation (Pi + ILaaS), utilisation et ajout de nouveaux skills dans
[`skills/README.md`](skills/README.md).

## Gestion de projet — Documents de suivi

Les projets de soutien d'ingénierie SequoIA s'accompagnent de documents de
cadrage et de suivi tout au long de la relation. Chaque phase dispose d'un
template générique (`templates/project-management/`) et d'exemples préremplis
(`examples/project-management/`).

### Phases

| Phase | Template | Exemples | Description |
|---|---|---|---|
| **Sélection** | [Synthèse BurEx](templates/project-management/selection-summary.md) | *(à venir)* | Vue des demandes de la session : enjeux, impact, scores, ressources, historique des soutiens et arbitrages du BurEx |
| **Lancement** | `templates/project-management/kickoff.md` | `#44_EoS-FM/` · `#46_WEIRDEX/` | Réunion de cadrage : identification, périmètre, livrables, prérequis, politique IA, organisation, calendrier, suivi et pérennité post-soutien |
| **Suivi** | `templates/project-management/follow-up.md` | *(à venir)* | Points réguliers d'avancement : état des livrables, actions ouvertes, risques, ajustements de planning et de périmètre |
| **Clôture** | `templates/project-management/closure.md` | *(à venir)* | Bilan de la tranche : livrables validés, documentation, transfert, retour d'expérience et perspectives de poursuite |

### Mode d'emploi

- **Sélection** : préparer une ligne par demande à partir des évaluations du
pôle, faire relire la synthèse, puis consigner les décisions du BurEx.
- **Kick-off** : préremplir le template à partir de la demande EasyChair,
modifier collectivement pendant la réunion, finaliser ensuite et valider le
cadrage en section 8. Les actions identifiées sont reportées dans l'outil de suivi choisi.
- **Suivi** : utiliser le template pour consigner l'avancement à chaque point
régulier ; lever ou mettre à jour les actions de la section correspondante.
- **Clôture** : compiler un bilan complet des livrables, du transfert et du
retour d'expérience ; documenter les perspectives d'une éventuelle seconde
tranche.

Voir [`templates/project-management/`](templates/project-management/) et
[`examples/project-management/`](examples/project-management/) pour les
fichiers.


## Démarrer un nouveau projet d’ingénierie

Utilisez le [modèle SequoIA project-starter](https://github.com/Cluster-SequoIA-pole-ingenieurs/project-starter) pour initialiser un projet Python. Son guide décrit l’installation, les vérifications locales et la configuration de la CI sur GitHub ou GitLab.

## Contribuer

Ajouter une fonctionnalité = ajouter un fichier dans le bon sous-module.
Procédure en 5 étapes dans [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

[EUPL-1.2](LICENSE) — European Union Public Licence, version 1.2.
