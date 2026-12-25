<p align="center">
  <a href="README.ja.md">日本語</a> | <a href="README.zh.md">中文</a> | <a href="README.es.md">Español</a> | <a href="README.md">English</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.it.md">Italiano</a> | <a href="README.pt-BR.md">Português (BR)</a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/mcp-tool-shop-org/brand/main/logos/armature/readme.png" alt="armature — you block the shot, the model shoots it" width="820">
</p>

<p align="center">
  <a href="https://github.com/mcp-tool-shop-org/armature/actions/workflows/ci.yml"><img src="https://github.com/mcp-tool-shop-org/armature/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://pypi.org/project/armature-studio/"><img src="https://img.shields.io/pypi/v/armature-studio" alt="PyPI"></a>
  <a href="https://www.npmjs.com/package/@mcptoolshop/armature-studio"><img src="https://img.shields.io/npm/v/%40mcptoolshop/armature-studio" alt="npm"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT License"></a>
  <a href="https://mcp-tool-shop-org.github.io/armature/"><img src="https://img.shields.io/badge/Landing_Page-live-blue" alt="Landing Page"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/mcp-tool-shop-org/armature"><img src="https://api.scorecard.dev/projects/github.com/mcp-tool-shop-org/armature/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://www.bestpractices.dev/en/projects/17830"><img src="https://www.bestpractices.dev/projects/17830/badge" alt="OpenSSF Best Practices"></a>
</p>

# armature

**Vous bloquez la prise de vue. Le modèle la réalise.**

