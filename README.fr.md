<p align="center">
  <a href="README.ja.md">日本語</a> | <a href="README.zh.md">中文</a> | <a href="README.es.md">Español</a> | <a href="README.md">English</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.it.md">Italiano</a> | <a href="README.pt-BR.md">Português (BR)</a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/mcp-tool-shop-org/brand/main/logos/armature/readme.png" alt="armature — you block the shot, the model shoots it" width="820">
</p>

<p align="center">
  <a href="https://github.com/mcp-tool-shop-org/armature/actions/workflows/ci.yml"><img src="https://github.com/mcp-tool-shop-org/armature/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT License"></a>
  <a href="https://mcp-tool-shop-org.github.io/armature/"><img src="https://img.shields.io/badge/Landing_Page-live-blue" alt="Landing Page"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/mcp-tool-shop-org/armature"><img src="https://api.scorecard.dev/projects/github.com/mcp-tool-shop-org/armature/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://www.bestpractices.dev/en/projects/17830"><img src="https://www.bestpractices.dev/projects/17830/badge" alt="OpenSSF Best Practices"></a>
</p>

# armature

**Vous bloquez le tir. Le modèle effectue le tir.**

**[Page d’accueil et manuel →](https://mcp-tool-shop-org.github.io/armature/)**

Un modèle vidéo peut produire du mouvement, de la lumière et de la vie que aucun moteur de rendu ne peut reproduire. On ne peut pas déterminer *qui est à l’écran et où il se trouve*. Armature fournit exactement cela : un maillage de personnage standard est mis en scène et animé dans Blender sans interface graphique, et le rendu devient une **séquence de contrôle** par image que le modèle vidéo doit respecter. Ainsi, la vidéo générée par l’IA peut présenter un personnage principal constant dont la position et la pose sont connues à chaque image.

**Armature est une transformation d’image en vidéo avec un fichier GLB au lieu d’une image.** Tout ce qui concerne l’espace est créé, et le modèle y ajoute de la vie. Le résultat est un montage : film, cinématiques, poses et mouvements de personnages, toute scène imaginable. Un jeu n’est qu’un utilisateur de ces séquences vidéo, et non une limite à cet outil.

Mettez en scène votre personnage dans Blender. Effectuez le rendu de la séquence de contrôle. Laissez le modèle vidéo y ajouter de la vie. La structure provient de la géométrie que vous possédez ; la vie provient du modèle ; l’identité est une entité nommée et versionnée qui se trouve dans l’invite et la pile de références, et non un simple hasard d’une image réussie.

## Installer

```bash
pip install armature-studio
```

```bash
npm install -g @mcptoolshop/armature-studio   # the same command, as a launcher
```

```bash
armature check
armature canon --help
armature verify --help
armature weights --help
armature shot measure --help
armature routes --help
```

Le paquet installable est **`armature_core`** : les portails, la structure et les solveurs de mouvements,
le contrat de spécification des plans, les calculs des canaux et les générateurs de données. Chacun d’eux importe
sous un simple CPython, ce qui permet de les tester et de les empaqueter sans que Blender soit présent.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**Les scripts de rendu ne sont pas des points d’entrée pour la console, et c’est intentionnel.**
`render_turnaround.py`, `stage_render.py` et leurs modules associés s’exécutent dans l’**interpréteur propre à Blender** ; un script de console Python sur votre système ne pourrait pas importer `bpy` et échouerait dès la première ligne. Par conséquent, inclure un tel script serait une promesse que le paquet ne pourrait pas tenir :

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

Ils restent ici dans le dépôt, où l’invocation qui fonctionne est celle qui est écrite.
`armature_core.blender_scene` est le module unique qui importe `bpy` ; `armature check` le signale
comme `needs-blender` plutôt que comme un défaut. `check` indique ce qui est vrai de l’installation que
vous avez exécutée, et pas seulement ce qui est importé : il résout également les importations locales à la fonction, de sorte qu’une source
extraite ou une installation `--no-deps` manquant OpenCV, Pillow ou matplotlib signale `needs-cv2` /
`needs-PIL` lignes, affiche `UNRESOLVED:` et se termine avec le code 1 — alors qu’auparavant, il affichait « tous les modules
résolus » lors d’une installation dont les fonctions de dessin ne pouvaient pas s’exécuter. Une ligne qui échoue affiche le
type et le message de l’exception ; `--json` contient les mêmes lignes sous `module_rows`.

Le paquet npm est un **lanceur, et non une porte d’entrée** : réimplémenter un seuil dans un deuxième langage est la façon dont un seuil dérive. Il transmet donc les données au Python qui contient la vérité et refuse – de manière claire, avec un code d’erreur différent de zéro, en utilisant la seule commande qui le corrige – plutôt que d’installer quoi que ce soit pour vous.

---

## État : la thèse est mesurée au niveau du produit

Fondée le **10-08-2026**. Treize expériences ont été clôturées et la thèse est passée de *en cours de test*
à **mesurée au niveau du produit** : le personnage a dansé à l’écran, animé par son propre squelette
et libre, un monde créé manuellement persiste jusqu’à la dernière image sur deux bases (E12), et **l’identité survit désormais à une couche hébergée, entraînée par des humains et alimentée uniquement par des références créées** (E13) — le tout
est évalué par l’œil de la personne qui assure la maintenance. L’audit de la phase de fondation se trouve à
[docs/audit-first-arc.md](docs/audit-first-arc.md) ; l’approche depuis le 12-08-2026 est celle d’un monoréférentiel d’apprentissage : les expériences prouvent les voies, aucune voie n’est canonique par inertie ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| | |
|---|---|
| Expériences | **E01–E14 clôturées** (E05 retirée sur la base d’une prémisse fausse) — la séquence de contrôle (E01–E06) · réparation du squelette + approbation du squelette (E07) · **le premier plan rendu** (E08) · la base de référence de la chaîne propre (E09) · adoption d’un système de pilotage plus dense (E10) · la voie sans contrôle, trois vagues menant à un échec instructif (E11) · **la voie libre acquiert un monde** et la base de référence 6.0 / uni_pc (E12) · **la voie composée répond à sa question** (E13 — envoyée, arrêtée avec zéro dépense, réparée par une séquence de support, réarmée, exécutée et clôturée dans une seule date : l’identité est maintenue selon l’œil de la personne qui assure la maintenance ; les références de base guident les mondes décidés par le modèle) · **la scène LoRA, dont le prix est fixé, est diffusée en direct** (E14 — le test de rendu : les deux styles LoRAs se lient aux poids dérivés ; le personnage persiste sur `technically_color` et échoue sur la paire photoréaliste ; le gagnant possède une couche de fichiers diffusés non résolvable et une obligation de crédit, toutes deux enregistrées). |
| Voies | **trois, mesurées** — la **voie pilotée** (les éléments AAPose rendus par le squelette → Animer ; prouvée au niveau du plan, mise en pause et autorisée pour sa réactivation) · la **voie libre** (début de plan créé en GLB → niveau de la caméra à la base de référence 6.0 / uni_pc ; l’identité est maintenue sans ancrage, un monde créé manuellement persiste sur deux bases, et la scène LoRA est mesurée en direct — E14) · la **voie composée** (références créées dans une couche d’identité hébergée — graduée par E13 : identité verrouillée, cinématographie décidée par le modèle avec des mondes guidés par ce que les références contiennent ; note de divulgation dans sa spécification). |
| Dépenses | 22 tests dans la phase de fondation, chacun coûtant 4 crédits ; la séquence E08–E12 a coûté **0 crédit** (facturation à l’heure de GPU) dans le cadre de plafonds par expérience ; **les quatre générations de E13 représentent les premières dépenses en crédits de partenaire du dépôt, dans le cadre de la fourchette prédéfinie de 424 à 844** ; les deux générations de E14 ont coûté **0 crédit de partenaire** dans le cadre d’un plafond de deux générations, atteint exactement. |
| Carte des licences | chaque dépendance adoptée contient un **document de licence récupéré** ; NON VÉRIFIÉ est traité comme NON ; les voies à travers les couches tierces contiennent également une **divulgation par voie** (décision de la personne qui assure la maintenance, 12-08-2026) ; l’objectif déclaré de la porte est de publier l’art du studio. |
| Points de contrôle | **La porte CANON** refuse une soumission payante dont le sujet ne peut pas être associé à un canon lisible par une machine — la ligne est la surface, un occupant nul est un **trou plutôt qu’une absence**, et les deux directions sont vérifiées (l’invite couvre le canon ; tout ce qui se trouve dans l’invite *est* canon). Elle se déclenche **avant** la création du répertoire de sortie, dans chacun des sept générateurs de charge utile, car l’étape irréversible que ce dépôt gère est l’écriture d’une charge utile. La solution est basée sur un recensement : `--no-canon` pour un sujet qui *a* un canon est refusé, et non accepté — et depuis le premier contrôle de conformité, elle est **très claire pour chaque transaction** : chaque générateur affiche `[canon] ARMED: <subject>`, et lors de la validation du recensement, `[canon] UNGATED: <subject> — <the census row's reason>`, de sorte qu’un journal de construction distingue un trou validé d’un sujet dont le canon n’a jamais été écrit ; et enregistre le verdict sous `gates.CANON`, de sorte qu’aucun enregistrement ne puisse laisser la question de savoir si le canon a été activé ou désactivé sans réponse. |
| Tests | **8631 tests réussis sur le squelette** (`78` ignorés, `83.01%` de couverture de ligne sur `tools/` ; en hausse par rapport à `8602` à `v0.6.0` après l’ajout de `v0.6.1` `fuzz/` tests de corpus et de `v0.6.2` `verify.py`, tests multiplateformes `curl` et tests de parité de l’interface avant) ; identiques sous `-O` ; CI applique une couverture de ligne de `>=80%` sur Python `3.13` et ignore les éléments locaux au squelette de manière visible. |
| État | **v0.9.0** — évaluation du squelette de personnage multi-backend (`rig_audit`), tests de contrainte de déformation LBS FK (`pose_check`), saisie cylindrique à cinq doigts en forme fermée (`grasp`, `grasp_gltf`, porte `GRASP`), C2 `SO(3)` flux / 60 Hz multi-clips glTF rendu / `1,584 B` Troje `K=8` `.pmbank` mathématiques procédurales (`so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`), retargeting hybride UE5 / `SOMA77` de vidéo et distillation `.pmbank` (`mocap_glb_retarget`, `mocap_retarget`), ingestion de squelette GLB multi-membres/exotiques/héros/prises externes (`external_rig`), C1 séquences de mouvement de créatures/navires (`creature_arc`), multiplateforme `curl` + stdlib `verify.py`, OpenSSF `#17830`, `80%` augmentation de la couverture CI, `fuzz/` corpus et CLI à 11 sous-commandes sur 49 `SURFACE` modules. Pas en version 1.0.0 : `filled` et `shotdiag.py`, l’étalonnage visuel reste ouvert. |

### Ce qui est mesuré (la phase actuelle)

- **La cohérence de l’identité est maintenue** — grâce à une approche (E08 : l’image du visage est reconnaissable comme celle du jumeau tout au long de la séquence) *et* à une approche non contrainte (E11, séquence 1 : chaque élément est présent jusqu’à la dernière image, sans référence, sans vision par clips, sans signal de contrôle). L’œil de la personne qui supervise est le juge ultime pour les deux.
- **La caméra obéit à un contrôle explicite sur un seul pixel** sur les paramètres de la caméra (E11, séquence 3) — et effectue un mouvement non commandé sans cela (E11, séquence 1).
- **La densité influence le signal, pas la performance** (E10) — le rééchantillonnage lisse les étapes de 41 %, la performance de 8,6 %; malgré cela, l’œil décide : plus d’images par seconde donnent un meilleur résultat.
- **Une ligne de licence n’est pas une revendication de câblage** (E11, séquence 2) — un modèle Apache mappé et un graphique qui ne l’a jamais chargé ont produit 65 images de bruit à chaque image où le signal est vert. La paire de portes est désormais disponible.
- **La composition de la scène est volatile** (E10 / E11) — un texte identique recompose le monde entier à partir de différentes sources. **Une revendication de scène nécessite deux sources avant de devenir une propriété.**
- **Un monde cohérent est maintenu** (E12) — une pièce réelle dans l’image de départ est présente jusqu’à la dernière image sur deux sources sur les paramètres de la caméra, une seule variable étant attribuée à l’image de départ par différence de champ. La même source a permis de créer une prévisualisation vide qui a maintenu le vide (E11, séquence 3) : les mondes sont créés, puis conservés.
- **Le catalogue 6.0 / uni_pc est la base des paramètres de la caméra** (E12) — la prémisse héritée 3.5 / euler a été réduite à sa propre échelle : dans les paramètres du catalogue, les mêmes sources qui ont perdu une partie et en ont fait apparaître une autre maintiennent la figure à f80. Le coût est défini : une adhérence plus forte a permis d’appliquer la **clause d’identité non limitée** au groupe sur une seule source parmi deux ; l’invite axée sur le sujet est le levier privilégié.
- **L’identité survit à une source hébergée alimentée uniquement par des références créées** (E13) — sur la référence vers la vidéo de wan2.7, les deux bras, les deux sources, l’interprète stylisé en bois est apparu comme le même personnage, tel que perçu par la personne qui supervise, grâce à un modèle entraîné par un humain. Trois prédictions aveugles sur deux sessions ont permis de s’attendre à ce que la source écrase la structure non humaine ; aucune n’était correcte — un pessimisme unidirectionnel concernant ces modèles est désormais consigné en tant que doctrine d’étalonnage.
- **Les sources de référence guident les mondes décidés par le modèle et dominent le chaos des sources sur cette source** (E13) — les plaques grises ont donné naissance à un studio gris, un clip de bar chaleureux a donné naissance à un intérieur chaleureux, et les deux sources par bras étaient d’accord. L’attribution du mécanisme (débordement de la plaque par rapport à la valeur par défaut du studio) est honnêtement ouverte à quatre générations ; une revendication de qualité de propriété est appliquée dans le cadre de la loi des deux sources dans une suite conçue.
- **Une VIDÉO construite atteint les prises VIDÉO** (E13) — il n’existe aucun chemin de téléchargement pour les clips, mais 81 images créées ont été assemblées dans le graphique (`CreateVideo`) et acceptées dans une prise vidéo de référence. Chaque entrée de type VIDÉO sur la plateforme est, en principe, accessible à partir des images créées.

### Ce qui n’est pas

- **Bras et mains en mouvement.** Échec persistant à f80 sur les deux sources et avec les deux paramètres (E12). Le levier est réorienté vers une approche **axée sur la présentation** — positionnement du poignet et de la caméra, à partir du diagnostic de la personne qui supervise sur le fichier GLB (la griffe est un artefact de projection, et non un dommage au maillage) — avec une réparation du maillage comme solution de secours, et non comme première étape.
- **La revendication de la caméra sur les mondes photographiques.** 0/81 détections d’horizon sur les quatre clips E12 est un détecteur qui recherche une couture que ce monde n’a pas — enregistré en aveugle avant la soumission, jamais converti en résultat de caméra. Un **instrument de caméra sans couture** est requis avant qu’un nombre de caméra ne soit lu sur une pièce réelle.
- **La bibliothèque de narration** (consultez #7) : points de terminaison, invites par segment, conditionnement de la zone temporelle de la vidéo, intégrations de caméra — adoptées, sous licence si nécessaire, non testées.

Une réponse négative reste un succès total ici — l’échec de E11 a permis d’obtenir trois portes, deux lois et la forme exacte du prochain travail, et la feuille de route l’avait annoncé avant que des preuves n’apparaissent.

## Comment ce dépôt fonctionne

- [docs/engineering-rules.md](docs/engineering-rules.md) — les règles d’ingénierie que le code applique (la porte de licence, les crédits limités, les portes qui augmentent plutôt que qui affirment, et le jugement de l’identité visuelle).
- [docs/ROADMAP.md](docs/ROADMAP.md) — l’ensemble du processus, session par session, avec les déclencheurs de dérive nommés à l’avance.
- `docs/experiments/` — chaque modification non triviale est exécutée en tant qu’expérience numérotée :
**spécification avant le travail → rapport après → décision finale de l’expert.**
- `docs/license-map.md` — la carte vérifiée de l’utilisation commerciale. Rien n’entre dans le pipeline sans un document de licence récupéré.

La méthode est héritée de [facet](https://github.com/mcp-tool-shop-org/facet), où elle a été payée : lors de la session de fondation de facet, six revendications héritées ont été falsifiées, chacune en quelques minutes, car chacune était à côté d’un code exécutable. armature est en aval de facet — facet découpe et peint la figure ; armature la met en scène et la met en œuvre.

## Son exécution

`armature_core` s’installe à partir de PyPI (ci-dessus) ; l’**enregistrement de l’expérience et les instruments de rendu** sont ce dépôt, clonés et exécutés — aucun service, aucun démon. Chaque instrument est invoqué directement :

```
python tools/<name>.py --help                       # the 58 CPython instruments: measurement, sheets, payload builders
blender -b -P tools/<name>.py -- <args>             # the 22 Blender-reaching instruments (stage_render, the rig_* tools, the
                                                    # 3D renderers): headless only; `python tools/<name>.py` on the 21 `bpy`
                                                    # scripts fails with `No module named 'bpy'`
python verify.py                                    # cross-platform (Linux/macOS/Windows): tests, -O leg, package clean rooms, site build
pwsh -NoProfile -File .\verify.ps1                  # Windows PowerShell 7.4+ equivalent
```

Chaque outil, en fonction de sa manière de fonctionner, avec sa propre description en une seule ligne : [docs/tools.md](docs/tools.md) (généré à partir des docstrings de tous les 80 instruments, 2026-12-04).

### Lecture d’un arrêt

Chaque instrument CPython renvoie **0** lorsqu’il effectue l’action prévue, **2** en cas de refus délibéré (une porte est fermée, une condition préalable échoue, une requête est refusée) et **1** en cas de plantage. Un refus ou un plantage affiche exactement une ligne du format `<TOOL>_HALT {json}` dont l’enregistrement contient six clés : `tool`, `outcome`, `gate`, `error`, `message`, `evidence`, où `outcome` est l’une des trois phrases (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `FAILED — message d’erreur non géré`), `` est le texte propre au refus, et `evidence.clause` est le mot lisible par machine sur lequel un appelant se base ; le vocabulaire de la clause est conservé par la suite (`tests/test_refusal_clauses.py`). Le succès est un indicateur que l’outil obtient grâce à un effet (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), et non pas seulement grâce au code de sortie — `blender -b -P` renvoie 0 lorsqu’une exception d’un script se propage, ce qui explique pourquoi les outils côté Blender affichent la même ligne d’arrêt via un gestionnaire local et cinq des outils de rigging affichent également un `halt.json` à côté des résultats qu’ils n’ont pas produits. La seule implémentation du contrat CPython est `armature_core.parts.run_tool_main` ; sa docstring est la spécification. L’enregistrement est affiché au format JSON strict, le texte propre à l’outil étant conservé tel quel ; lorsque l’encodage du terminal ne peut pas prendre en charge un caractère, la ligne utilise une séquence d’échappement `\uXXXX` pour ce caractère au lieu d’échouer, et le code de sortie n’est pas affecté dans les deux cas.

Trois familles de refus sont apparues avec l’étape C (2026-09-06) et se lisent de la même manière partout :

- **Un outil qui écrirait sur les artefacts d’une exécution précédente** — le graphique et l’enregistrement d’une construction, les images d’un rendu — refuse avec la clause `output_already_exists` et les nomme (une construction nomme les deux fichiers et les deux hachages) ; `--overwrite` les remplace, et l’enregistrement de succès contient alors `out_dir_pre_existed` et `overwrote`. Le seul générateur de transaction qui se trouve sous la porte CANON `out_dir_not_empty` refuse un `--out` non vide une porte plus tôt et n’accepte aucun indicateur.
- **Un outil qui attend** — un encodage, un décodage, un rendu, un téléchargement — affiche une ligne de progression en minuscules sur stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, avant et après l’attente (et par élément lorsque le travail est quantifiable) ; stdout ne contient toujours qu’une seule ligne de succès ou d’arrêt. Chaque sous-processus contient une limite dérivée du travail, et une limite qui est atteinte est un refus par nom (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) qui nomme le travail partiel sur le disque et ne réessaie jamais — sur le chemin payant, une nouvelle tentative dépense des crédits qui n’ont pas de compensation.
- **Une porte qui se déclenche après l’existence du répertoire de sortie** l’indique : le refus nomme le répertoire, indique qu’il contient un travail partiel et qu’il n’est pas un résultat, et indique la prochaine étape prise en charge.

### Exécution de la suite

```
.venv\Scripts\python.exe -m pytest -q                           # from the repo root, on the repo venv — never the system Python
```

Six leviers d’environnement, tous facultatifs : `PYTHONPATH=<repo>/../record-index` (ou `ARMATURE_RECORD_INDEX`, la copie de travail sœur que les tests d’index importent ; sans cela, ces tests sont ignorés par leur nom), `ARMATURE_BLENDER` (l’exécutable Blender que les outils de test Blender exécutent ; sans cela, ou si ce rigging n’est pas utilisé, ces tests sont clairement ignorés), `ARMATURE_GIT` (le git que le test d’empaquetage invoque), `ARMATURE_FFMPEG` (remplace la résolution binaire de FFmpeg dans `tools/encode_control.py` avant `imageio-ffmpeg` et `PATH`), `ARMATURE_TWIN_PROMPT_JSON` (chemin d’accès au fichier JSON E33 de type twin-prompt de facet, lu par `build_animate_payload.identity_clause` ; par défaut, `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`), et `ARMATURE_E09_PROVENANCE` (chemin d’accès au fichier E09 de prévisualisation `render_provenance.json` ; par défaut, `outputs/E09/b2-a3-render-lifted/render_provenance.json`). La recette exacte de CI est le fichier `python-tests` dans `.github/workflows/ci.yml` ; `verify.ps1` exécute la même suite deux fois (une fois sous `-O`), puis crée le package et l’installe dans deux environnements propres (wheel et sdist).

Le bloc `ceiling` d’une spécification de base contient les nombres qui lient : `submissions`, la division par bras ou par vague, `counted_in`, `note`. L’historique des corrections qui les sous-tend est conservé à l’adresse [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (déplacé de huit copies identiques dans la spécification le 2026-09-06 ; `specs/*.json` est passé de 80 321 à 45 585 octets).

| | |
|---|---|
| Plateforme | Windows 11 sur la machine (Omen 45L, RTX 5090). Les tests hermétiques sont également exécutés sur `ubuntu-latest` dans CI ; les tests dépendants de Blender **sautent visiblement** lorsque Blender est absent plutôt que de passer silencieusement. |
| Python | `>=3.11,<3.15` par package ; CI exécute les versions 3.11 et 3.13, l’environnement virtuel du rigging exécute la version 3.14. `pip install armature-studio` installe `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy` et `pygltflib` : les dépendances d’exécution que le code importe réellement (déclarées depuis la validation de la vague 3 ; une installation propre importait auparavant `armature_core`, puis échouait lors de son premier appel de dessin). pytest est la seule dépendance réservée aux tests ; CI fixe opencv à la version du rigging, car les tests de rasterisation de pose affirment que la rasterisation est stable en termes d’octets. |
| Blender | 5.2, uniquement en mode sans tête. Une session GUI active produit des artefacts sans paramètres enregistrés, et une recette qui ne reproduit pas sa sortie n’est pas une recette. |
| Node | Le lanceur `armature` (`npm/`) est testé sur les versions 18 et 22 dans l’intégration continue ; le site situé à l’adresse `site/` est compilé sur la version 22. |
| Génération | s’exécute sur Comfy Cloud et est soumise par l’opérateur ; le rendu et la mesure s’effectuent localement. |

Les chemins d’accès absolus sont intégrés à de nombreux outils et documents ; ils ne sont pas secrets, mais cela signifie que la plupart des modèles ne fonctionneront pas sans modification sur une autre machine.

## Règles fondamentales qui régissent tout ici

**Aucun modèle non commercial, jamais, y compris dans les expériences.** CC-BY-NC, les licences réservées à la recherche et à l’usage académique sont purement et simplement interdites. Une conclusion tirée sur un modèle interdit est une conclusion qui doit être rejetée, elle ne peut donc jamais commencer.

**Les métriques sont des diagnostics ; c’est le responsable qui juge.** Que la figure à l’écran représente le même personnage est un fait établi, et aucune métrique ne s’en approche. Chaque expérience de génération crée une feuille **contrôle | sortie | référence | provenance** avant qu’un seul nombre ne soit mentionné.

**Les crédits cloud sont limités avant d’être utilisés.** Les crédits utilisés ne peuvent pas être annulés, donc chaque spécification indique son plafond par branche à l’avance.

**Les itinéraires révèlent ce qui les accompagne** (décision du responsable, 2026-08-12). Tout itinéraire passant par une couche tierce documente l’utilisation des données et la politique de formation de ses fournisseurs, ses obligations de divulgation de contenu IA et sa politique de filigrane, en se basant sur les documents récupérés dans la carte des licences. Les itinéraires entièrement locaux indiquent que rien n’est envoyé en dehors du rigging. Un itinéraire sans sa note de divulgation est incomplet ; la première application utilise la spécification E13.

## Modèle de confiance et de menace

La politique complète se trouve dans le fichier [SECURITY.md](SECURITY.md), et est mesurée par rapport à l’arborescence plutôt que par une simple affirmation. La forme abrégée :

- **Données utilisées** : maillages, rendus, vidéos, images et fichiers JSON sur le disque local, aux chemins que vous spécifiez dans la ligne de commande, ainsi que `docs/index/armature.db`, un index SQLite *dérivé* du code markdown de ce dépôt. Les ressources canoniques sont consommées en lecture seule à partir des arborescences sœurs et ne sont jamais écrites.
- **Données NON utilisées** : aucune information d’identification de quelque nature que ce soit ne se trouve dans ce dépôt : aucune n’est stockée dans les fichiers suivis, et une analyse de chaque fichier suivi à la recherche de clés, de jetons, de blocs de clés privées et d’affectations de secrets en ligne préfixés par le fournisseur renvoie zéro résultat. Lorsque vous invoquez explicitement un chargement/une soumission en direct (`build_uploads_payload.py` / `build_submit_payload.py --live`), votre `COMFY_CLOUD_API_KEY` est lu à partir de l’environnement et transmis à `curl -K -` (`curl.exe` sous Windows, `curl` sous POSIX) uniquement via stdin (jamais via argv, jamais écrit sur le disque). **Aucune télémétrie, analyse ou comptage d’utilisation** n’est collectée ou envoyée ; il n’y a pas d’option de désactivation, car il n’y a rien à désactiver.
- **Échange de données réseau** : aucune bibliothèque de mise en réseau Python n’est importée dans `tools/` ou `tests/`. Quatre outils exécutent des commandes vers des outils natifs `curl` (`curl.exe` sous Windows, `curl` sous POSIX) uniquement via HTTPS lorsqu’ils sont invoqués (`fetch_run.py`, `fetch_t2v_run.py`, `build_uploads_payload.py` et `build_submit_payload.py --live`). `build_routes_payload.py` délègue ces tâches aux outils et n’ajoute aucun chemin réseau distinct. Aucun autre élément ici n’effectue d’appel réseau.
- **Autorisations** : autorisations utilisateur standard. Pas d’élévation de privilèges, pas d’installation de service, pas d’écriture dans le registre ou les paramètres système.
- **Les aspects délicats, divulgués plutôt que dissimulés** : les opérations sur les fichiers ne sont pas isolées ; un outil écrit à l’endroit indiqué par ses arguments. Les échecs inattendus affichent une trace de pile brute. Les refus délibérés ne l’affichent pas : chaque porte déclenche une erreur typée qui contient la mesure qui l’a déclenchée, et **aucune d’entre elles n’est une `assert`** ; la suite s’exécute une deuxième fois sous `-O` dans CI pour prouver qu’elles continuent de se déclencher.
- **État de prise en charge** : `main` est le seul état pris en charge. Des versions sont disponibles (`v0.9.0` est la version actuelle) ; il n’y a pas de politique de rétroportage et pas de SLA.

**Gouvernance et communauté.** Le fichier [GOVERNANCE.md](GOVERNANCE.md) documente l’autorité du responsable, la signature des versions et la carte des meilleures pratiques OpenSSF (`projects/17830`) / OSPS. Le fichier [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) adopte le Contributor Covenant v2.1.

**Portail de validation.** Le fichier [SHIP_GATE.md](SHIP_GATE.md) contient les critères de validation stricts A à D tels qu’ils sont réellement définis, chaque critère étant soit vérifié en fonction des preuves disponibles, soit omis en raison de son manque de pertinence. Tous les éléments d’identification des critères de validation souples sont vérifiés.

## Licence

MIT — voir [LICENSE](LICENSE). La licence de tout *modèle* utilisé via cet outil est une question distincte, et elle est suivie dans `docs/license-map.md`.
