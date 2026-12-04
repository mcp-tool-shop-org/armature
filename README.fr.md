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
</p>

# armature

**Vous bloquez la prise de vue. Le modèle la réalise.**

**[Page d’accueil et manuel →](https://mcp-tool-shop-org.github.io/armature/)**

Un modèle vidéo peut produire du mouvement, de la lumière et de la vie que aucun moteur de rendu ne peut reproduire. On ne peut pas savoir *qui est à l’écran et où il se trouve*. Armature fournit exactement cela : un modèle de personnage standard est mis en scène et animé dans Blender sans interface graphique, et le rendu devient une **séquence de contrôle** par image que le modèle vidéo doit respecter, de sorte qu’une vidéo générée par l’IA puisse présenter un personnage principal persistant dont la position et la pose sont connues à chaque image.

**Armature est une transformation d’image en vidéo avec un fichier GLB au lieu d’une image.** Tout ce qui est spatial est créé, et le modèle y ajoute de la vie. Le résultat est un montage vidéo : film, cinématiques, poses et mouvements de personnages, toute séquence possible. Un jeu n’est qu’un utilisateur de ce montage, et non une limite de l’outil.

Mettez en scène votre personnage dans Blender. Effectuez le rendu de la séquence de contrôle. Laissez le modèle vidéo y ajouter de la vie. La structure provient de la géométrie que vous possédez ; la vie provient du modèle ; l’identité est une entité nommée et versionnée qui est incluse dans l’invite et la pile de références, et non le résultat fortuit d’une image réussie.

## Installation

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

Le paquet installable est **`armature_core`** : les portes, les solveurs de cadrage et de rotation, le contrat de spécification de la séquence, les calculs de canaux et les générateurs de données. Chacun d’eux est importé sous un simple CPython, ce qui permet de les tester et de les empaqueter sans que Blender soit présent.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**Les scripts de rendu ne sont pas des points d’entrée de la console, et c’est intentionnel.**
`render_turnaround.py`, `stage_render.py` et leurs dérivés s’exécutent dans **l’interpréteur de Blender** : un script de console sur votre Python ne pourrait pas importer `bpy` et échouerait dès la première ligne, de sorte que l’inclure serait une promesse que le paquet ne pourrait pas tenir :

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

Ils restent ici, dans le dépôt, où l’invocation qui fonctionne est celle qui est écrite. `armature_core.blender_scene` est le seul module qui importe `bpy` ; `armature check` le signale comme `needs-blender` plutôt que comme un défaut. `check` indique ce qui est vrai de l’installation à partir de laquelle vous l’avez exécuté, et pas seulement ce qui est importé : il résout également les importations locales à la fonction, de sorte qu’une extraction de code source ou une installation `--no-deps` manquant OpenCV, Pillow ou matplotlib signale `needs-cv2` / `needs-PIL` lignes, affiche `UNRESOLVED:` et se termine avec le code 1, alors qu’auparavant, il affichait « tous les modules résolus » lors d’une installation dont les fonctions de dessin ne pouvaient pas s’exécuter. Une ligne qui échoue affiche le type et le message de l’exception ; `--json` contient les mêmes lignes sous `module_rows`.

Le paquet npm est un **lanceur, et non un port **: réimplémenter un seuil dans un deuxième langage est la façon dont un seuil dérive, il transmet donc les informations au Python qui contient la vérité, et refuse (de manière bruyante, avec un code différent de zéro, avec la seule commande qui le corrige) plutôt que d’installer quoi que ce soit pour vous.

---

## État : la thèse est mesurée au niveau du produit

Fondé le **10 août 2026**. Treize expériences ont été clôturées et la thèse est passée de « en cours de test » à « mesurée au niveau du produit » : le personnage a dansé à l’écran, animé à partir de son propre squelette et en liberté, un monde créé tient jusqu’à la dernière image sur deux ensembles de données (E12), et **l’identité survit désormais à une couche hébergée et entraînée par des humains, alimentée uniquement par des références créées** (E13) : le tout est jugé par l’œil du responsable de la maintenance. L’audit de la phase de fondation se trouve à l’adresse [docs/audit-first-arc.md](docs/audit-first-arc.md) ; l’approche depuis le 12 août 2026 est un monorepos d’apprentissage : les expériences prouvent les voies, aucune voie n’est canonique par inertie ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| | |
|---|---|
| Expériences | **E01–E14 clôturées** (E05 retirées sur la base d’une prémisse erronée) : la séquence de contrôle (E01–E06) ; réparation du squelette et approbation (E07) ; **la première séquence animée** (E08) ; la séquence de référence (E09) ; l’adoption d’une séquence plus dense (E10) ; la séquence sans contrôle, trois vagues menant à un échec instructif (E11) ; **la séquence libre obtient un monde** et la séquence de référence 6.0 / uni_pc (E12) ; **la séquence composée répond à sa question** (E13 : envoyée, arrêtée avec zéro dépense, réparée par une séquence de support, réarmée, exécutée et clôturée dans une seule date : l’identité est maintenue par l’œil du responsable de la maintenance ; les références créent des mondes décidés par le modèle) ; **la séquence LoRA, avec une scène de test en direct** (E14 : le test : les deux styles LoRAs s’appliquent aux poids dérivés ; le personnage est maintenu sur `technically_color` et échoue sur la paire photoréaliste ; le gagnant comporte une couche de fichiers non résolvable et une obligation de crédit, toutes deux enregistrées). |
| Séquences | **trois, mesurées** : la **séquence animée** (squelette rendu AAPose → Animer ; prouvée au niveau de la séquence, mise en pause et autorisée pour sa réutilisation) ; la **séquence libre** (début de séquence GLB créé → séquence de caméra à la séquence de référence 6.0 / uni_pc ; l’identité est maintenue sans ancrage, un monde créé est maintenu sur deux ensembles de données, et la séquence de test LoRA est mesurée en direct — E14) ; la **séquence composée** (références créées dans une couche d’identité hébergée : graduée par E13 : identité verrouillée, cinématographie décidée par le modèle avec des mondes guidés par ce que les références contiennent ; note de divulgation dans sa spécification). |
| Dépenses | 22 tests dans la phase de fondation, à 4 crédits chacun ; la séquence E08–E12 a coûté **0 crédit** (facturation à l’heure de GPU) dans le cadre des plafonds par expérience ; les **quatre générations de E13 représentent les premières dépenses en crédits de partenaire du dépôt, dans la fourchette prédéfinie de 424 à 844** ; les deux générations de E14 ont coûté **0 crédit de partenaire** avec un plafond de deux générations, atteint exactement. |
| Carte des licences | chaque dépendance adoptée comporte un **document de licence récupéré** ; NON VÉRIFIÉ est traité comme NON ; les séquences passant par des couches tierces comportent également une **divulgation par séquence** (décision du responsable de la maintenance, 2026-08-12) ; l’objectif déclaré de la porte est de publier l’art du studio. |
| Portes de dépenses | **Gate CANON** refuse une soumission payante dont le sujet ne peut pas être associé à un canon lisible par une machine : la surface est la ligne, un occupant nul est un **trou plutôt qu’une absence**, et les deux directions sont vérifiées (l’invite couvre le canon ; tout ce qui figure dans l’invite *est* canon). Il s’exécute **avant** la création du répertoire de sortie, dans chacun des sept générateurs de charge utile, car l’étape irréversible que ce dépôt gère est l’écriture d’une charge utile. La solution de contournement est basée sur un recensement : `--no-canon` pour un sujet qui *possède* un canon est refusée, et non acceptée ; et, depuis le premier contrôle de conformité, elle est **très claire pour chaque utilisation** : chaque générateur affiche `[canon] ARMED: <subject>`, et lors de la solution de contournement du recensement `[canon] UNGATED: <subject> — <the census row's reason>`, de sorte qu’un journal de construction distingue un trou validé d’un sujet dont le canon n’a jamais été écrit ; et enregistre le verdict sous `gates.CANON`, de sorte qu’aucun enregistrement ne puisse laisser la question de savoir si le canon a été activé ou contourné sans réponse. |
| Tests | **8602 tests réussis sur la plateforme** (mesurés le 2026-12-04 après le contrôle de conformité des étapes A à D de la campagne n° 6 et le test de fonctionnalité `v0.6.0` — 7538 à v0.4.0, 8051 à v0.5.0), identiques sous `-O` ; les tests CI simulent ce qu’un exécuteur peut faire honnêtement : les actifs locaux de la plateforme **sont clairement ignorés**. |
| Statut | **v0.6.0** — 16 séries d’étapes A à D (207 problèmes corrigés) et 15 tests de fonctionnalité `v0.6.0` en plus des post-v0.5.0 diagnostics (`shotdiag`, `measure_weights`) et des distributeurs de routes/de chargement (`build_uploads_payload.py`, `build_routes_payload.py`, `build_submit_payload.py`). L’interface CLI installée expose 11 sous-commandes (`check` / `modules` / `where` / `gates` / `canon` / `verify` / `spec` / `donor` / `weights` / `shot` / `routes`), 8602 tests. Ce n’est pas la version 1.0.0 : la partie remplie est toujours en cours. |

### Ce qui est mesuré (l’arc actuel)

- **L’identité est maintenue** — guidée (E08 : le visage est reconnu comme celui du jumeau dans l’image) *et*
non ancrée (E11, série 1 : chaque caractéristique jusqu’au dernier cadre, sans référence, sans vision de clip,
sans signal de guidage). L’œil du responsable du projet est le verdict enregistré pour les deux.
- **La caméra obéit à un contrôle explicite sur un seul pixel** sur les poids de la caméra (E11, série 3) —
et effectue un zoom non commandé sans cela (E11, série 1).
- **La densité déplace le signal, et non la performance** (E10) — le rééchantillonnage lisse les étapes de 41 %,
la performance de 8,6 % ; adopté de toute façon visuellement : plus d’images par seconde donnent une meilleure impression.
- **Une ligne de licence n’est pas une revendication de câblage** (E11, série 2) — un modèle Apache mappé et un graphique qui
ne l’a jamais chargé ont produit 65 images de bruit avec chaque porte en vert. La porte PAIR existe maintenant.
- **La composition de la scène est volatile en fonction de la graine** (E10 / E11) — un texte identique a recomposé le monde
entièrement entre les différentes graines. **Une revendication de scène nécessite deux graines avant de devenir une propriété.**
- **Un monde cohérent est maintenu** (E12) — une pièce réelle dans le cadre de départ survit jusqu’au dernier cadre
sur deux graines sur la couche de la caméra, une seule variable étant attribuée à l’image de départ par différence de champ.
La même couche, lorsqu’elle a créé un espace vide de prévisualisation, a maintenu un espace vide (E11, série 3) : les mondes sont créés, puis maintenus.
- **Le catalogue 6.0 / uni_pc est la base de la couche de la caméra** (E12) — la base héritée
3.5 / euler est tombée à son propre niveau : avec les paramètres du catalogue, les mêmes graines qui ont perdu une
tête et fait pousser un membre maintiennent la figure jusqu’à f80. Le coût est nommé : une adhérence plus forte a
poussé la **clause d’identité non délimitée** sur la foule avec une seule graine sur deux ; l’invite délimitée au sujet
est le levier privilégié.
- **L’identité survit à une couche hébergée alimentée uniquement par des références créées** (E13) — sur wan2.7,
la référence vers la vidéo, les deux bras, les deux graines, l’interprète en bois stylisé est apparu comme le même
personnage à l’œil du responsable du projet dans un modèle entraîné par un humain. Trois prédictions aveugles
sur deux sessions ont prévu que la couche écraserait la structure non humaine ; aucune n’a eu raison —
un pessimisme unidirectionnel concernant ces modèles est désormais consigné en tant que doctrine d’étalonnage.
- **Les références guident les mondes décidés par le modèle et dominent le chaos des graines sur cette couche**
(E13) — les plaques grises ont donné naissance à un studio gris, un clip de bar chaleureux a donné naissance à un intérieur chaleureux, et les deux
graines par bras étaient d’accord. L’attribution du mécanisme (débordement de la plaque par rapport à la valeur par défaut du studio) est honnêtement ouverte
à quatre générations ; une revendication de qualité est soumise à la loi des deux graines dans un suivi conçu.
- **Une VIDÉO construite atteint les sockets VIDÉO** (E13) — il n’existe aucun chemin de chargement pour les clips, mais
81 images créées ont été assemblées dans le graphique (`CreateVideo`) et acceptées à un socket de vidéo de référence. Chaque entrée de type VIDÉO sur la plateforme est, en principe, accessible à partir des images créées.

### Ce qui n’est pas

- **Les bras et les mains à grande vitesse.** Échec toujours à f80 sur les deux graines avec les deux paramètres (E12).
Le levier est redéfini avec une **présentation d’abord** — positionnement du poignet et de la caméra, à partir du
diagnostic du responsable du projet sur le GLB (la griffe est un artefact de projection, et non un dommage du maillage) —
avec une chirurgie du maillage comme solution de repli, et non comme première étape.
- **La revendication de la caméra sur les mondes photographiques.** 0/81 détections d’horizon sur les quatre clips E12
est un détecteur qui souhaite une couture que ce monde n’a pas — enregistré aveuglément avant la soumission, jamais converti en un résultat de caméra. Un **instrument de caméra sans couture** est dû
avant qu’un nombre de caméra ne soit lu sur une pièce réelle.
- **La bibliothèque de narration** (voir #7) : points de terminaison, invites par segment, conditionnement de la zone temporelle de la vidéo, intégrations de la caméra — adoptés, sous licence si nécessaire, non testés.

Une réponse négative reste un succès total ici — l’échec de E11 a permis de créer trois portes, deux lois et la forme exacte du prochain travail, et la feuille de route l’avait dit avant que des preuves n’arrivent.

## Comment ce dépôt fonctionne

- [docs/engineering-rules.md](docs/engineering-rules.md) — les règles d’ingénierie que le code applique (la porte de licence, les crédits limités, les portes qui augmentent plutôt que qui affirment, et le jugement de l’identité visuelle).
- [docs/ROADMAP.md](docs/ROADMAP.md) — l’ensemble du processus, session par session, avec les points de basculement nommés à l’avance.
- `docs/experiments/` — chaque modification non triviale est exécutée en tant qu’expérience numérotée :
**spécification avant le travail → rapport après → décision finale du conseiller.**
- `docs/license-map.md` — la carte vérifiée de l’utilisation commerciale. Rien n’entre dans le pipeline sans un document de licence récupéré.

La méthode est héritée de [facet](https://github.com/mcp-tool-shop-org/facet), où elle a été financée : lors de la session de création de facet, six revendications héritées ont été falsifiées, chacune en quelques minutes, car chacune était placée à côté d’un code exécutable. Armature est en aval de facet : facet découpe et peint la figure ; armature la met en scène et la met en œuvre.

## Son exécution

`armature_core` s’installe à partir de PyPI (ci-dessus) ; le **journal de l’expérience et les instruments de rendu** sont ce dépôt, cloné et exécuté : aucun service, aucun démon. Chaque instrument est invoqué directement :

```
python tools/<name>.py --help                       # the 58 CPython instruments: measurement, sheets, payload builders
blender -b -P tools/<name>.py -- <args>             # the 22 Blender-reaching instruments (stage_render, the rig_* tools, the
                                                    # 3D renderers): headless only; `python tools/<name>.py` on the 21 `bpy`
                                                    # scripts fails with `No module named 'bpy'`
pwsh -NoProfile -File .\verify.ps1                  # tests, tests under -O, package build + two clean installs (wheel + sdist), site build
```

Chaque outil, en fonction de sa manière de fonctionner, avec sa propre description en une seule ligne : [docs/tools.md](docs/tools.md) (généré à partir des docstrings de tous les 80 instruments, 2026-12-04).

### Lecture d’un arrêt

Chaque instrument CPython renvoie **0** lorsqu’il a fait ce qu’il devait, **2** en cas de refus délibéré (une porte est fermée, une condition préalable échoue, un argument est refusé) et **1** en cas de plantage. Un refus ou un plantage affiche exactement une ligne du format `<TOOL>_HALT {json}` dont le journal contient six clés : `tool`, `outcome`, `gate`, `error`, `message`, `evidence` ; où `outcome` est l’une des trois phrases (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `FAILED — une erreur non gérée`), `message` est le texte propre du refus, et `evidence.clause` est le mot lisible par machine sur lequel un appelant se base ; le vocabulaire des clauses est conservé par la suite (`tests/test_refusal_clauses.py`). Le succès est un indicateur que l’outil obtient grâce à un effet (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), et non pas seulement grâce au code de sortie : `blender -b -P` renvoie 0 lorsqu’une exception d’un script se propage, ce qui explique pourquoi les outils côté Blender contiennent la même ligne d’arrêt via un gestionnaire local et cinq des outils de rig écrivent également un `halt.json` à côté des résultats qu’ils n’ont pas produits. La seule implémentation du contrat CPython est `armature_core.parts.run_tool_main` ; sa docstring est la spécification. Le journal est affiché au format JSON strict, le texte propre de l’outil étant conservé tel quel ; lorsque l’encodage du terminal ne peut pas prendre en charge un caractère, la ligne revient à un `\uXXXX` d’échappement pour ce caractère plutôt que d’échouer, et le code de sortie n’est pas affecté de quelque manière que ce soit.

Trois familles de refus sont apparues avec la phase C (2026-09-06) et se lisent de la même manière partout :

- **Un outil qui écrirait sur les artefacts d’une exécution précédente** : le graphique et le journal d’une compilation, les images d’un rendu : refuse avec la clause `output_already_exists` et les nomme (une compilation nomme les deux fichiers et les deux hachages) ; `--overwrite` les remplace, et le journal de succès contient alors `out_dir_pre_existed` et `overwrote`. Le seul outil de compilation qui se trouve sous la porte CANON `out_dir_not_empty` refuse un `--out` non vide une porte plus tôt et n’utilise aucun indicateur.
- **Un outil qui attend** : un encodage, un décodage, un rendu, un téléchargement : affiche une ligne de progression en minuscules sur stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, avant et après l’attente (et par élément lorsque le travail est quantifiable) ; stdout ne contient toujours qu’une seule ligne de succès ou d’arrêt. Chaque sous-processus contient une limite dérivée du travail, et une limite qui est atteinte est un refus par nom (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) qui nomme le travail partiel sur le disque et ne réessaie jamais : sur le chemin payant, une nouvelle tentative consomme des crédits qui n’ont pas de compensation.
- **Une porte qui se déclenche après l’existence du répertoire de sortie** l’indique : le refus nomme le répertoire, indique qu’il contient un travail partiel et qu’il ne s’agit pas d’un résultat, et indique la prochaine étape prise en charge.

### Exécution de la suite

```
.venv\Scripts\python.exe -m pytest -q                           # from the repo root, on the repo venv — never the system Python
```

Six leviers d’environnement, tous facultatifs : `PYTHONPATH=<repo>/../record-index` (ou `ARMATURE_RECORD_INDEX`, la copie de travail sœur que les tests d’index importent ; sans cela, ces tests sont ignorés par nom), `ARMATURE_BLENDER` (l’exécutable Blender que les accessoires qui pilotent Blender exécutent ; sans cela, ou en dehors de ce rig, ces tests sont ignorés de manière visible), `ARMATURE_GIT` (le git que le test d’empaquetage invoque), `ARMATURE_FFMPEG` (remplace la résolution binaire FFmpeg dans `tools/encode_control.py` avant `imageio-ffmpeg` et `PATH`), `ARMATURE_TWIN_PROMPT_JSON` (chemin vers le fichier JSON E33 à double invite de facet, lu par `build_animate_payload.identity_clause` ; par défaut, `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`), et `ARMATURE_E09_PROVENANCE` (chemin vers l’accessoire E09 de prévisualisation `render_provenance.json` ; par défaut, `outputs/E09/b2-a3-render-lifted/render_provenance.json`). La recette exacte de CI est le travail `python-tests` dans `.github/workflows/ci.yml` ; `verify.ps1` exécute la même suite deux fois (une fois sous `-O`), puis compile le package et l’installe dans deux environnements propres (wheel et sdist).

Le bloc `ceiling` des spécifications d’une graine contient les nombres qui définissent les limites : `submissions`, la division par bras ou par vague, `counted_in`, `note`. L’historique des corrections qui les sous-tend se trouve à l’adresse [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (déplacé là à partir de huit copies identiques dans les spécifications le 2026-09-06 ; `specs/*.json` est passé de 80 321 à 45 585 octets).

| | |
|---|---|
| Plateforme | Windows 11 sur le rig (Omen 45L, RTX 5090). Les tests hermétiques s’exécutent également sur `ubuntu-latest` dans CI ; les tests dépendants de Blender sont **ignorés de manière visible** lorsque Blender est absent plutôt que de se terminer silencieusement. |
| Python | `>=3.11,<3.15` selon le package ; CI exécute 3.11 et 3.13, l’environnement virtuel du rig exécute 3.14. `pip install armature-studio` installe numpy, opencv-python-headless, Pillow et matplotlib : les dépendances d’exécution que le code importe réellement (déclarées depuis la phase de santé de la vague 3 ; une installation propre importait auparavant `armature_core`, puis échouait lors de son premier appel de dessin). pytest est la seule dépendance spécifique aux tests ; CI fixe opencv à la version du rig, car les tests de rasterisation de pose affirment la stabilité des octets. |
| Blender | 5.2, uniquement en mode sans tête. Une session GUI en direct produit des artefacts sans paramètres enregistrés, et une recette qui ne reproduit pas sa sortie n’est pas une recette. |
| Node | le lanceur `armature` (`npm/`) est testé sur les versions 18 et 22 dans CI ; le site sous `site/` est compilé sur la version 22. |
| Génération | s’exécute sur Comfy Cloud et est soumis par l’opérateur ; le rendu et la mesure s’exécutent localement. |

Les chemins absolus du rig sont intégrés à de nombreux outils et documents : ils ne sont pas des secrets, mais ils signifient que la plupart des instruments ne fonctionneront pas sans modification sur une autre machine.

## Règles générales qui façonnent tout ici

**Aucun modèle non commercial, jamais, y compris dans les expériences.** CC-BY-NC, les licences réservées à la recherche et à l’usage académique sont purement et simplement interdites. Une conclusion tirée d’un modèle interdit est une conclusion qui doit être rejetée, elle ne commence donc jamais.

**Les métriques sont des éléments de diagnostic ; c’est le responsable de la maintenance qui juge.** Que le personnage affiché à l’écran soit bien le personnage canonique ou non, aucune métrique ne permet de le vérifier avec précision. Chaque expérience de génération crée une feuille indiquant les éléments suivants : **contrôle | sortie | référence | provenance**, avant qu’un seul chiffre ne soit mentionné.

**Le nombre de crédits cloud est limité avant leur utilisation.** Les crédits utilisés ne peuvent pas être annulés. Par conséquent, chaque spécification indique à l’avance la limite par branche.

**Les itinéraires indiquent ce qui les accompagne** (décision du responsable de la maintenance, 12 août 2026). Tout itinéraire passant par une couche tierce documente l’utilisation des données et la politique de formation de ses fournisseurs, ses obligations en matière de divulgation du contenu généré par l’IA et sa politique de filigrane, le tout étant basé sur les documents récupérés dans le plan de licence. Les itinéraires entièrement locaux indiquent que rien n’est envoyé à l’extérieur du système. Un itinéraire sans sa note de divulgation est incomplet ; la première application utilise la spécification E13.

## Modèle de confiance et de menace

La politique complète est disponible dans le fichier [SECURITY.md](SECURITY.md), et elle est évaluée par rapport à l’arborescence plutôt que simplement affirmée. La version abrégée :

- **Données utilisées** : maillages, rendus, vidéos, images et fichiers JSON sur le disque local, aux chemins que vous spécifiez dans la ligne de commande, ainsi que `docs/index/armature.db`, un index SQLite *dérivé* du fichier markdown de ce dépôt. Les ressources canoniques sont consommées en lecture seule à partir des arborescences sœurs et ne sont jamais écrites.
- **Données non utilisées** : aucun identifiant de quelque nature que ce soit n’est stocké dans ce dépôt : aucun n’est conservé dans les fichiers suivis, et une analyse de chaque fichier suivi pour détecter les clés, les jetons, les blocs de clés privées et les affectations de secrets préfixés par le fournisseur ne donne aucun résultat. Lorsque vous activez explicitement le téléchargement/la soumission en direct (`build_uploads_payload.py` / `build_submit_payload.py --live`), votre `COMFY_CLOUD_API_KEY` est lu à partir de l’environnement et transmis à `curl.exe -K -` uniquement via stdin (jamais via argv, jamais écrit sur le disque). **Aucune télémétrie, analyse ou comptage d’utilisation** n’est collectée ou envoyée ; il n’y a pas d’option de désactivation, car il n’y a rien à désactiver.
- **Communication réseau** : aucune bibliothèque de mise en réseau Python n’est importée dans `tools/` ou `tests/`. Quatre outils effectuent des appels à `curl.exe` uniquement via HTTPS lorsqu’ils sont activés (`fetch_run.py`, `fetch_t2v_run.py`, `build_uploads_payload.py` et `build_submit_payload.py --live`). Aucun autre élément ici n’effectue de communication réseau.
- **Autorisations** : autorisations utilisateur standard. Aucune élévation de privilèges, aucune installation de service, aucune écriture dans le registre ou les paramètres système.
- **Les aspects délicats, qui sont divulgués plutôt que dissimulés** : les opérations sur les fichiers ne sont pas exécutées dans un environnement isolé ; un outil écrit à l’endroit indiqué par ses arguments. Les erreurs inattendues affichent une trace d’exécution brute. Les refus délibérés ne l’affichent pas : chaque porte déclenche une erreur typée qui contient la mesure qui l’a déclenchée, et **aucune d’entre elles n’est une `assert`** ; la suite est exécutée une deuxième fois sous `-O` dans l’environnement CI pour prouver qu’elles se produisent toujours.
- **État de prise en charge** : `main` est le seul état pris en charge. Des versions étiquetées existent (`v0.6.0` est la version actuelle) ; il n’y a pas de politique de rétroportage et pas de SLA.

**Porte de validation.** Le fichier [SHIP_GATE.md](SHIP_GATE.md) contient les portes A à D telles qu’elles sont réellement définies, chaque ligne étant soit vérifiée avec ses preuves, soit ignorée avec la justification correspondante. Les éléments d’identité de la porte souple sont répertoriés honnêtement, y compris celui qui est encore ouvert.

## Licence

MIT : voir [LICENSE](LICENSE). La licence de tout *modèle* utilisé via cet outil est une question distincte, suivie dans `docs/license-map.md`.
