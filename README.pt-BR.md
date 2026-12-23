<p align="center">
  <a href="README.ja.md">日本語</a> | <a href="README.zh.md">中文</a> | <a href="README.es.md">Español</a> | <a href="README.fr.md">Français</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.it.md">Italiano</a> | <a href="README.md">English</a>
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

Você bloqueia o disparo. O modelo o executa.

**[Página inicial e manual →](https://mcp-tool-shop-org.github.io/armature/)**

Um modelo de vídeo pode produzir movimento, luz e vida que nenhum renderizador consegue. Não se pode dizer *quem está na tela e onde está*. A armadura fornece exatamente isso: uma malha de personagem canônica é preparada e animada no Blender sem interface, e o render se torna uma
**sequência de controle** por quadro que o modelo de vídeo deve obedecer — para que o vídeo gerado por IA possa apresentar um personagem principal persistente cuja posição e pose sejam conhecidas em cada quadro.

**A armadura é imagem para vídeo com um arquivo GLB em vez de uma imagem.** Tudo o que é espacial é criado, e o modelo adiciona vida a ele. O resultado é uma filmagem — filme, cenas, poses e movimentos de personagens, qualquer tipo de cena. Um jogo é apenas um dos consumidores dessa filmagem, nunca o limite da ferramenta.

Prepare seu personagem no Blender. Renderize a sequência de controle. Deixe o modelo de vídeo adicionar vida a ela. A estrutura vem da geometria que você possui; a vida vem do modelo; a identidade é algo nomeado e versionado que está no prompt e na pilha de referências — nunca um acidente de um quadro sortudo.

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
armature review --help
armature arachnid --help
armature mocap-gate --help
armature wan22 --help
```

O pacote instalável é **`armature_core`** — os portões, os solucionadores de enquadramento e rotação, o contrato de especificações da cena, os cálculos de canal e os criadores de carga útil. Cada um deles é importado sob um CPython simples, o que permite que sejam testados e empacotados sem que o Blender esteja presente.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**Os scripts de renderização não são pontos de entrada do console, e isso é intencional.**
`render_turnaround.py`, `stage_render.py` e seus derivados são executados dentro do **próprio interpretador do Blender** — um script de console em seu Python não poderia importar `bpy` e falharia na primeira linha, portanto, incluí-lo seria uma promessa que o pacote não pode cumprir:

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

Eles permanecem aqui no repositório, onde a invocação que funciona é aquela que está escrita.
`armature_core.blender_scene` é o único módulo que importa `bpy`; `armature check` o relata como `needs-blender` em vez de como um defeito. `check` declara o que é verdade sobre a instalação que você executou, e não apenas o que é importado: ele também resolve as importações locais da função, para que uma extração de código-fonte ou uma instalação `--no-deps` que esteja faltando OpenCV, Pillow ou matplotlib relate `needs-cv2` / `needs-PIL` linhas, imprima `UNRESOLVED:` e saia com o código 1 — onde antes imprimia "todos os módulos resolvidos" em uma instalação cujas funções de desenho não podiam ser executadas. Uma linha com falha imprime o tipo e a mensagem da exceção; `--json` contém as mesmas linhas sob `module_rows`.

O pacote npm é um **lançador, não uma porta**: reimplementar um limite em uma segunda linguagem é a forma como um limite se desvia, então ele encaminha para o Python que contém a verdade e se recusa — de forma sonora, com um valor diferente de zero, com o único comando que o corrige — em vez de instalar qualquer coisa em seu nome.

---

## Estado: a tese é medida no nível do produto

Fundado em **10 de agosto de 2026**. Treze experimentos foram concluídos e a tese passou de *em teste* para **medida no nível do produto**: o personagem dançou na tela, controlado por seu próprio sistema de rigging e livre, um mundo criado manualmente permanece até o último quadro em duas sementes (E12), e **a identidade agora sobrevive a uma camada hospedada, treinada por humanos, alimentada apenas com referências criadas** (E13) — tudo julgado pelo olhar do mantenedor. A auditoria do arco de fundação está em [docs/audit-first-arc.md](docs/audit-first-arc.md); a postura desde 12 de agosto de 2026 é um monorepos de aprendizado — os experimentos comprovam os caminhos, nenhum caminho é canônico por impulso ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| | |
|---|---|
| Experimentos | **E01–E14 concluídos** (E05 retirado com base em uma premissa falsa) — o arco de controle (E01–E06) · reparo do sistema de rigging + aprovação do esqueleto (E07) · **a primeira cena renderizada** (E08) · a linha de base de cadeia limpa (E09) · direção densificada adotada (E10) · a rota sem controle, três ondas para uma falha instrutiva (E11) · **a rota livre ganha um mundo** e a linha de base 6.0 / uni_pc (E12) · **a rota composta responde à sua pergunta** (E13 — enviada, interrompida com gasto zero, reparada por um arco de suporte, rearmada, executada e concluída em uma única data: a identidade se mantém sob o olhar do mantenedor; os fundamentos de referência orientam os mundos decididos pelo modelo) · **a cena LoRA com preço ao vivo** (E14 — o teste: ambos os estilos LoRAs se ligam aos pesos derivados; o personagem se mantém em `technically_color` e falha no par fotorrealista; o vencedor carrega uma camada de arquivo servido irresolvível e uma obrigação de crédito, ambos registrados) |
| Rotas | **três, medidas** — a **rota controlada** (os sistemas de rigging renderizados AAPose se conectam → Animar; comprovada no nível da cena, estacionada e com licença liberada para sua desativação) · a **rota livre** (início de quadro criado em GLB → camada de câmera na linha de base 6.0 / uni_pc; a identidade se mantém sem ancoragem, um mundo criado manualmente se mantém em duas sementes, e a cena LoRA é medida ao vivo — E14) · a **rota composta** (referências criadas em uma camada de bloqueio de identidade hospedada — graduada por E13: cinematografia com identidade bloqueada e mundo decidido pelo modelo, com mundos orientados pelo que as referências carregam; nota de divulgação em sua especificação) |
| Gasto | 22 sondagens no arco de fundação com 4 créditos cada; o arco E08–E12 mediu **0 créditos** (cobrança por hora de GPU) sob tetos por experimento; **as quatro gerações de E13 são o primeiro gasto com créditos de parceiro do repositório, dentro de sua faixa pré-declarada de 424–844**; as duas gerações de E14 mediram **0 créditos de parceiro** em um teto de duas gerações, atingido exatamente |
| Mapa de licenças | cada dependência adotada carrega um **documento de licença recuperado**; NÃO VERIFICADO é tratado como NÃO; rotas através de camadas de terceiros também carregam **divulgação por rota** (decisão do mantenedor, 12 de agosto de 2026); o propósito declarado do portão é publicar a arte do estúdio |
| Portões de gasto | **Gate CANON** rejeita um envio pago cujo assunto não pode ser associado a um cânone legível por máquina — a superfície é a linha, um ocupante nulo é um **buraco, e não uma ausência**, e ambas as direções são verificadas (o prompt cobre o cânone; tudo no prompt *é* cânone). Ele é executado **antes** da criação do diretório de saída, dentro de cada um dos sete construtores de carga, porque o passo irreversível que este repositório controla é a escrita de uma carga. A proteção é baseada em dados: `--no-canon` em um assunto que *tem* cânone é rejeitado, não aceito — e, como no primeiro teste de integridade, é **explícito em cada uso**: cada construtor imprime `[canon] ARMED: <subject>` e, na proteção de dados, `[canon] UNGATED: <subject> — <the census row's reason>`, de modo que um registro de construção distingue um buraco validado de um assunto cujo cânone nunca foi escrito; e registra o resultado em `gates.CANON`, para que nenhum registro deixe em aberto a questão de se o cânone foi ativado ou protegido. |
| Testes | **8631 aprovados no conjunto de testes** (`78` ignorados, `83.01%` de cobertura de linhas em `tools/`; aumento em relação a `8602` em `v0.6.0` após a adição de `v0.6.1` `fuzz/` testes de corpus e `v0.6.2` `verify.py`, multiplataforma `curl` e testes de paridade na interface), idênticos em `-O`; o CI impõe `>=80%` de cobertura de linhas no Python `3.13` e ignora ativos locais do conjunto de testes. |
| Status | **v0.10.0** — solucionador de pés inversos humanoide de 3 pontos e estabilização da cabeça vestibulo-ocular (`foot_head_stabilizer`), Gate `MOCAP_QUALITY` + destilador de conjunto multi-ciclo `.pmbank` (`mocap_quality_gate`), driver puro de stdlib Split-Expert local Wan 2.2 A14B (`wan22_local_driver`), captura de movimento de aracnídeo de 8 patas + `ARACHNID_PMBANK_v1` (`1,052 B`) + IK de garra radial de 6 pontos (`arachnid_mocap`, Gate `ARACHNID_MOCAP`), localhost MP4 Review Desk (`review_desk`), avaliação de rig de personagem multi-backend (`rig_audit`), teste de estresse de deformação LBS FK (`pose_check`), preensão cilíndrica de arma de cinco dedos de forma fechada (`grasp`, `grasp_gltf`, Gate `GRASP`), C2 `SO(3)` fluxo / 60 Hz multi-clip glTF baking / `1,584 B` Troje `K=8` `.pmbank` matemática procedural (`so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`), híbrido UE5 / `SOMA77` retargeting de vídeo (`mocap_glb_retarget`, `mocap_retarget`), ingestão de rig GLB externo (`external_rig`), C1 arcos de movimento de criatura/nave (`creature_arc`), multiplataforma `curl` + stdlib `verify.py`, OpenSSF `#17830`, `80%` aumento da cobertura do CI, `fuzz/` corpus e CLI de 15 subcomandos em mais de 54 `SURFACE` módulos. Não é 1.0.0: `filled` e `shotdiag.py` a calibração visual permanece pendente. |

### O que é medido (o arco atual)

- **A identidade se mantém** — direcionada (E08: o rosto é reconhecido como o do gêmeo ao longo da cena) *e*
não ancorada (E11 onda 1: cada característica até o último quadro, sem referência, sem visão de recorte,
sem sinal de direção). O olhar do mantenedor é o veredicto registrado em ambos os casos.
- **A câmera obedece ao controle explícito de um pixel** nos pesos da camada da câmera (E11 onda 3) —
e se move sem comando quando não deveria (E11 onda 1).
- **A densidade move o sinal, não o desempenho** (E10) — o reamostragem suaviza os passos em 41%,
o desempenho em 8,6%; adotado mesmo assim, visualmente: mais fps resulta em melhor aparência.
- **Uma linha de licença não é uma reivindicação de fiação** (E11 onda 2) — um modelo mapeado Apache e um gráfico que
nunca o carregou produziram 65 quadros de ruído com todos os pontos verdes. O Gate PAIR agora existe.
- **A composição da cena é volátil em relação à semente** (E10 / E11) — o mesmo texto recompôs o mundo
inteiro em diferentes sementes. **Uma reivindicação de cena precisa de duas sementes antes de ser uma propriedade.**
- **Um mundo com orientação se mantém** (E12) — uma sala real no quadro inicial sobrevive até o último quadro
em duas sementes na camada da câmera, com um único atributo variável atribuído à imagem inicial por meio da diferença de campo.
A mesma camada, ao apresentar um vazio de pré-visualização, manteve o vazio (E11 onda 3): os mundos são criados e, em seguida, mantidos.
- **O catálogo 6.0 / uni_pc é a linha de base da camada da câmera** (E12) — a premissa herdada
3.5 / euler caiu em seu próprio nível: nas configurações do catálogo, as mesmas sementes que perderam uma
cabeça e fizeram crescer um membro mantêm a figura em f80. O custo é nomeado — uma adesão mais forte impôs
a **cláusula de identidade não definida** à multidão em uma das duas sementes; o prompt com escopo de assunto é a alavanca promovida.
- **A identidade sobrevive a uma camada hospedada alimentada apenas por referências criadas** (E13) — em wan2.7,
na referência para vídeo, ambos os braços, ambas as sementes, o artista de madeira estilizado passou por um
modelo treinado por humanos como o mesmo personagem, aos olhos do mantenedor. Três previsões cegas
em duas sessões esperavam que a camada sobrescrevesse a estrutura não humana; nenhuma estava certa —
o pessimismo unidirecional sobre esses modelos agora está registrado como doutrina de calibração.
- **As referências orientam os mundos decididos pelo modelo e dominam o caos da semente nessa camada**
(E13) — placas cinzas geraram um estúdio cinza, um clipe de bar quente gerou um interior quente e ambas
as sementes por braço concordaram. A atribuição do mecanismo (sangramento da placa vs. padrão do estúdio) está
abertamente em quatro gerações; uma reivindicação de nível de propriedade é executada sob a lei das duas sementes em um
acompanhamento projetado.
- **Um VÍDEO construído alcança os sockets de VÍDEO** (E13) — não existe um caminho de upload para clipes, mas
81 quadros criados foram montados no gráfico (`CreateVideo`) e aceitos em um socket de vídeo de referência.
Todo input do tipo VÍDEO na plataforma é, em princípio, acessível a partir de quadros criados.

### O que não é

- **Braços e mãos em velocidade.** Ainda falhando em f80 em ambas as sementes e em ambas as configurações (E12).
A alavanca é redefinida com foco na **apresentação** — posicionamento do pulso e da câmera, a partir do
diagnóstico do próprio mantenedor no GLB (a garra é um artefato de projeção, não dano à malha) —
com cirurgia de malha como último recurso, nunca o primeiro passo.
- **A reivindicação da câmera em mundos fotográficos.** 0/81 detecções de horizonte em todos os quatro E12
clipes é um detector que deseja uma junção que este mundo não tem — registrado como cego antes do envio,
nunca convertido em um resultado da câmera. Um **instrumento de câmera sem junções** é necessário
antes que qualquer número de câmera seja lido em uma sala real.
- **A prateleira da narração** (consulte #7): pontos finais da cena, prompts por trecho, condicionamento da área do tempo do vídeo,
incorporações de câmera — adotado, licenciado quando necessário, não testado.

Uma resposta negativa continua sendo um sucesso total aqui — a falha irrestrita de E11 resultou em três verificações, duas regras e a forma exata do próximo trabalho, e o plano dizia que isso aconteceria antes de qualquer evidência surgir.

## Como este repositório funciona

- [docs/engineering-rules.md](docs/engineering-rules.md) — as regras de engenharia que o código aplica (a verificação de licença, créditos limitados, verificações que levantam em vez de afirmar e avaliação da identidade visual).
- [docs/ROADMAP.md](docs/ROADMAP.md) — todo o processo de construção, sessão a sessão, com os pontos críticos definidos antecipadamente.
- `docs/experiments/` — cada alteração não trivial é executada como um experimento numerado:
**especificação antes do trabalho → relatório após → decisão final do revisor.**
- `docs/license-map.md` — o mapa verificado para uso comercial. Nada entra no processo sem um documento de licença recuperado.

O método é herdado de [facet](https://github.com/mcp-tool-shop-org/facet), onde foi pago: na sessão de fundação do facet, seis alegações herdadas foram falsificadas, cada uma em minutos, porque cada uma estava ao lado de um código executável. armature é um derivado de facet — facet corta e pinta a figura; armature a organiza e a executa.

## Executando-o

`armature_core` instala a partir de PyPI (acima); o **registro do experimento e os instrumentos de renderização** são este repositório, clonado e executado — sem serviço, sem daemon. Cada instrumento é invocado diretamente:

```
python tools/<name>.py --help                       # the 58 CPython instruments: measurement, sheets, payload builders
blender -b -P tools/<name>.py -- <args>             # the 22 Blender-reaching instruments (stage_render, the rig_* tools, the
                                                    # 3D renderers): headless only; `python tools/<name>.py` on the 21 `bpy`
                                                    # scripts fails with `No module named 'bpy'`
python verify.py                                    # cross-platform (Linux/macOS/Windows): tests, -O leg, package clean rooms, site build
pwsh -NoProfile -File .\verify.ps1                  # Windows PowerShell 7.4+ equivalent
```

Cada ferramenta, pela forma como é executada, com sua própria descrição de uma linha: [docs/tools.md](docs/tools.md) (gerado a partir das docstrings de todos os 80 instrumentos, 2026-12-04).

### Lendo uma interrupção

Cada instrumento CPython sai com **0** quando faz o que diz, **2** em caso de recusa deliberada (uma verificação falhou, uma premissa falhou, um argumento foi recusado) e **1** em caso de falha. Uma recusa ou uma falha imprimem exatamente uma linha no formato `<TOOL>_HALT {json}`, cujo registro contém seis chaves — `tool`, `outcome`, `gate`, `error`, `message`, `evidence` — onde `outcome` é uma de três frases (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `FALHOU — um erro não tratado`), `mensagem` é o próprio texto da recusa, e `evidence.clause` é a palavra legível por máquina na qual o chamador se baseia; o vocabulário da cláusula é mantido pela suíte (`tests/test_refusal_clauses.py`). O sucesso é um sinal que a ferramenta obtém por meio de um efeito (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), nunca apenas o código de saída — `blender -b -P` sai com 0 quando uma exceção de um script se propaga, e é por isso que as ferramentas do lado do Blender carregam a mesma linha de interrupção por meio de um manipulador local e cinco das ferramentas de rigging também escrevem um `halt.json` ao lado das saídas que não produziram. A única implementação do contrato CPython é `armature_core.parts.run_tool_main`; sua docstring é a especificação. O registro é impresso como JSON estrito, com a própria prosa da ferramenta deixada como prosa; onde a codificação do terminal não pode exibir um caractere, a linha volta a um `\uXXXX` escape para esse caractere, em vez de falhar ao imprimir, e o código de saída também não é afetado.

Três famílias de recusas chegaram com a aprovação da Fase C (2026-09-06) e têm a mesma leitura em todos os lugares:

- **Uma ferramenta que sobrescreveria os artefatos de uma execução anterior** — o gráfico e o registro de uma construção, os quadros de uma renderização — recusa com a cláusula `output_already_exists` e os nomeia (uma construção nomeia ambos os arquivos e ambos os hashes); `--overwrite` os substitui, e o registro de sucesso então contém `out_dir_pre_existed` e `overwrote`. O único construtor que usa os recursos sob a verificação CANON `out_dir_not_empty` recusa um `--out` não vazio uma verificação antes e não usa nenhuma flag.
- **Uma ferramenta que espera** — uma codificação, uma decodificação, uma renderização, um download — imprime uma linha de progresso em letras minúsculas para stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, antes e depois da espera (e por item, onde o trabalho é contável); stdout ainda contém apenas a única linha de sucesso ou interrupção. Cada subprocesso carrega um limite derivado do trabalho, e um limite que é atingido é uma recusa por nome (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) que nomeia o trabalho parcial no disco e nunca tenta novamente — no caminho pago, uma nova tentativa consome créditos que não têm compensação.
- **Uma verificação que é acionada após a existência do diretório de saída** diz isso: a recusa nomeia o diretório, diz que ele contém trabalho parcial e não é um resultado e diz qual é a próxima etapa suportada.

### Executando a suíte

```
.venv\Scripts\python.exe -m pytest -q                           # from the repo root, on the repo venv — never the system Python
```

Seis alavancas de ambiente, todas opcionais: `PYTHONPATH=<repo>/../record-index` (ou `ARMATURE_RECORD_INDEX`, a cópia de trabalho irmã que os testes de índice importam; sem ela, esses testes são ignorados por nome), `ARMATURE_BLENDER` (o executável do Blender que os acessórios que controlam o Blender executam; sem ele, ou fora deste ambiente, esses testes são ignorados visivelmente), `ARMATURE_GIT` (o git que o teste de empacotamento invoca), `ARMATURE_FFMPEG` (substitui a resolução binária de FFmpeg em `tools/encode_control.py` antes de `imageio-ffmpeg` e `PATH`), `ARMATURE_TWIN_PROMPT_JSON` (caminho para o JSON de prompt gêmeo do facet E33 lido por `build_animate_payload.identity_clause`; o padrão é `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`) e `ARMATURE_E09_PROVENANCE` (caminho para o acessório de pré-visualização E09 `render_provenance.json`; o padrão é `outputs/E09/b2-a3-render-lifted/render_provenance.json`). A receita exata do CI é o trabalho `python-tests` em `.github/workflows/ci.yml`; `verify.ps1` executa a mesma suíte duas vezes (uma vez sob `-O`) e, em seguida, constrói o pacote e o instala em dois ambientes limpos (wheel e sdist).

O bloco `ceiling` de uma especificação de semente contém os números que vinculam — `submissions`, a divisão por braço ou por onda, `counted_in`, `note`. O histórico de correção por trás deles tem um lar em [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (movido para lá a partir de oito cópias idênticas dentro da especificação em 2026-09-06; `specs/*.json` passou de 80.321 para 45.585 bytes).

| | |
|---|---|
| Plataforma | Windows 11 no ambiente (Omen 45L, RTX 5090). Os testes herméticos também são executados em `ubuntu-latest` no CI; os testes dependentes do Blender são **ignorado visivelmente** quando o Blender está ausente, em vez de passar silenciosamente. |
| Python | `>=3.11,<3.15`, conforme o pacote; o CI executa as versões 3.11 e 3.13, o ambiente virtual do ambiente executa a versão 3.14. `pip install armature-studio` instala `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy` e `pygltflib` — as dependências de tempo de execução que o código realmente importa (declaradas desde a aprovação da fase 3; uma instalação limpa costumava importar `armature_core` e, em seguida, falhava em sua primeira chamada de desenho). pytest é a única dependência de teste; o CI fixa o opencv para a versão do ambiente, porque os testes de rasterização de pose afirmam a rasterização estável em bytes. |
| Blender | 5.2, apenas em modo headless. Uma sessão de GUI ao vivo produz artefatos sem parâmetros registrados, e uma receita que não reproduz sua saída não é uma receita. |
| Node | o lançador `armature` (`npm/`) é testado nas versões 18 e 22 no CI; o site em `site/` é compilado na versão 22. |
| Geração | executa-se no Comfy Cloud e é submetido pelo operador; a renderização e a medição são executadas localmente. |

Os caminhos absolutos dos recursos são incorporados em muitas ferramentas e documentações — não são segredos, mas significam que a maioria dos instrumentos não funcionará sem modificações em outra máquina.

## Regras básicas que moldam tudo aqui

**Nenhum modelo não comercial, nunca — incluindo em experimentos.** CC-BY-NC, licenças apenas para pesquisa e apenas para fins acadêmicos são expressamente proibidas. Uma conclusão obtida com um modelo proibido é uma conclusão que deve ser descartada, para que nunca comece.

**As métricas são diagnósticos; o mantenedor decide.** Se a imagem na tela for o mesmo personagem, é considerado canônico, e nenhuma métrica se aproxima disso. Cada experimento de geração cria uma folha de **controle | saída | referência | proveniência** antes que qualquer número seja citado.

**Os créditos da nuvem são limitados antes de serem gastos.** Os créditos gastos não podem ser revertidos, portanto, cada especificação indica seu limite por instância com antecedência.

**Os caminhos revelam o que os acompanha** (decisão do mantenedor, 2026-08-12). Qualquer caminho através de uma camada de terceiros documenta o uso de dados e a postura de treinamento de seus provedores, seus deveres de divulgação de conteúdo de IA e sua política de marca d'água, com base nos documentos recuperados no mapa de licenças. Os caminhos totalmente locais indicam que nada sai do ambiente. Um caminho sem sua nota de divulgação não está completo — a primeira aplicação usa a especificação E13.

## Modelo de confiança e ameaças

A política completa está em [SECURITY.md](SECURITY.md), medida em relação à árvore, e não apenas declarada.
A versão resumida:

- **Dados acessados** — malhas, renderizações, vídeos, imagens e JSON no disco local, nos caminhos que você fornece na linha de comando, mais `docs/index/armature.db`, um índice SQLite *derivado* deste repositório. Os recursos canônicos são consumidos em modo somente leitura a partir de árvores irmãs e nunca são gravados.
- **Dados NÃO acessados** — nenhuma credencial de qualquer tipo está presente neste repositório: nenhuma é armazenada em arquivos rastreados, e uma verificação de cada arquivo rastreado em busca de chaves, tokens, blocos de chave privada e atribuições de segredos embutidos, com prefixo de provedor, retorna zero correspondências. Quando você invoca explicitamente o upload/envio (`build_uploads_payload.py` / `build_submit_payload.py --live`), seu `COMFY_CLOUD_API_KEY` é lido do ambiente e passado para `curl -K -` (`curl.exe` no Windows, `curl` no POSIX) apenas via stdin (nunca argv, nunca gravado em disco). **Nenhuma telemetria, análise ou contagem de uso** é coletada ou enviada; não há opção de desativar, porque não há nada para desativar.
- **Saída de rede** — nenhuma biblioteca de rede de terceiros é importada em nenhum lugar em `tools/` ou `tests/`. Quatro ferramentas de rota na nuvem executam comandos nativos `curl` (`curl.exe` no Windows, `curl` no POSIX) apenas via HTTPS quando invocadas (`fetch_run.py`, `fetch_t2v_run.py`, `build_uploads_payload.py` e `build_submit_payload.py --live`); `build_routes_payload.py` delega para essas ferramentas sem um caminho de rede separado.
Dois módulos de estúdio locais opcionais (`review_desk.py` e `wan22_local_driver.py`) usam o HTTP da biblioteca padrão do Python, vinculado a `127.0.0.1` por padrão, quando invocados explicitamente pelo operador.
Nada mais aqui faz uma chamada de rede.
- **Permissões** — permissões de usuário comuns. Sem elevação, sem instalação de serviço, sem gravações no registro ou nas configurações do sistema.
- **Os pontos críticos, divulgados em vez de ocultados** — as operações de arquivo não são executadas em um ambiente isolado; uma ferramenta grava onde seus argumentos indicam. Falhas inesperadas imprimem um rastreamento bruto. As recusas deliberadas não: cada barreira gera um erro tipado que contém a medição que a acionou, e **nenhum deles é um `assert`** — o conjunto é executado uma segunda vez em `-O` no CI para provar que ainda geram erros.
- **Status de suporte** — `main` é o único estado suportado. Existem versões marcadas (`v0.10.0` é a atual); não há política de retrocompatibilidade e não há SLA.

**Governança e comunidade.** [GOVERNANCE.md](GOVERNANCE.md) documenta a autoridade do mantenedor, a assinatura de lançamentos e o mapa de evidências das OpenSSF Melhores Práticas (`projects/17830`) / OSPS.
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) adota o Contributor Covenant v2.1.

**Barreira de lançamento.** [SHIP_GATE.md](SHIP_GATE.md) contém as barreiras rígidas A–D conforme estão, com cada linha sendo verificada com suas evidências ou ignorada com a razão em seus próprios méritos. Todos os itens de identidade da barreira suave são verificados.

## Licença

MIT — veja [LICENSE](LICENSE). A licença de qualquer *modelo* usado por meio desta ferramenta é uma questão separada, rastreada em `docs/license-map.md`.
