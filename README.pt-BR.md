<p align="center">
  <a href="README.ja.md">日本語</a> | <a href="README.zh.md">中文</a> | <a href="README.es.md">Español</a> | <a href="README.fr.md">Français</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.it.md">Italiano</a> | <a href="README.md">English</a>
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

**Você bloqueia o disparo. O modelo o realiza.**

**[Página inicial e manual →](https://mcp-tool-shop-org.github.io/armature/)**

Um modelo de vídeo pode produzir movimento, luz e vida que nenhum renderizador consegue. Não se pode dizer *quem está na tela e onde está posicionado*. A armadura fornece exatamente isso: uma malha de personagem canônica é preparada e animada no Blender sem interface, e o render se torna uma
**sequência de controle** por quadro que o modelo de vídeo deve obedecer — para que o vídeo gerado por IA possa apresentar um personagem principal persistente cuja posição e pose sejam conhecidas em cada quadro.

**A armadura é imagem para vídeo com um arquivo GLB em vez de uma imagem.** Tudo o que é espacial é criado, e o modelo adiciona vida a ele. O resultado é uma filmagem — filme, cenas, poses e movimentos de personagens, qualquer tipo de cena. Um jogo é apenas um dos consumidores dessa filmagem, nunca o limite da ferramenta.

Posicione seu personagem no Blender. Renderize a sequência de controle. Deixe o modelo de vídeo adicionar vida a ela. A estrutura vem da geometria que você possui; a vida vem do modelo; a identidade é algo nomeado e versionado que está presente no prompt e na pilha de referências — nunca um acidente de um quadro sortudo.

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

O pacote instalável é **`armature_core`** — os portões, os solucionadores de enquadramento e rotação, o contrato de especificações da cena, os cálculos de canal e os criadores de carga útil. Cada um deles é importado sob um CPython simples, o que permite que sejam testados e empacotados sem que o Blender esteja presente.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**Os scripts de renderização não são pontos de entrada do console, e isso é intencional.**
`render_turnaround.py`, `stage_render.py` e seus derivados são executados dentro do **próprio interpretador do Blender** — um script de console em seu Python não poderia importar `bpy` e falharia na primeira linha, portanto, incluir um seria uma promessa que o pacote não pode cumprir:

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

Eles permanecem aqui no repositório, onde a invocação que funciona é aquela que está escrita.
`armature_core.blender_scene` é o único módulo que importa `bpy`; `armature check` o relata como `needs-blender` em vez de como um defeito. `check` declara o que é verdade sobre a instalação que você executou, e não apenas o que é importado: ele também resolve as importações locais da função, para que uma extração de código-fonte ou uma instalação `--no-deps` que esteja faltando OpenCV, Pillow ou matplotlib relatem `needs-cv2` /
`needs-PIL` linhas, imprimam `UNRESOLVED:` e saiam com o código 1 — onde antes imprimiam "todos os módulos resolvidos" em uma instalação cujas funções de desenho não podiam ser executadas. Uma linha com falha imprime o tipo e a mensagem da exceção; `--json` contém as mesmas linhas sob `module_rows`.

O pacote npm é um **lançador, não uma porta**: reimplementar um limite em uma segunda linguagem é a forma como um limite se desvia, portanto, ele encaminha para o Python que contém a verdade e se recusa — de forma clara, com um código de saída diferente de zero, com o único comando que o corrige — em vez de instalar qualquer coisa em seu nome.

---

## Estado: a tese é medida no nível do produto

Fundado em **10 de agosto de 2026**. Treze experimentos foram concluídos e a tese passou de *em teste* para **medida no nível do produto**: o personagem dançou na tela, controlado por seu próprio sistema de rigging e livre, um mundo criado à mão se mantém até o último quadro em duas sementes (E12), e **a identidade agora sobrevive a uma camada hospedada, treinada por humanos, alimentada apenas com referências criadas** (E13) — tudo julgado pelo olhar do mantenedor. A auditoria do arco de fundação está em [docs/audit-first-arc.md](docs/audit-first-arc.md); a postura desde 12 de agosto de 2026 é um monorepos de aprendizado — os experimentos comprovam caminhos, nenhum caminho é canônico por impulso ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| Área | Resumo |
|---|---|
| Experimentos | **E01–E14 concluídos** (E05 retirado com base em uma premissa falsa) — arco de controle, reparo do sistema de rigging, primeira cena renderizada, mundo de rota livre, bloqueio de identidade composto e LoRA teste comparativo. |
| Rotas | **Três rotas medidas** — **controlada** (armazenada, com licença liberada), **livre** (6.0 / linha de base uni_pc + LoRA alavanca) e **composta** (graduada por E13, divulgada na especificação). |
| Gastos | 22 sondagens de fundação a 4 créditos cada; E08–E12 mediram **0 créditos** (cobrança por hora de GPU); E13 gastos em 424–844 créditos de parceiros; E14 mediram **0 créditos de parceiros**. |
| Mapa de licenças | Cada dependência adotada carrega um **documento de licença recuperado** (NÃO VERIFICADO = NÃO); camadas de terceiros adicionam **divulgação por rota** (decisão do mantenedor, 2026-08-12). |
| Portões de gastos | O **portão CANON** rejeita envios pagos cujo assunto não pode ser correspondido a um cânone legível por máquina, disparando **antes** que o diretório de saída seja criado. |
| Testes | Última linha de base completa medida (`v0.6.2`, 2026-12-19): **8631 aprovados** (`78` ignorados, `83.01%` cobertura de linha em `tools/`); o CI aplica `>=80%` no Python `3.13` e `-O`. |
| Status | **v0.12.0** (alvo do manifesto, tag pendente; `v0.11.0` é a última tag git) — CLI de 19 subcomandos que tem como alvo 60 `SURFACE` módulos (`59` CPython + `blender_scene`). |

- **Detalhes dos experimentos:** arco de controle (`E01–E06`), reparo do equipamento + aprovação do esqueleto (`E07`), **primeira cena renderizada** (`E08`), linha de base de animação limpa (`E09`), animação mais detalhada (`E10`), falha crítica sem controle (`E11`), **mundo de rota livre** na versão 6.0 / `uni_pc` (`E12`), **rota composta** com bloqueio de identidade (`E13`, enviada, interrompida com gasto zero, reparada, reativada, executada e finalizada dentro de uma data; referências que orientam o modelo para determinar os mundos), e **LoRA cena-alavanca** em teste comparativo (`E14`: ambos os estilos LoRAs aplicados em pesos derivados; a figura mantém-se em `technically_color` e falha no par fotorrealista; o vencedor recebe uma camada de arquivo servido irresolvível e uma obrigação de crédito).
- **Detalhes das rotas:** **rota animada** (elementos renderizados pelo equipamento AAPose → Animar; comprovada no nível da cena, pausada, com licença válida para ser retomada), **rota livre** (quadro inicial criado em GLB → camada da câmera na versão 6.0 / `uni_pc`; a identidade mantém-se sem ancoragem, o mundo mantido possui duas sementes, LoRA cena-alavanca medida em E14), **rota composta** (referências criadas em uma camada de bloqueio de identidade hospedada — identidade bloqueada, cinematografia determinada pelo modelo com mundos orientados por referências; nota de divulgação na especificação).
- **Detalhes do Gate CANON:** verifica ambas as direções (o prompt abrange o cânone; tudo no prompt *é* cânone), tratando um ocupante nulo como um **buraco em vez de uma ausência**, dentro de cada um dos sete criadores de carga. `--no-canon` em um assunto que *tem* cânone é recusado; cada execução imprime `[canon] ARMED: <subject>` ou `[canon] UNGATED: <subject> — <census row reason>` e registra o resultado em `gates.CANON`.
- **Detalhes dos testes:** `8631` aumentou em relação a `8602` em `v0.6.0` após a adição de `v0.6.1` `fuzz/` testes de corpus e `v0.6.2` `verify.py`, testes multiplataforma `curl` e testes de paridade da interface. As sequências pós-`v0.6.2` (`external_rig`, `creature_arc`, `rig_audit`, `pose_check`, `grasp`, `mocap_*`, `arachnid_mocap`, `multimorph_mocap`, `wan22_local_driver`, `review_desk`, testes de colisão da Sprint 91 e `procedural`) são reavaliadas pelo CI / verificação serial antes da marcação `v0.12.0`; os recursos locais do equipamento são ignorados visivelmente.
- **Detalhes do status:** adiciona Arc 0 + Arc 1, `SO(3)` simbólico de destilação de movimento procedural e `CUBICSPLINE` compilador (`procedural`), a sequência de testes de colisão GLB da Sprint 91 com zero cortes, locomoção multi-mórfica/aracnídea/humanoide e portões de captura de movimento, driver local Wan 2.2 e OpenSSF `#17830` / `80%` de aumento da cobertura do CI. Não é a versão 1.0.0: `filled` e `shotdiag.py` permanecem abertos para calibração visual. Consulte abaixo, [CHANGELOG.md](CHANGELOG.md) e [docs/tools.md](docs/tools.md).

### Capacidades atuais (alvo do manifesto `v0.12.0`)

- **Destilação procedural de IA e captura de movimento (mocap) e compilação de `CUBICSPLINE` (Arc 0 + Arc 1):** pré-download/pré-inferência da licença do sistema de captura de movimento (mocap) (`Gate PROCEDURAL`), distância geodésica `SO(3)` de Fréchet + destilação simbólica de movimento de fase compartilhada de Fourier / cúbica Hermite adaptativa / mola-amortecedor (`ProceduralMotionSpec`), ajuste de parâmetros simbólicos imutáveis (`tune`) e glTF 2.0 Apêndice C `CUBICSPLINE` + `v0x0086` `.pmbank` compilação (`procedural` / `armature procedural {license-check,fit,verify,tune,compile}`).
- **Simulação de colisão e de vestuário (Sprint 91):** scanner de interseção de triângulos GLB de malha deformada para todas as partes (`glb_clip_scanner` / `armature clip-scan`, Gate `CLIP_SCAN`), simulação refinada de 24 ossos para casaco/fivela/dobra + `enforce_zero_clip_coat_over_legs` (`garment_sim`) e `100%`, e armadura/ombradeira rígida acoplada `SO(3)xR^3` com IK de cone de pulso HEMA (`self_collision_ik`).
- **Morfologia múltipla e locomoção de aracnídeos:** codecs para quadrúpedes/serpentes/bípedes alados `.pmbank` (`1,280 B` / `1,184 B` / `1,408 B`), rastreador de cinemática de vídeo de silhueta, compiladores de rig de contorno duplo geodésico (`FACET-DOGFOOD-04..07`), sintetizadores de múltiplos clipes Hard-IK de 60 Hz + auditor de malha deformada LBS (`multimorph_mocap`, Gate `MULTIMORPH_MOCAP`) e captura de movimento de aracnídeo com 8 patas + `ARACHNID_PMBANK_v1` (`1,052 B`) + IK radial de garra com 6 articulações (`arachnid_mocap`, Gate `ARACHNID_MOCAP`).
- **Captura de movimento de personagens humanoides, auditoria e otimização de animações:** Solucionador de pés com três pontos de articulação e estabilização da cabeça vestibulo-ocular (`foot_head_stabilizer`), Gate `MOCAP_QUALITY` + destilador de conjunto multi-ciclo `.pmbank` (`mocap_quality_gate`), avaliação de animações de personagens com múltiplos sistemas (`rig_audit`), teste de estresse de deformação LBS FK (`pose_check`), preensão cilíndrica de arma com cinco dedos (`grasp`, `grasp_gltf`, Gate `GRASP`), C2 `SO(3)` fluxo / otimização multi-clip de 60 Hz glTF / `1,584 B`, matemática procedural Troje `K=8` `.pmbank` (`so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`), retargeting híbrido UE5 / `SOMA77` de vídeo (`mocap_glb_retarget`, `mocap_retarget`), ingestão de animação GLB externa (`external_rig`) e C1 arcos de movimento de criaturas/naves (`creature_arc`).
- **Ferramentas e práticas de engenharia para o ambiente de desenvolvimento local:** pure-stdlib Split-Expert local Wan 2.2 A14B driver (`wan22_local_driver`), localhost MP4 Review Desk com comparação A/B sincronizada e `B` marcadores de quadros (`review_desk`), inspetor/verificador unificado em 7 formatos `.pmbank` (`pmbank_inspect` / `armature pmbank`, Gate `PMBANK`), compatível com várias plataformas `curl` + stdlib `verify.py`, OpenSSF `#17830`, `80%`, cobertura de testes CI, `fuzz/`, conjunto de dados de teste e CLI com 19 subcomandos, direcionado a 60 `SURFACE` módulos (`59` CPython + `blender_scene`).

### O que é medido (o arco atual)

- **A identidade se mantém** — definida (E08: a imagem facial é reconhecida como a do gêmeo ao longo da sequência) *e*
não ancorada (E11, onda 1: cada detalhe até o último quadro, sem referência, sem visão de recorte,
sem sinal de direcionamento). O olhar do responsável é o veredicto definitivo em ambos os casos.
- **A câmera obedece a um controle explícito para um único pixel** nos pesos da camada da câmera (E11, onda 3) —
e se move sem comando quando não há controle (E11, onda 1).
- **A densidade move o sinal, não o desempenho** (E10) — o reamostragem suaviza em 41%,
o desempenho em 8,6%; ainda assim, é adotado visualmente: mais fps resulta em melhor qualidade.
- **Uma linha de licença não é uma reivindicação de fiação** (E11, onda 2) — um modelo mapeado Apache e um gráfico que
nunca o carregou produziram 65 quadros de ruído com cada porta verde. A porta PAIR agora existe.
- **A composição da cena é volátil em relação à semente** (E10 / E11) — o mesmo texto, recomposto, alterou o mundo
completamente em diferentes sementes. **Uma reivindicação de cena precisa de duas sementes antes de se tornar uma propriedade.**
- **Um mundo definido se mantém** (E12) — uma sala real no quadro inicial sobrevive até o último quadro
em duas sementes na camada da câmera, com um único atributo variável atribuído à imagem inicial por meio da diferença de campo.
A mesma camada, em um cenário vazio, manteve o vazio (E11, onda 3): os mundos são criados e, em seguida, mantidos.
- **O catálogo 6.0 / uni_pc é a linha de base da camada da câmera** (E12) — a premissa herdada
de 3.5 / euler caiu em seu próprio nível: nas configurações do catálogo, as mesmas sementes que perderam uma
cabeça e ganharam um membro mantêm a figura em f80. O custo é definido — uma adesão mais forte impulsionou
a **cláusula de identidade não restrita** para o grupo em uma das duas sementes; o prompt com escopo no assunto é o gatilho promovido.
- **A identidade sobrevive em uma camada hospedada alimentada apenas por referências criadas** (E13) — em wan2.7,
na referência para vídeo, ambos os braços, ambas as sementes, o artista de madeira estilizado surgiu como
o mesmo personagem, conforme o olhar do responsável, por meio de um modelo treinado por humanos. Três previsões cegas
em duas sessões esperavam que a camada substituísse a estrutura não humana; nenhuma estava correta —
o pessimismo unidirecional sobre esses modelos agora está registrado como doutrina de calibração.
- **As referências orientam os mundos decididos pelo modelo e dominam o caos da semente nessa camada**
(E13) — placas cinzas geraram um estúdio cinza, um clipe de bar quente gerou um interior quente, e ambas
as sementes por braço concordaram. A atribuição do mecanismo (sangramento da placa vs. padrão do estúdio) é honestamente aberta
em quatro gerações; uma reivindicação de nível de propriedade é executada sob a lei das duas sementes em um acompanhamento projetado.
- **Um VÍDEO construído alcança os sockets de VÍDEO** (E13) — não existe um caminho de upload para clipes, mas
81 quadros criados foram montados no gráfico (`CreateVideo`) e aceitos em um socket de vídeo de referência. Cada entrada do tipo VÍDEO na plataforma é, em princípio, acessível a partir de quadros criados.

### O que não é

- **Braços e mãos em alta velocidade.** Ainda falhando em f80 em ambas as sementes e em ambas as configurações (E12).
O gatilho é redefinido como **apresentação em primeiro lugar** — posicionamento do pulso e da câmera, a partir
do próprio diagnóstico do responsável no GLB (a garra é um artefato de projeção, não dano à malha) —
com cirurgia de malha como último recurso, nunca o primeiro movimento.
- **A reivindicação da câmera em mundos fotográficos.** 0/81 detecções de horizonte em todos os quatro clipes E12
é um detector que deseja uma junção que este mundo não tem — registrado como cego antes do envio, nunca convertido em um resultado da câmera. Um **instrumento de câmera sem junções** é devido
antes que qualquer número de câmera seja lido em uma sala real.
- **A prateleira da narração** (consulte #7): pontos finais da batida, prompts por trecho, condicionamento da área de tempo do vídeo, incorporações da câmera — adotado, licenciado quando necessário, não testado.

Uma resposta negativa continua sendo um sucesso total aqui — a falha difícil de E11 comprou três portas, duas leis
e a forma exata do próximo trabalho, e o roteiro dizia que isso aconteceria antes que qualquer evidência chegasse.

## Como este repositório funciona

- [docs/engineering-rules.md](docs/engineering-rules.md) — as regras de engenharia que o código impõe (a porta de licença,
créditos limitados, portas que aumentam em vez de afirmar e julgamento da identidade visual).
- [docs/ROADMAP.md](docs/ROADMAP.md) — todo o processo de construção, sessão a sessão, com os gatilhos de desvio nomeados com antecedência.
- `docs/experiments/` — cada alteração não trivial é executada como um experimento numerado:
**especificação antes do trabalho → relatório após → avaliação final do consultor.**
- `docs/license-map.md` — o mapa verificado de uso comercial. Nada entra no pipeline sem
um documento de licença recuperado.

O método é herdado de [facet](https://github.com/mcp-tool-shop-org/facet), onde foi pago: na sessão de fundação de facet, seis reivindicações herdadas foram falsificadas, cada uma em minutos, porque cada uma estava ao lado de um código executável. armature é um derivado de facet — facet corta e pinta a figura; armature a encena e a executa.

## Executando-o

`armature_core` é instalado a partir de PyPI (acima); o **registro do experimento e os instrumentos de renderização** são este repositório, clonado e executado — sem serviço, sem daemon. Cada instrumento é
invocado diretamente:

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

Cada ferramenta, por como é executada, com sua própria descrição de uma linha: [docs/tools.md](docs/tools.md)
(gerado a partir das docstrings em todos os 80 instrumentos de nível superior, 25 de dezembro de 2026; anterior aos módulos da biblioteca Sprint 86–91 `armature_core`).

### Lendo uma interrupção

Cada instrumento CPython retorna **0** quando executa o que se espera, **2** em caso de recusa deliberada (um portão é fechado, uma premissa falha, um argumento é rejeitado) e **1** em caso de falha. Uma recusa ou falha imprime exatamente uma linha no formato `<TOOL>_HALT {json}`, cujo registro contém seis chaves — `tool`, `outcome`, `gate`, `error`, `message`, `evidence` —, onde `outcome` é uma de três frases (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `FALHA — uma mensagem de erro não tratada`), `` é o texto da recusa, e `evidence.clause` é a palavra legível por máquina na qual o chamador se ramifica; o vocabulário da cláusula é mantido pela suíte (`tests/test_refusal_clauses.py`). O sucesso é um sinal que a ferramenta obtém por meio de um efeito (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), nunca apenas pelo código de saída — `blender -b -P` retorna 0 quando uma exceção de um script é propagada, e é por isso que as ferramentas do lado do Blender carregam a mesma linha de interrupção por meio de um manipulador local e cinco das ferramentas de rigging também escrevem um `halt.json` ao lado das saídas que não produziram. A única implementação do contrato CPython é `armature_core.parts.run_tool_main`; sua docstring é a especificação. O registro é impresso como JSON estrito, com a prosa da ferramenta mantida como prosa; onde a codificação do terminal não pode exibir um caractere, a linha recorre a um escape `\uXXXX` para esse caractere, em vez de falhar na impressão, e o código de saída também não é afetado.

Três famílias de recusas chegaram com a passagem da Fase C (2026-09-06) e são lidas da mesma forma em todos os lugares:

- **Uma ferramenta que sobrescreveria os artefatos de uma execução anterior** — o gráfico e o registro de uma construção, os quadros de uma renderização — recusa com a cláusula `output_already_exists` e os nomeia (uma construção nomeia ambos os arquivos e ambos os hashes); `--overwrite` os substitui, e o registro de sucesso então contém `out_dir_pre_existed` e `overwrote`. O único construtor que está sob o `out_dir_not_empty` de Gate CANON recusa um `--out` não vazio uma etapa antes e não usa nenhuma flag.
- **Uma ferramenta que espera** — uma codificação, uma decodificação, uma renderização, um download — imprime uma linha de progresso em letras minúsculas para stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, antes e depois da espera (e por item, quando o trabalho é quantificável); stdout ainda contém apenas a linha de sucesso ou interrupção. Cada subprocesso contém um limite derivado do trabalho, e um limite que é atingido é uma recusa por nome (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) que nomeia o trabalho parcial no disco e nunca tenta novamente — no caminho pago, uma nova tentativa consome créditos que não têm compensação.
- **Um portão que é acionado após a existência do diretório de saída** diz isso: a recusa nomeia o diretório, diz que ele contém trabalho parcial e não é um resultado, e diz qual é a próxima etapa suportada.

### Executando a suíte

```bash
# Windows, from the repo root on the repo venv — never the system Python
.venv\Scripts\python.exe -m pytest -q
# Linux / macOS
.venv/bin/python -m pytest -q
```

### Alavancas de ambiente opcionais

| Variável | Finalidade | Valor padrão / Alternativa |
|---|---|---|
| `PYTHONPATH` / `ARMATURE_RECORD_INDEX` | Cópia de trabalho irmã `record-index` importada pelos testes de índice | Não definida (os testes de índice são ignorados por nome) |
| `ARMATURE_BLENDER` | Arquivo executável do Blender usado pelos casos de teste que utilizam o Blender | Não definido (os testes do Blender são ignorados visivelmente) |
| `ARMATURE_GIT` | Arquivo executável `git` invocado pelo teste de empacotamento | Sistema `git` em `PATH` |
| `ARMATURE_FFMPEG` | Substituição do binário FFmpeg para `tools/encode_control.py` e `wan22_local_driver.py` | Antes de `imageio-ffmpeg` e `PATH` |
| `ARMATURE_TWIN_PROMPT_JSON` | JSON de prompt duplo da faceta E33 lido por `build_animate_payload.identity_clause` | `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json` |
| `ARMATURE_E09_PROVENANCE` | Caminho do fixture de pré-visualização E09 em `render_provenance.json` | `outputs/E09/b2-a3-render-lifted/render_provenance.json` |
| `ARMATURE_WARDEN_GLB` | GLB de vários clipes de herói armazenado para `tests/test_collision_aware_glb.py` | Não definido (os testes de integração são ignorados) |
| `ARMATURE_CURL_BIN` | Substituição do arquivo executável nativo `curl` em `tools/fetch_run.py` | `curl.exe` no Windows, `curl` no POSIX |
| `ARMATURE_PYTHON` | Substituição do arquivo executável Python para `npm/bin/armature.mjs` e `tools/render_performer.py` | `<repo>/.venv`, depois `sys.executable` |
| `ARMATURE_FONT_DIR` | Diretórios de fontes extras separados por `os.pathsep`, pesquisados em `tools/sheet_compose.py` | Pesquisado antes dos diretórios de fontes da plataforma |
| `ARMATURE_INDEX_DB` | Substituição do caminho do índice SQLite em `tools/armature_index.py` | `docs/index/armature.db` |

A receita exata do CI é o trabalho `python-tests` em `.github/workflows/ci.yml`; `verify.py` (multiplataforma) e `verify.ps1` (Windows PowerShell 7.4+) executam a mesma suíte duas vezes (uma vez sob `-O`) e, em seguida, constroem o pacote e o instalam em dois ambientes limpos (wheel e sdist).

O bloco `ceiling` de uma especificação de semente contém os números que definem — `submissions`, a divisão por braço ou por onda, `counted_in`, `note`. O histórico de correção por trás deles tem um lar em [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (movido para lá a partir de oito cópias idênticas dentro da especificação em 2026-09-06; `specs/*.json` passou de 80.321 para 45.585 bytes).

| Tempo de execução | Requisito |
|---|---|
| Plataforma | Windows 11 no rig (Omen 45L, RTX 5090). Os testes herméticos também são executados em `ubuntu-latest` no CI; os testes dependentes do Blender são **ignorado visivelmente** quando o Blender está ausente, em vez de passar silenciosamente. |
| Python | `>=3.11,<3.15` por metadados de pacote; o CI executa `3.11` e `3.13`, o ambiente virtual do rig executa `3.14`. As dependências de tempo de execução são instaladas por meio de `pip install armature-studio`; as ferramentas de desenvolvimento/teste são instaladas por meio de `pip install -e ".[dev]"`. |
| Blender | 5.2, apenas em modo headless. Uma sessão GUI ativa produz artefatos sem parâmetros registrados, e uma receita que não reproduz sua saída não é uma receita. |
| Node | o lançador `armature` (`npm/`) é testado nas versões 18 e 22 no CI; o site sob `site/` é construído na versão 22. |
| Geração | executado no Comfy Cloud e enviado pelo operador; a renderização e a medição são executadas localmente. |

- **Dependências Python:** `pip install armature-studio` instala `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy` e `pygltflib` — as dependências de tempo de execução que o código realmente importa (declaradas desde a passagem de saúde da onda 3; uma instalação limpa costumava importar `armature_core` e falhar em sua primeira chamada de desenho).
- **Extras de desenvolvimento (`pip install -e ".[dev]"`):** adiciona `pytest`, `opencv-python-headless==5.0.0.93` e `matplotlib==3.11.2` fixos para testes de pose-raster estáveis em termos de bytes, `build>=1.5,<2`, `requests>=2.32,<3`, `coverage>=7.6,<8`, `pip-audit>=2.7,<3` e `setuptools>=83.0.0,<85`.

Caminhos absolutos do rig estão incorporados em muitas ferramentas e documentos — eles não são segredos, mas significam que a maioria dos instrumentos não será executada sem modificação em outra máquina.

## Regras permanentes que moldam tudo aqui

**Nenhum modelo não comercial, nunca — incluindo em experimentos.** CC-BY-NC, licenças apenas para pesquisa e apenas para fins acadêmicos são proibidas. Uma conclusão tirada de um modelo proibido é uma conclusão que deve ser descartada, portanto, ela nunca começa.

**As métricas são diagnósticos; o responsável decide.** Se a imagem na tela representa o mesmo
personagem, isso é canônico, e nenhuma métrica se aproxima disso. Cada experimento de geração cria uma
**tabela de controle | saída | referência | origem** antes que qualquer número seja citado.

**Os créditos da nuvem são limitados antes de serem usados.** Os créditos usados não podem ser desfeitos, portanto, cada especificação
define seu limite por instância com antecedência.

**As rotas revelam o que é transmitido por elas** (decisão do responsável, 2026-08-12). Qualquer rota
através de uma camada de terceiros documenta o uso de dados e a postura de treinamento de seus provedores, seus
deveres de divulgação de conteúdo de IA e sua política de marca d'água, com base nos documentos obtidos do
mapa de licenças. As rotas totalmente locais indicam que nada sai do sistema. Uma rota sem sua
nota de divulgação não está completa — a primeira aplicação usa a especificação E13.

## Modelo de confiança e ameaças

A política completa está em [SECURITY.md](SECURITY.md), avaliada em relação à árvore, e não apenas declarada.
A versão resumida:

- **Dados acessados** — malhas, renderizações, vídeos, imagens e JSON no disco local, nos caminhos que você passa
na linha de comando, mais `docs/index/armature.db`, um índice SQLite *derivado* deste repositório. Os ativos canônicos são consumidos em modo somente leitura de árvores irmãs e nunca são gravados.
- **Dados NÃO acessados** — nenhuma credencial de qualquer tipo está presente neste repositório: nenhuma é armazenada em
arquivos rastreados, e uma verificação de cada arquivo rastreado em busca de chaves, tokens,
blocos de chave privada e atribuições de segredo embutidas, com prefixo de provedor, retorna zero correspondências. Quando você invoca explicitamente
o upload/envio (`build_uploads_payload.py` / `build_submit_payload.py --live`),
seu `COMFY_CLOUD_API_KEY` é lido do ambiente e passado para `curl -K -` (`curl.exe`
no Windows, `curl` no POSIX) apenas via stdin (nunca argv, nunca gravado no disco). **Nenhuma telemetria, análise ou contagem de uso**
é coletada ou enviada; não há opção de desativar, porque não há nada para desativar.
- **Tráfego de rede** — nenhuma biblioteca de rede de terceiros é importada em nenhum lugar em `tools/`
(`tests/test_packaging.py:34` contém uma única exceção de metadados, `import requests.utils` para
`NETRC_FILES`, com zero chamadas de rede). Quatro ferramentas de rota de nuvem executam comandos para o `curl` nativo (`curl.exe` no Windows, `curl` no POSIX) apenas via HTTPS quando invocadas (`fetch_run.py`,
`fetch_t2v_run.py`, `build_uploads_payload.py` e `build_submit_payload.py --live`);
`build_routes_payload.py` delega para essas ferramentas sem um caminho de rede separado.
Dois módulos de estúdio local opcionais (`review_desk.py` e `wan22_local_driver.py`) usam a biblioteca HTTP padrão do Python, vinculada a `127.0.0.1` por padrão, quando invocados explicitamente pelo operador.
Nada mais aqui faz uma chamada de rede.
- **Permissões** — permissões de usuário comuns. Sem elevação, sem instalação de serviço, sem
gravações no registro ou nas configurações do sistema.
- **Os pontos críticos, divulgados em vez de ocultados** — as operações de arquivo não são executadas em um ambiente isolado;
uma ferramenta grava onde seus argumentos indicam. Falhas inesperadas imprimem um rastreamento bruto.
As recusas deliberadas não: cada barreira levanta um erro tipado que contém a medição que
a acionou, e **nenhuma delas é uma `assert`** — o conjunto é executado uma segunda vez sob `-O` no CI
para provar que elas ainda são acionadas.
- **Status de suporte** — `main` é o único estado suportado. Existem versões marcadas (`v0.12.0`
é o destino atual do manifesto, aguardando a criação da tag; `v0.11.0` é a tag git mais recente); não há política de retrocompatibilidade e nem SLA.

**Governança e comunidade.** [GOVERNANCE.md](GOVERNANCE.md) documenta a autoridade do responsável,
a assinatura de lançamentos e o mapa de evidências das OpenSSF Melhores Práticas (`projects/17830`) / OSPS.
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) adota o Contributor Covenant v2.1.

**Barreira de lançamento.** [SHIP_GATE.md](SHIP_GATE.md) contém as barreiras rígidas A–D conforme estão,
com cada linha sendo verificada com suas evidências ou ignorada com a razão em seus próprios méritos. Todos os itens de identidade da barreira flexível são verificados.

## Licença

MIT — veja [LICENSE](LICENSE). A licença de qualquer *modelo* usado por meio desta ferramenta é uma questão separada, rastreada em `docs/license-map.md`.
