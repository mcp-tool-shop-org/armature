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

Un modello video può produrre movimento, luce e vita che nessun motore di rendering è in grado di fare. Non si può stabilire *chi*
*è sullo schermo e dove si trova*. Armature fornisce esattamente questo: una mesh del personaggio canonica viene posizionata e animata in Blender senza interfaccia grafica, e il rendering diventa una sequenza di controllo per ogni fotogramma che il modello video deve seguire; quindi, un video generato dall'IA può presentare un personaggio principale coerente la cui posizione e postura sono note in ogni fotogramma.

**Armature è la trasformazione da immagine a video con un file GLB al posto di un'immagine.** Tutto ciò che riguarda lo spazio viene creato, e il modello vi aggiunge vita. Il risultato finale è un filmato: scene cinematografiche, sequenze d'azione, pose e movimenti dei personaggi, qualsiasi tipo di inquadratura. Un gioco è solo uno degli utilizzi possibili di questo filmato, non il limite dello strumento.

Posiziona il tuo personaggio in Blender. Esegui il rendering della sequenza di controllo. Lascia che il modello video aggiunga vita al risultato. La struttura deriva dalla geometria che possiedi; la vita proviene dal modello; l'identità è un elemento nominato e con versioni, presente nel prompt e nello stack di riferimento: non si tratta mai di una coincidenza fortuita in un singolo fotogramma.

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
```

Il pacchetto installabile è **`armature_core`**: i gate, la struttura e i risolutori di animazione, il contratto delle specifiche della scena, le operazioni matematiche sui canali e i generatori di dati. Ognuno di essi importa tramite un semplice CPython, il che consente di testarli e impacchettarli senza che Blender sia presente.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**Gli script di rendering non sono punti di ingresso della console, ed è una scelta intenzionale.**
`render_turnaround.py`, `stage_render.py` e i loro elementi correlati vengono eseguiti all'interno dell'**interprete di Blender**. Uno script della console Python sul tuo sistema non potrebbe importare `bpy` e fallirebbe alla prima riga; quindi, includerne uno nel pacchetto sarebbe una promessa che il pacchetto non potrebbe mantenere:

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

Rimangono qui nel repository, dove l'invocazione che funziona è quella scritta. `armature_core.blender_scene` è il singolo modulo che importa `bpy`; `armature check` lo segnala come `needs-blender` anziché come un difetto. `check` indica cosa è vero dell'installazione da cui è stato eseguito, e non solo cosa importa: risolve anche le importazioni locali alla funzione, quindi un checkout del codice sorgente o un'installazione `--no-deps` che manca di OpenCV, Pillow o matplotlib segnala `needs-cv2` / `needs-PIL` righe, stampa `UNRESOLVED:` ed esce con codice 1, mentre in precedenza stampava "tutti i moduli risolti" in un'installazione le cui funzioni di disegno non potevano essere eseguite. Una riga che fallisce stampa il tipo e il messaggio dell'eccezione; `--json` contiene le stesse righe sotto `module_rows`.

Il pacchetto npm è un **lanciatore, non una porta**: reimplementare una soglia in un secondo linguaggio è ciò che fa sì che la soglia si sposti; quindi, indirizza verso il Python che contiene la verità e rifiuta — in modo evidente, con un valore diverso da zero, tramite l'unico comando che lo risolve — invece di installare qualcosa per tuo conto.

---

## Stato: la tesi viene valutata a livello del prodotto

Fondato il **2026-08-10**. Tredici esperimenti sono stati completati e la tesi è passata da *in fase di test* a **misurata a livello di prodotto**: il personaggio ha ballato sullo schermo, animato dal suo rig e libero, un mondo creato a mano si mantiene fino all'ultimo fotogramma su due seed (E12), e **l'identità ora sopravvive a un livello ospitato, addestrato da esseri umani, alimentato solo con riferimenti creati** (E13) — tutto giudicato dall'occhio del manutentore. L'audit dell'arco di fondazione è disponibile all'indirizzo [docs/audit-first-arc.md](docs/audit-first-arc.md); l'approccio a partire dal 2026-08-12 è un monorepositorio di apprendimento: gli esperimenti dimostrano i percorsi, nessun percorso è canonico per inerzia ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| | |
|---|---|
| Esperimenti | **E01–E14 completati** (E05 ritirato sulla base di una premessa falsa) — l'arco di controllo (E01–E06) · riparazione del rig + approvazione dello scheletro (E07) · **la prima scena animata** (E08) · la base della catena pulita (E09) · animazione densificata adottata (E10) · il percorso senza controllo, tre fasi verso un fallimento istruttivo (E11) · **il percorso libero ottiene un mondo** e la base 6.0 / uni_pc (E12) · **il percorso composto risponde alla sua domanda** (E13 — inviato, interrotto con spesa pari a zero, riparato da un arco di supporto, riarmato, eseguito e completato entro una data: l'identità si mantiene secondo il giudizio del manutentore; i riferimenti di base guidano i mondi decisi dal modello) · **la scena LoRA con prezzo live** (E14 — il test di rendering: entrambi gli stili LoRAs si applicano ai pesi derivati; il personaggio si mantiene su `technically_color` e fallisce sulla coppia fotorealistica; il vincitore ha un livello di file servito irrisolvibile e un obbligo di credito, entrambi registrati). |
| Percorsi | **tre, misurati** — il **percorso animato** (rig-rendered AAPose sticks → Animate; dimostrato a livello di scena, messo in pausa e con licenza valida per la sua riattivazione) · il **percorso libero** (GLB-authored start frame → livello della telecamera alla base 6.0 / uni_pc; l'identità si mantiene non ancorata, un mondo creato a mano si mantiene su due seed e la scena LoRA viene misurata in diretta — E14) · il **percorso composto** (riferimenti creati in un livello di identità ospitato — valutato da E13: identità bloccata, cinematografia decisa dal modello con mondi guidati da ciò che i riferimenti contengono; nota di divulgazione nelle sue specifiche). |
| Spesa | 22 prove nell'arco di fondazione a 4 crediti ciascuna; l'arco E08–E12 ha registrato **0 crediti** (addebito per ora di GPU) in base ai massimali per esperimento; **le quattro generazioni di E13 rappresentano la prima spesa di crediti partner del repository, all'interno del loro intervallo predefinito di 424–844**; le due generazioni di E14 hanno registrato **0 crediti partner** con un limite di due generazioni, raggiunto esattamente. |
| Mappa delle licenze | ogni dipendenza adottata contiene un **documento di licenza recuperato**; NON VERIFICATO è trattato come NO; i percorsi attraverso i livelli di terze parti contengono inoltre **divulgazioni per percorso** (decisione del manutentore, 2026-08-12); lo scopo dichiarato del gate è la pubblicazione dell'arte dello studio. |
| Punti di controllo | **Gate CANON** rifiuta un invio a pagamento il cui oggetto non può essere associato a un canone leggibile da una macchina: la superficie è la riga, un elemento nullo è un **buco piuttosto che un'assenza** e entrambe le direzioni vengono verificate (il prompt copre il canone; tutto nel prompt *è* canone). Si attiva **prima** che venga creata la directory di output, all'interno di ciascuno dei sette generatori di payload, perché il passaggio irreversibile di cui questo repository si occupa è la scrittura di un payload. L'escape è supportato da un censimento: `--no-canon` su un oggetto che *ha* un canone viene rifiutato, non accettato, e poiché ha superato il primo controllo di integrità, è **esplicito in ogni operazione**: ogni generatore stampa `[canon] ARMED: <subject>` e, durante l'escape del censimento, stampa `[canon] UNGATED: <subject> — <the census row's reason>`, in modo che un registro di build distingua un buco convalidato da un oggetto il cui canone non è mai stato scritto; e registra il verdetto sotto `gates.CANON`, in modo che nessun record possa lasciare irrisolta la questione se il canone è stato attivato o meno. |
| Test | **8631 superati sul rig** (`78` saltati, `83.01%` copertura di righe su `tools/`; in aumento da `8602` a `v0.6.0` dopo aver aggiunto `v0.6.1` `fuzz/` test del corpus e `v0.6.2` `verify.py`, test multipiattaforma `curl` e test di parità di interfaccia utente), identici sotto `-O`; CI applica `>=80%` copertura di righe su Python `3.13` e salta gli asset locali del rig in modo visibile. |
| Stato | **v0.9.0** — valutazione del rig di personaggi multi-backend (`rig_audit`), test di stress della deformazione LBS FK (`pose_check`), presa cilindrica a cinque dita in forma chiusa (`grasp`, `grasp_gltf`, Gate `GRASP`), C2 `SO(3)` flusso / 60 Hz multi-clip glTF rendering / `1,584 B` Troje `K=8` `.pmbank` matematica procedurale (`so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`), retargeting ibrido UE5 / `SOMA77` video-lift e `.pmbank` distillazione (`mocap_glb_retarget`, `mocap_retarget`), ingestione di rig GLB multi-arto/esotico/eroe/socket esterni (`external_rig`), C1 archi di movimento di creature/navi (`creature_arc`), multipiattaforma `curl` + stdlib `verify.py`, OpenSSF `#17830`, `80%` ratchet di copertura CI, `fuzz/` corpus e CLI a 11 sottocomandi su 49 `SURFACE` moduli. Non 1.0.0: `filled` e `shotdiag.py` la calibrazione visiva rimane aperta. |

