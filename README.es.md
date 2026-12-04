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
</p>

# armature

Bloqueas el disparo. El modelo lo realiza.

**[Página de inicio y manual →](https://mcp-tool-shop-org.github.io/armature/)**

Un modelo de video puede producir movimiento, luz y vida que ningún renderizador puede. No se puede determinar *quién está en la pantalla y dónde está parado*. Armadura proporciona exactamente eso: una malla de personaje canónica se coloca y anima en Blender sin interfaz gráfica, y el render se convierte en una
**secuencia de control** por fotograma que el modelo de video debe obedecer; de esta manera, el video generado por IA puede presentar un personaje principal persistente cuya posición y pose se conocen en cada fotograma.

**Armadura es imagen a video con un archivo GLB en lugar de una imagen.** Todo lo espacial se crea, y el modelo le da vida. El resultado es un metraje: película, escenas, poses y movimientos de personajes, cualquier toma. Un juego es uno de los consumidores de ese metraje, nunca el límite de la herramienta.

Coloca a tu personaje en Blender. Renderiza la secuencia de control. Deja que el modelo de video le dé vida. La estructura proviene de la geometría que posees; la vida proviene del modelo; la identidad es algo con nombre y versión que se incluye en el mensaje y la pila de referencias, y nunca es un accidente de un fotograma afortunado.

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

El paquete instalable es **`armature_core`**: las puertas, los solucionadores de encuadre y rotación, el contrato de especificación de la toma, las matemáticas de los canales y los creadores de carga útil. Cada uno de ellos se importa bajo un CPython simple, lo que permite probarlos y empaquetarlos sin que Blender esté presente.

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

El paquete npm es un **lanzador, no un puerto**: volver a implementar un umbral en un segundo lenguaje es la forma en que un umbral se desvía, por lo que se dirige al Python que contiene la verdad y se niega, en voz alta, con un valor distinto de cero, con el único comando que lo soluciona, en lugar de instalar nada en tu nombre.

---

## Estado: la tesis se mide a nivel de producto

Fundado el **10 de agosto de 2026**. Trece experimentos cerrados y la tesis ha pasado de *en prueba* a **medida a nivel de producto**: el personaje ha bailado en la pantalla, controlado por su propio sistema de rigging y libre, un mundo creado a mano se mantiene hasta el último fotograma en dos semillas (E12), y **la identidad ahora sobrevive a una capa alojada y entrenada por humanos, alimentada solo con referencias creadas** (E13); todo ello juzgado por el ojo del mantenedor. La auditoría del arco fundacional está en [docs/audit-first-arc.md](docs/audit-first-arc.md); la postura desde el 12 de agosto de 2026 es un monorepositorio de aprendizaje: los experimentos demuestran caminos, ninguna ruta es canónica por inercia ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| | |
|---|---|
| Experimentos | **E01–E14 cerrados** (E05 retirado por una premisa falsificada); el arco de control (E01–E06) · reparación del sistema de rigging + aprobación del esqueleto (E07) · **la primera toma renderizada** (E08) · la línea de base de cadena limpia (E09) · se adopta una conducción densificada (E10) · la ruta sin control, tres oleadas hacia un fallo instructivo (E11) · **la ruta libre gana un mundo** y la línea de base 6.0 / uni_pc (E12) · **la ruta compuesta responde a su pregunta** (E13 — enviada, detenida con cero gasto, reparada por un arco de soporte, rearmada, ejecutada y cerrada en una sola fecha: la identidad se mantiene según el criterio del mantenedor; las referencias sirven de guía para los mundos decididos por el modelo) · **la escena LoRA con precio en vivo** (E14 — la prueba: ambos estilos LoRAs se unen a los pesos derivados; el personaje se mantiene en `technically_color` y falla en el par fotorrealista; el ganador lleva consigo una capa de archivos servidos irresolubles y una obligación de crédito, ambos registrados) |
| Rutas | **tres, medidas** — la **ruta impulsada** (los elementos renderizados del sistema de rigging AAPose se adhieren → Animar; probada a nivel de toma, aparcada y con licencia clara para su desenganche) · la **ruta libre** (el fotograma de inicio creado con GLB → capa de cámara en la línea de base 6.0 / uni_pc; la identidad se mantiene sin anclar, un mundo creado a mano se mantiene en dos semillas, y la escena LoRA se mide en vivo — E14) · la **ruta compuesta** (referencias creadas en una capa de bloqueo de identidad alojada — graduada por E13: cinematografía con identidad bloqueada y mundos decididos por el modelo, guiados por lo que llevan las referencias; nota de divulgación en sus especificaciones) |
| Gasto | 22 pruebas en el arco fundacional a 4 créditos cada una; el arco E08–E12 midió **0 créditos** (facturación por hora de GPU) bajo límites por experimento; **las cuatro generaciones de E13 son el primer gasto de créditos de socio del repositorio, dentro de su rango preestablecido de 424–844**; las dos generaciones de E14 midieron **0 créditos de socio** con un límite de dos generaciones, alcanzado exactamente |
| Mapa de licencias | cada dependencia adoptada lleva consigo un **documento de licencia recuperado**; NO VERIFICADO se trata como NO; las rutas a través de capas de terceros también llevan consigo **divulgación por ruta** (decisión del mantenedor, 2026-08-12); el propósito declarado de la puerta es publicar el arte del estudio |
| Puertas de gasto | **Gate CANON** rechaza un envío de pago cuyo tema no puede ser nombrado en relación con un canon legible por máquina: la superficie es la fila, un ocupante nulo es un **hueco en lugar de una ausencia**, y ambas direcciones se verifican (el mensaje incluye el canon; todo en el mensaje *es* canon). Se ejecuta **antes** de que se cree el directorio de salida, dentro de cada uno de los siete generadores de carga útil, porque el paso irreversible que gestiona este repositorio es la escritura de una carga útil. La solución se basa en el censo: `--no-canon` en un tema que *tiene* canon se rechaza, no se aprueba, y dado que superó la primera prueba de calidad, es **muy estricto en cada uso**: cada generador imprime `[canon] ARMED: <subject>` y, en la solución del censo, `[canon] UNGATED: <subject> — <the census row's reason>`, por lo que un registro de compilación distingue un hueco validado de un tema cuyo canon nunca se escribió; y registra el veredicto en `gates.CANON`, para que no quede ninguna duda sobre si el canon estaba activo o no. |
| Pruebas | **8602 aprobadas en el entorno de prueba** (medido el 2026-12-04 después de la prueba de calidad de las etapas A–D de la campaña n.º 6 y la prueba de la función `v0.6.0` — 7538 en v0.4.0, 8051 en v0.5.0), idéntico en `-O`; las pruebas de CI simulan lo que un ejecutor puede hacer de forma realista: los activos locales del entorno de prueba **se omiten de forma visible**. |
| Estado | **v0.6.0** — prueba de calidad de las etapas A–D de 16 iteraciones (se corrigieron 207 errores) y prueba de 15 funciones `v0.6.0`, además de diagnósticos de post-v0.5.0 tomas (`shotdiag`, `measure_weights`) y despachadores de ruta/carga (`build_uploads_payload.py`, `build_routes_payload.py`, `build_submit_payload.py`). La CLI instalada expone 11 subcomandos (`check` / `modules` / `where` / `gates` / `canon` / `verify` / `spec` / `donor` / `weights` / `shot` / `routes`), 8602 pruebas. No es la versión 1.0.0: el espacio disponible sigue estando abierto. |

### Qué se mide (el arco actual)

- **La identidad se mantiene** — impulsada (E08: la cara se parece a la del gemelo en la toma) *y*
sin anclar (E11, iteración 1: cada característica hasta el último fotograma sin ninguna referencia, sin visión de recorte,
sin señal de control). El ojo del mantenedor es el veredicto definitivo en ambos casos.
- **La cámara obedece el control explícito a un píxel** en las ponderaciones de nivel de cámara (E11, iteración 3) —
y se acerca sin que se le ordene (E11, iteración 1).
- **La densidad mueve la señal, no el rendimiento** (E10) — el remuestreo suaviza los pasos en un 41 %,
el rendimiento en un 8,6 %; de todos modos, se adopta visualmente: más fotogramas por segundo se ven mejor.
- **Una fila de licencias no es una reclamación de cableado** (E11, iteración 2) — un modelo Apache asignado y un gráfico que
nunca lo cargó produjeron 65 fotogramas de ruido con cada puerta en verde. Ahora existe Gate PAIR.
- **La composición de la escena es volátil en función de la semilla** (E10 / E11) — el mismo texto reconstruyó el mundo
por completo en diferentes semillas. **Una reclamación de escena necesita dos semillas antes de que sea una propiedad.**
- **Un mundo definido se mantiene** (E12) — una habitación real en el fotograma de inicio sobrevive hasta el último fotograma
en dos semillas en el nivel de cámara, con un solo atributo variable asignado a la imagen de inicio mediante la diferencia de campo.
El mismo nivel, al mostrar un vacío de previsualización, mantuvo el vacío (E11, iteración 3): los mundos se crean y luego se conservan.
- **El catálogo 6.0 / uni_pc es la línea de base del nivel de cámara** (E12) — la premisa heredada
3.5 / euler fracasó en su propio nivel: con la configuración del catálogo, las mismas semillas que perdieron una
cabeza y desarrollaron una extremidad mantienen la figura hasta f80. El coste se indica: una mayor adherencia impuso
la **cláusula de identidad no definida** a la multitud en una de las dos semillas; el mensaje con ámbito en el sujeto es la palanca promovida.
- **La identidad sobrevive a un nivel alojado alimentado solo con referencias creadas** (E13) — en wan2.7,
con la referencia a vídeo, ambos brazos, ambas semillas, el intérprete de madera estilizado se mantuvo como el mismo personaje a ojos del mantenedor. Tres predicciones ciegas en dos sesiones esperaban que el nivel sobrescribiera la estructura no humana; ninguna acertó;
el pesimismo unidireccional sobre estos modelos ahora se registra como doctrina de calibración.
- **Las referencias guían los mundos decididos por el modelo y dominan el caos de las semillas en ese nivel**
(E13) — las placas grises generaron un estudio gris, un clip de un bar cálido generó un interior cálido, y ambas
semillas por brazo estuvieron de acuerdo. La atribución del mecanismo (difusión de la placa frente a la configuración predeterminada del estudio) es honestamente abierta
en cuatro generaciones; una reclamación de calidad se rige por la ley de las dos semillas en un seguimiento diseñado.
- **Un VÍDEO construido llega a los sockets de VÍDEO** (E13) — no existe ninguna ruta de carga para los clips, pero
81 fotogramas creados se ensamblaron en el gráfico (`CreateVideo`) y se aceptaron en un socket de vídeo de referencia. En principio, se puede acceder a todas las entradas de tipo VÍDEO en la plataforma a partir de fotogramas creados.

### Qué no

- **Brazos y manos a alta velocidad.** Sigue fallando en f80 con ambas semillas y ambas configuraciones (E12).
La palanca se vuelve a definir con un **énfasis en la presentación** — posicionamiento de la muñeca y la cámara, a partir
del diagnóstico del propio mantenedor en el archivo GLB (la garra es un artefacto de proyección, no un daño en la malla) —
con la cirugía de la malla como último recurso, nunca como el primer movimiento.
- **La reclamación de la cámara en los mundos fotográficos.** 0/81 detecciones de horizonte en los cuatro clips E12
es un detector que busca una costura que este mundo no tiene; se registró como ciego antes del envío, nunca se convirtió en un resultado de la cámara. Se debe una **instrumentación de cámara sin costuras**
antes de que se lea cualquier número de cámara en una habitación real.
- **El estante de la narración** (consulte #7): puntos finales de la trama, mensajes por fragmento, condicionamiento del área de tiempo de vídeo, incrustaciones de cámara; se adoptó, se licenció cuando fue necesario, no se probó.

Una respuesta negativa sigue siendo un éxito total aquí: el fallo contundente de E11 obtuvo tres puertas, dos leyes y la forma exacta del próximo trabajo, y la hoja de ruta decía que sería así antes de que llegaran las pruebas.

## Cómo funciona este repositorio

- [docs/engineering-rules.md](docs/engineering-rules.md) — las reglas de ingeniería que el código aplica (la puerta de la licencia,
los créditos limitados, las puertas que elevan en lugar de afirmar y el juicio de la identidad visual).
- [docs/ROADMAP.md](docs/ROADMAP.md) — toda la compilación, sesión por sesión, con los puntos de inflexión definidos de antemano.
- `docs/experiments/` — cada cambio no trivial se ejecuta como un experimento numerado:
**especificación antes del trabajo → informe después → decisión final del asesor.**
- `docs/license-map.md` — el mapa de uso comercial verificado. Nada entra en la canalización sin
un documento de licencia recuperado.

El método se hereda de [facet](https://github.com/mcp-tool-shop-org/facet), donde se pagó por él: en la sesión de inicio de facet. Se falsificaron seis afirmaciones heredadas, cada una en cuestión de minutos, porque cada una estaba junto a código ejecutable. Armature es posterior a facet: facet corta y pinta la figura; armature la prepara y la ejecuta.

## Ejecutándolo

`armature_core` se instala desde PyPI (arriba); el **registro del experimento y los instrumentos de renderizado** son este repositorio, clonado y ejecutado; no hay ningún servicio, ni ningún demonio. Cada instrumento se invoca directamente:

```
python tools/<name>.py --help                       # the 58 CPython instruments: measurement, sheets, payload builders
blender -b -P tools/<name>.py -- <args>             # the 22 Blender-reaching instruments (stage_render, the rig_* tools, the
                                                    # 3D renderers): headless only; `python tools/<name>.py` on the 21 `bpy`
                                                    # scripts fails with `No module named 'bpy'`
pwsh -NoProfile -File .\verify.ps1                  # tests, tests under -O, package build + two clean installs (wheel + sdist), site build
```

Cada herramienta, según cómo se ejecuta, con su propia descripción de una línea: [docs/tools.md](docs/tools.md) (generado a partir de las cadenas de documentación de los 80 instrumentos, 04-12-2026).

### Leyendo una parada

Cada instrumento CPython sale con **0** cuando hace lo que dice, **2** en caso de un rechazo deliberado (se activó una puerta, falló una premisa, se rechazó un argumento) y **1** en caso de un fallo. Un rechazo o un fallo imprime exactamente una línea del formato `<TOOL>_HALT {json}`, cuyo registro contiene seis claves: `tool`, `outcome`, `gate`, `error`, `message`, `evidence`, donde `outcome` es una de las tres frases (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `FALLO: un error no controlado`), `mensaje` es el texto del rechazo, y `evidence.clause` es la palabra legible por máquina en la que se bifurca el llamador; el vocabulario de la cláusula lo mantiene la suite (`tests/test_refusal_clauses.py`). El éxito es una señal que la herramienta obtiene por un efecto (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), nunca solo por el código de salida; `blender -b -P` sale con 0 cuando una excepción de un script se propaga, por lo que las herramientas del lado de Blender llevan la misma línea de parada a través de un controlador local y cinco de las herramientas de rigging también escriben un `halt.json` junto a las salidas que no produjeron. La única implementación del contrato CPython es `armature_core.parts.run_tool_main`; su cadena de documentación es la especificación. El registro se imprime como JSON estricto, dejando la prosa de la herramienta como prosa; donde la codificación del terminal no puede mostrar un carácter, la línea recurre a una secuencia de escape `\uXXXX` para ese carácter en lugar de fallar al imprimir, y el código de salida tampoco se ve afectado.

Tres familias de rechazos llegaron con la fase C (06-09-2026) y se leen de la misma manera en todas partes:

- **Una herramienta que sobrescribiría los artefactos de una ejecución anterior** (el gráfico y el registro de una compilación, los fotogramas de un renderizado) se niega con la cláusula `output_already_exists` y los nombra (una compilación nombra ambos archivos y ambos resúmenes); `--overwrite` los reemplaza y el registro de éxito luego contiene `out_dir_pre_existed` y `overwrote`. El único generador que se encuentra debajo de la puerta CANON `out_dir_not_empty` se niega a tener un `--out` no vacío una puerta antes y no toma ninguna marca.
- **Una herramienta que espera** (una codificación, una decodificación, un renderizado, una descarga) imprime una línea de progreso en minúsculas en stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, antes y después de la espera (y por elemento cuando el trabajo es cuantificable); stdout sigue conteniendo solo la línea de éxito o de parada. Cada subproceso contiene un límite derivado del trabajo, y un límite que se alcanza es un rechazo por nombre (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) que nombra el trabajo parcial en el disco y nunca vuelve a intentarlo; en la ruta pagada, un reintento gasta créditos que no tienen compensación.
- **Una puerta que se activa después de que existe el directorio de salida** lo indica: el rechazo nombra el directorio, dice que contiene trabajo parcial y que no es un resultado, y dice cuál es el siguiente paso admitido.

### Ejecutando la suite

```
.venv\Scripts\python.exe -m pytest -q                           # from the repo root, on the repo venv — never the system Python
```

Seis palancas de entorno, todas opcionales: `PYTHONPATH=<repo>/../record-index` (o `ARMATURE_RECORD_INDEX`, la copia de trabajo hermana que importan las pruebas de índice; sin ella, esas pruebas se omiten por nombre), `ARMATURE_BLENDER` (el ejecutable de Blender que ejecutan los accesorios que controlan Blender; sin él, o fuera de este entorno, esas pruebas se omiten visiblemente), `ARMATURE_GIT` (el git que invoca la prueba de empaquetado), `ARMATURE_FFMPEG` (anula la resolución binaria de FFmpeg en `tools/encode_control.py` antes de `imageio-ffmpeg` y `PATH`), `ARMATURE_TWIN_PROMPT_JSON` (ruta al archivo JSON de facet E33 que lee `build_animate_payload.identity_clause`; por defecto, `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`) y `ARMATURE_E09_PROVENANCE` (ruta al archivo E09 de previsualización `render_provenance.json`; por defecto, `outputs/E09/b2-a3-render-lifted/render_provenance.json`). La receta exacta de CI es el trabajo `python-tests` en `.github/workflows/ci.yml`; `verify.ps1` ejecuta la misma suite dos veces (una vez bajo `-O`) y luego compila el paquete y lo instala en dos entornos limpios (wheel y sdist).

El bloque `ceiling` de una especificación de semilla contiene los números que se vinculan: `submissions`, la división por brazo o por onda, `counted_in`, `note`. El historial de correcciones detrás de ellos tiene un hogar en [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (se trasladó allí desde ocho copias idénticas dentro de la especificación el 06-09-2026; `specs/*.json` pasó de 80.321 a 45.585 bytes).

| | |
|---|---|
| Plataforma | Windows 11 en el entorno (Omen 45L, RTX 5090). Las pruebas herméticas también se ejecutan en `ubuntu-latest` en CI; las pruebas dependientes de Blender se **omiten visiblemente** cuando Blender está ausente en lugar de pasar en silencio. |
| Python | `>=3.11,<3.15` según el paquete; CI ejecuta 3.11 y 3.13, el entorno virtual del entorno ejecuta 3.14. `pip install armature-studio` instala numpy, opencv-python-headless, Pillow y matplotlib: las dependencias de tiempo de ejecución que el código realmente importa (declaradas desde la fase de salud de la onda 3; una instalación limpia solía importar `armature_core` y luego fallaba en su primera llamada de dibujo). pytest es la única dependencia solo para pruebas; CI fija opencv a la versión del entorno porque las pruebas de rasterización de pose afirman la rasterización estable en bytes. |
| Blender | 5.2, solo en modo sin cabeza. Una sesión de GUI en vivo produce artefactos sin parámetros registrados, y una receta que no reproduce su salida no es una receta. |
| Node | el lanzador `armature` (`npm/`) se prueba en las versiones 18 y 22 en CI; el sitio bajo `site/` se compila en la versión 22. |
| Generación | se ejecuta en Comfy Cloud y lo envía el operador; el renderizado y la medición se ejecutan localmente. |

Las rutas absolutas del entorno se incluyen en muchas herramientas y documentos; no son secretos, pero sí significan que la mayoría de las herramientas no se ejecutarán sin modificar en otra máquina.

## Reglas permanentes que dan forma a todo aquí

**Nunca se utilizarán modelos no comerciales, ni siquiera en experimentos.** CC-BY-NC, las licencias de solo investigación y solo académicas están prohibidas. Una conclusión obtenida a partir de un modelo prohibido es una conclusión que debe descartarse, por lo que nunca comienza.

**Las métricas son diagnósticos; el responsable es quien las evalúa.** No importa si la imagen que se muestra en la pantalla es el mismo personaje canónico, ya que ninguna métrica se acerca a representarlo. Cada experimento de generación crea una hoja de **control | salida | referencia | procedencia** antes de que se registre un solo número.

**Los créditos en la nube tienen un límite antes de ser utilizados.** Los créditos utilizados no se pueden deshacer, por lo que cada especificación establece su límite máximo por cada componente por adelantado.

**Las rutas revelan qué elementos se utilizan en ellas** (decisión del responsable, 2026-08-12). Cualquier ruta que pase por una capa de terceros documenta el uso de datos y la política de entrenamiento de sus proveedores, sus obligaciones de divulgación de contenido de IA y su política de marcas de agua, todo ello basado en los documentos recuperados del mapa de licencias. Las rutas completamente locales indican que nada sale del sistema. Una ruta sin su nota de divulgación no está completa; la primera aplicación utiliza la especificación de E13.

## Modelo de confianza y amenazas

La política completa es [SECURITY.md](SECURITY.md), y se mide en relación con el árbol en lugar de afirmarse.
La versión resumida:

- **Datos accedidos:** mallas, renderizados, vídeos, imágenes y JSON en el disco local, en las rutas que se especifican en la línea de comandos, además de `docs/index/armature.db`, un índice SQLite *derivado* de los archivos markdown de este repositorio. Los activos canónicos se consumen en modo de solo lectura desde árboles hermanos y nunca se escriben en ellos.
- **Datos NO accedidos:** no hay credenciales de ningún tipo en este repositorio: ninguna se almacena en archivos rastreados, y un análisis de cada archivo rastreado en busca de claves, tokens, bloques de clave privada y asignaciones de secretos con prefijo de proveedor devuelve cero coincidencias. Cuando se invoca explícitamente la carga/envío en vivo (`build_uploads_payload.py` / `build_submit_payload.py --live`), su `COMFY_CLOUD_API_KEY` se lee del entorno y se pasa a `curl.exe -K -` solo a través de stdin (nunca argv, nunca se escribe en el disco). **No se recopila ni se envía ninguna telemetría, análisis o recuento de uso**; no hay opción de exclusión porque no hay nada de lo que excluirse.
- **Comunicación de red:** no se importa ninguna biblioteca de red de Python en `tools/` o `tests/`. Cuatro herramientas ejecutan comandos en `curl.exe` solo a través de HTTPS cuando se invocan (`fetch_run.py`, `fetch_t2v_run.py`, `build_uploads_payload.py` y `build_submit_payload.py --live`). Nada más aquí realiza una llamada de red.
- **Permisos:** permisos de usuario normales. No hay elevación de privilegios, ni instalación de servicios, ni escrituras en el registro o en la configuración del sistema.
- **Los aspectos críticos, que se revelan en lugar de ocultarse:** las operaciones de archivo no están aisladas; una herramienta escribe donde sus argumentos lo indican. Los fallos inesperados imprimen un rastreo completo. Los rechazos deliberados no lo hacen: cada puerta de enlace genera un error tipificado que contiene la medición que lo activó, y **ninguno de ellos es un `assert`**; la suite se ejecuta una segunda vez bajo `-O` en CI para demostrar que siguen activándose.
- **Estado de soporte:** `main` es el único estado compatible. Existen versiones etiquetadas (`v0.6.0` es la actual); no hay una política de retrocompatibilidad ni un SLA.

**Puerta de lanzamiento.** [SHIP_GATE.md](SHIP_GATE.md) contiene las puertas estrictas A–D tal como están realmente, con cada línea verificada con sus pruebas o omitida con la razón de su mérito. Los elementos de la identidad de la puerta de enlace flexible se enumeran honestamente, incluido el que aún está abierto.

## Licencia

MIT: consulte [LICENSE](LICENSE). La licencia de cualquier *modelo* utilizado a través de esta herramienta es una cuestión diferente, que se rastrea en `docs/license-map.md`.
