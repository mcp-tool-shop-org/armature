<p align="center">
  <a href="README.ja.md">日本語</a> | <a href="README.zh.md">中文</a> | <a href="README.md">English</a> | <a href="README.fr.md">Français</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.it.md">Italiano</a> | <a href="README.pt-BR.md">Português (BR)</a>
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

# armadura

**Bloqueas el disparo. El modelo lo realiza.**

**[Página de inicio y manual →](https://mcp-tool-shop-org.github.io/armature/)**

Un modelo de video puede producir movimiento, luz y vida que ningún renderizador puede. No se puede determinar *quién está en la pantalla y dónde está parado*. Armature proporciona exactamente eso: se prepara y anima una malla de personaje canónica en Blender sin interfaz gráfica, y el render se convierte en una
**secuencia de control** por fotograma que el modelo de video debe obedecer; de esta manera, el video generado por IA puede presentar un personaje principal persistente cuya posición y pose se conocen en cada fotograma.

**Armature es imagen a video con un archivo GLB en lugar de una imagen.** Todo lo espacial se crea, y el modelo le da vida. El resultado es un metraje: película, escenas, poses y movimientos de personajes, cualquier toma. Un juego es uno de los consumidores de ese metraje, nunca el límite de la herramienta.

Prepara tu personaje en Blender. Renderiza la secuencia de control. Deja que el modelo de video le dé vida. La estructura proviene de la geometría que posees; la vida proviene del modelo; la identidad es algo con nombre y versión que se incluye en el mensaje y la pila de referencias, y nunca es un accidente de un fotograma afortunado.

```mermaid
flowchart LR
  A["GLB + .pmbank"] --> B["60 Hz IK & Zero-Clip"]
  B --> C["Blender Control Passes"]
  C --> D["Gate ROUTE / PAIR"]
  D --> E["Video Model"]
```

## Instalar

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

El paquete instalable es **`armature_core`**: las puertas, los solucionadores de encuadre y rotación, el contrato de especificación de la toma, las matemáticas de los canales y los creadores de carga útil. Cada uno de ellos se importa bajo un simple CPython, lo que permite probarlos y empaquetarlos sin que Blender esté presente.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**Los scripts de renderizado no son puntos de entrada de la consola, y esto es deliberado.**
`render_turnaround.py`, `stage_render.py` y sus derivados se ejecutan dentro del **intérprete de Blender**: un script de consola en tu Python no podría importar `bpy` y fallaría en su primera línea, por lo que incluir uno sería una promesa que el paquete no puede cumplir:

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

Permanecen aquí, en el repositorio, donde la invocación que funciona es la que está escrita.
`armature_core.blender_scene` es el único módulo que importa `bpy`; `armature check` lo informa como `needs-blender` en lugar de como un defecto. `check` indica lo que es cierto de la instalación desde la que lo ejecutaste, no solo lo que se importa: también resuelve las importaciones locales de la función, por lo que una extracción de código fuente o una instalación `--no-deps` que falte OpenCV, Pillow o matplotlib informa `needs-cv2` /
`needs-PIL` filas, imprime `UNRESOLVED:` y sale con 1, donde antes imprimía "todos los módulos resueltos" en una instalación cuyas funciones de dibujo no podían ejecutarse. Una fila que falla imprime el tipo y el mensaje de la excepción; `--json` contiene las mismas filas bajo `module_rows`.

El paquete npm es un **lanzador, no un puerto**: reimplementar un umbral en un segundo lenguaje es la forma en que un umbral se desvía, por lo que se dirige al Python que contiene la verdad y se niega, en voz alta, con un valor distinto de cero, con el único comando que lo soluciona, en lugar de instalar nada en tu nombre.

---

## Estado: la tesis se mide a nivel de producto

Fundado el **10 de agosto de 2026**. Trece experimentos cerrados y la tesis ha pasado de *en prueba* a **medida a nivel de producto**: el personaje ha bailado en la pantalla, impulsado por su propio sistema de rigging y libre, un mundo creado a mano se mantiene hasta el último fotograma en dos semillas (E12), y **la identidad ahora sobrevive a una capa alojada y entrenada por humanos, alimentada solo con referencias creadas** (E13); todo ello juzgado por el ojo del mantenedor. La auditoría del arco fundacional está en [docs/audit-first-arc.md](docs/audit-first-arc.md); la postura desde el 12 de agosto de 2026 es un monorepositorio de aprendizaje: los experimentos demuestran caminos, ninguna ruta es canónica por inercia ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| Área | Resumen |
|---|---|
| Experimentos | **E01–E14 cerrados** (E05 retirado por una premisa falsificada): arco de control, reparación del sistema de rigging, primera toma renderizada, mundo de ruta libre, bloqueo de identidad compuesto y LoRA prueba comparativa. |
| Rutas | **Tres rutas medidas**: **impulsada** (estacionada, con licencia clara), **libre** (6.0 / línea de base uni_pc + LoRA palanca) y **compuesta** (graduada por E13, divulgada en la especificación). |
| Gasto | 22 pruebas iniciales a 4 créditos cada una; E08–E12 medido en **0 créditos** (facturación por hora de GPU); E13 gastado dentro de 424–844 créditos de socios; E14 medido en **0 créditos de socios**. |
| Mapa de licencias | Cada dependencia adoptada lleva un **documento de licencia recuperado** (NO VERIFICADO = NO); los niveles de terceros añaden **divulgación por ruta** (decisión del mantenedor, 2026-08-12). |
| Puertas de gasto | **La puerta CANON** rechaza las envíos pagados cuyo sujeto no se puede hacer coincidir con un canon legible por máquina, activándose **antes** de que se cree el directorio de salida. |
| Pruebas | Última línea de base de la suite completa medida (`v0.6.2`, 2026-12-19): **8631 aprobadas** (`78` omitidas, `83.01%` cobertura de líneas en `tools/`); CI aplica `>=80%` en Python `3.13` y `-O`. |
| Estado | **v0.12.0** (objetivo del manifiesto, etiqueta pendiente); `v0.11.0` es la última etiqueta git. 19 subcomandos CLI dirigidos a 60 `SURFACE` módulos (`59` CPython + `blender_scene`). |

- **Detalles de los experimentos:** arco de control (`E01–E06`), reparación del montaje + aprobación del esqueleto (`E07`), **primer plano renderizado** (`E08`), línea de base de cadena limpia (`E09`), movimiento más dinámico (`E10`), fallo crítico sin control (`E11`), **mundo de ruta libre** en 6.0 / `uni_pc` (`E12`), bloqueo de identidad de **ruta compuesta** (`E13`, enviado, detenido con gasto cero, reparado, rearmado, ejecutado y cerrado en una sola fecha; los parámetros de referencia guían los mundos decididos por el modelo), y **LoRA escena-palanca** para pruebas comparativas (`E14`: ambos estilos LoRAs se aplican a pesos derivados; la figura se mantiene en `technically_color` y falla en el par fotorrealista; el ganador obtiene una capa de archivo servido irresoluble y una obligación de crédito).
- **Detalles de las rutas:** **ruta guiada** (montaje renderizado AAPose → Animar; probado a nivel de plano, estacionado, licencia aprobada para su reanudación), **ruta libre** (inicio de fotograma creado en GLB → capa de cámara en 6.0 / `uni_pc`; la identidad se mantiene sin anclar, el mundo guiado se mantiene en dos semillas, LoRA escena-palanca medida en E14), **ruta compuesta** (referencias creadas en una capa de bloqueo de identidad alojada; cinematografía con bloqueo de identidad y mundos guiados por referencias decididos por el modelo; nota de divulgación en las especificaciones).
- **Detalles de la puerta CANON:** comprueba ambas direcciones (el mensaje cubre el canon; todo en el mensaje *es* canon), tratando un ocupante nulo como un **hueco en lugar de una ausencia**, dentro de cada uno de los siete constructores de carga útil. `--no-canon` en un sujeto que *tiene* canon es rechazado; cada ejecución imprime `[canon] ARMED: <subject>` o `[canon] UNGATED: <subject> — <census row reason>` y registra el resultado en `gates.CANON`.
- **Detalles de las pruebas:** `8631` ha mejorado con respecto a `8602` en `v0.6.0` después de agregar `v0.6.1` `fuzz/` pruebas de corpus y `v0.6.2` `verify.py`, pruebas multiplataforma `curl` y pruebas de paridad de la interfaz principal. Las suites posteriores a `v0.6.2` (`external_rig`, `creature_arc`, `rig_audit`, `pose_check`, `grasp`, `mocap_*`, `arachnid_mocap`, `multimorph_mocap`, `wan22_local_driver`, `review_desk`, pruebas de colisión de Sprint 91 y `procedural`) se vuelven a medir mediante CI / verificación en serie antes de etiquetar `v0.12.0`; los activos locales del montaje se omiten visiblemente.
- **Detalles del estado:** agrega Arc 0 + Arc 1, `SO(3)` simbólico de destilación de movimiento procedimental y `CUBICSPLINE` compilador (`procedural`), suite de colisión GLB de cero clips de Sprint 91, locomoción multi-mórfica / aracnidea / humanoide y puertas de captura de movimiento, controlador local Wan 2.2 y OpenSSF `#17830` / `80%` aumento de la cobertura de CI. No es 1.0.0: `filled` y `shotdiag.py` la calibración visual permanece abierta. Consulte a continuación, [CHANGELOG.md](CHANGELOG.md) y [docs/tools.md](docs/tools.md).

### Capacidades actuales (objetivo del manifiesto `v0.12.0`)

- **Destilación de IA procedimental y mocap, y compilación de `CUBICSPLINE` (Arc 0 + Arc 1):** descarga/preprocesamiento de la licencia del backend de mocap (`Gate PROCEDURAL`), media geodésica `SO(3)` de Fréchet + destilación simbólica de movimiento de fase compartida/Fourier/cúbica de Hermite adaptativa/muelle-amortiguador (`ProceduralMotionSpec`), ajuste de parámetros simbólicos inmutable (`tune`) y compilación de glTF 2.0 Apéndice C `CUBICSPLINE` + `v0x0086` `.pmbank` (`procedural` / `armature procedural {license-check,fit,verify,tune,compile}`).
- **Simulación de colisiones y prendas (Sprint 91):** escáner de intersección de triángulos de malla deformada de todas las partes GLB (`glb_clip_scanner` / `armature clip-scan`, Gate `CLIP_SCAN`), simulación purificada de 24 huesos de abrigo/hebilla/pliegue + `enforce_zero_clip_coat_over_legs` (`garment_sim`) y `100%` férula/hombrera rígida acoplada `SO(3)xR^3` HEMA con IK de cono de muñeca (`self_collision_ik`).
- **Multimorfología y locomoción arácnida:** códecs de cuadrúpedo/serpiente/bípedo alado `.pmbank` (`1,280 B` / `1,184 B` / `1,408 B`), rastreador cinemático de vídeo de silueta, compiladores de rig de contorno dual geodésico (`FACET-DOGFOOD-04..07`), sintetizadores de múltiples clips de 60 Hz con Hard-IK + auditor de LBS de malla deformada (`multimorph_mocap`, Gate `MULTIMORPH_MOCAP`) y mocap arácnida de 8 patas + `ARACHNID_PMBANK_v1` (`1,052 B`) + IK radial de garra de 6 puertas (`arachnid_mocap`, Gate `ARACHNID_MOCAP`).
- **Mocap humanoide, auditoría y horneado de rig:** solucionador de pie inverso de 3 pivotes y estabilización de cabeza vestibulo-ocular (`foot_head_stabilizer`), Gate `MOCAP_QUALITY` + destilador de conjunto de múltiples ciclos `.pmbank` (`mocap_quality_gate`), clasificación de rig de personaje de múltiples backends (`rig_audit`), pruebas de estrés de deformación LBS FK (`pose_check`), agarre cilíndrico de arma de cinco dedos en forma cerrada (`grasp`, `grasp_gltf`, Gate `GRASP`), C2 `SO(3)` flujo / horneado de múltiples clips de 60 Hz glTF / `1,584 B` Troje `K=8` `.pmbank` matemáticas procedimentales (`so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`), retargeting híbrido UE5 / `SOMA77` de vídeo (`mocap_glb_retarget`, `mocap_retarget`), ingestión de rig GLB externo (`external_rig`) y C1 arcos de movimiento de criatura/nave (`creature_arc`).
- **Herramientas de estudio local e higiene de ingeniería:** controlador local Split-Expert de stdlib puro Wan 2.2 A14B (`wan22_local_driver`), Review Desk de localhost MP4 con comparación A/B sincronizada y `B` marcadores de fotogramas (`review_desk`), inspector/verificador unificado de 7 formatos `.pmbank` (`pmbank_inspect` / `armature pmbank`, Gate `PMBANK`), multiplataforma `curl` + stdlib `verify.py`, OpenSSF `#17830`, `80%`, umbral de cobertura CI, `fuzz/` corpus y CLI de 19 subcomandos que se dirige a 60 `SURFACE` módulos (`59` CPython + `blender_scene`).

### Qué se mide (el arco actual)

- **La identidad se mantiene** — definida (E08: la imagen muestra el rostro del gemelo a lo largo de la secuencia) *y*
sin anclaje (E11, secuencia 1: cada detalle hasta el último fotograma, sin referencias, sin visión de clips,
sin señal de control). El ojo del responsable es el veredicto definitivo en ambos casos.
- **La cámara obedece a un control explícito a un píxel** en las ponderaciones de la capa de la cámara (E11, secuencia 3) —
y se desplaza sin que se le ordene (E11, secuencia 1).
- **La densidad mueve la señal, no el rendimiento** (E10) — el remuestreo suaviza los pasos en un 41 %,
el rendimiento en un 8,6 %; aun así, se adopta visualmente: más fotogramas por segundo se ven mejor.
- **Una fila de licencias no es una reclamación de cableado** (E11, secuencia 2) — un modelo Apache asignado y un gráfico que
nunca lo cargó produjeron 65 fotogramas de ruido con cada puerta en verde. Ahora existe el par de puertas.
- **La composición de la escena es volátil** (E10 / E11) — el mismo texto reconstruyó el mundo
completamente en diferentes semillas. **Una reclamación de escena necesita dos semillas antes de que sea una propiedad.**
- **Un mundo definido se mantiene** (E12) — una habitación real en el fotograma inicial sobrevive hasta el último fotograma
en dos semillas en la capa de la cámara, con un atributo de una sola variable asignado a la imagen inicial mediante la diferencia de campo.
La misma capa que creó un espacio vacío de previsualización mantuvo el vacío (E11, secuencia 3): los mundos se crean y luego se conservan.
- **El catálogo 6.0 / uni_pc es la línea de base de la capa de la cámara** (E12) — la premisa heredada
de 3.5 / euler se redujo a su propio nivel: en la configuración del catálogo, las mismas semillas que perdieron una
cabeza y desarrollaron una extremidad mantienen la figura en f80. El costo se denomina: una mayor adherencia impulsó
la **cláusula de identidad sin restricciones** en la multitud con una de las dos semillas; la indicación con alcance en el sujeto es la palanca promovida.
- **La identidad sobrevive a una capa alojada alimentada solo con referencias creadas** (E13) — en wan2.7,
la referencia a video, ambos brazos, ambas semillas, el estilizado intérprete de madera apareció a través de
un modelo entrenado por humanos como el mismo personaje a los ojos del responsable. Tres predicciones ciegas
en dos sesiones esperaban que la capa sobrescribiera la estructura no humana; ninguna acertó;
el pesimismo unidireccional sobre estos modelos ahora se registra como doctrina de calibración.
- **Las referencias fundamentales guían los mundos decididos por el modelo y dominan el caos de las semillas en esa capa**
(E13) — las placas grises dieron origen a un estudio gris, un clip de un bar cálido dio origen a un interior cálido, y ambas
semillas por brazo estuvieron de acuerdo. La atribución del mecanismo (difusión de la placa frente al valor predeterminado del estudio) está realmente abierta
en cuatro generaciones; una reclamación de calidad de propiedad se rige por la ley de las dos semillas en una
secuencia diseñada.
- **Un VIDEO construido llega a los sockets de VIDEO** (E13) — no existe ninguna ruta de carga para los clips, pero
81 fotogramas creados se ensamblaron en el gráfico (`CreateVideo`) y se aceptaron en un socket de video de referencia.
En principio, cada entrada de tipo VIDEO en la plataforma es accesible desde los fotogramas creados.

### Qué no es

- **Brazos y manos a alta velocidad.** Sigue fallando en f80 con ambas semillas y en ambas configuraciones (E12).
La palanca se vuelve a enfocar en **la presentación en primer lugar** — posicionamiento de la muñeca y la cámara, a partir
del propio diagnóstico del responsable en el archivo GLB (la garra es un artefacto de proyección, no un daño en la malla) —
con la cirugía de la malla como último recurso, nunca como el primer paso.
- **La reclamación de la cámara en los mundos fotográficos.** 0/81 detecciones de horizonte en los cuatro clips E12
es un detector que busca una costura que este mundo no tiene; se registró como ciego antes de la presentación, nunca se convirtió en un resultado de la cámara. Se debe
una **instrumentación de cámara sin costuras** antes de que se lea cualquier número de cámara en una habitación real.
- **La estantería de la narración** (consulte #7): puntos finales de la secuencia, indicaciones por fragmento, condicionamiento del área de tiempo de video, incrustaciones de la cámara; se adoptó, se licenció cuando fue necesario, no se probó.

Una respuesta negativa sigue siendo un éxito total aquí: el fallo contundente de E11 obtuvo tres puertas, dos leyes y la forma exacta del próximo trabajo, y la hoja de ruta decía que lo haría antes de que llegara cualquier evidencia.

## Cómo funciona este repositorio

- [docs/engineering-rules.md](docs/engineering-rules.md) — las reglas de ingeniería que el código aplica (la puerta de la licencia,
créditos limitados, puertas que se elevan en lugar de afirmar y juicio de identidad visual).
- [docs/ROADMAP.md](docs/ROADMAP.md) — toda la construcción, sesión por sesión, con los puntos de inflexión definidos por adelantado.
- `docs/experiments/` — cada cambio no trivial se ejecuta como un experimento numerado:
**especificación antes del trabajo → informe después → la decisión final del asesor.**
- `docs/license-map.md` — el mapa verificado de uso comercial. Nada entra en la canalización sin
un documento de licencia recuperado.

El método se hereda de [facet](https://github.com/mcp-tool-shop-org/facet), donde se pagó por él: en la sesión fundacional de facet, seis reclamaciones heredadas se falsificaron, cada una en minutos, porque cada una estaba junto a un código ejecutable. armature es posterior a facet: facet corta y pinta la figura; armature la escenifica y la interpreta.

## Ejecutándolo

`armature_core` se instala desde PyPI (arriba); el **registro de experimentos y los instrumentos de renderizado** son este repositorio, clonado y ejecutado; no hay servicio, no hay demonio. Cada instrumento se invoca directamente:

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

Cada herramienta, por cómo se ejecuta, con su propia descripción de una línea: [docs/tools.md](docs/tools.md)
(generado a partir de las cadenas de documentación de los 80 instrumentos de nivel superior, 25 de diciembre de 2026; anterior a los módulos de la biblioteca Sprint 86-91 `armature_core`).

### Leyendo una parada

Cada instrumento CPython sale con **0** cuando hace lo que se espera, **2** en caso de un rechazo deliberado (se cierra una puerta, falla una premisa, se rechaza un argumento) y **1** en caso de un fallo. Un rechazo o un fallo imprime exactamente una línea del formato `<TOOL>_HALT {json}`, cuyo registro contiene seis claves: `tool`, `outcome`, `gate`, `error`, `message`, `evidence`, donde `outcome` es una de tres frases (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `FALLO: un mensaje de error no gestionado`), `` es el texto del rechazo, y `evidence.clause` es la palabra legible por máquina sobre la que se bifurca el llamador; el vocabulario de la cláusula lo mantiene la suite (`tests/test_refusal_clauses.py`). El éxito es un indicador que la herramienta obtiene mediante un efecto (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), nunca solo el código de salida; `blender -b -P` sale con 0 cuando una excepción de un script se propaga, por lo que las herramientas del lado de Blender tienen la misma línea de finalización a través de un controlador local y cinco de las herramientas de rigging también escriben un `halt.json` junto a las salidas que no produjeron. La única implementación del contrato CPython es `armature_core.parts.run_tool_main`; su cadena de documentación es la especificación. El registro se imprime como JSON estricto, dejando la prosa de la herramienta como prosa; donde la codificación del terminal no puede mostrar un carácter, la línea recurre a una secuencia de escape `\uXXXX` para ese carácter en lugar de fallar al imprimir, y el código de salida no se ve afectado de ninguna manera.

Tres familias de rechazos llegaron con la fase C (06-09-2026) y se leen de la misma manera en todas partes:

- **Una herramienta que sobrescribiría los artefactos de una ejecución anterior:** el gráfico y el registro de una compilación, los fotogramas de un renderizado, se rechaza con la cláusula `output_already_exists` y los nombra (una compilación nombra ambos archivos y ambos resúmenes); `--overwrite` los reemplaza y el registro de éxito contiene entonces `out_dir_pre_existed` y `overwrote`. El único generador que se encuentra debajo de `out_dir_not_empty` de Gate CANON rechaza un `--out` no vacío una puerta antes y no toma ninguna marca.
- **Una herramienta que espera:** una codificación, una decodificación, un renderizado, una descarga, imprime una línea de progreso en minúsculas en stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, antes y después de la espera (y por elemento cuando el trabajo es cuantificable); stdout sigue conteniendo solo la línea de éxito o finalización. Cada subproceso contiene un límite derivado del trabajo, y un límite que se alcanza es un rechazo por nombre (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) que nombra el trabajo parcial en el disco y nunca vuelve a intentarlo; en la ruta de pago, un reintento gasta créditos que no tienen compensación.
- **Una puerta que se activa después de que existe el directorio de salida:** lo indica: el rechazo nombra el directorio, dice que contiene trabajo parcial y que no es un resultado, y dice cuál es el siguiente paso admitido.

### Ejecutando la suite

```bash
# Windows, from the repo root on the repo venv — never the system Python
.venv\Scripts\python.exe -m pytest -q
# Linux / macOS
.venv/bin/python -m pytest -q
```

### Variables de entorno opcionales

| Variable | Propósito | Valor predeterminado / Alternativa |
|---|---|---|
| `PYTHONPATH` / `ARMATURE_RECORD_INDEX` | Copia de trabajo del elemento secundario `record-index` importada por las pruebas de índice | No establecida (las pruebas de índice se omiten por nombre) |
| `ARMATURE_BLENDER` | Ejecutable de Blender utilizado por los casos de prueba que ejecutan Blender | No establecida (las pruebas de Blender se omiten visiblemente) |
| `ARMATURE_GIT` | Ejecutable `git` invocado por la prueba de empaquetado | Sistema `git` en `PATH` |
| `ARMATURE_FFMPEG` | Anulación del binario FFmpeg para `tools/encode_control.py` y `wan22_local_driver.py` | Antes de `imageio-ffmpeg` y `PATH` |
| `ARMATURE_TWIN_PROMPT_JSON` | Facet E33, JSON de doble solicitud leído por `build_animate_payload.identity_clause` | `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json` |
| `ARMATURE_E09_PROVENANCE` | Ruta del elemento E09 de previsualización `render_provenance.json` | `outputs/E09/b2-a3-render-lifted/render_provenance.json` |
| `ARMATURE_WARDEN_GLB` | GLB de héroe multiclip almacenado para `tests/test_collision_aware_glb.py` | No establecida (las pruebas de integración se omiten) |
| `ARMATURE_CURL_BIN` | Anulación del ejecutable nativo `curl` en `tools/fetch_run.py` | `curl.exe` en Windows, `curl` en POSIX |
| `ARMATURE_PYTHON` | Anulación del ejecutable de Python para `npm/bin/armature.mjs` y `tools/render_performer.py` | `<repo>/.venv`, luego `sys.executable` |
| `ARMATURE_FONT_DIR` | Directorios de fuentes adicionales separados por `os.pathsep` que se buscan en `tools/sheet_compose.py` | Se busca antes que los directorios de fuentes de la plataforma |
| `ARMATURE_INDEX_DB` | Anulación de la ruta del índice SQLite en `tools/armature_index.py` | `docs/index/armature.db` |

La receta exacta de CI es el trabajo `python-tests` en `.github/workflows/ci.yml`; `verify.py` (multiplataforma) y `verify.ps1` (Windows PowerShell 7.4+) ejecutan la misma suite dos veces (una vez bajo `-O`) y luego compilan el paquete y lo instalan en dos entornos limpios (wheel y sdist).

El bloque `ceiling` de una especificación de semilla contiene los números que vinculan: `submissions`, la división por brazo o por ola, `counted_in`, `note`. El historial de correcciones detrás de ellos tiene un hogar en [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (se trasladó allí desde ocho copias idénticas dentro de la especificación el 06-09-2026; `specs/*.json` pasó de 80.321 a 45.585 bytes).

| Tiempo de ejecución | Requisito |
|---|---|
| Plataforma | Windows 11 en el equipo (Omen 45L, RTX 5090). Las pruebas herméticas también se ejecutan en `ubuntu-latest` en CI; las pruebas dependientes de Blender se **omiten visiblemente** cuando falta Blender en lugar de pasar en silencio. |
| Python | `>=3.11,<3.15` por metadatos de paquete; CI ejecuta `3.11` y `3.13`, el entorno virtual del equipo ejecuta `3.14`. Las dependencias de tiempo de ejecución se instalan a través de `pip install armature-studio`; las herramientas de desarrollo/prueba a través de `pip install -e ".[dev]"`. |
| Blender | 5.2, solo en modo sin cabeza. Una sesión de GUI en vivo produce artefactos sin parámetros registrados, y una receta que no reproduce su salida no es una receta. |
| Nodo | el lanzador `armature` (`npm/`) se prueba en las versiones 18 y 22 en CI; el sitio bajo `site/` se compila en la versión 22 |
| Generación | se ejecuta en Comfy Cloud y lo envía el operador; el renderizado y la medición se ejecutan localmente |

- **Dependencias de Python:** `pip install armature-studio` instala `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy` y `pygltflib`: las dependencias de tiempo de ejecución que el código realmente importa (declaradas desde la fase de salud de la ola 3; una instalación limpia solía importar `armature_core` y fallaba en su primera llamada de dibujo).
- **Extras de desarrollo (`pip install -e ".[dev]"`):** agrega `pytest`, `opencv-python-headless==5.0.0.93` y `matplotlib==3.11.2` fijados para las pruebas de pose-raster estables, `build>=1.5,<2`, `requests>=2.32,<3`, `coverage>=7.6,<8`, `pip-audit>=2.7,<3` y `setuptools>=83.0.0,<85`.

Las rutas absolutas del equipo están integradas en muchas herramientas y documentos; no son secretos, pero sí significan que la mayoría de los instrumentos no se ejecutarán sin modificar en otra máquina.

## Reglas permanentes que dan forma a todo aquí

**Nunca se utilizarán modelos no comerciales, ni siquiera en experimentos.** CC-BY-NC, las licencias de uso exclusivo para investigación y fines académicos están prohibidas. Una conclusión obtenida a partir de un modelo prohibido es una conclusión que debe descartarse, por lo que nunca comienza.

**Las métricas son diagnósticos; el mantenedor es quien decide.** Si la imagen que se muestra en la pantalla es el mismo personaje canónico, y ninguna métrica se acerca a ello. Cada experimento de generación crea una hoja de **control | salida | referencia | procedencia** antes de que se cite un solo número.

**Los créditos en la nube tienen un límite antes de ser utilizados.** Los créditos utilizados no se pueden deshacer, por lo que cada especificación indica su límite por rama por adelantado.

**Las rutas revelan qué elementos se utilizan en ellas** (decisión del mantenedor, 2026-08-12). Cualquier ruta que pase por una capa de terceros documenta el uso de datos y la postura de entrenamiento de sus proveedores, sus obligaciones de divulgación de contenido de IA y su política de marcas de agua, basándose en los documentos recuperados del mapa de licencias. Las rutas totalmente locales indican que nada sale del sistema. Una ruta sin su nota de divulgación no está completa; la primera aplicación utiliza la especificación E13.

## Modelo de confianza y amenazas

La política completa es [SECURITY.md](SECURITY.md), que se mide en relación con el árbol en lugar de afirmarse.
La versión resumida:

- **Datos accedidos:** archivos de malla, renderizados, vídeos, imágenes y JSON en el disco local, en las rutas que se especifican en la línea de comandos, además de `docs/index/armature.db`, un índice SQLite *derivado* de los archivos markdown de este repositorio. Los recursos canónicos se consumen en modo de solo lectura desde los árboles hermanos y nunca se escriben en ellos.
- **Datos NO accedidos:** no hay credenciales de ningún tipo en este repositorio: ninguna se almacena en archivos rastreados, y un análisis de cada archivo rastreado en busca de claves, tokens, bloques de clave privada y asignaciones de secretos en línea con prefijos de proveedor devuelve cero coincidencias. Cuando se invoca explícitamente la carga/envío en vivo (`build_uploads_payload.py` / `build_submit_payload.py --live`), su `COMFY_CLOUD_API_KEY` se lee del entorno y se pasa a `curl -K -` (`curl.exe` en Windows, `curl` en POSIX) solo a través de stdin (nunca argv, nunca se escribe en el disco). **No se recopila ni se envía ninguna telemetría, análisis o recuento de uso**; no hay opción de exclusión porque no hay nada de lo que excluirse.
- **Comunicación de red:** no se importa ninguna biblioteca de red de terceros en `tools/` (`tests/test_packaging.py:34` contiene una única excepción de metadatos, `import requests.utils` para `NETRC_FILES`, sin llamadas de red). Cuatro herramientas de ruta en la nube ejecutan comandos a `curl` nativo (`curl.exe` en Windows, `curl` en POSIX) a través de HTTPS solo cuando se invocan (`fetch_run.py`, `fetch_t2v_run.py`, `build_uploads_payload.py` y `build_submit_payload.py --live`); `build_routes_payload.py` delega a estas herramientas sin una ruta de red separada. Dos módulos de estudio locales opcionales (`review_desk.py` y `wan22_local_driver.py`) utilizan HTTP de la biblioteca estándar de Python, que por defecto está vinculado a `127.0.0.1` cuando se invocan explícitamente por el operador. Nada más aquí realiza una llamada de red.
- **Permisos:** permisos de usuario normales. Sin elevación de privilegios, sin instalación de servicios, sin escrituras en el registro o en la configuración del sistema.
- **Los aspectos críticos, que se revelan en lugar de ocultarse:** las operaciones de archivo no están aisladas; una herramienta escribe donde sus argumentos lo indican. Los fallos inesperados imprimen un rastreo completo. Los rechazos deliberados no lo hacen: cada puerta de enlace genera un error tipificado que contiene la medición que lo activó, y **ninguno de ellos es un `assert`**: la suite se ejecuta una segunda vez bajo `-O` en CI para demostrar que siguen generando errores.
- **Estado de soporte:** `main` es el único estado compatible. Existen versiones etiquetadas (`v0.12.0` es el objetivo actual del manifiesto, a la espera de que se cree la etiqueta; `v0.11.0` es la última etiqueta de git creada); no hay una política de retrocompatibilidad ni un SLA.

**Gobernanza y comunidad.** [GOVERNANCE.md](GOVERNANCE.md) documenta la autoridad del mantenedor, la firma de versiones y el mapa de pruebas de las OpenSSF Mejores Prácticas (`projects/17830`) / OSPS. [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) adopta el Contributor Covenant v2.1.

**Puerta de lanzamiento.** [SHIP_GATE.md](SHIP_GATE.md) contiene las puertas estrictas A–D tal como están actualmente, con cada línea verificada con sus pruebas o omitida con la razón de su validez. Todos los elementos de la puerta de acceso flexible se verifican.

## Licencia

MIT: consulte [LICENSE](LICENSE). La licencia de cualquier *modelo* utilizado a través de esta herramienta es una cuestión diferente, que se rastrea en `docs/license-map.md`.
