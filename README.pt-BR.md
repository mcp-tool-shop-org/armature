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

**Você bloqueia o disparo. O modelo realiza o disparo.**

**[Página inicial e manual →](https://mcp-tool-shop-org.github.io/armature/)**

Um modelo de vídeo pode produzir movimento, luz e vida que nenhum renderizador consegue. Não se pode determinar *quem está na tela e onde está posicionado*. O armature fornece exatamente isso: uma malha de personagem canônica é preparada e animada no Blender sem interface gráfica, e o render se torna uma **sequência de controle** por quadro que o modelo de vídeo deve obedecer — para que o vídeo gerado por IA possa apresentar um personagem principal consistente cuja posição e pose sejam conhecidas em cada quadro.

**O armature é a conversão de imagem para vídeo com um arquivo GLB em vez de uma imagem.** Tudo relacionado ao espaço é criado, e o modelo adiciona vida a ele. O resultado final é uma filmagem — filme, cenas, poses e movimentos de personagens, qualquer tipo de cena. Um jogo é apenas um dos consumidores dessa filmagem, nunca o limite da ferramenta.

Prepare seu personagem no Blender. Renderize a sequência de controle. Deixe o modelo de vídeo adicionar vida a ela. A estrutura vem da geometria que você possui; a vida vem do modelo; a identidade é algo nomeado e versionado que está presente no prompt e na pilha de referências — nunca um acidente em um quadro sortudo.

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

O pacote instalável é **`armature_core`** — os portões, a estrutura e os solucionadores de rotação,
o contrato de especificações da cena, os cálculos de canal e os criadores de carga. Cada um deles importa
sob um simples CPython, o que permite que sejam testados e empacotados sem que o Blender esteja presente.

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**Os scripts de renderização não são pontos de entrada para o console, e isso é intencional.**
`render_turnaround.py`, `stage_render.py` e seus módulos relacionados são executados dentro do **próprio interpretador do Blender** — um script de console no seu Python não conseguiria importar `bpy` e falharia na primeira linha; portanto, incluir um seria uma promessa que o pacote não poderia cumprir:

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

Eles permanecem aqui no repositório, onde a invocação que funciona é aquela que foi escrita.
`armature_core.blender_scene` é o único módulo que importa `bpy`; `armature check` relata
isso como `needs-blender`, em vez de como um defeito. `check` declara o que é verdade sobre a instalação que
você executou, e não apenas o que importa: ele também resolve as importações locais da função, de modo que uma
extração de código-fonte ou uma instalação `--no-deps` que esteja faltando OpenCV, Pillow ou matplotlib, relata `needs-cv2` /
`needs-PIL` linhas, imprime `UNRESOLVED:` e sai com o código 1 — onde antes imprimia "todos os módulos
resolvidos" em uma instalação cujas funções de desenho não podiam ser executadas. Uma linha com falha imprime o
tipo e a mensagem da exceção; `--json` contém as mesmas linhas sob `module_rows`.

O pacote npm é um **lançador, não uma porta**: reimplementar um limite em uma segunda linguagem é a forma como um limite se desvia, então ele encaminha para o Python que contém a verdade e recusa — de forma clara, com um código de erro diferente de zero, usando o único comando que o corrige — em vez de instalar qualquer coisa em seu nome.

---

## Estado: a tese é medida no nível do produto

Fundado em **2026-08-10**. Treze experimentos foram concluídos e a tese passou de *em teste*
para **medida em nível de produto**: o personagem dançou na tela, controlado por seu próprio sistema de animação
e livre; um mundo criado manualmente mantém-se até o último quadro em duas amostras (E12), e **a identidade agora
sobrevive a uma camada hospedada, treinada por humanos, alimentada apenas com referências criadas** (E13) — tudo
avaliado pelo olhar do mantenedor. A auditoria do arco de fundação está em
[docs/audit-first-arc.md](docs/audit-first-arc.md); a postura desde 2026-08-12 é um monorepositorio de aprendizado — os experimentos comprovam os caminhos, nenhum caminho é canônico por impulso ([docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)).

| | |
|---|---|
| Experimentos | **E01–E14 concluído** (E05 retirado com base em uma premissa falsa) — o arco de controle (E01–E06) · reparo do sistema de animação + aprovação do esqueleto (E07) · **a primeira cena renderizada** (E08) · a linha de base da cadeia limpa (E09) · condução densificada adotada (E10) · o caminho sem controle, três ondas para uma falha instrutiva (E11) · **o caminho livre ganha um mundo** e a linha de base 6.0 / uni_pc (E12) · **o caminho composto responde à sua pergunta** (E13 — enviado, interrompido com gasto zero, reparado por um arco de suporte, reativado, executado e concluído em uma única data: a identidade mantém-se sob o olhar do mantenedor; as referências de base orientam os mundos decididos pelo modelo) · **a cena LoRA com preço ao vivo** (E14 — o teste de renderização: ambos os estilos LoRAs são vinculados aos pesos derivados; o personagem mantém-se em `technically_color` e falha no par fotorrealista; o vencedor carrega uma camada de arquivo servido irresolvível e uma obrigação de crédito, ambos registrados) |
| Caminhos | **três, medido** — o **caminho guiado** (sistema de animação renderizado AAPose → Animate; comprovado em nível de cena, estacionado e com licença liberada para sua desativação) · o **caminho livre** (início de cena criado em GLB → camada de câmera na linha de base 6.0 / uni_pc; a identidade mantém-se sem ancoragem, um mundo criado manualmente mantém-se em duas amostras, e a cena LoRA é medida ao vivo — E14) · o **caminho composto** (referências criadas em uma camada de bloqueio de identidade hospedada — graduado por E13: identidade bloqueada, cinematografia decidida pelo modelo com mundos orientados pelo que as referências carregam; nota de divulgação em suas especificações) |
| Gastos | 22 sondas no arco de fundação a 4 créditos cada; o arco E08–E12 mediu **0 créditos** (cobrança por hora de GPU) sob limites por experimento; **as quatro gerações de E13 são os primeiros gastos com créditos de parceiro do repositório, dentro de seu intervalo pré-declarado de 424–844**; as duas gerações de E14 mediram **0 créditos de parceiro** em um limite de duas gerações, alcançado exatamente |
| Mapa de licenças | cada dependência adotada carrega um **documento de licença recuperado**; NÃO VERIFICADO é tratado como NÃO; os caminhos através de camadas de terceiros também carregam **divulgação por caminho** (decisão do mantenedor, 2026-08-12); o propósito declarado do portão é publicar a arte do estúdio |
| Limites de uso | **Gate CANON** rejeita um envio pago cujo assunto não pode ser nomeado em relação a um cânone legível por máquina — a superfície é a linha, um ocupante nulo é um **buraco, e não uma ausência**, e ambas as direções são verificadas (o prompt cobre o cânone; tudo no prompt *é* cânone). Ele é executado **antes** que o diretório de saída seja criado, dentro de cada um dos sete construtores de carga útil, porque o passo irreversível que este repositório executa é escrever uma carga útil. A saída é baseada em dados de censo: `--no-canon` em um assunto que *tem* cânone é rejeitado, não aceito — e, desde o primeiro teste de integridade, é **explícito em cada execução**: cada construtor imprime `[canon] ARMED: <subject>` e, na saída do censo, `[canon] UNGATED: <subject> — <the census row's reason>`, de modo que um log de construção distingue um buraco aprovado de um assunto cujo cânone nunca foi escrito; e registra o resultado em `gates.CANON`, para que nenhum registro deixe em aberto a questão de se o cânone foi ativado ou não. |
| Testes | **8631 aprovados no sistema de animação** (`78` ignorado, `83.01%` cobertura de linha em `tools/`; aumento de `8602` em `v0.6.0` após adicionar `v0.6.1` `fuzz/` testes de corpus e `v0.6.2` `verify.py`, testes multiplataforma `curl` e testes de paridade de front-end), idêntico sob `-O`; o CI impõe `>=80%` cobertura de linha em Python `3.13` e ignora os recursos locais do sistema de animação visivelmente |
| Status | **v0.9.0** — classificação de sistema de animação multi-backend (`rig_audit`), teste de estresse de deformação LBS FK (`pose_check`), aperto cilíndrico de arma de cinco dedos em forma fechada (`grasp`, `grasp_gltf`, Portão `GRASP`), C2 `SO(3)` fluxo / 60 Hz multi-clip glTF renderização / `1,584 B` Troje `K=8` `.pmbank` matemática procedural (`so3_flow_and_inertializer`, `gltf_multiclip_baker`, `sprint86_pose_compiler`), retargeting híbrido UE5 / `SOMA77` de elevação de vídeo e `.pmbank` destilação (`mocap_glb_retarget`, `mocap_retarget`), ingestão de sistema de animação GLB multi-membros/exóticos/heróis/soquetes externos (`external_rig`), C1 arcos de movimento de criaturas/naves (`creature_arc`), multiplataforma `curl` + stdlib `verify.py`, OpenSSF `#17830`, `80%` ratchet de cobertura CI, `fuzz/` corpus e CLI de 11 subcomandos em 49 `SURFACE` módulos. Não 1.0.0: `filled` e `shotdiag.py` a calibração visual permanecem abertas. |

### O que é medido (o arco atual)

- **A identidade se mantém** — definida (E08: a imagem facial é consistente com a do gêmeo ao longo da sequência) *e*
não ancorada (E11, sequência 1: cada detalhe até o último quadro, sem referência, sem visão de recorte,
sem sinal de controle). O olhar do responsável é o veredicto definitivo em ambos os casos.
- **A câmera obedece a um controle explícito para um único pixel** nos pesos da camada da câmera (E11, sequência 3) —
e se move sem comando quando não há controle (E11, sequência 1).
- **A densidade influencia o sinal, não o desempenho** (E10) — o reamostragem suaviza em 41%,
o desempenho em 8,6%; ainda assim, é adotado visualmente: mais fps resulta em melhor qualidade.
- **Uma linha de licença não é uma reivindicação de configuração** (E11, sequência 2) — um modelo mapeado Apache e um gráfico que
nunca o carregou produziram 65 quadros de ruído com cada porta verde. A porta PAIR agora existe.
- **A composição da cena é volátil em relação à semente** (E10 / E11) — o mesmo texto, recomposto, alterou o mundo
completamente em diferentes sementes. **Uma reivindicação de cena precisa de duas sementes antes de se tornar uma propriedade.**
- **Um mundo definido se mantém** (E12) — uma sala real no quadro inicial sobrevive até o último quadro
em duas sementes na camada da câmera, com um único atributo variável atribuído à imagem inicial por meio da diferença de campo.
A mesma camada, em um cenário de pré-visualização, manteve um vazio (E11, sequência 3): os mundos são criados e, em seguida, mantidos.
- **O catálogo 6.0 / uni_pc é a linha de base da camada da câmera** (E12) — a premissa herdada
3.5 / euler caiu em sua própria categoria: nas configurações do catálogo, as mesmas sementes que perderam uma
cabeça e ganharam um membro mantêm a figura em f80. O custo é definido — uma adesão mais forte impulsionou
a **cláusula de identidade não restrita** para o grupo em uma das duas sementes; o prompt com escopo no assunto é o gatilho principal.
- **A identidade sobrevive em uma camada hospedada alimentada apenas por referências criadas** (E13) — em wan2.7,
na referência para vídeo, ambos os braços, ambas as sementes, o artista de madeira estilizado surgiu como
o mesmo personagem, conforme o olhar do responsável, em um modelo treinado por humanos. Três previsões cegas
em duas sessões esperavam que a camada substituísse a estrutura não humana; nenhuma estava correta —
o pessimismo unidirecional sobre esses modelos agora está registrado como doutrina de calibração.
- **As referências orientam os mundos decididos pelo modelo e dominam o caos da semente nessa camada**
(E13) — placas cinzas geraram um estúdio cinza, um clipe de bar quente gerou um interior quente, e ambas
as sementes por braço concordaram. A atribuição do mecanismo (sangramento da placa versus padrão do estúdio) está
abertamente disponível em quatro gerações; uma reivindicação de qualidade de propriedade é executada sob a lei das duas sementes em um acompanhamento projetado.
- **Um VÍDEO construído alcança os sockets de VÍDEO** (E13) — não existe um caminho de upload para clipes, mas
81 quadros criados foram montados no gráfico (`CreateVideo`) e aceitos em um socket de vídeo de referência. Cada entrada do tipo VÍDEO na plataforma é, em princípio, acessível a partir de quadros criados.

### O que não

- **Braços e mãos em alta velocidade.** Ainda falhando em f80 em ambas as sementes e em ambas as configurações (E12).
O gatilho é redefinido para ser **focado na apresentação** — posicionamento do pulso e da câmera, a partir
do próprio diagnóstico do responsável no GLB (a garra é um artefato de projeção, não dano à malha) —
com cirurgia na malha como último recurso, nunca o primeiro passo.
- **A reivindicação da câmera em mundos fotográficos.** 0/81 detecções de horizonte em todos os quatro clipes E12
é um detector que deseja uma junção que este mundo não tem — registrado como cego antes do envio, nunca convertido em um resultado da câmera. Um **instrumento de câmera sem junções** é necessário
antes que qualquer número de câmera seja lido em uma sala real.
- **A prateleira da narração** (consulte #7): pontos finais da cena, prompts por trecho, condicionamento da área do tempo do vídeo, incorporações da câmera — adotado, licenciado quando necessário, não testado.

Uma resposta negativa ainda é um sucesso total aqui — a falha de E11 resultou em três portas, duas leis
e a forma exata do próximo trabalho, e o roteiro dizia que isso aconteceria antes que qualquer evidência surgisse.

## Como este repositório funciona

- [docs/engineering-rules.md](docs/engineering-rules.md) — as regras de engenharia que o código impõe (a porta de licença,
créditos limitados, portas que aumentam em vez de afirmar e julgamento da identidade visual).
- [docs/ROADMAP.md](docs/ROADMAP.md) — todo o processo de construção, sessão a sessão, com os gatilhos de desvio nomeados com antecedência.
- `docs/experiments/` — cada alteração não trivial é executada como um experimento numerado:
**especificação antes do trabalho → relatório após → avaliação final do consultor.**
- `docs/license-map.md` — o mapa verificado de uso comercial. Nada entra no pipeline sem
um documento de licença recuperado.

O método é herdado de [facet](https://github.com/mcp-tool-shop-org/facet), onde foi pago: na sessão de fundação de facet, seis reivindicações herdadas foram falsificadas, cada uma em minutos, porque cada uma estava ao lado de um código executável. armature está a jusante de facet — facet corta e pinta a figura; armature a encena e a executa.

## Executando-o

`armature_core` é instalado a partir de PyPI (acima); o **registro do experimento e os instrumentos de renderização** são este repositório, clonado e executado — sem serviço, sem daemon. Cada instrumento é
invocado diretamente:

```
python tools/<name>.py --help                       # the 58 CPython instruments: measurement, sheets, payload builders
blender -b -P tools/<name>.py -- <args>             # the 22 Blender-reaching instruments (stage_render, the rig_* tools, the
                                                    # 3D renderers): headless only; `python tools/<name>.py` on the 21 `bpy`
                                                    # scripts fails with `No module named 'bpy'`
python verify.py                                    # cross-platform (Linux/macOS/Windows): tests, -O leg, package clean rooms, site build
pwsh -NoProfile -File .\verify.ps1                  # Windows PowerShell 7.4+ equivalent
```

Cada ferramenta, pela forma como é executada, com sua própria descrição de uma linha: [docs/tools.md](docs/tools.md)
(gerado a partir das docstrings de todos os 80 instrumentos, 04-12-2026).

### Lendo uma interrupção

Cada instrumento CPython retorna **0** quando executa o que se espera, **2** em caso de recusa deliberada (uma barreira é ativada, uma premissa falha, um argumento é rejeitado) e **1** em caso de falha. Uma recusa ou falha imprime exatamente uma linha no formato `<TOOL>_HALT {json}`, cujo registro contém seis chaves — `tool`, `outcome`, `gate`, `error`, `message`, `evidence` —, onde `outcome` é uma de três frases (`HALTED — a gate fired`, `REFUSED — the tool declined to proceed`, `FAILED — uma mensagem de erro não tratada`), `` é o texto da recusa, e `evidence.clause` é a palavra legível por máquina na qual o chamador se baseia; o vocabulário da cláusula é mantido pela suíte (`tests/test_refusal_clauses.py`). O sucesso é um indicador que a ferramenta obtém por meio de um efeito (`BUILD_PAYLOAD_OK`, `RIG_OK`, `ENCODE_OK`, …), nunca apenas pelo código de saída — `blender -b -P` retorna 0 quando uma exceção de um script é propagada, e é por isso que as ferramentas do lado do Blender têm a mesma linha de interrupção por meio de um manipulador local, e cinco das ferramentas de rigging também escrevem um `halt.json` ao lado das saídas que não produziram. A única implementação do contrato CPython é `armature_core.parts.run_tool_main`; sua docstring é a especificação. O registro é impresso como JSON estrito, com a prosa da ferramenta mantida como prosa; onde a codificação do terminal não pode exibir um caractere, a linha recorre a uma sequência de escape `\uXXXX` para esse caractere, em vez de falhar na impressão, e o código de saída também não é afetado.

Três famílias de rejeições surgiram com a passagem da Fase C (2026-09-06) e têm o mesmo conteúdo em todos os lugares:

- **Uma ferramenta que sobrescreveria os artefatos de uma execução anterior** — o gráfico e o registro de uma construção, os quadros de uma renderização — rejeita com a cláusula `output_already_exists` e os nomeia (uma construção nomeia ambos os arquivos e ambos os hashes); `--overwrite` os substitui, e o registro de sucesso então contém `out_dir_pre_existed` e `overwrote`. O único construtor de execução que está sob o `out_dir_not_empty` do Gate CANON rejeita um `--out` não vazio uma etapa antes e não aceita nenhum sinalizador.
- **Uma ferramenta que espera** — uma codificação, uma decodificação, uma renderização, um download — imprime uma linha de progresso em letras minúsculas para stderr, `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`, antes e depois da espera (e por item, onde o trabalho é contável); stdout ainda contém apenas a única linha de sucesso ou interrupção. Cada subprocesso contém um limite derivado do trabalho, e um limite que é atingido é uma rejeição por nome (`ffmpeg_exceeded_the_time_bound`, `downloader_exceeded_the_time_bound`) que nomeia o trabalho parcial no disco e nunca tenta novamente — no caminho pago, uma nova tentativa consome créditos que não têm compensação.
- **Um gatilho que é acionado após a existência do diretório de saída** diz isso: a rejeição nomeia o diretório, diz que ele contém trabalho parcial e não é um resultado e diz qual é a próxima etapa suportada.

### Executando o conjunto de testes

```
.venv\Scripts\python.exe -m pytest -q                           # from the repo root, on the repo venv — never the system Python
```

Seis alavancas de ambiente, todas opcionais: `PYTHONPATH=<repo>/../record-index` (ou `ARMATURE_RECORD_INDEX`, a cópia de trabalho irmã que os testes de índice importam; sem ela, esses testes são ignorados por nome), `ARMATURE_BLENDER` (o executável do Blender que os testes do Blender executam; sem ele, ou fora deste rigging, esses testes são visivelmente ignorados), `ARMATURE_GIT` (o Git que o teste de empacotamento invoca), `ARMATURE_FFMPEG` (substitui a resolução binária de FFmpeg em `tools/encode_control.py` antes de `imageio-ffmpeg` e `PATH`), `ARMATURE_TWIN_PROMPT_JSON` (caminho para o JSON de prompt gêmeo de E33 do facet, lido por `build_animate_payload.identity_clause`; o padrão é `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`) e `ARMATURE_E09_PROVENANCE` (caminho para o acessório de pré-visualização E09 `render_provenance.json`; o padrão é `outputs/E09/b2-a3-render-lifted/render_provenance.json`). A receita exata do CI é o trabalho `python-tests` em `.github/workflows/ci.yml`; `verify.ps1` executa a mesma suíte duas vezes (uma vez sob `-O`) e, em seguida, cria o pacote e o instala em dois ambientes limpos (wheel e sdist).

O bloco `ceiling` de uma especificação de semente contém os números que vinculam — `submissions`, a divisão por braço ou por onda, `counted_in`, `note`. O histórico de correção por trás deles tem um local em [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) (movido para lá de oito cópias idênticas dentro da especificação em 2026-09-06; `specs/*.json` passou de 80.321 para 45.585 bytes).

| | |
|---|---|
| Plataforma | Windows 11 na máquina (Omen 45L, RTX 5090). Os testes herméticos também são executados em `ubuntu-latest` no CI; os testes dependentes do Blender **são ignorados visivelmente** quando o Blender está ausente, em vez de serem executados silenciosamente. |
| Python | `>=3.11,<3.15` por pacote; o CI executa as versões 3.11 e 3.13, o ambiente virtual do rigging executa a versão 3.14. `pip install armature-studio` instala `numpy`, `opencv-python-headless`, `Pillow`, `matplotlib`, `scipy` e `pygltflib` — as dependências de tempo de execução que o código realmente importa (declaradas desde a passagem de saúde da onda 3; uma instalação limpa costumava importar `armature_core` e, em seguida, falhar em sua primeira chamada de desenho). pytest é a única dependência exclusiva para testes; o CI fixa o opencv para a versão do rigging porque os testes de rasterização de pose afirmam a estabilidade de bytes. |
| Blender | 5.2, apenas no modo "headless". Uma sessão GUI ativa produz artefatos sem parâmetros registrados, e uma receita que não reproduz sua saída não é uma receita. |
| Node | o lançador `armature` (`npm/`) é testado nas versões 18 e 22 no ambiente de integração contínua (CI); o site em `site/` é construído na versão 22. |
| Geração | executado no Comfy Cloud e enviado pelo operador; a renderização e a medição são executadas localmente. |

Caminhos absolutos da máquina estão incorporados em muitas ferramentas e documentos — eles não são segredos, mas significam que a maioria dos instrumentos não será executada sem modificações em outra máquina.

## Regras permanentes que moldam tudo aqui

**Nenhum modelo não comercial, nunca — incluindo em experimentos.** CC-BY-NC, licenças exclusivas para pesquisa e uso acadêmico são proibidas. Uma conclusão obtida com um modelo proibido é uma conclusão que deve ser descartada, portanto, nunca começa.

**As métricas são diagnósticos; o mantenedor julga.** Se a figura na tela é o mesmo caractere, é canônico, e nenhuma métrica se aproxima disso. Cada experimento de geração cria uma planilha **controle | saída | referência | proveniência** antes que um único número seja citado.

**Os créditos da nuvem são limitados antes de serem gastos.** Os créditos gastos não podem ser desfeitos, portanto, cada especificação
indica seu limite por "braço" com antecedência.

**Os caminhos revelam o que os acompanha** (decisão do mantenedor, 2026-08-12). Qualquer caminho por meio de uma camada de terceiros documenta o uso de dados e a postura de treinamento de seus provedores, seus deveres de divulgação de conteúdo de IA e sua política de marca d'água, com base nos documentos obtidos no mapa de licenças. Os caminhos totalmente locais afirmam que nada sai do rigging. Um caminho sem sua nota de divulgação não está completo — a primeira aplicação usa a especificação de E13.

## Modelo de confiança e ameaças

A política completa está em [SECURITY.md](SECURITY.md), medida em relação à árvore, e não apenas afirmada. A forma resumida:

- **Dados acessados** — meshes, renders, vídeos, imagens e JSON no disco local, nos caminhos que você passa na linha de comando, mais `docs/index/armature.db`, um índice SQLite *derivado* do próprio markdown deste repositório. Os ativos canônicos são consumidos em leitura somente de árvores irmãs e nunca são gravados.
- **Dados NÃO acessados** — nenhuma credencial de qualquer tipo reside neste repositório: nenhuma é armazenada em arquivos rastreados, e uma varredura de cada arquivo rastreado em busca de chaves, tokens, blocos de chave privada e atribuições de segredo embutidas com prefixo de provedor retorna zero correspondências. Quando você invoca explicitamente o upload/envio ativo (`build_uploads_payload.py` / `build_submit_payload.py --live`), seu `COMFY_CLOUD_API_KEY` é lido do ambiente e passado para `curl -K -` (`curl.exe` no Windows, `curl` no POSIX) apenas por meio de stdin (nunca argv, nunca gravado em disco). **Nenhuma telemetria, análise ou contagem de uso** é coletada ou enviada; não há opção de desativar, porque não há nada para desativar.
- **Egresso de rede** — nenhuma biblioteca de rede Python é importada em nenhum lugar em `tools/` ou `tests/`. Quatro ferramentas executam comandos em ferramentas nativas `curl` (`curl.exe` no Windows, `curl` no POSIX) apenas por meio de HTTPS quando são invocadas (`fetch_run.py`, `fetch_t2v_run.py`, `build_uploads_payload.py` e `build_submit_payload.py --live`). `build_routes_payload.py` delega para essas ferramentas e não adiciona nenhum caminho de rede separado. Nada mais aqui faz uma chamada de rede.
- **Permissões** — permissões de usuário comuns. Sem elevação, sem instalação de serviço, sem gravações no registro ou nas configurações do sistema.
- **Os pontos críticos, divulgados em vez de ocultados** — as operações de arquivo não são isoladas; uma ferramenta grava onde seus argumentos indicam. Falhas inesperadas imprimem um rastreamento bruto. Recusas deliberadas não: cada barreira levanta um erro tipado que contém a medição que a acionou, e **nenhuma delas é um `assert`** — a suíte é executada uma segunda vez sob `-O` no CI para provar que elas ainda são acionadas.
- **Status de suporte** — `main` é o único estado suportado. Existem lançamentos com tags (`v0.9.0` é o atual); não há política de retrocompatibilidade e não há SLA.

**Governança e comunidade.** [GOVERNANCE.md](GOVERNANCE.md) documenta a autoridade do mantenedor, a assinatura de lançamentos e o mapa de evidências das OpenSSF Melhores Práticas (`projects/17830`) / OSPS Baseline. [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) adota o Contributor Covenant v2.1.

**Portão do navio.** O ficheiro [SHIP_GATE.md](SHIP_GATE.md) contém os dados dos portões físicos A–D, tal como se encontram, com cada linha verificada com as respetivas evidências ou omitida com a justificação correspondente. Todos os elementos de identificação dos portões virtuais são verificados.

## Licença

MIT — consulte [LICENSE](LICENSE). A licença de qualquer *modelo* utilizado através desta ferramenta é uma questão distinta, registada em `docs/license-map.md`.
