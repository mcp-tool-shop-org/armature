<p align="center">
  <a href="README.ja.md">日本語</a> | <a href="README.zh.md">中文</a> | <a href="README.md">English</a> | <a href="README.fr.md">Français</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.it.md">Italiano</a> | <a href="README.pt-BR.md">Português (BR)</a>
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

# armadura

**Bloqueas el disparo. El modelo lo realiza.**

**[Página de inicio y manual →](https://mcp-tool-shop-org.github.io/armature/)**

Un modelo de vídeo puede generar movimiento, luz y vida que ningún motor de renderizado puede lograr. No se puede determinar *quién está en la pantalla y dónde está*. Armature proporciona exactamente eso: un modelo de personaje canónico se coloca y anima en Blender sin interfaz gráfica, y el renderizado se convierte en una
**secuencia de control** por fotograma a la que el modelo de vídeo debe obedecer; de este modo, el vídeo generado por IA puede presentar un personaje principal persistente cuya posición y pose se conocen en cada fotograma.

**Armature es imagen a vídeo con un archivo GLB en lugar de una imagen.** Todo lo espacial está diseñado, y el modelo le da vida. El resultado final es metraje: película, escenas, poses y movimientos de personajes, cualquier toma. Un juego es uno de los consumidores de ese metraje, nunca el límite de la herramienta.

Coloca tu personaje en Blender. Renderiza la secuencia de control. Deja que el modelo de vídeo le dé vida. La estructura proviene de la geometría que posees; la vida proviene del modelo; la identidad es algo con nombre y versión que se incluye en el mensaje y la pila de referencias, nunca un accidente de un fotograma afortunado.

## Instalar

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

El paquete instalable es **`armature_core`**: las puertas, la estructura y los solucionadores de recorrido,
el contrato de especificaciones de la toma, las operaciones matemáticas de los canales y los generadores de carga útil. Cada uno de ellos importa
bajo un simple CPython, lo que permite que se prueben y empaqueten sin que esté presente Blender.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**Los scripts de renderizado no son puntos de entrada de la consola, y esto es intencional.**
`render_turnaround.py`, `stage_render.py` y sus derivados se ejecutan dentro del **intérprete propio de Blender**: un script de consola en tu Python no podría importar `bpy` y fallaría en su primera línea, por lo que incluir uno sería una promesa que el paquete no puede cumplir:

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

Permanecen aquí en el repositorio, donde la invocación que funciona es la que está escrita.
`armature_core.blender_scene` es el único módulo que importa `bpy`; `armature check` lo informa
como `needs-blender` en lugar de como un defecto. `check` indica lo que es cierto de la instalación que
ejecutaste, no solo lo que importa: también resuelve las importaciones locales de la función, por lo que una copia de la fuente o una instalación `--no-deps` que falte OpenCV, Pillow o matplotlib informa `needs-cv2` /
`needs-PIL` filas, imprime `UNRESOLVED:` y sale con el código 1, donde antes imprimía "todos los módulos resueltos" en una instalación cuyas funciones de dibujo no podían ejecutarse. Una fila que falla imprime
el tipo y el mensaje de la excepción; `--json` contiene las mismas filas bajo `module_rows`.

El paquete npm es un **lanzador, no un puerto**: volver a implementar un umbral en un segundo lenguaje es la forma en que un umbral se desvía, por lo que redirige al Python que contiene la verdad y se niega (de manera sonora, con un valor distinto de cero, mediante el único comando que lo soluciona) en lugar de instalar nada en tu nombre.

---

## Estado: la tesis se mide a nivel de producto

Fundada el **10 de agosto de 2026**. Trece experimentos cerrados y la tesis ha pasado de *en fase de prueba*
a **medida a nivel de producto**: el personaje ha bailado en la pantalla, controlado por su propio sistema de animación y libre, un mundo modelado se mantiene hasta el último fotograma en dos semillas (E12), y **la identidad ahora sobrevive a una capa alojada, entrenada por humanos, alimentada solo con referencias creadas** (E13); todo
evaluado por el ojo del mantenedor. La auditoría del arco fundacional está en
[docs/audit-first-arc.md](docs/audit-first-arc.md); la postura desde el 12 de agosto de 2026 es un monorepositorio de aprendizaje: los experimentos demuestran caminos, ningún camino es canónico por inercia ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| | |
|---|---|
| Experimentos | **E01–E14 cerrados** (E05 retirado con una premisa falsa) — el arco de control (E01–E06) · reparación del sistema de animación + aprobación del esqueleto (E07) · **la primera toma renderizada** (E08) · la línea de base de la cadena limpia (E09) · la conducción densificada adoptada (E10) · la ruta sin control, tres oleadas hacia un fallo instructivo (E11) · **la ruta libre gana un mundo** y la línea de base 6.0 / uni_pc (E12) · **la ruta compuesta responde a su pregunta** (E13 — enviada, detenida con cero gasto, reparada por un arco de soporte, rearmada, ejecutada y cerrada en una sola fecha: la identidad se mantiene según el ojo del mantenedor; las referencias base guían los mundos decididos por el modelo) · **la escena LoRA con precio en vivo** (E14 — la prueba de renderizado: ambos estilos LoRAs se unen a los pesos derivados; el personaje se mantiene en `technically_color` y falla en el par fotorrealista; el ganador tiene una capa de archivo servido irresoluble y una obligación de crédito, ambos registrados) |
| Rutas | **tres, medido** — la **ruta controlada** (sistema de animación renderizado AAPose → Animate; probado a nivel de toma, estacionado y con licencia clara para su desestacionamiento) · la **ruta libre** (fotograma de inicio creado con GLB → capa de cámara en la línea de base 6.0 / uni_pc; la identidad se mantiene sin anclar, un mundo modelado se mantiene en dos semillas, y la escena LoRA se mide en vivo — E14) · la **ruta compuesta** (referencias creadas en una capa de bloqueo de identidad alojada — graduada por E13: cinematografía con identidad bloqueada y mundos decididos por el modelo, guiados por lo que llevan las referencias; nota de divulgación en sus especificaciones) |
| Gasto | 22 pruebas en el arco fundacional a 4 créditos cada una; el arco E08–E12 medido con **0 créditos** (facturación por hora de GPU) bajo límites por experimento; **las cuatro generaciones de E13 son el primer gasto de créditos de socio del repositorio, dentro de su rango preestablecido de 424–844**; las dos generaciones de E14 midieron **0 créditos de socio** con un límite de dos generaciones, alcanzado exactamente. |
| Mapa de licencias | cada dependencia adoptada lleva un **documento de licencia recuperado**; NO VERIFICADO se trata como NO; las rutas a través de capas de terceros también llevan **divulgación por ruta** (decisión del mantenedor, 12 de agosto de 2026); el propósito declarado de la puerta es publicar el arte del estudio. |
| Umbrales de gasto | **Gate CANON** rechaza un envío de pago cuyo tema no se puede nombrar en relación con un canon legible por máquina: la superficie es la fila, un ocupante nulo es un **hueco en lugar de una ausencia**, y ambas direcciones se verifican (el mensaje cubre el canon; todo en el mensaje *es* canon). Se activa **antes** de que se cree el directorio de salida, dentro de cada uno de los siete generadores de carga útil, porque el paso irreversible que posee este repositorio es escribir una carga útil. La solución se basa en el censo: `--no-canon` en un tema que *tiene* canon se rechaza, no se acepta; y, dado que pasó la primera verificación de estado, es **muy estricto en cada gasto**: cada generador imprime `[canon] ARMED: <subject>` y, en la solución del censo, `[canon] UNGATED: <subject> — <the census row's reason>`, por lo que un registro de compilación distingue un hueco ratificado de un tema cuyo canon nunca se escribió; y registra el veredicto en `gates.CANON`, por lo que ningún registro puede dejar sin respuesta la pregunta de si el canon estaba activo o se evitó. |
| Pruebas | **8631 aprobados en el sistema de animación** (`78` omitido, `83.01%` cobertura de líneas en `tools/`; sube desde `8602` en `v0.6.0` después de agregar `v0.6.1` `fuzz/` pruebas de corpus y `v0.6.2` `verify.py`, pruebas multiplataforma `curl` y pruebas de paridad de la interfaz frontal), idéntico bajo `-O`; CI aplica `>=80%` cobertura de líneas en Python `3.13` y omite los activos locales del sistema de animación de forma visible. |
| Estado | **v0.9.0** — calificación del sistema de animación de múltiples backends (`rig_audit`), pruebas de estrés de deformación LBS FK (`pose_check`), agarre cilíndrico de cinco dedos de arma de forma cerrada (`grasp`, `grasp_gltf`, Puerta `GRASP`), C2 `SO(3)` flujo / 60 Hz multi-clip glTF renderizado / `1,584 B` Troje `K=8` `.pmbank` matemáticas procedimentales (`so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`), retargeting híbrido UE5 / `SOMA77` de elevación de video y `.pmbank` destilación (`mocap_glb_retarget`, `mocap_retarget`), ingestión de sistemas de animación GLB externos de múltiples extremidades/exóticos/héroes/sockets (`external_rig`), C1 arcos de movimiento de criaturas/naves (`creature_arc`), multiplataforma `curl` + stdlib `verify.py`, OpenSSF `#17830`, `80%` aumento de la cobertura CI, `fuzz/` corpus y CLI de 11 subcomandos sobre 49 `SURFACE` módulos. No 1.0.0: `filled` y `shotdiag.py` la calibración visual permanece abierta. |

### Qué se mide (el arco actual)

- **La identidad se mantiene** — definida (E08: la imagen se interpreta como la del gemelo a lo largo de la secuencia) *y*
sin anclar (E11, secuencia 1: cada detalle hasta el último fotograma, sin referencias, sin visión de clips,
sin señal de control). El ojo del responsable es el veredicto definitivo en ambos casos.
- **La cámara obedece a un control explícito a un píxel** en las ponderaciones de la capa de la cámara (E11, secuencia 3) —
y se desplaza sin que se le ordene (E11, secuencia 1).
- **La densidad mueve la señal, no el rendimiento** (E10) — el remuestreo suaviza los pasos en un 41 %,
el rendimiento en un 8,6 %; aun así, se adopta visualmente: más fotogramas por segundo se ven mejor.
- **Una fila de licencias no es una reclamación de cableado** (E11, secuencia 2) — un modelo Apache mapeado y un gráfico que
nunca lo cargó produjeron 65 fotogramas de ruido con cada puerta en verde. Ahora existe el par de puertas.
- **La composición de la escena es volátil** (E10 / E11) — el mismo texto reconstruyó el mundo
por completo en diferentes semillas. **Una reclamación de escena necesita dos semillas antes de que sea una propiedad.**
- **Un mundo definido se mantiene** (E12) — una habitación real en el fotograma inicial sobrevive hasta el último fotograma
en dos semillas en la capa de la cámara, con un solo atributo variable atribuido a la imagen inicial mediante la diferencia de campo.
La misma capa, al mostrar un entorno de previsualización vacío, mantuvo el vacío (E11, secuencia 3): los mundos se crean y luego se conservan.
- **El catálogo 6.0 / uni_pc es la línea de base de la capa de la cámara** (E12) — la premisa heredada
de 3.5 / euler se redujo a su propio nivel: en la configuración del catálogo, las mismas semillas que perdieron una
cabeza y desarrollaron una extremidad mantienen la figura en f80. El costo se denomina: una mayor adherencia impulsó
la **cláusula de identidad no definida** en la multitud con una de las dos semillas; la indicación con alcance en el sujeto es la palanca promovida.
- **La identidad sobrevive a una capa alojada alimentada solo con referencias creadas** (E13) — en wan2.7,
la referencia a video, ambos brazos, ambas semillas, el estilizado intérprete de madera apareció a través de
un modelo entrenado por humanos como el mismo personaje a los ojos del responsable. Tres predicciones ciegas
en dos sesiones esperaban que la capa sobrescribiera la estructura no humana; ninguna fue correcta;
el pesimismo unidireccional sobre estos modelos ahora se registra como doctrina de calibración.
- **Las referencias fundamentales guían los mundos decididos por el modelo y dominan el caos de las semillas en esa capa**
(E13) — las placas grises dieron origen a un estudio gris, un clip de un bar cálido dio origen a un interior cálido, y ambas
semillas por brazo estuvieron de acuerdo. La atribución del mecanismo (difusión de la placa frente al valor predeterminado del estudio) está realmente abierta
en cuatro generaciones; una reclamación de calidad de propiedad se rige por la ley de las dos semillas en una
evaluación de seguimiento diseñada.
- **Un VIDEO construido llega a los sockets de VIDEO** (E13) — no existe ninguna ruta de carga para los clips, pero
81 fotogramas creados se ensamblaron en el gráfico (`CreateVideo`) y se aceptaron en un socket de video de referencia.
En principio, cada entrada de tipo VIDEO en la plataforma es accesible desde los fotogramas creados.

### Qué no

- **Brazos y manos a alta velocidad.** Sigue fallando en f80 con ambas semillas y en ambos ajustes (E12).
La palanca se vuelve a enfocar en la **presentación en primer lugar** — posicionamiento de la muñeca y la cámara, a partir del
propio diagnóstico del responsable en el archivo GLB (la garra es un artefacto de proyección, no un daño en la malla) —
con la cirugía de la malla como último recurso, nunca como el primer movimiento.
- **La reclamación de la cámara en los mundos fotográficos.** 0/81 detecciones de horizonte en los cuatro clips E12
es un detector que necesita una costura que este mundo no tiene; se registró como ciego antes de la presentación, nunca se convirtió en un resultado de la cámara. Se debe
una **instrumentación de cámara sin costuras** antes de que se lea cualquier número de cámara en una habitación real.
- **La estantería de la narración** (consulte #7): puntos finales de la secuencia, indicaciones por fragmento, condicionamiento del área de tiempo de video, incrustaciones de la cámara; adoptado, con licencia cuando es necesario, sin probar.

Una respuesta negativa sigue siendo un éxito total aquí: el fallo contundente de E11 obtuvo tres puertas, dos leyes y la forma exacta del próximo trabajo, y la hoja de ruta decía que lo haría antes de que llegaran las pruebas.

## Cómo funciona este repositorio

- [docs/engineering-rules.md](docs/engineering-rules.md) — las reglas de ingeniería que el código aplica (la puerta de la licencia, los créditos limitados, las puertas que se elevan en lugar de afirmar y el juicio de la identidad visual).
- [docs/ROADMAP.md](docs/ROADMAP.md) — toda la construcción, sesión por sesión, con los puntos de inflexión definidos de antemano.
- `docs/experiments/` — cada cambio no trivial se ejecuta como un experimento numerado:
**especificación antes del trabajo → informe después → la decisión final del asesor.**
- `docs/license-map.md` — el mapa verificado de uso comercial. Nada entra en la canalización sin un documento de licencia recuperado.

El método se hereda de [facet](https://github.com/mcp-tool-shop-org/facet), donde se pagó por él: en la sesión fundacional de facet, seis reclamaciones heredadas se falsificaron, cada una en minutos, porque cada una estaba junto a un código ejecutable. armature está aguas abajo de facet: facet corta y pinta la figura; armature la escenifica y la interpreta.

## Cómo ejecutarlo

`armature_core` se instala desde PyPI (arriba); el **registro de experimentos y los instrumentos de renderizado** son este repositorio, clonado y ejecutado; no hay servicio, no hay demonio. Cada instrumento se invoca directamente:

```
python tools/<name>.py --help                       # the 58 CPython instruments: measurement, sheets, payload builders
blender -b -P tools/<name>.py -- <args>             # the 22 Blender-reaching instruments (stage_render, the rig_* tools, the
                                                    # 3D renderers): headless only; `python tools/<name>.py` on the 21 `bpy`
                                                    # scripts fails with `No module named 'bpy'`
python verify.py                                    # cross-platform (Linux/macOS/Windows): tests, -O leg, package clean rooms, site build
pwsh -NoProfile -File .\verify.ps1                  # Windows PowerShell 7.4+ equivalent
```

Cada herramienta, por cómo se ejecuta, con su propia descripción de una línea: [docs/tools.md](docs/tools.md)
(generado a partir de las cadenas de documentación de los 80 instrumentos, 04-12-2026).

### Leyendo una interrupción

Cada instrumento CPython sale con **0** cuando realiza lo que se espera, **2** en caso de una negativa deliberada (se cierra una puerta, falla una premisa, se rechaza un argumento) y **1** en caso de un fallo. Una negativa o un fallo imprimen exactamente una línea del formato `<TOOL>_HALT {json}`, cuyo registro contiene seis claves: `tool`, `outcome`, `gate`, `error`, `message`, `evidence`, donde `outcome` es una de las tres frases (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `FALLO: un mensaje de error no gestionado`), `` es el texto de la negativa, y `evidence.clause` es la palabra legible por máquina sobre la que se bifurca el llamador; el vocabulario de la cláusula lo mantiene la suite (`tests/test_refusal_clauses.py`). El éxito es un indicador que la herramienta obtiene mediante un efecto (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), nunca solo el código de salida; `blender -b -P` sale con 0 cuando una excepción de un script se propaga, por lo que las herramientas del lado de Blender tienen la misma línea de finalización a través de un controlador local y cinco de las herramientas de rigging también escriben un `halt.json` junto a las salidas que no produjeron. La única implementación del contrato CPython es `armature_core.parts.run_tool_main`; su cadena de documentación es la especificación. El registro se imprime como JSON estricto, dejando la prosa de la herramienta como prosa; donde la codificación del terminal no puede mostrar un carácter, la línea recurre a una secuencia de escape `\uXXXX` para ese carácter en lugar de fallar al imprimir, y el código de salida no se ve afectado de ninguna manera.

Tres familias de rechazos llegaron con la etapa C (2026-09-06) y se leen de la misma manera en todas partes:

- **Una herramienta que sobrescribiría los artefactos de una ejecución anterior** — el gráfico y el registro de una compilación, los fotogramas de un renderizado — se rechaza con la cláusula `output_already_exists` y los nombra (una compilación nombra ambos archivos y ambos resúmenes); `--overwrite` los reemplaza y el registro de éxito luego contiene `out_dir_pre_existed` y `overwrote`. El único generador de gasto que se encuentra debajo de la `out_dir_not_empty` de Gate CANON rechaza un `--out` no vacío una puerta antes y no toma ninguna marca.
- **Una herramienta que espera** — una codificación, una decodificación, un renderizado, una descarga — imprime una línea de progreso en minúsculas a stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, antes y después de la espera (y por elemento donde el trabajo es contable); stdout sigue conteniendo solo la única línea de éxito o interrupción. Cada subproceso contiene un límite derivado del trabajo, y un límite que se alcanza es un rechazo por nombre (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) que nombra el trabajo parcial en el disco y nunca vuelve a intentarlo; en la ruta de pago, un reintento gasta créditos que no tienen compensación.
- **Una puerta que se activa después de que existe el directorio de salida** lo indica: el rechazo nombra el directorio, dice que contiene trabajo parcial y que no es un resultado, y dice cuál es el siguiente paso admitido.

### Ejecutando el conjunto de pruebas

```
.venv\Scripts\python.exe -m pytest -q                           # from the repo root, on the repo venv — never the system Python
```

Seis palancas de entorno, todas opcionales: `PYTHONPATH=<repo>/../record-index` (o `ARMATURE_RECORD_INDEX`, la copia de trabajo hermana que los tests de índice importan; sin ella, esos tests se omiten por nombre), `ARMATURE_BLENDER` (el ejecutable de Blender que ejecutan los dispositivos de prueba de Blender; sin él, o fuera de este entorno de rigging, esos tests se omiten visiblemente), `ARMATURE_GIT` (el git que invoca la prueba de empaquetado), `ARMATURE_FFMPEG` (anula la resolución binaria de FFmpeg en `tools/encode_control.py` antes de `imageio-ffmpeg` y `PATH`), `ARMATURE_TWIN_PROMPT_JSON` (ruta al JSON de indicación gemela E33 de facet leído por `build_animate_payload.identity_clause`; por defecto, `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`), y `ARMATURE_E09_PROVENANCE` (ruta al dispositivo de prueba de previsualización E09 `render_provenance.json`; por defecto, `outputs/E09/b2-a3-render-lifted/render_provenance.json`). La receta exacta de CI es el trabajo `python-tests` en `.github/workflows/ci.yml`; `verify.ps1` ejecuta la misma suite dos veces (una vez bajo `-O`) y luego construye el paquete y lo instala en dos entornos limpios (wheel y sdist).

El bloque `ceiling` de una especificación de semilla contiene los números que se vinculan: `submissions`, la división por brazo o por ola, `counted_in`, `note`. El historial de correcciones detrás de ellos tiene un único origen en [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (movido allí desde ocho copias idénticas dentro de la especificación el 2026-09-06; `specs/*.json` pasó de 80.321 a 45.585 bytes).

| | |
|---|---|
| Plataforma | Windows 11 en el equipo (Omen 45L, RTX 5090). Las pruebas herméticas también se ejecutan en `ubuntu-latest` en CI; las pruebas dependientes de Blender **se omiten visiblemente** cuando no está presente, en lugar de pasar silenciosamente. |
| Python | `>=3.11,<3.15` por paquete; CI ejecuta 3.11 y 3.13, el entorno virtual de rigging ejecuta 3.14. `pip install armature-studio` instala `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy` y `pygltflib`: las dependencias de tiempo de ejecución que el código realmente importa (declaradas desde la fase de salud de la ola 3; una instalación limpia solía importar `armature_core` y luego fallaba en su primera llamada de dibujo). pytest es la única dependencia exclusiva para pruebas; CI fija opencv a la versión del entorno de rigging porque las pruebas de rasterización de poses afirman la estabilidad de bytes en la rasterización. |
| Blender | 5.2, solo en modo sin cabeza. Una sesión GUI activa produce artefactos sin parámetros registrados, y una receta que no reproduce su salida no es una receta. |
| Node | el lanzador `armature` (`npm/`) se prueba en las versiones 18 y 22 en el entorno de integración continua; el sitio que se encuentra en `site/` se compila en la versión 22. |
| Generación | se ejecuta en Comfy Cloud y se envía por el operador; la renderización y la medición se ejecutan localmente. |

Las rutas absolutas del equipo están integradas en muchas herramientas y documentos: no son secretos, pero sí
significan que la mayoría de los instrumentos no se ejecutarán sin modificar en otra máquina.

## Reglas permanentes que dan forma a todo aquí

**Nunca se utilizarán modelos no comerciales, ni siquiera en experimentos.** CC-BY-NC, las licencias de uso exclusivo para investigación y académico están prohibidas. Una conclusión obtenida de un modelo prohibido es una conclusión que debe descartarse, por lo que nunca comienza.

**Las métricas son diagnósticos; el mantenedor juzga.** Si la figura en la pantalla es el mismo personaje, es canónico, y ninguna métrica lo aproxima. Cada experimento de generación construye una hoja de **control | salida | referencia | procedencia** antes de citar un solo número.

**Los créditos en la nube están limitados antes de que se gasten.** Los créditos gastados no tienen deshacer, por lo que cada especificación
indica su límite por brazo con anticipación.

**Las rutas revelan lo que llevan consigo** (decisión del mantenedor, 2026-08-12). Cualquier ruta a través de un nivel de terceros documenta el uso de datos y la postura de entrenamiento de sus proveedores, sus obligaciones de divulgación de contenido de IA y su política de marca de agua, basadas en los documentos recuperados del mapa de licencias. Las rutas totalmente locales indican que nada sale del entorno de rigging. Una ruta sin su nota de divulgación no está completa; la primera aplicación utiliza la especificación E13.

## Modelo de confianza y amenazas

La política completa está en [SECURITY.md](SECURITY.md), medida en relación con el árbol, en lugar de afirmada. La forma abreviada:

- **Datos afectados:** mallas, renderizados, vídeos, imágenes y JSON en el disco local, en las rutas que se pasan en la línea de comandos, más `docs/index/armature.db`, un índice SQLite *derivado* de este repositorio. Los activos canónicos se consumen en modo de solo lectura desde árboles hermanos y nunca se escriben en ellos.
- **Datos NO afectados:** ningún tipo de credencial reside en este repositorio: ninguna se almacena en archivos rastreados, y un análisis de cada archivo rastreado en busca de claves, tokens, bloques de clave privada y asignaciones de secretos en línea con prefijo de proveedor devuelve cero coincidencias. Cuando invoca explícitamente la carga/envío en vivo (`build_uploads_payload.py` / `build_submit_payload.py --live`), su `COMFY_CLOUD_API_KEY` se lee del entorno y se pasa a `curl -K -` (`curl.exe` en Windows, `curl` en POSIX) solo a través de stdin (nunca argv, nunca se escribe en el disco). **No se recopila ni se envía ninguna telemetría, análisis o recuento de uso; no hay opción de exclusión porque no hay nada de lo que excluirse.**
- **Salida de red:** ninguna biblioteca de red de Python se importa en ningún lugar de `tools/` o `tests/`. Cuatro herramientas ejecutan comandos a herramientas nativas `curl` (`curl.exe` en Windows, `curl` en POSIX) solo a través de HTTPS cuando se invocan (`fetch_run.py`, `fetch_t2v_run.py`, `build_uploads_payload.py` y `build_submit_payload.py --live`). `build_routes_payload.py` delega en esas herramientas y no agrega ninguna ruta de red separada. Nada más aquí realiza una llamada de red.
- **Permisos:** permisos de usuario normales. Sin elevación, sin instalación de servicios, sin escrituras en el registro o en la configuración del sistema.
- **Los aspectos críticos, revelados en lugar de ocultados:** las operaciones de archivo no están aisladas; una herramienta escribe donde sus argumentos indican. Los fallos inesperados imprimen un rastreo sin procesar. Las negativas deliberadas no: cada puerta genera un error tipificado que contiene la medición que lo activó, y **ninguno de ellos es un `assert`**: la suite se ejecuta una segunda vez bajo `-O` en CI para demostrar que siguen generando errores.
- **Estado de soporte:** `main` es el único estado compatible. Existen versiones etiquetadas (`v0.9.0` es la actual); no existe una política de retrocompatibilidad ni un SLA.

**Gobernanza y comunidad.** [GOVERNANCE.md](GOVERNANCE.md) documenta la autoridad del mantenedor, la firma de versiones y el mapa de evidencia de las OpenSSF Mejores prácticas (`projects/17830`) / Línea de base de OSPS. [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) adopta el Pacto de Contribuyentes v2.1.

**Puerta del barco.** El archivo [SHIP_GATE.md](SHIP_GATE.md) contiene la información detallada de las puertas fijas A–D, tal como están, con cada línea verificada con su evidencia correspondiente o omitida con una justificación razonada. Todos los elementos de identificación de las puertas virtuales se han verificado.

## Licencia

MIT — consulte [LICENSE](LICENSE). La licencia de cualquier *modelo* utilizado a través de esta herramienta es una cuestión aparte, que se registra en `docs/license-map.md`.
