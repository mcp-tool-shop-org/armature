<p align="center">
  <a href="README.ja.md">日本語</a> | <a href="README.zh.md">中文</a> | <a href="README.es.md">Español</a> | <a href="README.fr.md">Français</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.md">English</a> | <a href="README.pt-BR.md">Português (BR)</a>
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

# armatura

**Blocchi l'inquadratura. Il modello la esegue.**

**[Pagina di destinazione e manuale →](https://mcp-tool-shop-org.github.io/armature/)**

Un modello video può produrre movimento, luce e vita che nessun motore di rendering può. Non si può dire *chi è sullo schermo e dove si trova*. Armatura fornisce esattamente questo: una mesh di personaggio canonica viene posizionata e animata in Blender senza interfaccia grafica e il rendering diventa una **sequenza di controllo** per ogni fotogramma a cui il modello video deve attenersi, in modo che il video generato dall'IA possa presentare un personaggio principale coerente la cui posizione e posa sono note in ogni fotogramma.

**Armatura è la trasformazione da immagine a video con un file GLB invece di un'immagine.** Tutto ciò che è spaziale viene creato e il modello vi aggiunge la vita. Il risultato è un filmato: film, scene, pose e movimenti dei personaggi, qualsiasi tipo di inquadratura. Un gioco è solo uno dei possibili utilizzi di questo filmato, non il limite dello strumento.

Posiziona il tuo personaggio in Blender. Esegui il rendering della sequenza di controllo. Lascia che il modello video aggiunga la vita. La struttura deriva dalla geometria che possiedi; la vita deriva dal modello; l'identità è un elemento denominato e versionato che si trova nel prompt e nello stack di riferimento, e non è mai il risultato fortuito di un fotogramma casuale.

## Installa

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
armature review --help
armature arachnid --help
armature mocap-gate --help
armature wan22 --help
```

Il pacchetto installabile è **`armature_core`**: i gate, gli strumenti per l'inquadratura e la rotazione, il contratto per le specifiche dell'inquadratura, le formule per i canali e i generatori di payload. Ognuno di essi viene importato sotto un semplice CPython, il che consente di testarli e impacchettarli senza che Blender sia presente.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**Gli script di rendering non sono punti di ingresso della console, ed è intenzionale.**
`render_turnaround.py`, `stage_render.py` e i loro elementi correlati vengono eseguiti all'interno dell'**interprete di Blender**: uno script della console sul tuo Python non potrebbe importare `bpy` e fallirebbe alla prima riga, quindi includerne uno sarebbe una promessa che il pacchetto non può mantenere:

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

Rimanendo qui nel repository, l'invocazione che funziona è quella scritta.
`armature_core.blender_scene` è il singolo modulo che importa `bpy`; `armature check` lo segnala come `needs-blender` anziché come un difetto. `check` indica cosa è vero dell'installazione da cui lo hai eseguito, e non solo cosa viene importato: risolve anche le importazioni locali alla funzione, quindi un checkout del codice sorgente o un'installazione `--no-deps` che manca di OpenCV, Pillow o matplotlib segnala `needs-cv2` / `needs-PIL` righe, stampa `UNRESOLVED:` ed esce con codice 1, mentre prima stampava "tutti i moduli risolti" in un'installazione le cui funzioni di disegno non potevano essere eseguite. Una riga che fallisce stampa il tipo e il messaggio dell'eccezione; `--json` contiene le stesse righe sotto `module_rows`.

Il pacchetto npm è un **lanciatore, non una porta**: reimplementare una soglia in un secondo linguaggio è il modo in cui una soglia si modifica, quindi reindirizza al Python che contiene la verità e rifiuta, in modo esplicito, con un codice di errore diverso da zero, con l'unico comando che lo risolve, invece di installare qualcosa per tuo conto.

---

## Stato: la tesi viene misurata a livello di prodotto

Fondato il **10-08-2026**. Tredici esperimenti sono stati completati e la tesi è passata da *in fase di test* a **misurata a livello di prodotto**: il personaggio ha ballato sullo schermo, animato dal suo rig e libero, un mondo creato a mano è rimasto inalterato fino all'ultimo fotogramma su due set di dati (E12) e **l'identità ora sopravvive a un livello ospitato, addestrato da esseri umani, alimentato solo con riferimenti creati** (E13), il tutto giudicato dall'occhio del manutentore. L'audit dell'arco di fondazione è disponibile all'indirizzo [docs/audit-first-arc.md](docs/audit-first-arc.md); l'approccio dal 2026-08-12 è un monorepo di apprendimento: gli esperimenti dimostrano i percorsi, nessun percorso è canonico per inerzia ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| | |
|---|---|
| Esperimenti | **E01–E14 completati** (E05 ritirato sulla base di una premessa falsa), l'arco di controllo (E01–E06), la riparazione del rig + l'approvazione dello scheletro (E07), **la prima inquadratura animata** (E08), la base della catena pulita (E09), l'adozione di un sistema di controllo più denso (E10), il percorso senza controllo, tre fasi che portano a un fallimento istruttivo (E11), **il percorso libero ottiene un mondo** e la base 6.0 / uni_pc (E12), **il percorso composto risponde alla sua domanda** (E13, inviato, interrotto con spesa pari a zero, riparato da un arco di supporto, riarmato, eseguito e completato in una sola data: l'identità è mantenuta dall'occhio del manutentore; i riferimenti di base guidano i mondi decisi dal modello), **la scena LoRA con prezzo live** (E14, il confronto: entrambi gli stili LoRAs si applicano ai pesi derivati; il personaggio si mantiene su `technically_color` e fallisce sulla coppia fotorealistica; il vincitore ha un livello di file non risolvibile e un obbligo di credito, entrambi registrati). |
| Percorsi | **tre, misurato** — il **percorso predefinito** (gli elementi AAPose renderizzati tramite rig vengono trasmessi ad Animate; testato a livello di inquadratura, memorizzato e approvato per la sua versione finale) · il **percorso libero** (la sequenza iniziale creata in GLB viene trasmessa al livello della telecamera alla baseline 6.0 / uni_pc; l’identità rimane non ancorata, un mondo gestito manualmente si basa su due elementi, e la leva della scena LoRA viene misurata in tempo reale — E14) · il **percorso composito** (i riferimenti vengono inseriti in un livello di blocco dell’identità ospitato — graduato da E13: identità bloccata, cinematografia definita dal modello con mondi guidati da ciò che i riferimenti contengono; nota di divulgazione nelle specifiche) |
| Spesa | 22 prove nell'arco di fondazione a 4 crediti ciascuna; l'arco E08–E12 ha registrato **0 crediti** (fatturazione per ora di GPU) entro i limiti per esperimento; le **quattro generazioni di E13 rappresentano la prima spesa in crediti partner del repository, all'interno dell'intervallo predefinito di 424–844**; le due generazioni di E14 hanno registrato **0 crediti partner** con un limite di due generazioni, raggiunto esattamente. |
| Mappa delle licenze | ogni dipendenza adottata ha un **documento di licenza recuperato**; NON VERIFICATO è trattato come NO; i percorsi attraverso i livelli di terze parti includono anche **la divulgazione per percorso** (decisione del manutentore, 2026-08-12); lo scopo dichiarato del gate è la pubblicazione dell'arte dello studio. |
| Gate di spesa | **Gate CANON** rifiuta un contributo a pagamento il cui argomento non può essere associato a un canone leggibile da una macchina: la superficie è la riga, un elemento nullo è un **vuoto piuttosto che un'assenza**, e entrambe le direzioni vengono verificate (il prompt copre il canone; tutto nel prompt *è* canone). Si attiva **prima** che venga creata la directory di output, all'interno di ciascuno dei sette moduli di generazione del payload, perché il passaggio irreversibile di cui questo repository si occupa è la scrittura di un payload. L'elusione è supportata da un censimento: `--no-canon` su un argomento che *ha* un canone viene rifiutato, non accettato; e poiché ha superato il primo controllo di integrità, è **chiaro in ogni operazione**: ogni modulo stampa `[canon] ARMED: <subject>` e, in caso di elusione del censimento, `[canon] UNGATED: <subject> — <the census row's reason>`, in modo che un registro di build distingua un vuoto convalidato da un argomento il cui canone non è mai stato scritto; e registra il risultato sotto `gates.CANON`, in modo che nessuna registrazione possa lasciare irrisolta la questione se il canone sia stato attivato o eluso. |
| Test | **8631 test superati sulla piattaforma** (`78` saltati, copertura del `83.01%`% su `tools/`; in aumento rispetto a `8602` a `v0.6.0` dopo l'aggiunta di `v0.6.1` `fuzz/` test del corpus e `v0.6.2` `verify.py`, test multipiattaforma `curl` e test di parità di base), identici sotto `-O`; CI applica una copertura del `>=80%`% su Python `3.13` e salta gli asset locali della piattaforma in modo evidente. |
| Stato | **v0.10.0** — risolutore inverso a 3 leve per umanoidi e stabilizzazione vestibolo-oculare della testa (`foot_head_stabilizer`), Gate `MOCAP_QUALITY` + distillatore di ensemble multi-ciclo `.pmbank` (`mocap_quality_gate`), driver pure-stdlib Split-Expert locale Wan 2.2 A14B (`wan22_local_driver`), mocap di aracnide a 8 zampe + `ARACHNID_PMBANK_v1` (`1,052 B`) + IK radiale a 6 leve (`arachnid_mocap`, Gate `ARACHNID_MOCAP`), Review Desk localhost MP4 (`review_desk`), valutazione del rig del personaggio multi-backend (`rig_audit`), test di stress della deformazione LBS FK (`pose_check`), presa cilindrica a cinque dita in forma chiusa (`grasp`, `grasp_gltf`, Gate `GRASP`), C2 `SO(3)` flusso / 60 Hz multi-clip glTF baking / `1,584 B` Troje `K=8` `.pmbank` matematica procedurale (`so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`), retargeting ibrido UE5 / `SOMA77` video-lift (`mocap_glb_retarget`, `mocap_retarget`), ingestione di rig GLB esterno (`external_rig`), C1 archi di movimento di creature/navi (`creature_arc`), multipiattaforma `curl` + stdlib `verify.py`, OpenSSF `#17830`, `80%` aumento della copertura CI, `fuzz/` corpus e CLI a 15 sottocomandi su 54 `SURFACE` moduli. Non è la versione 1.0.0: `filled` e `shotdiag.py` la calibrazione visiva rimane aperta. |

### Cosa viene misurato (l'arco corrente)

- **L'identità viene mantenuta** — grazie a un controllo preciso (E08: l'immagine del volto corrisponde a quella del gemello durante l'intera sequenza) *e*
senza alcun riferimento (E11, sequenza 1: ogni dettaglio viene mantenuto fino all'ultimo fotogramma, senza riferimenti, senza visione basata su clip,
senza segnale di controllo). L'occhio dell'operatore è il giudice finale in entrambi i casi.
- **La telecamera risponde a un controllo esplicito su un singolo pixel** sui pesi della telecamera (E11, sequenza 3) —
e si muove in modo non controllato anche senza (E11, sequenza 1).
- **La densità influenza il segnale, non le prestazioni** (E10) — il ricampionamento attenua i passaggi del 41%,
le prestazioni del 8,6%; tuttavia, viene comunque adottato in base all'osservazione visiva: un numero maggiore di fotogrammi al secondo produce un risultato migliore.
- **Una riga di licenza non è una richiesta di collegamento** (E11, sequenza 2) — un modello Apache mappato e un grafico che
non lo ha mai caricato hanno prodotto 65 fotogrammi di rumore con ogni fotogramma verde. Ora esiste la funzione Gate PAIR.
- **La composizione della scena è volatile in base al seme** (E10 / E11) — un testo identico ha ricomposto l'intero mondo
in base ai diversi semi. **Un'affermazione sulla scena richiede due semi prima di poter essere considerata una proprietà.**
- **Un mondo coerente viene mantenuto** (E12) — una stanza reale nel fotogramma iniziale sopravvive fino all'ultimo fotogramma
su due semi nella gerarchia della telecamera, con un singolo attributo variabile assegnato all'immagine iniziale tramite la differenza di campo.
La stessa gerarchia ha mantenuto una visualizzazione preliminare vuota (E11, sequenza 3): i mondi vengono creati e poi mantenuti.
- **Il valore 6.0 / uni_pc del catalogo rappresenta il valore di riferimento per la gerarchia della telecamera** (E12) — il valore ereditato
3.5 / euler è diminuito fino a raggiungere il proprio livello: nelle impostazioni del catalogo, gli stessi semi che hanno perso una
parte del corpo e ne hanno fatta crescere un'altra mantengono la figura fino a f80. Il costo è definito: una maggiore aderenza ha spinto
la **clausola di identità non limitata** sul gruppo di persone utilizzando un solo seme su due; il prompt con ambito sul soggetto è la leva principale.
- **L'identità sopravvive in una gerarchia ospitata alimentata solo da riferimenti creati** (E13) — su wan2.7,
il riferimento al video, entrambi i bracci, entrambi i semi, l'artista stilizzato in legno è apparso come lo stesso personaggio agli occhi dell'operatore, grazie a un modello addestrato con dati umani. Tre previsioni indipendenti
in due sessioni si aspettavano che la gerarchia sovrascrivesse la struttura non umana; nessuna era corretta:
il pessimismo unidirezionale su questi modelli è ora documentato come dottrina di calibrazione.
- **I riferimenti di base guidano i mondi decisi dal modello e dominano il caos dei semi in quella gerarchia**
(E13) — le piastre grigie hanno generato un set grigio, un breve video di un bar caldo ha generato un interno caldo e entrambi
i semi per braccio sono stati concordi. L'attribuzione del meccanismo (sfuocatura della piastra rispetto al valore predefinito del set) è chiaramente visibile
in quattro generazioni; un'affermazione di livello di proprietà è applicata in base alla legge dei due semi in un follow-up progettato.
- **Un VIDEO costruito raggiunge i socket VIDEO** (E13) — non esiste un percorso di caricamento per i clip, ma
81 fotogrammi creati sono stati assemblati nel grafico (`CreateVideo`) e accettati in un socket video di riferimento. Ogni input di tipo VIDEO sulla piattaforma è, in linea di principio, accessibile dai fotogrammi creati.

### Cosa non viene misurato

- **Braccia e mani in movimento.** Ancora in errore a f80 su entrambi i semi e con entrambe le impostazioni (E12).
La leva è ridefinita con un approccio **orientato alla presentazione** — posizionamento del polso e della telecamera,
dalla diagnosi del manutentore sul GLB (il granchio è un artefatto di proiezione, non un danno alla mesh) —
con la chirurgia della mesh come soluzione di riserva, mai come primo passo.
- **L'affermazione della telecamera sui mondi fotografici.** 0/81 rilevamenti dell'orizzonte su tutte e quattro le clip E12
è un rilevatore che desidera una cucitura che questo mondo non ha: registrato alla cieca prima dell'invio, mai convertito in un risultato della telecamera. Uno **strumento della telecamera senza cuciture** è dovuto
prima che venga letto qualsiasi numero della telecamera in una stanza reale.
- **La libreria di narrazione** (vedere #7): punti finali della sequenza, prompt per ogni sezione, condizionamento dell'area temporale del video, embedding della telecamera: adottato, con licenza ove necessario, non testato.

Una risposta negativa rimane comunque un successo completo in questo caso: il fallimento di E11 ha portato a tre modifiche, due regole e la forma esatta del lavoro successivo, e la tabella di marcia lo prevedeva prima che arrivassero le prove.

## Come funziona questo repository

- [docs/engineering-rules.md](docs/engineering-rules.md) — le regole di progettazione che il codice applica (il controllo delle licenze, i crediti limitati, i controlli che verificano piuttosto che affermare, e la valutazione dell'identità visiva).
- [docs/ROADMAP.md](docs/ROADMAP.md) — l'intero processo di creazione, sessione per sessione, con i punti critici definiti in anticipo.
- `docs/experiments/` — ogni modifica significativa viene eseguita come un esperimento numerato:
**specifiche prima del lavoro → report dopo → valutazione finale dell'esperto.**
- `docs/license-map.md` — la mappa verificata per l'uso commerciale. Nulla entra nel flusso di lavoro senza un documento di licenza recuperato.

Il metodo è ereditato da [facet](https://github.com/mcp-tool-shop-org/facet), dove è stato pagato: nella sessione di fondazione di facet, sei affermazioni ereditate sono state falsificate, ciascuna in pochi minuti, perché ciascuna era accanto a codice eseguibile. armature è a valle di facet: facet taglia e dipinge la figura; armature la mette in scena e la esegue.

## Come eseguirlo

`armature_core` si installa da PyPI (sopra); il **registro degli esperimenti e gli strumenti di rendering** sono questo repository, clonati ed eseguiti: nessun servizio, nessun daemon. Ogni strumento viene invocato direttamente:

```
python tools/<name>.py --help                       # the 58 CPython instruments: measurement, sheets, payload builders
blender -b -P tools/<name>.py -- <args>             # the 22 Blender-reaching instruments (stage_render, the rig_* tools, the
                                                    # 3D renderers): headless only; `python tools/<name>.py` on the 21 `bpy`
                                                    # scripts fails with `No module named 'bpy'`
python verify.py                                    # cross-platform (Linux/macOS/Windows): tests, -O leg, package clean rooms, site build
pwsh -NoProfile -File .\verify.ps1                  # Windows PowerShell 7.4+ equivalent
```

Ogni strumento, in base a come viene eseguito, con la sua descrizione di una riga: [docs/tools.md](docs/tools.md) (generato dalle docstring di tutti gli 80 strumenti, 2026-12-04).

### Lettura di un arresto

Ogni strumento CPython esce con **0** quando ha fatto ciò che doveva, **2** in caso di rifiuto deliberato (un controllo fallito, una premessa non valida, un argomento rifiutato) e **1** in caso di errore. Un rifiuto o un errore stampa esattamente una riga del formato `<TOOL>_HALT {json}`, il cui registro contiene sei chiavi: `tool`, `outcome`, `gate`, `error`, `message`, `evidence`, dove `outcome` è una delle tre frasi (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `FAILED — un errore non gestito`), `message` è il testo del rifiuto, e `evidence.clause` è la parola leggibile dalla macchina su cui si basa un chiamante; il vocabolario delle clausole è mantenuto dalla suite (`tests/test_refusal_clauses.py`). Il successo è un segnale che lo strumento ottiene grazie a un effetto (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), mai solo il codice di uscita: `blender -b -P` esce con 0 quando un'eccezione di uno script si propaga, motivo per cui gli strumenti lato Blender riportano la stessa riga di arresto attraverso un gestore locale e cinque degli strumenti di rigging scrivono anche un `halt.json` accanto agli output che non hanno prodotto. L'unica implementazione del contratto CPython è `armature_core.parts.run_tool_main`; la sua docstring è la specifica. Il registro viene stampato come JSON rigoroso, con la prosa dello strumento lasciata come prosa; dove la codifica del terminale non può gestire un carattere, la riga passa a una sequenza di escape `\uXXXX` per quel carattere invece di non stampare, e il codice di uscita non viene influenzato in alcun modo.

Tre famiglie di rifiuti sono arrivate con il passaggio della fase C (2026-09-06) e leggono allo stesso modo ovunque:

- **Uno strumento che sovrascriverebbe gli artefatti di un'esecuzione precedente** — il grafico e il registro di una build, i fotogrammi di un rendering — rifiuta con la clausola `output_already_exists` e li nomina (una build nomina sia i file che entrambi gli hash); `--overwrite` li sostituisce e il registro di successo contiene quindi `out_dir_pre_existed` e `overwrote`. L'unico builder che utilizza il credito che si trova sotto il controllo CANON `out_dir_not_empty` rifiuta un `--out` non vuoto una fase prima e non accetta alcun flag.
- **Uno strumento che attende** — una codifica, una decodifica, un rendering, un download — stampa una riga di avanzamento in minuscolo su stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, prima e dopo l'attesa (e per elemento quando il lavoro è quantificabile); stdout contiene ancora solo la riga di successo o di arresto. Ogni sottoprocesso contiene un limite derivato dal lavoro e un limite che viene raggiunto è un rifiuto per nome (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) che nomina il lavoro parziale sul disco e non riprova mai: nel percorso a pagamento, un tentativo consuma crediti che non hanno un compensatore.
- **Un controllo che si attiva dopo che la directory di output esiste** lo afferma: il rifiuto nomina la directory, afferma che contiene un lavoro parziale e non è un risultato e indica il passaggio successivo supportato.

### Esecuzione della suite

```
.venv\Scripts\python.exe -m pytest -q                           # from the repo root, on the repo venv — never the system Python
```

Sei leve ambientali, tutte opzionali: `PYTHONPATH=<repo>/../record-index` (o `ARMATURE_RECORD_INDEX`, la copia di lavoro sorella che i test di indice importano; senza di essa, tali test vengono saltati per nome), `ARMATURE_BLENDER` (l'eseguibile Blender che gli strumenti che guidano Blender eseguono; senza di esso, o al di fuori di questo rig, tali test vengono saltati in modo visibile), `ARMATURE_GIT` (il git che il test di packaging invoca), `ARMATURE_FFMPEG` (sovrascrive la risoluzione binaria FFmpeg in `tools/encode_control.py` prima di `imageio-ffmpeg` e `PATH`), `ARMATURE_TWIN_PROMPT_JSON` (percorso del file JSON E33 twin-prompt di facet letto da `build_animate_payload.identity_clause`; per impostazione predefinita, `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`) e `ARMATURE_E09_PROVENANCE` (percorso del file E09 previz `render_provenance.json`; per impostazione predefinita, `outputs/E09/b2-a3-render-lifted/render_provenance.json`). La ricetta esatta di CI è il lavoro `python-tests` in `.github/workflows/ci.yml`; `verify.ps1` esegue la stessa suite due volte (una volta sotto `-O`) e quindi crea il pacchetto e lo installa in due ambienti puliti (wheel e sdist).

Il blocco `ceiling` delle specifiche di un seme contiene i numeri che vincolano: `submissions`, la suddivisione per braccio o per onda, `counted_in`, `note`. La cronologia delle correzioni alla base di questi numeri ha una sede in [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (spostata lì da otto copie identiche nelle specifiche il 2026-09-06; `specs/*.json` è passato da 80.321 a 45.585 byte).

| | |
|---|---|
| Piattaforma | Windows 11 sul rig (Omen 45L, RTX 5090). I test ermetici vengono eseguiti anche su `ubuntu-latest` in CI; i test dipendenti da Blender **vengono saltati in modo visibile** quando Blender è assente anziché passare in silenzio. |
| Python | `>=3.11,<3.15` per il pacchetto; CI esegue 3.11 e 3.13, l'ambiente virtuale del rig esegue 3.14. `pip install armature-studio` installa `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy` e `pygltflib`: le dipendenze di runtime che il codice importa effettivamente (dichiarate dalla fase di controllo della salute della terza ondata; un'installazione pulita importava in precedenza `armature_core` e quindi falliva al primo tentativo di disegno). pytest è l'unica dipendenza specifica per i test; CI fissa opencv alla versione del rig perché i test di rasterizzazione della posa affermano la rasterizzazione stabile per byte. |
| Blender | 5.2, solo in modalità headless. Una sessione GUI live produce artefatti senza parametri registrati e una ricetta che non riproduce il suo output non è una ricetta. |
| Node | il launcher `armature` (`npm/`) viene testato nelle versioni 18 e 22 nell'ambiente CI; il sito in `site/` viene compilato nella versione 22. |
| Generazione | viene eseguito su Comfy Cloud e inviato dall'operatore; il rendering e la misurazione vengono eseguiti localmente. |

I percorsi assoluti delle risorse sono incorporati in molti strumenti e documenti; non si tratta di segreti, ma ciò significa che la maggior parte degli strumenti non funzionerà senza modifiche su un altro computer.

## Regole fondamentali che definiscono tutto ciò che accade qui

**Non sono ammessi modelli non commerciali, in nessun caso, nemmeno negli esperimenti.** CC-BY-NC, le licenze esclusivamente per la ricerca e per scopi accademici sono esplicitamente vietate. Una conclusione tratta da un modello vietato è una conclusione che deve essere scartata, quindi non deve mai iniziare.

**Le metriche sono strumenti diagnostici; è il manutentore a giudicare.** Che la figura sullo schermo rappresenti lo stesso personaggio è un dato di fatto, e nessuna metrica lo approssima. Ogni esperimento di generazione crea una scheda **controllo | output | riferimento | provenienza** prima di citare un singolo numero.

**I crediti cloud sono limitati prima di essere utilizzati.** I crediti utilizzati non possono essere annullati, quindi ogni specifica indica il limite per ogni ramo in anticipo.

**I percorsi rivelano cosa li accompagna** (decisione del manutentore, 2026-08-12). Qualsiasi percorso attraverso un livello di terze parti documenta l'utilizzo dei dati e le politiche di addestramento dei suoi fornitori, i suoi obblighi di divulgazione dei contenuti AI e la sua politica sui watermark, basati sui documenti recuperati dalla mappa delle licenze. I percorsi completamente locali indicano che nulla lascia l'ambiente di test. Un percorso senza la sua nota di divulgazione è incompleto: la prima applicazione utilizza la specifica E13.

## Modello di fiducia e di minaccia

La politica completa è [SECURITY.md](SECURITY.md), misurata rispetto all'albero piuttosto che affermata.
La versione breve:

- **Dati elaborati:** mesh, rendering, video, immagini e JSON su disco locale, nei percorsi che si passano dalla riga di comando, più `docs/index/armature.db`, un indice SQLite *derivato* da questo repository. Le risorse canoniche vengono utilizzate in sola lettura da alberi correlati e non vengono mai scritte.
- **Dati NON elaborati:** nessun tipo di credenziale è presente in questo repository: nessuno è memorizzato nei file tracciati e una scansione di ogni file tracciato per chiavi, token, blocchi di chiavi private e assegnazioni di segreti inline con prefisso del fornitore restituisce zero corrispondenze. Quando si invoca esplicitamente il caricamento/l'invio (`build_uploads_payload.py` / `build_submit_payload.py --live`),
il valore `COMFY_CLOUD_API_KEY` viene letto dall'ambiente e passato a `curl -K -` (`curl.exe` su Windows, `curl` su POSIX) solo tramite stdin (mai argv, mai scritto su disco). **Non vengono raccolti o inviati dati di telemetria, analisi o conteggio dell'utilizzo**; non è necessario disattivare nulla perché non c'è nulla da disattivare.
- **Traffico di rete:** nessuna libreria di rete di terze parti viene importata in `tools/` o `tests/`. Quattro strumenti di routing cloud eseguono comandi su `curl` nativo (`curl.exe` su Windows, `curl` su POSIX) tramite HTTPS solo quando vengono invocati (`fetch_run.py`, `fetch_t2v_run.py`, `build_uploads_payload.py` e `build_submit_payload.py --live`);
`build_routes_payload.py` delega a questi strumenti senza un percorso di rete separato.
Due moduli di studio locali opzionali (`review_desk.py` e `wan22_local_driver.py`) utilizzano HTTP della libreria standard di Python, collegato a `127.0.0.1` per impostazione predefinita quando vengono invocati esplicitamente dall'operatore.
Nient'altro qui effettua una chiamata di rete.
- **Autorizzazioni:** autorizzazioni utente ordinarie. Nessun aumento di privilegi, nessuna installazione di servizi, nessuna scrittura nel registro di sistema o nelle impostazioni di sistema.
- **Gli aspetti critici, divulgati piuttosto che nascosti:** le operazioni sui file non sono eseguite in un ambiente isolato; uno strumento scrive ovunque indichino i suoi argomenti. I fallimenti imprevisti stampano un tracciato di errore completo. I rifiuti intenzionali non lo fanno: ogni gate genera un errore tipizzato che contiene la misurazione che lo ha attivato e **nessuno di essi è un `assert`**; la suite viene eseguita una seconda volta in `-O` nell'ambiente CI per dimostrare che continuano a generare errori.
- **Stato del supporto:** `main` è l'unico stato supportato. Esistono versioni con tag (`v0.10.0` è l'ultima); non esiste una politica di backport e non esiste un SLA.

**Governance e comunità.** [GOVERNANCE.md](GOVERNANCE.md) documenta l'autorità del manutentore, la firma delle versioni e la mappa delle prove delle OpenSSF Best Practices (`projects/17830`) / OSPS Baseline.
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) adotta il Contributor Covenant v2.1.

**Gate di rilascio.** [SHIP_GATE.md](SHIP_GATE.md) contiene i gate rigidi A–D così come sono effettivamente, con ogni riga verificata con le relative prove o saltata con la motivazione in base ai suoi meriti. Tutti gli elementi di identità del gate "soft" sono verificati.

## Licenza

MIT: vedere [LICENSE](LICENSE). La licenza di qualsiasi *modello* utilizzato tramite questo strumento è una questione separata, tracciata in `docs/license-map.md`.