### Cosa viene misurato (l'arco corrente)

- **L'identità si mantiene** — coerente (E08: l'immagine mostra il volto del gemello durante l'intera sequenza) *e*
non ancorata (E11, sequenza 1: ogni dettaglio fino all'ultimo fotogramma, senza riferimenti, senza visione di clip,
senza segnale di guida). L'occhio dell'operatore è il giudice definitivo per entrambi.
- **La telecamera obbedisce a un controllo esplicito su un singolo pixel** sui pesi della telecamera (E11, sequenza 3) —
e si sposta in modo non comandato senza di esso (E11, sequenza 1).
- **La densità influenza il segnale, non la resa** (E10) — il ricampionamento attenua le transizioni del 41%,
la resa dell'8,6%; comunque adottato visivamente: più fotogrammi al secondo danno un risultato migliore.
- **Una riga di licenza non è una richiesta di cablaggio** (E11, sequenza 2) — un modello Apache mappato e un grafico che
non lo ha mai caricato hanno prodotto 65 fotogrammi di rumore con ogni fotogramma verde. Ora esiste la coppia di fotogrammi.
- **La composizione della scena è volatile** (E10 / E11) — lo stesso testo ricomposto ha ricostruito il mondo
completamente in diverse iterazioni. **Un'affermazione sulla scena richiede due iterazioni prima di diventare una proprietà.**
- **Un mondo definito si mantiene** (E12) — una stanza reale nel fotogramma iniziale sopravvive fino all'ultimo fotogramma
in due iterazioni sulla telecamera, con un singolo attributo variabile associato all'immagine iniziale tramite la differenza di campo.
La stessa iterazione ha mostrato un vuoto di previsualizzazione che ha mantenuto un vuoto (E11, sequenza 3): i mondi vengono creati, poi mantenuti.
- **Il catalogo 6.0 / uni_pc è la base della telecamera** (E12) — la premessa 3.5 / euler ereditata è scesa al suo livello: nelle impostazioni del catalogo, le stesse iterazioni che hanno perso una
parte e ne hanno fatta crescere un'altra mantengono la figura fino a f80. Il costo è definito: una maggiore aderenza ha spinto la
**clausola di identità non limitata** sul gruppo di persone in una delle due iterazioni; il prompt con ambito sul soggetto è la leva promossa.
- **L'identità sopravvive a un livello ospitato alimentato solo da riferimenti creati** (E13) — su wan2.7,
nel riferimento al video, entrambi i bracci, entrambe le iterazioni, l'artista stilizzato in legno è apparso come
lo stesso personaggio agli occhi dell'operatore, attraverso un modello addestrato da un essere umano. Tre previsioni alla cieca su due sessioni si aspettavano che il livello sovrascrivesse la struttura non umana; nessuna era corretta:
il pessimismo unidirezionale su questi modelli è ora registrato come dottrina di calibrazione.
- **I riferimenti guidano i mondi decisi dal modello e dominano il caos delle iterazioni su quel livello**
(E13) — le piastre grigie hanno generato uno studio grigio, una clip di un bar caldo ha generato un interno caldo e entrambe
le iterazioni per braccio sono state d'accordo. L'attribuzione del meccanismo (sanguinamento della piastra rispetto all'impostazione predefinita dello studio) è onestamente aperta
in quattro generazioni; un'affermazione di livello di proprietà si basa sulla legge delle due iterazioni in un follow-up progettato.
- **Un VIDEO costruito raggiunge i socket VIDEO** (E13) — non esiste un percorso di caricamento per le clip, ma
81 fotogrammi creati sono stati assemblati nel grafico (`CreateVideo`) e accettati in un socket video di riferimento. Ogni input di tipo VIDEO sulla piattaforma è, in linea di principio, raggiungibile dai fotogrammi creati.

### Cosa non

- **Braccia e mani in movimento.** Ancora in errore su f80 in entrambe le iterazioni e con entrambe le impostazioni (E12).
La leva è ridefinita come **prima la presentazione** — posizionamento del polso e della telecamera, dalla
diagnosi dell'operatore sul file GLB (l'artiglio è un artefatto di proiezione, non un danno alla mesh) —
con la chirurgia della mesh come soluzione di riserva, mai come prima mossa.
- **L'affermazione della telecamera sui mondi fotografici.** 0/81 rilevamenti dell'orizzonte su tutte e quattro le clip E12
è un rilevatore che desidera una cucitura che questo mondo non ha: registrato alla cieca prima dell'invio, mai convertito in un risultato della telecamera. Uno **strumento della telecamera senza cuciture** è dovuto
prima che venga letto qualsiasi numero di telecamera in una stanza reale.
- **La libreria delle narrazioni** (consultare #7): punti finali della sequenza, prompt per ogni sezione, condizionamento dell'area temporale del video, embedding della telecamera — adottato, con licenza ove necessario, non testato.

Una risposta negativa rimane un successo completo qui: il fallimento di E11 ha portato a tre fotogrammi, due leggi
e la forma esatta del lavoro successivo, e la tabella di marcia lo ha detto prima che arrivassero le prove.

## Come funziona questo repository

- [docs/engineering-rules.md](docs/engineering-rules.md) — le regole ingegneristiche che il codice applica (il gate di licenza,
i crediti limitati, i gate che aumentano piuttosto che affermare e il giudizio sull'identità visiva).
- [docs/ROADMAP.md](docs/ROADMAP.md) — l'intero processo di creazione, sessione per sessione, con i punti di controllo
definiti in anticipo.
- `docs/experiments/` — ogni modifica non banale viene eseguita come un esperimento numerato:
**specifiche prima del lavoro → rapporto dopo → giudizio finale dell'esperto.**
- `docs/license-map.md` — la mappa verificata per l'uso commerciale. Nulla entra nella pipeline senza
un documento di licenza recuperato.

Il metodo è ereditato da [facet](https://github.com/mcp-tool-shop-org/facet), dove è stato pagato: nella sessione di fondazione di facet, sei affermazioni ereditate sono state falsificate, ciascuna in pochi minuti, perché ciascuna era accanto a un codice eseguibile. armature è a valle di facet: facet taglia e dipinge la figura; armature la mette in scena e la esegue.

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

Ogni strumento, in base a come viene eseguito, con la sua descrizione di una riga: [docs/tools.md](docs/tools.md)
(generato dalle docstring di tutti gli 80 strumenti, 2026-12-04).

### Lettura di un'interruzione

Ogni strumento CPython termina con **0** quando ha eseguito ciò che era previsto, **2** in caso di rifiuto esplicito (un gate è stato attivato, una condizione preliminare non è stata soddisfatta, una richiesta è stata rifiutata) e **1** in caso di errore. Un rifiuto o un errore stampa esattamente una riga del formato `<TOOL>_HALT {json}`, il cui record contiene sei chiavi: `tool`, `outcome`, `gate`, `error`, `message`, `evidence`, dove `outcome` è una delle tre frasi (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `ERRORE — errore non gestito `), ``, che è il testo del rifiuto, e `evidence.clause` è la parola leggibile dalla macchina su cui si basa la diramazione del chiamante; il vocabolario delle clausole è gestito dalla suite `tests/test_refusal_clauses.py`). Il successo è un indicatore che lo strumento ottiene tramite un effetto (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), e non solo tramite il codice di uscita: `blender -b -P` restituisce 0 quando un'eccezione di uno script si propaga, ed è per questo che gli strumenti lato Blender utilizzano la stessa riga di interruzione tramite un gestore locale e cinque degli strumenti di rigging scrivono anche un `halt.json` accanto agli output che non hanno prodotto. L'unica implementazione del contratto CPython è `armature_core.parts.run_tool_main`; la sua docstring è la specifica. Il record viene stampato come JSON rigoroso, con il testo dello strumento lasciato come testo; quando la codifica del terminale non può gestire un carattere, la riga utilizza una sequenza di escape `\uXXXX` per quel carattere invece di non stampare, e il codice di uscita non viene influenzato in alcun modo.

Tre famiglie di rifiuti sono arrivate con il passaggio della fase C (2026-09-06) e si leggono allo stesso modo ovunque:

- **Uno strumento che sovrascriverebbe gli artefatti di un'esecuzione precedente** — il grafico e il record di una build, i fotogrammi di un rendering — rifiuta con la clausola `output_already_exists` e li nomina (una build nomina entrambi i file e entrambi gli hash); `--overwrite` li sostituisce e il record di successo contiene quindi `out_dir_pre_existed` e `overwrote`. L'unico generatore di invii che si trova sotto il `out_dir_not_empty` di Gate CANON rifiuta un `--out` non vuoto un punto di controllo prima e non accetta alcun flag.
- **Uno strumento che attende** — una codifica, una decodifica, un rendering, un download — stampa una riga di avanzamento in minuscolo su stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, prima e dopo l'attesa (e per elemento quando il lavoro è quantificabile); stdout contiene ancora solo l'unica riga di successo o di interruzione. Ogni sottoprocesso contiene un limite derivato dal lavoro e un limite che viene raggiunto è un rifiuto per nome (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) che nomina il lavoro parziale su disco e non riprova mai: nel percorso a pagamento, un tentativo consuma crediti che non hanno un compensatore.
- **Un punto di controllo che si attiva dopo che la directory di output esiste** lo indica: il rifiuto nomina la directory, indica che contiene un lavoro parziale e non è un risultato e indica il passaggio successivo supportato.

### Esecuzione della suite

```
.venv\Scripts\python.exe -m pytest -q                           # from the repo root, on the repo venv — never the system Python
```

Sei leve ambientali, tutte opzionali: `PYTHONPATH=<repo>/../record-index` (o `ARMATURE_RECORD_INDEX`, la copia di lavoro sorella che i test dell'indice importano; senza di essa, tali test vengono saltati per nome), `ARMATURE_BLENDER` (l'eseguibile Blender che gli strumenti di test di Blender eseguono; senza di esso, o se non viene utilizzato questo rigging, tali test vengono saltati in modo evidente), `ARMATURE_GIT` (il repository Git utilizzato dal test di packaging), `ARMATURE_FFMPEG` (sovrascrive la risoluzione binaria di FFmpeg in `tools/encode_control.py` prima di `imageio-ffmpeg` e `PATH`), `ARMATURE_TWIN_PROMPT_JSON` (percorso del file JSON con il prompt gemello di E33, letto da `build_animate_payload.identity_clause`; per impostazione predefinita, è `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`) e `ARMATURE_E09_PROVENANCE` (percorso del file E09 di anteprima `render_provenance.json`; per impostazione predefinita, è `outputs/E09/b2-a3-render-lifted/render_provenance.json`). La ricetta esatta di CI è il lavoro `python-tests` in `.github/workflows/ci.yml`; `verify.ps1` esegue la stessa suite due volte (una volta sotto `-O`) e quindi crea il pacchetto e lo installa in due ambienti puliti (wheel e sdist).

Il blocco `ceiling` delle specifiche di un seme contiene i numeri che definiscono i parametri: `submissions`, la suddivisione per ramo o per ondata, `counted_in`, `note`. La cronologia delle correzioni relativa a questi parametri è disponibile all'indirizzo [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (spostata lì da otto copie identiche all'interno delle specifiche il 6 settembre 2026; `specs/*.json` è passato da 80.321 a 45.585 byte).

| | |
|---|---|
| Piattaforma | Windows 11 sulla macchina (Omen 45L, RTX 5090). I test ermetici vengono eseguiti anche su `ubuntu-latest` in CI; i test dipendenti da Blender **vengono saltati** quando Blender è assente anziché essere eseguiti silenziosamente. |
| Python | Per il pacchetto, `>=3.11,<3.15`; CI esegue le versioni 3.11 e 3.13, l'ambiente virtuale del rigging esegue la versione 3.14. `pip install armature-studio` installa `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy` e `pygltflib`: le dipendenze di runtime che il codice effettivamente importa (dichiarate a partire dalla fase di controllo della terza ondata; un'installazione pulita in precedenza importava `armature_core` e quindi falliva al primo tentativo di rendering). pytest è l'unica dipendenza utilizzata solo per i test; CI fissa opencv alla versione del rigging perché i test di rasterizzazione della posa richiedono una rasterizzazione stabile. |
| Blender | 5.2, solo in modalità headless. Una sessione GUI attiva produce artefatti senza parametri registrati e una ricetta che non riproduce il suo output non è una ricetta. |
| Node | il launcher `armature` (`npm/`) viene testato sulle versioni 18 e 22 nell’ambiente CI; il sito all’indirizzo `site/` viene compilato sulla versione 22. |
| Generazione | viene eseguita su Comfy Cloud ed è inviata dall'operatore; il rendering e la misurazione vengono eseguiti localmente. |

