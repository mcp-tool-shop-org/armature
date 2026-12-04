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
</p>

# armature

**Blocchi la ripresa. Il modello la esegue.**

**[Pagina di destinazione e manuale →](https://mcp-tool-shop-org.github.io/armature/)**

Un modello video può produrre movimento, luce e vita che nessun motore di rendering può. Non si può dire *chi è sullo schermo e dove si trova*. Armatura fornisce esattamente questo: una mesh di personaggio canonica viene posizionata e animata in Blender senza interfaccia grafica e il rendering diventa una **sequenza di controllo** per ogni fotogramma a cui il modello video deve attenersi, in modo che il video generato dall'IA possa presentare un personaggio principale coerente la cui posizione e posa sono note in ogni fotogramma.

**Armatura è la trasformazione da immagine a video con un file GLB invece di un'immagine.** Tutto ciò che è spaziale viene creato e il modello aggiunge vita. Il risultato è un filmato: film, scene, pose e movimenti dei personaggi, qualsiasi tipo di ripresa. Un gioco è solo uno dei possibili utilizzi di questo filmato, non il limite dello strumento.

Posiziona il tuo personaggio in Blender. Esegui il rendering della sequenza di controllo. Lascia che il modello video aggiunga vita. La struttura deriva dalla geometria che possiedi; la vita deriva dal modello; l'identità è un elemento nominato e con versioni che si trova nel prompt e nello stack di riferimento, e non è mai il risultato di una fortuita coincidenza.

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

Il pacchetto installabile è **`armature_core`**: i gate, gli strumenti per il posizionamento e la rotazione, il contratto per le specifiche della ripresa, le formule per i canali e i generatori di payload. Ognuno di essi viene importato sotto un semplice CPython, il che consente di testarli e impacchettarli senza che Blender sia presente.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**Gli script di rendering non sono punti di ingresso della console, ed è una scelta deliberata.**
`render_turnaround.py`, `stage_render.py` e i loro elementi correlati vengono eseguiti all'interno dell'**interprete di Blender**: uno script della console sul tuo Python non potrebbe importare `bpy` e fallirebbe alla prima riga, quindi includerlo sarebbe una promessa che il pacchetto non può mantenere:

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

Rimanendo qui nel repository, l'invocazione che funziona è quella scritta. `armature_core.blender_scene` è il singolo modulo che importa `bpy`; `armature check` lo segnala come `needs-blender` anziché come un difetto. `check` indica cosa è vero dell'installazione da cui lo hai eseguito, e non solo cosa viene importato: risolve anche le importazioni locali alla funzione, quindi un checkout del codice sorgente o un'installazione `--no-deps` che manca di OpenCV, Pillow o matplotlib segnala `needs-cv2` / `needs-PIL` righe, stampa `UNRESOLVED:` ed esce con codice 1, mentre prima stampava "tutti i moduli risolti" in un'installazione le cui funzioni di disegno non potevano essere eseguite. Una riga che fallisce stampa il tipo e il messaggio dell'eccezione; `--json` contiene le stesse righe sotto `module_rows`.

Il pacchetto npm è un **lanciatore, non una porta**: reimplementare una soglia in un secondo linguaggio è il modo in cui una soglia si modifica, quindi reindirizza al Python che contiene la verità e rifiuta, in modo esplicito, con un codice di errore diverso da zero, con l'unico comando che lo risolve, invece di installare qualcosa per tuo conto.

---

## Stato: la tesi viene misurata a livello di prodotto

Fondato il **10-08-2026**. Tredici esperimenti sono stati completati e la tesi è passata da *in fase di test* a **misurata a livello di prodotto**: il personaggio ha ballato sullo schermo, animato dal suo rig e libero, un mondo creato a mano è rimasto stabile fino all'ultimo fotogramma con due seed (E12) e **l'identità ora sopravvive a un livello ospitato, addestrato da esseri umani, alimentato solo con riferimenti creati** (E13), il tutto giudicato dall'occhio del manutentore. L'audit dell'arco di fondazione è disponibile all'indirizzo [docs/audit-first-arc.md](docs/audit-first-arc.md); l'approccio dal 2026-08-12 è un monorepo di apprendimento: gli esperimenti dimostrano i percorsi, nessun percorso è canonico per inerzia ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| | |
|---|---|
| Esperimenti | **E01–E14 completati** (E05 ritirato sulla base di una premessa falsa) — l'arco di controllo (E01–E06) · riparazione del rig + approvazione dello scheletro (E07) · **la prima ripresa animata** (E08) · la baseline della catena pulita (E09) · guida densificata adottata (E10) · il percorso senza controllo, tre fasi che portano a un fallimento istruttivo (E11) · **il percorso libero ottiene un mondo** e la baseline 6.0 / uni_pc (E12) · **il percorso composto risponde alla sua domanda** (E13 — inviato, interrotto con spesa pari a zero, riparato da un arco di supporto, riarmato, eseguito e completato in una sola data: l'identità è mantenuta dall'occhio del manutentore; i riferimenti di base guidano i mondi decisi dal modello) · **la scena LoRA con prezzo live** (E14 — il confronto: entrambi gli stili LoRAs si applicano ai pesi derivati; il personaggio si mantiene su `technically_color` e fallisce sulla coppia fotorealistica; il vincitore ha un livello di file non risolvibile e un obbligo di credito, entrambi registrati) |
| Percorsi | **tre, misurati** — il **percorso guidato** (rig renderizzato AAPose → Animate; dimostrato a livello di ripresa, parcheggiato e con licenza chiara per il suo ripristino) · il **percorso libero** (frame iniziale creato con GLB → livello della telecamera alla baseline 6.0 / uni_pc; l'identità rimane non ancorata, un mondo creato a mano rimane stabile con due seed e la scena LoRA viene misurata in diretta — E14) · il **percorso composto** (riferimenti creati in un livello di blocco dell'identità ospitato — graduato da E13: identità bloccata, cinematografia decisa dal modello con mondi guidati da ciò che i riferimenti contengono; nota di divulgazione nelle sue specifiche) |
| Spesa | 22 prove nell'arco di fondazione a 4 crediti ciascuna; l'arco E08–E12 ha registrato **0 crediti** (fatturazione per ora di GPU) sotto i massimali per esperimento; le **quattro generazioni di E13 rappresentano la prima spesa in crediti partner del repository, all'interno dell'intervallo predefinito di 424–844**; le due generazioni di E14 hanno registrato **0 crediti partner** con un limite di due generazioni, raggiunto esattamente |
| Mappa delle licenze | ogni dipendenza adottata ha un **documento di licenza recuperato**; NON VERIFICATO è trattato come NO; i percorsi attraverso i livelli di terze parti includono anche **divulgazioni per percorso** (decisione del manutentore, 2026-08-12); lo scopo dichiarato del gate è la pubblicazione dell'arte dello studio |
| Gate di spesa | **Gate CANON** rifiuta un contributo a pagamento il cui argomento non può essere associato a un canone leggibile da una macchina: la superficie è la riga, un elemento nullo è un **vuoto piuttosto che un'assenza**, e entrambe le direzioni vengono verificate (il prompt copre il canone; tutto nel prompt *è* canone). Si attiva **prima** che venga creata la directory di output, all'interno di ciascuno dei sette generatori di payload, perché il passaggio irreversibile di cui questo repository si occupa è la scrittura di un payload. L'elusione è supportata da un censimento: `--no-canon` su un argomento che *ha* un canone viene rifiutato, non accettato, e poiché ha superato il primo controllo di integrità, è **chiaro in ogni operazione**: ogni generatore stampa `[canon] ARMED: <subject>` e, durante l'elusione del censimento, `[canon] UNGATED: <subject> — <the census row's reason>`, in modo che un registro di build distingua un vuoto convalidato da un argomento il cui canone non è mai stato scritto; e registra il verdetto sotto `gates.CANON`, in modo che nessuna registrazione possa lasciare irrisolta la questione se il canone è stato attivato o eluso. |
| Test | **8602 superati sul sistema di test** (misurati il 2026-12-04 dopo il superamento delle fasi A–D della campagna n. 6 e il superamento della funzionalità `v0.6.0` — 7538 a v0.4.0, 8051 a v0.5.0), identici sotto `-O`; i test CI simulano ciò che un esecutore può fare onestamente: le risorse locali del sistema di test **vengono visibilmente saltate**. |
| Stato | **v0.6.0** — superamento delle fasi A–D in 16 iterazioni (207 problemi risolti) e superamento di 15 funzionalità `v0.6.0`, oltre a post-v0.5.0 diagnostiche (`shotdiag`, `measure_weights`) e dispatcher di routing/upload (`build_uploads_payload.py`, `build_routes_payload.py`, `build_submit_payload.py`). L'installazione della CLI espone 11 sottocomandi (`check` / `modules` / `where` / `gates` / `canon` / `verify` / `spec` / `donor` / `weights` / `shot` / `routes`), 8602 test. Non è la versione 1.0.0: la parte compilata è ancora aperta. |

### Cosa viene misurato (l'arco corrente)

- **L'identità è coerente** — guidata (E08: l'immagine mostra il gemello nella ripresa) *e*
non ancorata (E11, iterazione 1: ogni caratteristica fino all'ultimo fotogramma, senza riferimenti, senza visione ravvicinata,
senza segnale di guida). L'occhio del manutentore è il verdetto definitivo per entrambi.
- **La telecamera obbedisce a un controllo esplicito su un singolo pixel** sui pesi di livello della telecamera (E11, iterazione 3) —
e si sposta in modo non comandato senza di esso (E11, iterazione 1).
- **La densità muove il segnale, non le prestazioni** (E10) — il ricampionamento attenua i passaggi del 41%,
le prestazioni dell'8,6%; comunque adottato visivamente: più fps si traducono in una migliore resa.
- **Una riga di licenza non è una richiesta di cablaggio** (E11, iterazione 2) — un modello mappato di Apache e un grafico che
non lo ha mai caricato hanno prodotto 65 fotogrammi di rumore con ogni gate verde. Gate PAIR ora esiste.
- **La composizione della scena è volatile in base al seme** (E10 / E11) — lo stesso testo ricomposto ha trasformato il mondo
completamente in base ai semi. **Un'affermazione sulla scena richiede due semi prima che diventi una proprietà.**
- **Un mondo definito è coerente** (E12) — una stanza reale nel fotogramma iniziale sopravvive fino all'ultimo fotogramma
su due semi nel livello della telecamera, con un singolo attributo variabile associato all'immagine iniziale tramite la differenza di campo.
Lo stesso livello ha mantenuto un vuoto di previz, che è rimasto un vuoto (E11, iterazione 3): i mondi vengono creati, quindi mantenuti.
- **Il catalogo 6.0 / uni_pc è la base del livello della telecamera** (E12) — la premessa ereditaria
3.5 / euler è caduta al suo livello: con le impostazioni del catalogo, gli stessi semi che hanno perso una
testa e fatto crescere un arto mantengono la figura fino a f80. Il costo è noto: una maggiore aderenza ha spinto
la **clausola di identità non definita** sul pubblico con un solo seme su due; il prompt definito per l'oggetto è la leva promossa.
- **L'identità sopravvive a un livello ospitato alimentato solo da riferimenti creati** (E13) — su wan2.7,
con il riferimento al video, entrambi i bracci, entrambi i semi, l'artista di legno stilizzato è apparso come
lo stesso personaggio agli occhi del manutentore attraverso un modello addestrato da un essere umano. Tre previsioni cieche
in due sessioni si aspettavano che il livello sovrascrivesse la struttura non umana; nessuna era corretta:
il pessimismo unidirezionale su questi modelli è ora registrato come dottrina di calibrazione.
- **I riferimenti guidano i mondi decisi dal modello e dominano il caos dei semi in quel livello**
(E13) — le piastre grigie hanno generato uno studio grigio, un breve video di un bar ha generato un interno caldo e entrambi
i semi per braccio sono stati d'accordo. L'attribuzione del meccanismo (sanguinamento della piastra rispetto all'impostazione predefinita dello studio) è onestamente aperta
in quattro generazioni; un'affermazione di livello di proprietà è regolata dalla legge dei due semi in un follow-up progettato.
- **Un VIDEO costruito raggiunge i socket VIDEO** (E13) — non esiste un percorso di caricamento per i clip, ma
81 fotogrammi creati sono stati assemblati nel grafico (`CreateVideo`) e accettati in un socket di riferimento video. Ogni input di tipo VIDEO sulla piattaforma è, in linea di principio, raggiungibile dai fotogrammi creati.

### Cosa non lo è

- **Bracci e mani in movimento.** Ancora in errore su f80 con entrambi i semi e entrambe le impostazioni (E12).
La leva è ridefinita con un approccio **basato sulla presentazione** — posizionamento del polso e della telecamera, dalla
diagnosi del manutentore sul file GLB (l'artiglio è un artefatto di proiezione, non un danno alla mesh) —
con la chirurgia della mesh come soluzione di riserva, mai come primo passo.
- **L'affermazione della telecamera sui mondi fotografici.** 0/81 rilevamenti dell'orizzonte su tutti e quattro i clip E12
è un rilevatore che desidera una cucitura che questo mondo non ha: registrato come cieco prima
dell'invio, mai convertito in un risultato della telecamera. Uno **strumento della telecamera senza cuciture** è dovuto
prima che venga letto qualsiasi numero della telecamera in una stanza reale.
- **La libreria di narrazione** (vedere #7): punti finali della sequenza, prompt per ogni sezione, condizionamento dell'area del tempo video,
embedding della telecamera: adottati, concessi in licenza ove necessario, non testati.

Una risposta negativa rimane un successo completo qui: il fallimento di E11 ha portato a tre gate, due leggi
e la forma esatta del lavoro successivo, e la tabella di marcia lo prevedeva prima dell'arrivo di qualsiasi prova.

## Come funziona questo repository

- [docs/engineering-rules.md](docs/engineering-rules.md) — le regole di ingegneria che il codice applica (il gate della licenza,
i crediti limitati, i gate che aumentano anziché affermare e il giudizio sull'identità visiva).
- [docs/ROADMAP.md](docs/ROADMAP.md) — l'intero processo di build, sessione per sessione, con i punti di svolta definiti in anticipo.
- `docs/experiments/` — ogni modifica non banale viene eseguita come un esperimento numerato:
**specifiche prima del lavoro → rapporto dopo → decisione finale dell'advisor.**
- `docs/license-map.md` — la mappa verificata per l'uso commerciale. Nulla entra nel flusso di lavoro senza
un documento di licenza recuperato.

Il metodo è ereditato da [facet](https://github.com/mcp-tool-shop-org/facet), dove è stato implementato: nella sessione di avvio di facet, sei affermazioni ereditarie sono state falsificate, ciascuna in pochi minuti, perché ciascuna era posizionata accanto a codice eseguibile. Armature è a valle di facet: facet crea e dipinge la figura; armature la prepara e la mette in scena.

## Eseguendolo

`armature_core` si installa da PyPI (sopra); il **registro degli esperimenti e gli strumenti di rendering** sono questo repository, clonato ed eseguito: nessun servizio, nessun daemon. Ogni strumento viene invocato direttamente:

```
python tools/<name>.py --help                       # the 58 CPython instruments: measurement, sheets, payload builders
blender -b -P tools/<name>.py -- <args>             # the 22 Blender-reaching instruments (stage_render, the rig_* tools, the
                                                    # 3D renderers): headless only; `python tools/<name>.py` on the 21 `bpy`
                                                    # scripts fails with `No module named 'bpy'`
pwsh -NoProfile -File .\verify.ps1                  # tests, tests under -O, package build + two clean installs (wheel + sdist), site build
```

Ogni strumento, in base al modo in cui viene eseguito, con la sua descrizione di una sola riga: [docs/tools.md](docs/tools.md) (generato dalle docstring di tutti gli 80 strumenti, 2026-12-04).

### Lettura di un arresto

Ogni strumento CPython termina con **0** quando ha fatto ciò che doveva, con **2** in caso di rifiuto intenzionale (un gate è stato attivato, una premessa è fallita, un argomento è stato rifiutato) e con **1** in caso di errore. Un rifiuto o un errore stampa esattamente una riga del formato `<TOOL>_HALT {json}`, il cui registro contiene sei chiavi: `tool`, `outcome`, `gate`, `error`, `message`, `evidence`, dove `outcome` è una delle tre frasi (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `FAILED — un errore non gestito`), `message` è il testo del rifiuto, e `evidence.clause` è la parola leggibile dalla macchina su cui si basa la diramazione del chiamante; il vocabolario delle clausole è gestito dalla suite (`tests/test_refusal_clauses.py`). Il successo è un indicatore che lo strumento ottiene grazie a un effetto (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), mai solo il codice di uscita: `blender -b -P` termina con 0 quando un'eccezione di uno script si propaga, ed è per questo che gli strumenti lato Blender riportano la stessa riga di arresto tramite un gestore locale e cinque degli strumenti di rigging scrivono anche un `halt.json` accanto agli output che non hanno prodotto. L'unica implementazione del contratto CPython è `armature_core.parts.run_tool_main`; la sua docstring è la specifica. Il registro viene stampato come JSON rigoroso, con la prosa dello strumento lasciata come prosa; dove la codifica del terminale non può gestire un carattere, la riga passa a una sequenza di escape `\uXXXX` per quel carattere invece di non stampare, e il codice di uscita non viene influenzato in alcun modo.

Tre famiglie di rifiuto sono arrivate con il passaggio Stage C (2026-09-06) e leggono allo stesso modo ovunque:

- **Uno strumento che sovrascriverebbe gli artefatti di un'esecuzione precedente** (il grafico e il registro di una build, i fotogrammi di un rendering) rifiuta con la clausola `output_already_exists` e li nomina (una build nomina sia i file che entrambi gli hash); `--overwrite` li sostituisce e il registro di successo contiene quindi `out_dir_pre_existed` e `overwrote`. L'unico builder che si trova sotto il gate CANON `out_dir_not_empty` rifiuta un `--out` non vuoto un gate prima e non accetta alcun flag.
- **Uno strumento che attende** (una codifica, una decodifica, un rendering, un download) stampa una riga di avanzamento in minuscolo su stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, prima e dopo l'attesa (e per ogni elemento in cui il lavoro è quantificabile); stdout contiene ancora solo la riga di successo o di arresto. Ogni sottoprocesso contiene un limite derivato dal lavoro e un limite che, una volta raggiunto, costituisce un rifiuto per nome (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) che nomina il lavoro parziale su disco e non riprova mai: nel percorso a pagamento, un tentativo di riprova comporta costi che non hanno compensazione.
- **Un gate che si attiva dopo che la directory di output esiste** lo comunica: il rifiuto nomina la directory, afferma che contiene un lavoro parziale e non è un risultato e indica il passaggio successivo supportato.

### Esecuzione della suite

```
.venv\Scripts\python.exe -m pytest -q                           # from the repo root, on the repo venv — never the system Python
```

Sei leve ambientali, tutte opzionali: `PYTHONPATH=<repo>/../record-index` (o `ARMATURE_RECORD_INDEX`, la copia di lavoro sorella che i test di indice importano; senza di essa, tali test vengono saltati per nome), `ARMATURE_BLENDER` (l'eseguibile Blender che gli strumenti di guida di Blender eseguono; senza di esso, o se non si trova in questo ambiente, tali test vengono saltati in modo evidente), `ARMATURE_GIT` (il git che il test di packaging invoca), `ARMATURE_FFMPEG` (sovrascrive la risoluzione binaria di FFmpeg in `tools/encode_control.py` prima di `imageio-ffmpeg` e `PATH`), `ARMATURE_TWIN_PROMPT_JSON` (percorso del file JSON E33 twin-prompt di facet letto da `build_animate_payload.identity_clause`; per impostazione predefinita, `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`) e `ARMATURE_E09_PROVENANCE` (percorso del fixture E09 previz `render_provenance.json`; per impostazione predefinita, `outputs/E09/b2-a3-render-lifted/render_provenance.json`). La ricetta esatta di CI è il job `python-tests` in `.github/workflows/ci.yml`; `verify.ps1` esegue la stessa suite due volte (una volta sotto `-O`) e quindi crea il pacchetto e lo installa in due ambienti puliti (wheel e sdist).

Il blocco `ceiling` delle specifiche di un seme contiene i numeri che definiscono i limiti: `submissions`, la suddivisione per braccio o per onda, `counted_in`, `note`. La cronologia delle correzioni che le supporta ha una sede in [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (spostata lì da otto copie identiche all'interno delle specifiche il 2026-09-06; `specs/*.json` è passato da 80.321 a 45.585 byte).

| | |
|---|---|
| Piattaforma | Windows 11 sull'ambiente di test (Omen 45L, RTX 5090). I test ermetici vengono eseguiti anche su `ubuntu-latest` in CI; i test dipendenti da Blender vengono **saltati in modo evidente** quando Blender è assente, anziché passare in silenzio. |
| Python | `>=3.11,<3.15` per il pacchetto; CI esegue 3.11 e 3.13, l'ambiente virtuale dell'ambiente di test esegue 3.14. `pip install armature-studio` installa numpy, opencv-python-headless, Pillow e matplotlib: le dipendenze di runtime che il codice effettivamente importa (dichiarate a partire dal passaggio di controllo della versione 3; un'installazione pulita importava in precedenza `armature_core` e quindi falliva alla prima chiamata di disegno). pytest è l'unica dipendenza specifica per i test; CI fissa opencv alla versione dell'ambiente di test perché i test di rasterizzazione della posa affermano la rasterizzazione stabile per byte. |
| Blender | 5.2, solo in modalità headless. Una sessione GUI live produce artefatti senza parametri registrati e una ricetta che non riproduce il suo output non è una ricetta. |
| Node | il launcher `armature` (`npm/`) viene testato nelle versioni 18 e 22 in CI; il sito sotto `site/` viene creato sulla versione 22. |
| Generazione | viene eseguita su Comfy Cloud ed è inviata dall'operatore; il rendering e la misurazione vengono eseguiti localmente. |

I percorsi assoluti dell'ambiente di test sono incorporati in molti strumenti e documenti: non sono segreti, ma ciò significa che la maggior parte degli strumenti non verranno eseguiti senza modifiche su un'altra macchina.

## Regole generali che definiscono tutto ciò che accade qui

**Nessun modello non commerciale, mai, inclusi gli esperimenti.** CC-BY-NC, le licenze solo per la ricerca e solo per scopi accademici sono vietate. Una conclusione tratta da un modello vietato è una conclusione che deve essere scartata, quindi non inizia mai.

**Le metriche sono indicatori diagnostici; è l'addetto alla manutenzione a valutarli.** Che la figura sullo schermo rappresenti lo stesso personaggio canonico è irrilevante, e nessuna metrica può approssimarlo. Ogni esperimento di generazione crea una
**tabella di controllo | output | riferimento | provenienza** prima di fornire qualsiasi dato numerico.

**I crediti cloud hanno un limite massimo di utilizzo.** I crediti utilizzati non possono essere annullati, quindi ogni specifica indica il limite massimo per ciascuna operazione.

**I percorsi rivelano quali dati vengono elaborati (decisione dell'addetto alla manutenzione, 2026-08-12).** Qualsiasi percorso che attraversa un livello di terze parti documenta l'utilizzo dei dati e le politiche di addestramento dei suoi fornitori, i suoi obblighi di divulgazione dei contenuti AI e la sua politica sui watermark, basati sui documenti recuperati dalla mappa delle licenze. I percorsi completamente locali indicano che nessun dato lascia il sistema. Un percorso privo della sua nota di divulgazione è incompleto: la prima applicazione utilizza la specifica E13.

## Modello di fiducia e di minaccia

La politica completa è [SECURITY.md](SECURITY.md), valutata rispetto all'albero piuttosto che semplicemente affermata.
La versione breve:

- **Dati elaborati:** mesh, rendering, video, immagini e JSON su disco locale, nei percorsi specificati nella riga di comando, più `docs/index/armature.db`, un indice SQLite *derivato* da questo repository. Le risorse canoniche vengono utilizzate in sola lettura da alberi di directory correlati e non vengono mai scritte.
- **Dati NON elaborati:** nessun tipo di credenziale è presente in questo repository: nessuna viene memorizzata nei file tracciati e una scansione di tutti i file tracciati per chiavi, token, blocchi di chiavi private e assegnazioni di segreti con prefisso del fornitore restituisce zero corrispondenze. Quando si invoca esplicitamente il caricamento/l'invio (`build_uploads_payload.py` / `build_submit_payload.py --live`),
il valore `COMFY_CLOUD_API_KEY` viene letto dall'ambiente e trasmesso a `curl.exe -K -` solo tramite stdin (mai argv, mai scritto su disco). **Non vengono raccolti o inviati dati di telemetria, analisi o conteggio dell'utilizzo;** non è prevista alcuna opzione di esclusione perché non c'è nulla da cui escludersi.
- **Traffico di rete in uscita:** nessuna libreria di rete Python viene importata in `tools/` o `tests/`. Quattro strumenti eseguono comandi esterni verso `curl.exe` tramite HTTPS solo quando vengono invocati (`fetch_run.py`, `fetch_t2v_run.py`, `build_uploads_payload.py` e `build_submit_payload.py --live`).
Nient'altro qui effettua chiamate di rete.
- **Autorizzazioni:** autorizzazioni utente ordinarie. Nessun aumento di privilegi, nessuna installazione di servizi, nessuna scrittura nel registro di sistema o nelle impostazioni di sistema.
- **Gli aspetti critici, divulgati piuttosto che nascosti:** le operazioni sui file non sono eseguite in un ambiente isolato; uno strumento scrive ovunque lo indichino i suoi argomenti. I fallimenti imprevisti stampano un tracciato di errore completo. I rifiuti intenzionali non lo fanno: ogni controllo genera un errore tipizzato che contiene la misurazione che lo ha attivato e **nessuno di essi è un `assert`:** la suite viene eseguita una seconda volta in `-O` in CI per dimostrare che continuano a generare errori.
- **Stato del supporto:** `main` è l'unico stato supportato. Esistono versioni con tag (`v0.6.0` è l'ultima); non esiste una politica di backporting e non è previsto alcun SLA.

**Controllo di rilascio.** [SHIP_GATE.md](SHIP_GATE.md) contiene i controlli rigorosi A–D così come sono effettivamente definiti, con ogni riga verificata con le relative prove o saltata con la motivazione. Gli elementi di identità del controllo "soft" sono elencati in modo trasparente, incluso quello ancora aperto.

## Licenza

MIT: vedere [LICENSE](LICENSE). La licenza di qualsiasi *modello* utilizzato tramite questo strumento è una questione separata, tracciata in `docs/license-map.md`.