**[Page d’accueil et manuel →](https://mcp-tool-shop-org.github.io/armature/)**

Un modèle vidéo peut produire du mouvement, de la lumière et de la vie que aucun moteur de rendu ne peut reproduire. On ne peut pas savoir *qui est à l’écran et où il se trouve*. Armature fournit exactement cela : un modèle de personnage standard est mis en scène et animé dans Blender sans interface, et le rendu devient une
**séquence de contrôle** par image que le modèle vidéo doit suivre, de sorte qu’une vidéo générée par l’IA puisse présenter un personnage principal persistant dont la position et la pose sont connues à chaque image.

**Armature est une transformation d’image en vidéo avec un fichier GLB au lieu d’une image.** Tout ce qui est spatial est créé, et le modèle y ajoute de la vie. Le résultat est un montage vidéo : film, cinématiques, poses et mouvements de personnages, toute séquence possible. Un jeu n’est qu’un utilisateur de ce montage, et non une limite de l’outil.

Mettez en scène votre personnage dans Blender. Effectuez le rendu de la séquence de contrôle. Laissez le modèle vidéo y ajouter de la vie. La structure provient de la géométrie que vous possédez ; la vie provient du modèle ; l’identité est une chose nommée et versionnée qui est incluse dans l’invite et la pile de références, et non le résultat fortuit d’une image réussie.

```mermaid
flowchart LR
  A["GLB + .pmbank"] --> B["60 Hz IK & Zero-Clip"]
  B --> C["Blender Control Passes"]
  C --> D["Gate ROUTE / PAIR"]
  D --> E["Video Model"]
```

## Installation

```bash
pip install armature-studio
```

```bash
npm install -g @mcptoolshop/armature-studio   # the same command, as a launcher
```

```bash
armature --help
armature check
armature canon --help
armature verify --help
armature weights --help
armature shot measure --help
armature routes --help
armature review --help
armature arachnid --help
armature mocap-gate --help
armature wan22 --help
armature multimorph-mocap --help
armature clip-scan --help
armature pmbank --help
armature procedural --help
```

Le paquet installable est **`armature_core`** : les portes, les solveurs de cadrage et de rotation, le contrat de spécification de la séquence, les calculs des canaux et les générateurs de données. Chacun d’eux est importé sous un simple CPython, ce qui permet de les tester et de les empaqueter sans que Blender soit présent.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**Les scripts de rendu ne sont pas des points d’entrée de la console, et c’est intentionnel.**
`render_turnaround.py`, `stage_render.py` et leurs dérivés s’exécutent dans **l’interpréteur de Blender** : un script de console sur votre Python ne pourrait pas importer `bpy` et échouerait à la première ligne, de sorte que l’inclusion d’un tel script serait une promesse que le paquet ne pourrait pas tenir :

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

Ils restent ici, dans le dépôt, où l’invocation qui fonctionne est celle qui est écrite. `armature_core.blender_scene` est le module unique qui importe `bpy` ; `armature check` le signale comme `needs-blender` plutôt que comme un défaut. `check` indique ce qui est vrai de l’installation à partir de laquelle vous l’avez exécuté, et pas seulement ce qui est importé : il résout également les importations locales à la fonction, de sorte qu’une extraction de code source ou une installation `--no-deps` manquant OpenCV, Pillow ou matplotlib signale `needs-cv2` / `needs-PIL` lignes, affiche `UNRESOLVED:` et se termine avec le code 1, alors qu’auparavant, il affichait « tous les modules résolus » lors d’une installation dont les fonctions de dessin ne pouvaient pas s’exécuter. Une ligne qui échoue affiche le type et le message de l’exception ; `--json` contient les mêmes lignes sous `module_rows`.

Le paquet npm est un **lanceur, et non un port **: la réimplémentation d’un seuil dans un deuxième langage est la façon dont un seuil dérive, il transmet donc les informations au Python qui contient la vérité, et refuse (de manière bruyante, avec un code de sortie non nul, avec la commande qui le corrige) plutôt que d’installer quoi que ce soit en votre nom.

---

## État : la thèse est mesurée au niveau du produit

Fondé le **10 août 2026**. Treize expériences ont été menées à bien et la thèse est passée de l’état « en cours de test » à l’état « mesurée au niveau du produit » : le personnage a dansé à l’écran, animé à partir de son propre squelette et en liberté, un monde créé à la main est maintenu jusqu’à la dernière image sur deux ensembles de données (E12), et **l’identité survit désormais à une couche hébergée et entraînée par des humains, alimentée uniquement par des références créées** (E13) : le tout est jugé par l’œil de la personne qui assure la maintenance. L’audit de la phase de fondation se trouve à l’adresse [docs/audit-first-arc.md](docs/audit-first-arc.md) ; l’approche depuis le 12 août 2026 est un monorepos d’apprentissage : les expériences prouvent les voies, aucune voie n’est canonique par inertie ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| Domaine | Résumé |
|---|---|
| Expériences | **E01–E14 terminées** (E05 retirées sur la base d’une prémisse erronée) : arc de contrôle, réparation du squelette, première séquence animée, monde en liberté, verrouillage de l’identité composée et LoRA comparaison. |
| Voies | **Trois voies mesurées** : **pilotée** (mise en pause, licence claire), **libre** (6.0 / base de référence uni_pc + LoRA levier) et **composée** (graduée par E13, divulguée dans les spécifications). |
| Dépenses | 22 tests initiaux à 4 crédits chacun ; E08–E12 ont entraîné **0 crédit** (facturation à l’heure d’utilisation du GPU) ; E13 dépensé dans le cadre de 424 à 844 crédits partenaires ; E14 a entraîné **0 crédit partenaire**. |
| Carte des licences | Chaque dépendance adoptée contient un **document de licence récupéré** (NON VÉRIFIÉ = NON) ; les niveaux tiers ajoutent une **divulgation par voie** (décision du responsable de la maintenance, 2026-08-12). |
| Barrières de dépenses | La **barrière CANON** refuse les soumissions payantes dont le sujet ne peut pas être mis en correspondance avec un canon lisible par une machine, et ce, **avant** la création du répertoire de sortie. |
| Tests | Dernière base de référence complète mesurée (`v0.6.2`, 2026-12-19) : **8631 tests réussis** (`78` ignorés, `83.01%` de couverture de code sur `tools/`) ; CI applique `>=80%` sur Python `3.13` et `-O`. |
| État | **v0.12.0** (cible du manifeste, balise en attente ; `v0.11.0` est la dernière balise git) : CLI à 19 sous-commandes ciblant 60 modules `SURFACE` (`59` CPython + `blender_scene`). |

- **Détails des expériences :** arc de contrôle (`E01–E06`), réparation de la structure + approbation du squelette (`E07`), **première séquence peinte** (`E08`), base de référence de la chaîne propre (`E09`), optimisation de la trajectoire (`E10`), échec critique sans contrôle (`E11`), **monde en libre parcours** à 6.0 / `uni_pc` (`E12`), verrouillage de l’identité de la **trajectoire composée** (`E13`, déplacée, arrêtée à zéro, réparée, réarmée, exécutée et fermée dans une même date ; les paramètres de référence guident les mondes décidés par le modèle), et **test comparatif de la scène LoRA** (`E14` : les deux styles LoRAs sont liés aux poids dérivés ; la figure est maintenue sur `technically_color` et échoue sur la paire photoréaliste ; le gagnant obtient un niveau de fichier servi non résolvable et une obligation de crédit).
- **Détails des trajectoires :** **trajectoire pilotée** (les éléments rendus par la structure AAPose → Animer ; prouvée au niveau de la séquence, mise en pause, licence validée pour la reprise), **trajectoire libre** (point de départ créé en GLB → niveau de la caméra à 6.0 / `uni_pc` ; l’identité est maintenue sans ancrage, le monde maintenu repose sur deux points de départ, la scène LoRA est mesurée en E14), **trajectoire composée** (références créées dans une couche de verrouillage d’identité hébergée — identité verrouillée, cinématographie décidée par le modèle avec des mondes guidés par des références ; note de divulgation dans les spécifications).
- **Détails de la porte CANON :** vérifie les deux directions (l’invite couvre le canon ; tout ce qui se trouve dans l’invite *est* canon), en traitant un occupant nul comme un **trou plutôt qu’une absence**, à l’intérieur de chacun des sept constructeurs de charge utile. `--no-canon` sur un sujet qui *possède* un canon est refusé ; chaque exécution affiche `[canon] ARMED: <subject>` ou `[canon] UNGATED: <subject> — <census row reason>` et enregistre le verdict sous `gates.CANON`.
- **Détails des tests :** `8631` est en hausse par rapport à `8602` à `v0.6.0` après l’ajout de `v0.6.1` `fuzz/` tests de corpus et de `v0.6.2` `verify.py`, de tests multiplateformes `curl` et de tests de parité de l’interface principale. Les suites post-`v0.6.2` (`external_rig`, `creature_arc`, `rig_audit`, `pose_check`, `grasp`, `mocap_*`, `arachnid_mocap`, `multimorph_mocap`, `wan22_local_driver`, `review_desk`, tests de collision du sprint 91 et `procedural`) sont remesurées par CI / vérification sérielle avant l’étiquetage `v0.12.0` ; les actifs locaux de la structure sont omis de manière visible.
- **Détails de l’état :** ajoute Arc 0 + Arc 1, distillation de mouvement procédurale symbolique `SO(3)` et `CUBICSPLINE`, compilateur (`procedural`), suite de collision GLB à zéro clip du sprint 91, locomotion multi-morph/arachnide/humanoïde et portes de capture de mouvement, pilote Wan 2.2 local et OpenSSF `#17830` / `80%`, augmentation de la couverture CI. Pas 1.0.0 : `filled` et `shotdiag.py`, l’étalonnage visuel reste ouvert. Voir ci-dessous, [CHANGELOG.md](CHANGELOG.md) et [docs/tools.md](docs/tools.md).

### Capacités actuelles (cible du manifeste `v0.12.0`)

- **Distillation procédurale de l’IA et de la capture de mouvement, et compilation `CUBICSPLINE` (Arc 0 + Arc 1) :** téléchargement/pré-inférence du back-end de capture de mouvement (licence `Gate PROCEDURAL`), moyenne de Fréchet géodésique `SO(3)` + distillation symbolique du mouvement en phase partagée/cubique d’Hermite adaptative/ressort-amortisseur (`ProceduralMotionSpec`), réglage immuable des paramètres symboliques (`tune`), et compilation glTF 2.0 Annexe C `CUBICSPLINE` + `v0x0086` `.pmbank` (`procedural` / `armature procedural {license-check,fit,verify,tune,compile}`).
- **Simulation de collisions et de vêtements (Sprint 91) :** scanner d’intersection de triangles de maillage déformé pour toutes les parties (`glb_clip_scanner` / `armature clip-scan`, Porte `CLIP_SCAN`), drapé purifié à 24 os pour manteau/boucle/pli + `enforce_zero_clip_coat_over_legs` (`garment_sim`), et `100%` épaulière/brassard rigide couplé `SO(3)xR^3` IK de poignet HEMA (`self_collision_ik`).
- **Multi-morphologie et locomotion d’arachnide :** codecs pour quadrupède/serpent/bipède ailé `.pmbank` (`1,280 B` / `1,184 B` / `1,408 B`), suivi cinématique vidéo de silhouette, compilateurs de rig de double contour géodésique (`FACET-DOGFOOD-04..07`), synthétiseurs multi-clips à 60 Hz avec Hard-IK + auditeur de maillage déformé LBS (`multimorph_mocap`, Porte `MULTIMORPH_MOCAP`), et capture de mouvement d’arachnide à 8 pattes + `ARACHNID_PMBANK_v1` (`1,052 B`) + IK de griffe radiale à 6 portes (`arachnid_mocap`, Porte `ARACHNID_MOCAP`).
- **Capture de mouvement humanoïde, audit et « baking » de rig :** solveur de pied inversé à 3 rochers et stabilisation vestibulo-oculaire de la tête (`foot_head_stabilizer`), Porte `MOCAP_QUALITY` + distillateur d’ensemble multi-cycle `.pmbank` (`mocap_quality_gate`), évaluation de rig de personnage multi-back-end (`rig_audit`), test de contrainte de déformation LBS FK (`pose_check`), prise cylindrique à cinq doigts en forme fermée pour arme (`grasp`, `grasp_gltf`, Porte `GRASP`), C2 `SO(3)` flux / 60 Hz multi-clips glTF « baking » / `1,584 B` Troje `K=8` `.pmbank` mathématiques procédurales (`so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`), retargeting hybride UE5 / `SOMA77` vidéo (`mocap_glb_retarget`, `mocap_retarget`), ingestion de rig GLB externe (`external_rig`), et C1 arcs de mouvement de créature/navire (`creature_arc`).
- **Outils et hygiène d’ingénierie pour studio local :** pilote local Split-Expert pure-stdlib Wan 2.2 A14B (`wan22_local_driver`), poste de révision localhost MP4 avec comparaison A/B synchronisée et `B` signets d’image (`review_desk`), inspecteur/vérificateur unifié à 7 formats `.pmbank` (`pmbank_inspect` / `armature pmbank`, Porte `PMBANK`), multiplateforme `curl` + stdlib `verify.py`, OpenSSF `#17830`, `80%` seuil de couverture CI, `fuzz/` corpus et CLI à 19 sous-commandes ciblant 60 modules `SURFACE` (`59` CPython + `blender_scene`).

### Ce qui est mesuré (l’arc actuel)

- **La cohérence de l’identité est maintenue** — elle est assurée (E08 : l’image du visage est reconnaissable comme celle du jumeau tout au long de la séquence) *et*
non contrainte (E11, séquence 1 : chaque élément est présent jusqu’à la dernière image, sans référence, sans vision par clips,
sans signal de contrôle). L’œil de la personne qui supervise est le juge ultime pour les deux.
- **La caméra obéit à un contrôle explicite sur un seul pixel** sur les paramètres de la caméra (E11, séquence 3) —
et effectue un mouvement non commandé sans cela (E11, séquence 1).
- **La densité influence le signal, pas la performance** (E10) — le rééchantillonnage lisse les étapes de 41 %,
la performance de 8,6 %; malgré cela, l’œil décide : plus d’images par seconde donnent un meilleur résultat.
- **Une ligne de licence n’est pas une revendication de câblage** (E11, séquence 2) — un modèle Apache mappé et un graphique qui
ne l’a jamais chargé ont produit 65 images de bruit à chaque image où le signal est vert. La paire de signaux existe maintenant.
- **La composition de la scène est volatile** (E10 / E11) — un texte identique recompose le monde
entièrement à travers les différentes versions. **Une revendication de scène nécessite deux versions avant de devenir une propriété.**
- **Un monde cohérent est maintenu** (E12) — une pièce réelle dans l’image de départ est présente jusqu’à la dernière image
dans deux versions sur les paramètres de la caméra, une seule variable est attribuée à l’image de départ par différence de champ.
La même version a créé un espace vide de prévisualisation qui a maintenu cet espace (E11, séquence 3) : les mondes sont créés, puis maintenus.
- **Le catalogue 6.0 / uni_pc est la base des paramètres de la caméra** (E12) — la base
3.5 / euler héritée a chuté à son propre niveau : dans les paramètres du catalogue, les mêmes versions qui ont perdu une
partie et en ont fait pousser une autre maintiennent la figure à f80. Le coût est défini — une adhérence plus forte a poussé
la **clause d’identité non limitée** sur l’ensemble, avec une seule version parmi deux ; l’invite axée sur le sujet est le levier privilégié.
- **L’identité survit à une version hébergée alimentée uniquement par des références créées** (E13) — sur wan2.7,
la référence vers la vidéo, les deux bras, les deux versions, l’interprète stylisé en bois est apparu
à travers un modèle entraîné par un humain, en tant que le même personnage, tel que perçu par la personne qui supervise. Trois prédictions aveugles
sur deux sessions ont prévu que la version écrase la structure non humaine ; aucune n’était correcte —
le pessimisme unilatéral concernant ces modèles est désormais consigné en tant que doctrine d’étalonnage.
- **Les références de base guident les mondes décidés par le modèle et dominent le chaos des versions dans cette version**
(E13) — les plaques grises ont donné naissance à un studio gris, un clip de bar chaleureux a donné naissance à un intérieur chaleureux, et les deux
versions par bras étaient d’accord. L’attribution du mécanisme (débordement de la plaque par rapport à la valeur par défaut du studio) est honnêtement
ouverte à quatre générations ; une revendication de qualité de propriété est appliquée dans le cadre de la loi des deux versions dans une suite
prévue.
- **Une VIDÉO construite atteint les sockets VIDÉO** (E13) — il n’existe pas de chemin de téléchargement pour les clips, mais
81 images créées ont été assemblées dans le graphique (`CreateVideo`) et acceptées dans un socket de vidéo de référence. Chaque entrée de type VIDÉO sur la plateforme est, en principe, accessible à partir des images créées.

### Ce qui n’est pas

- **Bras et mains en mouvement.** Échec persistant à f80 sur les deux versions et les deux paramètres (E12).
Le levier est réorienté vers une **présentation d’abord** — positionnement du poignet et de la caméra, à partir du
propre diagnostic de la personne qui supervise sur le fichier GLB (la griffe est un artefact de projection, pas un dommage au maillage) —
avec une chirurgie du maillage comme solution de secours, jamais comme première étape.
- **La revendication de la caméra sur les mondes photographiques.** 0/81 détections d’horizon sur les quatre clips E12
indiquent qu’un détecteur recherche une couture que ce monde n’a pas — enregistré en aveugle avant la soumission, jamais converti en un résultat de caméra. Un **instrument de caméra sans couture** est dû
avant qu’un nombre de caméra ne soit lu sur une pièce réelle.
- **La bibliothèque de narration** (consultez #7) : points de terminaison, invites par segment, conditionnement de la zone temporelle de la vidéo, intégrations de caméra — adoptées, sous licence si nécessaire, non testées.

Une réponse négative reste un succès total ici — l’échec de E11 a permis d’obtenir trois signaux, deux lois et
la forme exacte du prochain travail, et la feuille de route l’a dit avant que des preuves n’apparaissent.

## Comment ce dépôt fonctionne

- [docs/engineering-rules.md](docs/engineering-rules.md) — les règles d’ingénierie que le code applique (la porte de licence,
les crédits limités, les signaux qui augmentent plutôt qu’ils n’affirment, et le jugement de l’identité visuelle).
- [docs/ROADMAP.md](docs/ROADMAP.md) — l’ensemble de la construction, session par session, avec les points de basculement définis à l’avance.
- `docs/experiments/` — chaque modification non triviale est exécutée en tant qu’expérience numérotée :
**spécification avant le travail → rapport après → décision finale de l’expert.**
- `docs/license-map.md` — la carte vérifiée de l’utilisation commerciale. Rien n’entre dans le pipeline sans
un document de licence récupéré.

La méthode est héritée de [facet](https://github.com/mcp-tool-shop-org/facet), où elle a été payée : lors de la session de fondation de facet, six revendications héritées ont été falsifiées, chacune en quelques minutes, car chacune était à côté d’un code exécutable. armature est en aval de facet — facet découpe et peint la figure ; armature la met en scène et la fait jouer.

## Pour l’exécuter

`armature_core` s’installe à partir de PyPI (ci-dessus) ; le **registre des expériences et les instruments de rendu** sont ce dépôt, cloné et exécuté — pas de service, pas de démon. Chaque instrument est
invoqué directement :

```bash
# The 58 CPython instruments: measurement, sheets, payload builders
python tools/<name>.py --help
# The 22 Blender-reaching instruments (stage_render, rig_* tools, 3D renderers):
# headless only; `python tools/<name>.py` on the 21 `bpy` scripts fails with
# `No module named 'bpy'`
blender -b -P tools/<name>.py -- <args>
# Cross-platform (Linux/macOS/Windows): tests, -O leg, package clean rooms, site build
python verify.py
# Windows PowerShell 7.4+ equivalent
pwsh -NoProfile -File .\verify.ps1
```

Chaque outil, en fonction de la façon dont il s’exécute, avec sa propre description en une seule ligne : [docs/tools.md](docs/tools.md)
(généré à partir des docstrings de tous les 80 instruments de niveau supérieur, 25 décembre 2026 ; antérieur aux modules de bibliothèque Sprint 86–91 `armature_core`).

### Lecture d’un arrêt

Chaque instrument CPython renvoie **0** lorsqu’il effectue l’action prévue, **2** en cas de refus délibéré (une porte est fermée, une condition préalable échoue, une requête est refusée) et **1** en cas de plantage. Un refus ou un plantage affiche exactement une ligne du format `<TOOL>_HALT {json}` dont l’enregistrement contient six clés : `tool`, `outcome`, `gate`, `error`, `message`, `evidence`, où `outcome` est l’une des trois phrases (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `ÉCHEC — message d’erreur non géré`), `` est le texte propre au refus, et `evidence.clause` est le mot lisible par machine sur lequel un appelant se base ; le vocabulaire des clauses est conservé par la suite (`tests/test_refusal_clauses.py`). Le succès est un indicateur que l’outil obtient grâce à un effet (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), et non pas seulement grâce au code de sortie — `blender -b -P` renvoie 0 lorsqu’une exception d’un script se propage, ce qui explique pourquoi les outils côté Blender affichent la même ligne d’arrêt via un gestionnaire local et cinq des outils de rigging affichent également une ligne `halt.json` à côté des résultats qu’ils n’ont pas produits. La seule implémentation du contrat CPython est `armature_core.parts.run_tool_main` ; sa docstring est la spécification. L’enregistrement est affiché en JSON strict, le texte propre à l’outil étant conservé tel quel ; lorsque l’encodage du terminal ne peut pas afficher un caractère, la ligne utilise une séquence d’échappement `\uXXXX` pour ce caractère au lieu d’échouer, et le code de sortie n’est pas affecté dans les deux cas.

Trois familles de refus sont apparues avec la phase C (2026-09-06) et affichent le même message partout :

- **Un outil qui écrirait sur les artefacts d’une exécution précédente** — le graphe et l’enregistrement d’une compilation, les images d’un rendu — refuse avec la clause `output_already_exists` et les nomme (une compilation nomme les deux fichiers et les deux hachages) ; `--overwrite` les remplace, et l’enregistrement de succès contient alors `out_dir_pre_existed` et `overwrote`. Le seul générateur qui se trouve sous `out_dir_not_empty` de Gate CANON refuse un `--out` non vide une porte plus tôt et n’utilise aucun indicateur.
- **Un outil qui attend** — un encodage, un décodage, un rendu, un téléchargement — affiche une ligne de progression en minuscules sur stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, avant et après l’attente (et par élément lorsque le travail est quantifiable) ; stdout affiche toujours uniquement la ligne de succès ou d’arrêt. Chaque sous-processus contient une limite dérivée du travail, et une limite qui est atteinte est un refus par nom (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) qui nomme le travail partiel sur le disque et ne réessaie jamais — sur le chemin payant, une nouvelle tentative consomme des crédits qui n’ont pas de compensation.
- **Une porte qui se déclenche après l’existence du répertoire de sortie** l’indique : le refus nomme le répertoire, indique qu’il contient un travail partiel et qu’il ne s’agit pas d’un résultat, et indique la prochaine étape prise en charge.

### Exécution de la suite

```bash
# Windows, from the repo root on the repo venv — never the system Python
.venv\Scripts\python.exe -m pytest -q
# Linux / macOS
.venv/bin/python -m pytest -q
```

### Leviers d’environnement facultatifs

| Variable | Objectif | Valeur par défaut / Solution de repli |
|---|---|---|
| `PYTHONPATH` / `ARMATURE_RECORD_INDEX` | Copie de travail du frère `record-index` importée par les tests d’index | Non défini (les tests d’index sont ignorés par nom) |
| `ARMATURE_BLENDER` | Exécutable Blender utilisé par les environnements de test qui pilotent Blender | Non défini (les tests Blender sont ignorés de manière visible) |
| `ARMATURE_GIT` | Exécutable `git` appelé par le test d’empaquetage | Système `git` sur `PATH` |
| `ARMATURE_FFMPEG` | Remplacement du binaire FFmpeg pour `tools/encode_control.py` et `wan22_local_driver.py` | Avant `imageio-ffmpeg` et `PATH` |
| `ARMATURE_TWIN_PROMPT_JSON` | JSON à double invite de la facette E33 lu par `build_animate_payload.identity_clause` | `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json` |
| `ARMATURE_E09_PROVENANCE` | Chemin du montage `render_provenance.json` de prévisualisation E09 | `outputs/E09/b2-a3-render-lifted/render_provenance.json` |
| `ARMATURE_WARDEN_GLB` | GLB multi-clip de héros stocké pour `tests/test_collision_aware_glb.py` | Non défini (les tests d’intégration sont ignorés) |
| `ARMATURE_CURL_BIN` | Remplacement de l’exécutable natif `curl` dans `tools/fetch_run.py` | `curl.exe` sur Windows, `curl` sur POSIX |
| `ARMATURE_PYTHON` | Remplacement de l’exécutable Python pour `npm/bin/armature.mjs` et `tools/render_performer.py` | `<repo>/.venv`, puis `sys.executable` |
| `ARMATURE_FONT_DIR` | Répertoires de polices supplémentaires séparés par `os.pathsep`, recherchés dans `tools/sheet_compose.py` | Recherchés avant les répertoires de polices de la plateforme |
| `ARMATURE_INDEX_DB` | Remplacement du chemin d’index SQLite dans `tools/armature_index.py` | `docs/index/armature.db` |

La recette exacte de CI est le travail `python-tests` dans `.github/workflows/ci.yml` ; `verify.py` (multiplateforme) et `verify.ps1` (Windows PowerShell 7.4+) exécutent la même suite deux fois (une fois sous `-O`), puis compilent le package et l’installent dans deux environnements propres (wheel et sdist).

Le bloc `ceiling` d’une spécification de base contient les nombres qui définissent les limites : `submissions`, la division par bras ou par vague, `counted_in`, `note`. L’historique des corrections qui les sous-tend se trouve à l’adresse [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (déplacé là à partir de huit copies identiques dans la spécification le 2026-09-06 ; `specs/*.json` est passé de 80 321 à 45 585 octets).

| Temps d’exécution | Exigence |
|---|---|
| Plateforme | Windows 11 sur le rig (Omen 45L, RTX 5090). Les tests hermétiques s’exécutent également sur `ubuntu-latest` dans CI ; les tests dépendants de Blender sont **ignorés de manière visible** lorsque Blender est absent au lieu de se terminer silencieusement. |
| Python | `>=3.11,<3.15` par métadonnées de package ; CI exécute `3.11` et `3.13`, l’environnement virtuel du rig exécute `3.14`. Les dépendances d’exécution sont installées via `pip install armature-studio` ; les outils de développement/test via `pip install -e ".[dev]"`. |
| Blender | 5.2, uniquement en mode sans tête. Une session GUI en direct produit des artefacts sans paramètres enregistrés, et une recette qui ne reproduit pas sa sortie n’est pas une recette. |
| Nœud | le lanceur `armature` (`npm/`) est testé sur les versions 18 et 22 dans CI ; le site sous `site/` est compilé sur la version 22. |
| Génération | s’exécute sur Comfy Cloud et est soumis par l’opérateur ; le rendu et la mesure s’exécutent localement. |

- **Dépendances Python :** `pip install armature-studio` installe `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy` et `pygltflib` — les dépendances d’exécution que le code importe réellement (déclarées depuis la phase de santé 3 ; une installation propre importait auparavant `armature_core` et échouait lors de son premier appel de dessin).
- **Extras de développement (`pip install -e ".[dev]"`) :** ajoute `pytest`, `opencv-python-headless==5.0.0.93` et `matplotlib==3.11.2` fixés pour les tests de pose-raster stables en termes d’octets, `build>=1.5,<2`, `requests>=2.32,<3`, `coverage>=7.6,<8`, `pip-audit>=2.7,<3` et `setuptools>=83.0.0,<85`.

Les chemins absolus du rig sont intégrés à de nombreux outils et documents ; ce ne sont pas des secrets, mais cela signifie que la plupart des instruments ne fonctionneront pas sans modification sur une autre machine.

## Règles générales qui façonnent tout ici

**Aucun modèle non commercial, jamais, y compris dans les expériences.** CC-BY-NC, les licences uniquement à des fins de recherche et académiques sont purement et simplement interdites. Une conclusion tirée sur un modèle interdit est une conclusion qui doit être rejetée, elle ne commence donc jamais.

**Les métriques sont des éléments de diagnostic ; c’est le responsable de la maintenance qui juge.** Que le personnage affiché à l’écran soit bien le même personnage que celui défini dans le canon, et qu’aucune métrique ne s’en approche. Chaque expérience de génération crée une feuille de données **contrôle | sortie | référence | provenance** avant qu’un seul chiffre ne soit mentionné.

**Les crédits cloud sont limités avant d’être utilisés.** Les crédits utilisés ne peuvent pas être annulés, donc chaque spécification indique sa limite par branche à l’avance.

**Les itinéraires indiquent ce qui les accompagne** (décision du responsable de la maintenance, 2026-08-12). Tout itinéraire passant par une couche tierce documente l’utilisation des données et la politique de formation de ses fournisseurs, ses obligations de divulgation de contenu IA et sa politique de filigrane, le tout basé sur les documents récupérés dans le plan de licence. Les itinéraires entièrement locaux indiquent que rien n’est envoyé à l’extérieur. Un itinéraire sans sa note de divulgation est incomplet ; la première application utilise la spécification E13.

## Modèle de confiance et de menace

La politique complète est [SECURITY.md](SECURITY.md), mesurée par rapport à l’arborescence plutôt que simplement affirmée.
La version abrégée :

- **Données utilisées** : maillages, rendus, vidéos, images et fichiers JSON sur le disque local, aux chemins que vous spécifiez dans la ligne de commande, ainsi que `docs/index/armature.db`, un index SQLite *dérivé* de ce dépôt. Les ressources canoniques sont consommées en lecture seule à partir des arborescences sœurs et ne sont jamais écrites.
- **Données NON utilisées** : aucun identifiant de quelque nature que ce soit n’est stocké dans ce dépôt : aucun n’est stocké dans les fichiers suivis, et une analyse de chaque fichier suivi pour détecter les clés, les jetons, les blocs de clés privées et les affectations de secrets en ligne préfixés par le fournisseur ne donne aucun résultat. Lorsque vous activez explicitement le téléchargement/la soumission en direct (`build_uploads_payload.py` / `build_submit_payload.py --live`), votre `COMFY_CLOUD_API_KEY` est lu à partir de l’environnement et transmis à `curl -K -` (`curl.exe` sous Windows, `curl` sous POSIX) uniquement via stdin (jamais argv, jamais écrit sur le disque). **Aucune télémétrie, analyse ou comptage d’utilisation** n’est collectée ou envoyée ; il n’y a pas de possibilité de désactivation, car il n’y a rien à désactiver.
- **Échange de données réseau** : aucune bibliothèque réseau tierce n’est importée nulle part dans `tools/` (`tests/test_packaging.py:34` contient une seule exception, `import requests.utils` pour `NETRC_FILES`, sans aucun appel réseau). Quatre outils d’itinéraire cloud exécutent des commandes vers des éléments natifs `curl` (`curl.exe` sous Windows, `curl` sous POSIX) uniquement via HTTPS lorsqu’ils sont activés (`fetch_run.py`, `fetch_t2v_run.py`, `build_uploads_payload.py` et `build_submit_payload.py --live`) ; `build_routes_payload.py` délègue ces tâches à ces outils sans créer de chemin réseau distinct. Deux modules de studio locaux optionnels (`review_desk.py` et `wan22_local_driver.py`) utilisent la bibliothèque HTTP standard de Python, liée par défaut à `127.0.0.1` lorsqu’ils sont explicitement activés par l’opérateur. Aucun autre élément ici n’effectue d’appel réseau.
- **Autorisations** : autorisations utilisateur standard. Aucune élévation, aucune installation de service, aucun écriture dans le registre ou les paramètres système.
- **Les aspects délicats, divulgués plutôt que dissimulés** : les opérations sur les fichiers ne sont pas exécutées dans un environnement isolé ; un outil écrit là où ses arguments l’indiquent. Les échecs inattendus affichent une trace d’exécution brute. Les refus délibérés ne l’affichent pas : chaque porte déclenche une erreur typée qui contient la mesure qui l’a déclenchée, et **aucune d’entre elles n’est une `assert`** ; la suite s’exécute une deuxième fois sous `-O` dans l’environnement CI pour prouver qu’elles continuent de se déclencher.
- **État de prise en charge** : `main` est le seul état pris en charge. Des versions étiquetées existent (`v0.12.0` est la cible actuelle du manifeste, en attendant la création d’une étiquette ; `v0.11.0` est la dernière étiquette Git créée) ; il n’y a pas de politique de rétroportage et pas de SLA.

**Gouvernance et communauté.** [GOVERNANCE.md](GOVERNANCE.md) documente l’autorité du responsable de la maintenance, la signature des versions et la carte des preuves des OpenSSF meilleures pratiques (`projects/17830`) / OSPS. [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) adopte le Contributor Covenant v2.1.

**Porte de validation.** [SHIP_GATE.md](SHIP_GATE.md) contient les portes strictes A à D telles qu’elles sont réellement définies, chaque ligne étant soit vérifiée avec ses preuves, soit ignorée avec la raison de cette décision. Tous les éléments d’identité de la porte souple sont vérifiés.

## Licence

MIT : voir [LICENSE](LICENSE). La licence de tout *modèle* utilisé via cet outil est une question distincte, suivie dans `docs/license-map.md`.