I percorsi assoluti della macchina sono incorporati in molti strumenti e documenti: non sono segreti, ma ciò significa che la maggior parte degli strumenti non funzionerà senza modifiche su un'altra macchina.

## Regole fondamentali che definiscono tutto qui

**Mai modelli non commerciali, nemmeno negli esperimenti.** CC-BY-NC; le licenze esclusivamente per la ricerca e per scopi accademici sono esplicitamente vietate. Una conclusione tratta da un modello vietato è una conclusione che deve essere scartata, quindi non deve mai iniziare.

**Le metriche sono strumenti diagnostici; è il manutentore che giudica.** Se la figura sullo schermo è lo stesso personaggio, è considerato canonico e nessuna metrica può approssimarlo. Ogni esperimento di generazione crea una tabella **controllo | output | riferimento | provenienza** prima di citare un singolo numero.

**I crediti cloud sono limitati prima di essere spesi.** I crediti spesi non possono essere annullati, quindi ogni specifica indica il suo limite per ogni braccio in anticipo.

**I percorsi rivelano cosa li accompagna** (decisione del manutentore, 12 agosto 2026). Qualsiasi percorso che attraversa un livello di terze parti documenta l'utilizzo dei dati e le politiche di formazione dei suoi fornitori, i suoi obblighi di divulgazione dei contenuti AI e la sua politica sui watermark, basati sui documenti recuperati dalla mappa delle licenze. I percorsi completamente locali indicano che nulla lascia il rigging. Un percorso senza la sua nota di divulgazione è incompleto: la prima applicazione utilizza le specifiche di E13.

