<p align="center">
  <a href="README.ja.md">日本語</a> | <a href="README.zh.md">中文</a> | <a href="README.es.md">Español</a> | <a href="README.fr.md">Français</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.md">English</a> | <a href="README.pt-BR.md">Português (BR)</a>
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

# armatura

**Blocchi l'inquadratura. Il modello la esegue.**

**[Pagina di destinazione e manuale →](https://mcp-tool-shop-org.github.io/armature/)**

Un modello video può produrre movimento, luce e vita che nessun motore di rendering può. Non si può dire *chi
è sullo schermo e dove si trova*. Armatura fornisce esattamente questo: una mesh di personaggio
canonica viene posizionata e animata in Blender senza interfaccia grafica, e il rendering diventa una
**sequenza di controllo** per ogni fotogramma a cui il modello video deve attenersi, in modo che il video generato dall'IA possa presentare un personaggio principale coerente la cui posizione e posa sono note in ogni fotogramma.

**Armatura è la trasformazione da immagine a video con un file GLB invece di un'immagine.** Tutto ciò che è spaziale viene creato, e il modello vi aggiunge la vita. Il risultato è un filmato: film, scene, pose e movimenti dei personaggi, qualsiasi tipo di inquadratura. Un gioco è solo uno dei possibili utilizzi di questo filmato, e non ne definisce i limiti.

Posiziona il tuo personaggio in Blender. Esegui il rendering della sequenza di controllo. Lascia che il modello video aggiunga la vita. La struttura deriva dalla geometria che possiedi; la vita deriva dal modello; l'identità è un elemento nominato e con versioni, che si trova nel prompt e nello stack di riferimento, e non è mai il risultato di una fortuita coincidenza.

```mermaid
flowchart LR
  A["GLB + .pmbank"] --> B["60 Hz IK & Zero-Clip"]
  B --> C["Blender Control Passes"]
  C --> D["Gate ROUTE / PAIR"]
  D --> E["Video Model"]
```

## Installa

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
```

Il pacchetto installabile è **`armature_core`**: i gateway, gli strumenti per il posizionamento e la rotazione, il contratto per le specifiche dell'inquadratura, i calcoli dei canali e i generatori di payload. Ognuno di essi viene importato sotto un semplice CPython, il che consente di testarli e impacchettarli senza che Blender sia presente.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**Gli script di rendering non sono punti di ingresso della console, ed è una scelta deliberata.**
`render_turnaround.py`, `stage_render.py` e i loro elementi correlati vengono eseguiti all'interno dell'**interprete di Blender**: uno script della console nel tuo Python non potrebbe importare `bpy` e fallirebbe alla prima riga, quindi includerne uno sarebbe una promessa che il pacchetto non potrebbe mantenere:

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

Rimanendo qui nel repository, l'invocazione che funziona è quella scritta.
`armature_core.blender_scene` è il singolo modulo che importa `bpy`; `armature check` lo segnala come `needs-blender` invece che come un difetto. `check` indica cosa è vero dell'installazione da cui lo hai eseguito, e non solo cosa viene importato: risolve anche le importazioni locali alla funzione, quindi un checkout del codice sorgente o un'installazione `--no-deps` che manca di OpenCV, Pillow o matplotlib segnala `needs-cv2` /
`needs-PIL` righe, stampa `UNRESOLVED:` ed esce con codice 1, mentre prima stampava "tutti i moduli risolti" in un'installazione le cui funzioni di disegno non potevano essere eseguite. Una riga che fallisce stampa il tipo e il messaggio dell'eccezione; `--json` contiene le stesse righe sotto `module_rows`.

Il pacchetto npm è un **lanciatore, non una porta**: reimplementare una soglia in un secondo linguaggio è il modo in cui una soglia si modifica, quindi reindirizza al Python che contiene la verità e rifiuta, in modo esplicito, con un codice di errore diverso da zero, con l'unico comando che lo risolve, invece di installare qualcosa per tuo conto.

---

## Stato: la tesi viene misurata a livello di prodotto

Fondato il **10-08-2026**. Tredici esperimenti sono stati completati e la tesi è passata da *in fase di test* a **misurata a livello di prodotto**: il personaggio ha ballato sullo schermo, animato dal suo rig e libero, un mondo creato a mano è rimasto coerente fino all'ultimo fotogramma su due set di dati (E12), e **l'identità ora sopravvive a un livello ospitato e addestrato da esseri umani, alimentato solo da riferimenti creati manualmente** (E13), il tutto giudicato dall'occhio del manutentore. L'audit dell'arco di fondazione è disponibile all'indirizzo [docs/audit-first-arc.md](docs/audit-first-arc.md); l'approccio a partire dal 12-08-2026 è un monorepositorio di apprendimento: gli esperimenti dimostrano i percorsi, nessun percorso è canonico per inerzia ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| Area | Riepilogo |
|---|---|
| Esperimenti | **E01–E14 completati** (E05 ritirati a causa di una premessa falsa): arco di controllo, riparazione del rig, prima inquadratura animata, mondo a percorso libero, blocco dell'identità composto e LoRA confronto. |
| Percorsi | **Tre percorsi misurati**: **guidato** (parcheggiato, con licenza valida), **libero** (6.0 / baseline uni_pc + LoRA leva) e **composto** (graduato da E13, divulgato nelle specifiche). |
| Spesa | 22 prove iniziali a 4 crediti ciascuna; E08–E12 hanno richiesto **0 crediti** (fatturazione per ora di GPU); E13 spesi all'interno di 424–844 crediti partner; E14 hanno richiesto **0 crediti partner**. |
| Mappa delle licenze | Ogni dipendenza adottata include un **documento di licenza recuperato** (NON VERIFICATO = NO); i livelli di terze parti aggiungono una **divulgazione per ogni percorso** (decisione del manutentore, 12-08-2026). |
| Controlli della spesa | Il **gate CANON** rifiuta le proposte a pagamento il cui soggetto non può essere abbinato a un canone leggibile dalla macchina, attivandosi **prima** che venga creata la directory di output. |
| Test | Ultima baseline completa misurata (`v0.6.2`, 19-12-2026): **8631 superati** (`78` saltati, `83.01%` copertura di riga su `tools/`); CI applica `>=80%` su Python `3.13` e `-O`. |
| Stato | **v0.11.0** (obiettivo del manifest, in attesa del tag di rilascio; `v0.10.0` è l'ultimo tag git di rilascio): CLI con 18 sottocomandi che puntano a 59 `SURFACE` moduli (`58` CPython + `blender_scene`). |

- **Dettagli sugli esperimenti:** arco di controllo (`E01–E06`), riparazione del rig + approvazione dello scheletro (`E07`), **prima sequenza renderizzata** (`E08`), baseline della catena di animazione (`E09`), guida densificata (`E10`), fallimento critico senza controllo (`E11`), **mondo a percorso libero** a 6.0 / `uni_pc` (`E12`), blocco dell'identità del **percorso composto** (`E13`, inviato, interrotto a spesa zero, riparato, riarmato, eseguito e chiuso entro una data; i punti di riferimento definiscono i mondi decisi dal modello), e **LoRA scena-leva** per il confronto (`E14`: entrambi gli stili LoRAs applicati ai pesi derivati; la figura si mantiene su `technically_color` e fallisce sulla coppia fotorealistica; il vincitore ottiene un livello di file non risolvibile e un obbligo di credito).
- **Dettagli sui percorsi:** **percorso guidato** (elementi del rig renderizzati AAPose → Anima; testato a livello di sequenza, parcheggiato, licenza valida per lo sblocco), **percorso libero** (frame di inizio creato in GLB → livello della telecamera a 6.0 / `uni_pc`; l'identità rimane non ancorata, il mondo gestito si basa su due seed, LoRA scena-leva misurata in E14), **percorso composto** (riferimenti creati in un livello di blocco dell'identità ospitato — identità bloccata, cinematografia decisa dal modello con mondi guidati dai riferimenti; nota di divulgazione nelle specifiche).
- **Dettagli sul Gate CANON:** controlla entrambe le direzioni (il prompt copre il canone; tutto nel prompt *è* canone), trattando un elemento nullo come un **buco piuttosto che un'assenza**, all'interno di ciascuno dei sette costruttori di payload. `--no-canon` su un soggetto che *ha* un canone viene rifiutato; ogni spesa stampa `[canon] ARMED: <subject>` o `[canon] UNGATED: <subject> — <census row reason>` e registra il risultato sotto `gates.CANON`.
- **Dettagli sui test:** `8631` è in aumento rispetto a `8602` a `v0.6.0` dopo aver aggiunto `v0.6.1` `fuzz/` test del corpus e `v0.6.2` `verify.py`, test multipiattaforma `curl` e test di parità del front-end. Le suite post-`v0.6.2` (`external_rig`, `creature_arc`, `rig_audit`, `pose_check`, `grasp`, `mocap_*`, `arachnid_mocap`, `multimorph_mocap`, `wan22_local_driver`, `review_desk` e test di collisione di Sprint 91) vengono rimisurati da CI / verifica seriale prima di taggare `v0.11.0`; gli asset locali del rig vengono omessi visibilmente.
- **Dettagli sullo stato:** aggiunge la suite di collisioni GLB a zero clip di Sprint 91, la locomozione multi-morfologica / aracnide / umanoide e i gate di motion capture, il driver locale Wan 2.2 e OpenSSF `#17830` / `80%` per l'aumento della copertura CI. Non 1.0.0: `filled` e `shotdiag.py` la calibrazione visiva rimane aperta. Vedere di seguito, [CHANGELOG.md](CHANGELOG.md) e [docs/tools.md](docs/tools.md).

### Capacità attuali (obiettivo del manifest `v0.11.0`)

- **Simulazione di collisioni e di indumenti (Sprint 91):** scanner di intersezioni di triangoli GLB a maglia deformata per tutte le parti (`glb_clip_scanner` / `armature clip-scan`, Gate `CLIP_SCAN`), simulazione di drappeggio di cappotto/fibbia/piega con 24 ossa + `enforce_zero_clip_coat_over_legs` (`garment_sim`) e `100%` bracciale/spallaccio rigido accoppiato `SO(3)xR^3` con IK a cono per il polso HEMA (`self_collision_ik`).
- **Morfologia multipla e locomozione aracnide:** codec per quadrupedi/serpenti/bipedi alati `.pmbank` (`1,280 B` / `1,184 B` / `1,408 B`), tracciatore di cinematica video in silhouette, compilatori di rig a doppio contorno geodetico (`FACET-DOGFOOD-04..07`), sintetizzatori multi-clip a 60 Hz con Hard-IK + auditore di maglia deformata LBS (`multimorph_mocap`, Gate `MULTIMORPH_MOCAP`) e mocap aracnide a 8 zampe + `ARACHNID_PMBANK_v1` (`1,052 B`) + IK radiale a 6 porte per artiglio (`arachnid_mocap`, Gate `ARACHNID_MOCAP`).
- **Mocap umanoide, audit del rig e baking:** risolutore di piede inverso a 3 rocker e stabilizzazione della testa vestibolo-oculare (`foot_head_stabilizer`), Gate `MOCAP_QUALITY` + distillatore di ensemble multi-ciclo `.pmbank` (`mocap_quality_gate`), valutazione del rig del personaggio multi-backend (`rig_audit`), test di stress della deformazione LBS FK (`pose_check`), presa cilindrica a cinque dita per arma in forma chiusa (`grasp`, `grasp_gltf`, Gate `GRASP`), C2 `SO(3)` flusso / baking multi-clip a 60 Hz glTF / `1,584 B` matematica procedurale Troje `K=8` `.pmbank` (`so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`), retargeting ibrido UE5 / `SOMA77` video-lift (`mocap_glb_retarget`, `mocap_retarget`), ingestione di rig GLB esterno (`external_rig`) e C1 archi di movimento di creature/navi (`creature_arc`).
- **Strumenti e procedure di ingegneria per lo studio locale:** driver locale Split-Expert pure-stdlib Wan 2.2 A14B (`wan22_local_driver`), Review Desk localhost MP4 con confronto A/B sincronizzato e `B` segnalibri per fotogrammi (`review_desk`), ispettore/verificatore unificato a 7 formati `.pmbank` (`pmbank_inspect` / `armature pmbank`, Gate `PMBANK`), cross-platform `curl` + stdlib `verify.py`, OpenSSF `#17830`, `80%`, livello di copertura CI, `fuzz/` corpus e CLI a 18 sottocomandi che punta a 59 `SURFACE` moduli (`58` CPython + `blender_scene`).

### Cosa viene misurato (l'arco corrente)

- **L'identità si mantiene** — guidata (E08: l'immagine del volto corrisponde a quella del gemello durante la ripresa) *e*
non ancorata (E11, onda 1: ogni dettaglio fino all'ultimo fotogramma, senza riferimenti, senza visione di clip,
senza segnale di guida). L'occhio del responsabile è il verdetto definitivo per entrambi.
- **La telecamera obbedisce a un controllo esplicito su un singolo pixel** sui pesi del livello della telecamera (E11, onda 3) —
e si sposta senza un comando (E11, onda 1).
- **La densità influenza il segnale, non le prestazioni** (E10) — il ricampionamento attenua i passaggi del 41%,
le prestazioni del 8,6%; comunque adottato in base all'osservazione: più fotogrammi al secondo danno un risultato migliore.
- **Una riga di licenza non è una richiesta di cablaggio** (E11, onda 2) — un modello mappato Apache e un grafico che
non lo ha mai caricato hanno prodotto 65 fotogrammi di rumore con ogni fotogramma verde. Ora esiste la coppia di fotogrammi.
- **La composizione della scena è volatile in base al seme** (E10 / E11) — un testo identico ha ricomposto il mondo
completamente in base ai semi. **Un'affermazione sulla scena richiede due semi prima che diventi una proprietà.**
- **Un mondo definito si mantiene** (E12) — una stanza reale nel fotogramma iniziale sopravvive fino all'ultimo fotogramma
su due semi nel livello della telecamera, con un solo attributo variabile assegnato all'immagine iniziale tramite la differenza dei campi.
Lo stesso livello ha gestito un vuoto di previsualizzazione, mantenendo un vuoto (E11, onda 3): i mondi vengono creati, quindi mantenuti.
- **Il catalogo 6.0 / uni_pc è la base del livello della telecamera** (E12) — la
premessa 3.5 / euler ereditata è scesa al suo livello: nelle impostazioni del catalogo, gli stessi semi che hanno perso una
parte e ne hanno fatta crescere un'altra mantengono la figura fino a f80. Il costo è definito: una maggiore aderenza ha spinto
la **clausola di identità non definita** sul gruppo di persone con un solo seme su due; il prompt definito per il soggetto è la leva promossa.
- **L'identità sopravvive a un livello ospitato alimentato solo da riferimenti creati** (E13) — su wan2.7,
nel riferimento al video, entrambi i bracci, entrambi i semi, l'artista di legno stilizzato è apparso come
lo stesso personaggio agli occhi del responsabile, attraverso un modello addestrato da un essere umano. Tre previsioni cieche
in due sessioni si aspettavano che il livello sovrascrivesse la struttura non umana; nessuna era corretta:
il pessimismo unidirezionale su questi modelli è ora registrato come dottrina di calibrazione.
- **I riferimenti di base guidano i mondi decisi dal modello e dominano il caos dei semi in quel livello**
(E13) — le piastre grigie hanno generato uno studio grigio, una clip di un bar caldo ha generato un interno caldo e entrambi
i semi per braccio sono stati d'accordo. L'attribuzione del meccanismo (sanguinamento della piastra rispetto all'impostazione predefinita dello studio) è onestamente aperta
in quattro generazioni; un'affermazione di livello di proprietà si basa sulla legge dei due semi in un follow-up progettato.
- **Un VIDEO costruito raggiunge i socket VIDEO** (E13) — non esiste un percorso di caricamento per le clip, ma
81 fotogrammi creati sono stati assemblati nel grafico (`CreateVideo`) e accettati in un socket video di riferimento. Ogni input di tipo VIDEO sulla piattaforma è, in linea di principio, raggiungibile dai fotogrammi creati.

### Cosa non è

- **Braccia e mani in movimento.** Ancora in errore su f80 con entrambi i semi e in entrambe le impostazioni (E12).
La leva è ridefinita come **prima di tutto presentazione** — posizionamento del polso e della telecamera, dalla
diagnosi del responsabile sul GLB (l'artiglio è un artefatto di proiezione, non un danno alla mesh) —
con la chirurgia della mesh come soluzione di riserva, mai come primo passo.
- **L'affermazione della telecamera sui mondi fotografici.** 0/81 rilevamenti dell'orizzonte su tutte e quattro le clip E12
è un rilevatore che desidera una cucitura che questo mondo non ha — registrato in modo cieco prima
dell'invio, mai convertito in un risultato della telecamera. Uno **strumento della telecamera senza cuciture** è dovuto
prima che venga letto qualsiasi numero di telecamera in una stanza reale.
- **La libreria di narrazione** (consultare #7): punti finali della sequenza, prompt per ogni sezione, condizionamento dell'area temporale del video, embedding della telecamera — adottato, con licenza ove necessario, non testato.

Una risposta negativa rimane un successo completo qui: il fallimento di E11 ha portato a tre fotogrammi, due leggi
e la forma esatta del lavoro successivo, e la tabella di marcia lo diceva prima che arrivassero le prove.

## Come funziona questo repository

- [docs/engineering-rules.md](docs/engineering-rules.md) — le regole ingegneristiche che il codice applica (il gate di licenza,
i crediti limitati, i gate che aumentano anziché affermare e il giudizio sull'identità visiva).
- [docs/ROADMAP.md](docs/ROADMAP.md) — l'intero processo di creazione, sessione per sessione, con i punti di controllo
definiti in anticipo.
- `docs/experiments/` — ogni modifica non banale viene eseguita come un esperimento numerato:
**specifiche prima del lavoro → rapporto dopo → giudizio dell'esperto alla fine.**
- `docs/license-map.md` — la mappa verificata per l'uso commerciale. Nulla entra nella pipeline senza
un documento di licenza recuperato.

Il metodo è ereditato da [facet](https://github.com/mcp-tool-shop-org/facet), dove è stato pagato: nella sessione di fondazione di facet, sei affermazioni ereditate sono state falsificate, ciascuna in pochi minuti, perché ciascuna era accanto a un codice eseguibile. armature è a valle di facet: facet taglia e dipinge la figura; armature la mette in scena e la esegue.

## Come eseguirlo

`armature_core` si installa da PyPI (sopra); il **registro degli esperimenti e gli strumenti di rendering** sono questo repository, clonati ed eseguiti — nessun servizio, nessun daemon. Ogni strumento viene invocato direttamente:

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

Ogni strumento, in base a come viene eseguito, con la sua descrizione di una riga: [docs/tools.md](docs/tools.md)
(generato dalle docstring di tutti gli 80 strumenti di livello superiore, 25-12-2026; precedente ai moduli della libreria Sprint 86–91 `armature_core`).

### Lettura di un arresto

Ogni strumento CPython restituisce **0** quando ha eseguito correttamente l’operazione prevista, **2** in caso di rifiuto intenzionale (un gate viene disattivato, una condizione preliminare non è soddisfatta, un argomento viene rifiutato) e **1** in caso di errore. Un rifiuto o un errore generano esattamente una riga nel formato `<TOOL>_HALT {json}`, il cui record contiene sei chiavi: `tool`, `outcome`, `gate`, `error`, `message`, `evidence`, dove `outcome` è una delle tre frasi (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `ERRORE — messaggio di errore non gestito`), ``), che rappresenta il testo del rifiuto, e `evidence.clause` è la parola leggibile dalla macchina su cui si basa la diramazione della chiamata; il vocabolario delle clausole è gestito dalla suite (`tests/test_refusal_clauses.py`). Il successo è un indicatore che lo strumento ottiene tramite un effetto (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), e non semplicemente tramite il codice di uscita; `blender -b -P` restituisce 0 quando un’eccezione di uno script si propaga, ed è per questo che gli strumenti di Blender utilizzano la stessa riga di interruzione tramite un gestore locale e cinque degli strumenti di rigging scrivono anche un `halt.json` accanto agli output che non hanno prodotto. L’unica implementazione del contratto CPython è `armature_core.parts.run_tool_main`; la sua docstring è la specifica. Il record viene stampato in formato JSON rigoroso, lasciando il testo dello strumento come testo; quando la codifica del terminale non può gestire un carattere, la riga utilizza una sequenza di escape `\uXXXX` per quel carattere invece di non essere stampata, e il codice di uscita rimane inalterato in entrambi i casi.

Tre famiglie di strumenti di rifiuto sono state introdotte con il passaggio Stage C (2026-09-06) e leggono le stesse informazioni ovunque:

- **Uno strumento che sovrascriverebbe gli artefatti di un'esecuzione precedente:** il grafico e il record di una build, i fotogrammi di un rendering, rifiuta con la clausola `output_already_exists` e li nomina (una build nomina sia i file che entrambi gli hash); `--overwrite` li sostituisce e il record di successo contiene quindi `out_dir_pre_existed` e `overwrote`. L'unico builder che si trova sotto il `out_dir_not_empty` di Gate CANON rifiuta un `--out` non vuoto un gate prima e non accetta alcun flag.
- **Uno strumento che attende:** una codifica, una decodifica, un rendering, un download, stampa una riga di avanzamento in minuscolo su stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, prima e dopo l'attesa (e per ogni elemento quando il lavoro è quantificabile); stdout contiene ancora solo la riga di successo o di interruzione. Ogni sottoprocesso contiene un limite derivato dal lavoro e un limite che viene raggiunto è un rifiuto per nome (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) che nomina il lavoro parziale su disco e non riprova mai; nel percorso a pagamento, un tentativo di riprova comporta costi che non hanno compensazione.
- **Un gate che si attiva dopo che la directory di output esiste** lo comunica: il rifiuto nomina la directory, indica che contiene un lavoro parziale e non è un risultato e indica il passaggio successivo supportato.

### Esecuzione della suite

```bash
# Windows, from the repo root on the repo venv — never the system Python
.venv\Scripts\python.exe -m pytest -q
# Linux / macOS
.venv/bin/python -m pytest -q
```

### Leve ambientali opzionali

| Variabile | Scopo | Valore predefinito / Fallback |
|---|---|---|
| `PYTHONPATH` / `ARMATURE_RECORD_INDEX` | Copia di lavoro del fratello `record-index` importata dai test di indice | Non impostato (i test di indice vengono saltati per nome) |
| `ARMATURE_BLENDER` | Eseguibile Blender utilizzato dai test che utilizzano Blender | Non impostato (i test Blender vengono saltati in modo visibile) |
| `ARMATURE_GIT` | Eseguibile `git` invocato dal test di packaging | Sistema `git` su `PATH` |
| `ARMATURE_FFMPEG` | Sovrascrittura del binario FFmpeg per `tools/encode_control.py` e `wan22_local_driver.py` | Prima di `imageio-ffmpeg` e `PATH` |
| `ARMATURE_TWIN_PROMPT_JSON` | JSON con prompt gemello del facet E33 letto da `build_animate_payload.identity_clause` | `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json` |
| `ARMATURE_E09_PROVENANCE` | Percorso del fixture di previz E09 per `render_provenance.json` | `outputs/E09/b2-a3-render-lifted/render_provenance.json` |
| `ARMATURE_WARDEN_GLB` | GLB multi-clip di eroe memorizzato in cache per `tests/test_collision_aware_glb.py` | Non impostato (i test di integrazione vengono saltati) |
| `ARMATURE_CURL_BIN` | Sovrascrittura dell'eseguibile nativo `curl` in `tools/fetch_run.py` | `curl.exe` su Windows, `curl` su POSIX |
| `ARMATURE_PYTHON` | Sovrascrittura dell'eseguibile Python per `npm/bin/armature.mjs` e `tools/render_performer.py` | `<repo>/.venv`, quindi `sys.executable` |
| `ARMATURE_FONT_DIR` | Directory di font aggiuntive separate da `os.pathsep`, cercate in `tools/sheet_compose.py` | Cercate prima delle directory di font della piattaforma |
| `ARMATURE_INDEX_DB` | Sovrascrittura del percorso di indice SQLite in `tools/armature_index.py` | `docs/index/armature.db` |

La ricetta esatta di CI è il lavoro `python-tests` in `.github/workflows/ci.yml`; `verify.py` (multipiattaforma) e `verify.ps1` (Windows PowerShell 7.4+) eseguono la stessa suite due volte (una volta sotto `-O`) e quindi creano il pacchetto e lo installano in due ambienti puliti (wheel e sdist).

Il blocco `ceiling` di una specifica di seed contiene i numeri che definiscono i limiti: `submissions`, la suddivisione per braccio o per ondata, `counted_in`, `note`. La cronologia delle correzioni alla base di questi numeri ha una sede in [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (spostata lì da otto copie identiche all'interno della specifica il 2026-09-06; `specs/*.json` è passato da 80.321 a 45.585 byte).

| Runtime | Requisito |
|---|---|
| Piattaforma | Windows 11 sul rig (Omen 45L, RTX 5090). I test ermetici vengono eseguiti anche su `ubuntu-latest` in CI; i test dipendenti da Blender vengono saltati in modo visibile quando Blender è assente anziché passare in silenzio. |
| Python | `>=3.11,<3.15` per i metadati del pacchetto; CI esegue `3.11` e `3.13`, l'ambiente virtuale del rig esegue `3.14`. Le dipendenze di runtime vengono installate tramite `pip install armature-studio`; gli strumenti di sviluppo/test tramite `pip install -e ".[dev]"`. |
| Blender | 5.2, solo in modalità headless. Una sessione GUI live produce artefatti senza parametri registrati e una ricetta che non riproduce il suo output non è una ricetta. |
| Node | il launcher `armature` (`npm/`) viene testato sulle versioni 18 e 22 in CI; il sito sotto `site/` viene compilato sulla versione 22. |
| Generazione | viene eseguita su Comfy Cloud e inviata dall'operatore; il rendering e la misurazione vengono eseguiti localmente. |

- **Dipendenze Python:** `pip install armature-studio` installa `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy` e `pygltflib`: le dipendenze di runtime che il codice importa effettivamente (dichiarate a partire dal passaggio di controllo della salute della terza ondata; un'installazione pulita in precedenza importava `armature_core` e falliva al primo tentativo di disegno).
- **Extra di sviluppo (`pip install -e ".[dev]"`):** aggiunge `pytest`, `opencv-python-headless==5.0.0.93` e `matplotlib==3.11.2` fissati per i test di pose-raster stabili, `build>=1.5,<2`, `requests>=2.32,<3`, `coverage>=7.6,<8`, `pip-audit>=2.7,<3` e `setuptools>=83.0.0,<85`.

I percorsi assoluti del rig sono incorporati in molti strumenti e documenti: non sono segreti, ma ciò significa che la maggior parte degli strumenti non funzionerà senza modifiche su un'altra macchina.

## Regole fondamentali che definiscono tutto ciò che accade qui

**Nessun modello non commerciale, mai, inclusi gli esperimenti.** CC-BY-NC, le licenze solo per la ricerca e solo per uso accademico sono esplicitamente vietate. Una conclusione tratta da un modello vietato è una conclusione che deve essere scartata, quindi non inizia mai.

**Le metriche sono strumenti diagnostici; la decisione finale spetta al manutentore.** Che la figura sullo schermo rappresenti lo stesso personaggio canonico, e che nessuna metrica possa approssimarlo. Ogni esperimento di generazione crea una
**tabella di controllo | output | riferimento | provenienza** prima di fornire qualsiasi dato numerico.

**I crediti cloud hanno un limite massimo prima di essere utilizzati.** I crediti utilizzati non possono essere annullati, quindi ogni specifica indica il limite massimo per ciascuna configurazione.

**I percorsi rivelano cosa viene utilizzato insieme ad essi** (decisione del manutentore, 2026-08-12). Qualsiasi percorso che attraversa un livello di terze parti documenta l'utilizzo dei dati e le politiche di addestramento dei suoi fornitori, i suoi obblighi di divulgazione dei contenuti AI e la sua politica sui watermark, basati sui documenti recuperati dalla mappa delle licenze. I percorsi completamente locali indicano che nulla lascia l'ambiente. Un percorso privo della sua nota di divulgazione è incompleto: la prima applicazione utilizza la specifica E13.

## Modello di fiducia e di minaccia

La politica completa è [SECURITY.md](SECURITY.md), valutata rispetto all'albero piuttosto che semplicemente affermata.
La versione breve:

- **Dati elaborati:** mesh, rendering, video, immagini e JSON su disco locale, nei percorsi specificati nella riga di comando, più `docs/index/armature.db`, un indice SQLite *derivato* da questo repository. Le risorse canoniche vengono utilizzate in sola lettura da alberi correlati e non vengono mai scritte.
- **Dati NON elaborati:** nessun tipo di credenziale è presente in questo repository: nessuno è memorizzato nei file tracciati e una scansione di tutti i file tracciati per chiavi, token, blocchi di chiavi private e assegnazioni di segreti inline con prefisso del fornitore restituisce zero corrispondenze. Quando si invoca esplicitamente il caricamento/l'invio (`build_uploads_payload.py` / `build_submit_payload.py --live`),
il valore `COMFY_CLOUD_API_KEY` viene letto dall'ambiente e passato a `curl -K -` (`curl.exe` su Windows, `curl` su POSIX) solo tramite stdin (mai argv, mai scritto su disco). **Non vengono raccolti o inviati dati di telemetria, analisi o conteggio dell'utilizzo;** non è prevista alcuna opzione di esclusione perché non c'è nulla da cui escludersi.
- **Traffico di rete:** zero librerie di rete di terze parti sono importate in `tools/` (`tests/test_packaging.py:34` contiene un'unica eccezione relativa ai metadati, `import requests.utils` per `NETRC_FILES`, senza chiamate di rete). Quattro strumenti di routing cloud eseguono comandi su `curl` nativo (`curl.exe` su Windows, `curl` su POSIX) tramite HTTPS solo quando vengono invocati (`fetch_run.py`, `fetch_t2v_run.py`, `build_uploads_payload.py` e `build_submit_payload.py --live`);
`build_routes_payload.py` delega a questi strumenti senza un percorso di rete separato.
Due moduli di studio locali opzionali (`review_desk.py` e `wan22_local_driver.py`) utilizzano la libreria HTTP standard di Python, collegata a `127.0.0.1` per impostazione predefinita quando vengono invocati esplicitamente dall'operatore.
Nient'altro qui effettua chiamate di rete.
- **Autorizzazioni:** autorizzazioni utente ordinarie. Nessun aumento di privilegi, nessuna installazione di servizi, nessuna scrittura nel registro di sistema o nelle impostazioni di sistema.
- **Gli aspetti critici, divulgati piuttosto che nascosti:** le operazioni sui file non sono eseguite in un ambiente isolato; uno strumento scrive ovunque indichino i suoi argomenti. I fallimenti imprevisti stampano un tracciato di errore completo. I rifiuti intenzionali non lo fanno: ogni controllo solleva un errore tipizzato che contiene la misurazione che lo ha attivato e **nessuno di essi è un `assert`:** la suite viene eseguita una seconda volta in `-O` in CI per dimostrare che continuano a sollevare l'errore.
- **Stato del supporto:** `main` è l'unico stato supportato. Esistono versioni con tag (`v0.11.0` è l'obiettivo del manifest corrente, in attesa del rilascio del tag; `v0.10.0` è l'ultimo tag git rilasciato); non esiste una politica di backport e non esiste un SLA.

**Governance e comunità.** [GOVERNANCE.md](GOVERNANCE.md) documenta l'autorità del manutentore, la firma dei rilasci e la mappa delle prove delle OpenSSF migliori pratiche (`projects/17830`) / OSPS Baseline.
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) adotta il Contributor Covenant v2.1.

**Controllo del rilascio.** [SHIP_GATE.md](SHIP_GATE.md) contiene i controlli rigorosi A–D così come sono effettivamente, con ogni riga verificata con le relative prove o saltata con la motivazione. Tutti gli elementi di controllo meno rigorosi sono verificati.

## Licenza

MIT: vedere [LICENSE](LICENSE). La licenza di qualsiasi *modello* utilizzato tramite questo strumento è una questione separata, tracciata in `docs/license-map.md`.