## Modello di fiducia e minaccia

La politica completa è disponibile in [SECURITY.md](SECURITY.md), misurata rispetto all'albero piuttosto che affermata. La forma breve:

- **Dati interessati** — mesh, rendering, video, immagini e file JSON presenti sul disco locale, nei percorsi specificati tramite riga di comando, più `docs/index/armature.db`, un indice SQLite *derivato* dal file markdown di questo repository. Le risorse principali vengono lette in modalità sola lettura dagli alberi di directory correlati e non vengono mai scritte.
- **Dati non interessati** — nessun tipo di credenziale è presente in questo repository: nessuna viene memorizzata nei file tracciati e una scansione di tutti i file tracciati per individuare chiavi, token, blocchi di chiavi private e assegnazioni di segreti con prefisso del provider restituisce zero corrispondenze. Quando si attiva esplicitamente il caricamento/l'invio (`build_uploads_payload.py` / `build_submit_payload.py --live`), il valore `COMFY_CLOUD_API_KEY` viene letto dall'ambiente e passato a `curl -K -` (`curl.exe` su Windows, `curl` su POSIX) esclusivamente tramite stdin (mai tramite argv, mai scritto su disco). **Non vengono raccolti o inviati dati di telemetria, analisi o conteggio dell'utilizzo**; non è prevista alcuna opzione di esclusione perché non c'è nulla da escludere.
- **Traffico di rete in uscita** — nessuna libreria di rete Python viene importata in `tools/` o `tests/`. Quattro strumenti eseguono comandi esterni a `curl` nativo (`curl.exe` su Windows, `curl` su POSIX) esclusivamente tramite HTTPS quando vengono attivati (`fetch_run.py`, `fetch_t2v_run.py`, `build_uploads_payload.py` e `build_submit_payload.py --live`). `build_routes_payload.py` delega a questi strumenti e non aggiunge percorsi di rete separati. Nient'altro qui effettua chiamate di rete.
- **Autorizzazioni** — autorizzazioni utente standard. Nessun aumento di privilegi, nessuna installazione di servizi, nessuna scrittura nel registro di sistema o nelle impostazioni di sistema.
- **Aspetti critici, resi noti anziché nascosti** — le operazioni sui file non sono eseguite in un ambiente isolato; uno strumento scrive ovunque lo indichino i suoi argomenti. In caso di errori imprevisti, viene visualizzato un tracciato di errore completo. I rifiuti intenzionali non vengono segnalati: ogni controllo genera un errore tipizzato che contiene la misurazione che lo ha attivato e **nessuno di essi è un `assert`**; la suite viene eseguita una seconda volta sotto `-O` nell'ambiente CI per dimostrare che continuano a generare errori.
- **Stato del supporto** — `main` è l'unico stato supportato. Esistono versioni con tag (`v0.9.0` è la versione corrente); non è prevista alcuna politica di backport e non è previsto alcun SLA.

**Governance e comunità.** [GOVERNANCE.md](GOVERNANCE.md) documenta l'autorità del manutentore, la firma delle versioni e la mappa delle prove delle OpenSSF Best Practices (`projects/17830`) / OSPS Baseline. [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) adotta il Contributor Covenant v2.1.

**Porta di spedizione.** Il file [SHIP_GATE.md](SHIP_GATE.md) contiene le informazioni relative alle porte fisiche A–D, così come sono effettivamente disposte, con ogni riga verificata rispetto alle prove corrispondenti o omessa con una motivazione specifica. Tutti gli elementi relativi all’identità delle porte virtuali sono stati verificati.

## Licenza

MIT — consultare [LICENSE](LICENSE). La licenza di qualsiasi *modello* utilizzato tramite questo strumento è una questione distinta, di cui si tiene traccia in `docs/license-map.md`.
