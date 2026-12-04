<p align="center">
  <a href="README.ja.md">日本語</a> | <a href="README.md">English</a> | <a href="README.es.md">Español</a> | <a href="README.fr.md">Français</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.it.md">Italiano</a> | <a href="README.pt-BR.md">Português (BR)</a>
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

**你挡住了镜头。模型拍摄了它。**

**[登录页面和手册 →](https://mcp-tool-shop-org.github.io/armature/)**

一个视频模型可以产生渲染器无法产生的运动、光线和生命。无法判断*谁*在屏幕上以及*他们站在哪里*。armature 正好提供了这一点：一个规范的角色网格在无头 Blender 中进行设置和动画，渲染结果成为每一帧的**控制序列**，视频模型必须遵守该序列——因此，AI 生成的视频可以呈现一个持续存在的主要角色，并且每一帧都知道该角色的位置和姿势。

**armature 是图像到视频的转换，使用 GLB 文件代替图像。** 所有空间元素都由人工创作，模型在其之上赋予生命。最终交付的是视频片段——电影、过场动画、角色姿势和动作，以及任何镜头。游戏只是该视频片段的消费者之一，而不是该工具的边界。

在 Blender 中设置你的角色。渲染控制序列。让视频模型在其之上赋予生命。结构来自你拥有的几何体；生命来自模型；身份是一个命名的、版本化的事物，它存在于提示和参考堆栈中——而不是某个幸运帧的偶然结果。

## 安装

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

可安装的包是 **`armature_core`**——关卡、框架和回转求解器、镜头规范合同、通道数学和有效负载生成器。它们都以纯 CPython 导入，这使得它们可以在没有 Blender 的情况下进行测试和打包。

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**渲染脚本不是控制台入口点，这是有意的。**
`render_turnaround.py`、`stage_render.py` 及其相关模块在 **Blender 自身的解释器**中运行——你的 Python 中的控制台脚本无法导入 `bpy`，并且会在第一行失败，因此提供一个这样的脚本将违背该包的承诺：

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

它们保留在仓库中，其中有效的调用方式是记录的方式。`armature_core.blender_scene` 是导入 `bpy` 的唯一模块；`armature check` 将其报告为 `needs-blender`，而不是作为缺陷。`check` 说明了你运行的安装的真实情况，而不仅仅是导入的内容：它还会解析函数级别的导入，因此从源代码检出或缺少 OpenCV、Pillow 或 matplotlib 的 `--no-deps` 安装会报告 `needs-cv2` / `needs-PIL` 行，打印 `UNRESOLVED:` 并退出，代码为 1——而之前它会在安装成功时打印“所有模块已解析”，但该安装的绘图函数无法运行。失败的行会打印异常类型和消息；`--json` 在 `module_rows` 下包含相同的行。

npm 包是一个**启动器，而不是一个端口**：在第二种语言中重新实现一个阈值，会导致阈值发生漂移，因此它会转发到包含真实数据的 Python，并拒绝——以响亮、非零的方式，使用唯一可以修复它的命令——而不是代表你安装任何东西。

---

## 状态：该论点在产品级别进行衡量

成立于 **2026-08-10**。完成了 13 个实验，该论点已从*正在测试中* 变为 **在产品级别进行衡量**：角色在屏幕上跳舞，由其自身的骨架驱动，并且自由地活动；一个手工制作的世界在最后一帧保持不变，使用了两个种子（E12），并且**身份现在可以在托管的、由人类训练的分层系统中生存，该系统仅接收人工创作的参考**（E13）——所有这些都由维护者进行判断。创始阶段的审计位于 [docs/audit-first-arc.md](docs/audit-first-arc.md)；自 2026-08-12 以来，其姿态是一个学习型单仓库——实验证明了路径，没有路径可以通过惯性成为规范（[docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)）。

| | |
|---|---|
| 实验 | **E01–E14 已关闭**（E05 因虚假前提而被撤回）——控制阶段（E01–E06）·骨架修复 + 骨骼批准（E07）·**第一个绘制的镜头**（E08）·干净链基线（E09）·密集化驱动采用（E10）·无控制路线，三个阶段导致明确的失败（E11）·**自由路线获得了一个世界**，以及 6.0 / uni_pc 基线（E12）·**组合路线回答了其问题**（E13——已发布，在零花费时停止，由支持阶段修复、重新武装、运行并在一天的范围内关闭；身份在维护者的眼中保持不变；参考点引导模型决定的世界）。**LoRA 场景级别定价已上线**（E14——烘焙测试：两种风格 LoRAs 都绑定在导数权重上；角色在 `technically_color` 上保持不变，但在照片级配对上失败；获胜者拥有一个无法解析的已服务文件层和一个信用义务，两者都已记录）。 |
| 路线 | **三种，已衡量**——**驱动路线**（骨架渲染 AAPose 贴图 → 动画；在镜头级别证明，已暂停，并且已获得许可以供其重新启动）·**自由路线**（GLB 人工创作的起始帧 → 6.0 / uni_pc 基线上的相机层；身份保持未锚定，一个手工制作的世界在两个种子上保持不变，并且 LoRA 场景级别已上线——E14）·**组合路线**（人工创作的参考进入托管的身份锁定层——由 E13 毕业：身份锁定、模型决定的电影摄影，世界由参考中包含的内容引导；其规范中包含披露说明）。 |
| 花费 | 创始阶段的 22 个探测，每个探测花费 4 个积分；E08–E12 阶段的开销为 **0 积分**（GPU 小时计费），低于每个实验的上限；**E13 的四个版本是仓库中第一个合作伙伴积分开销，位于其先前声明的 424–844 范围内**；E14 的两个版本开销为 **0 合作伙伴积分**，达到两个版本的上限。 |
| 许可地图 | 每个采用的依赖项都包含一个**检索到的许可文档**；未验证的内容被视为“无”；通过第三方层进行的路线还包含**每个路线的披露**（维护者的决定，2026-08-12）；该关卡声明的目的是发布工作室的艺术作品。 |
| 花费关卡 | **Gate CANON** 拒绝接受那些无法针对机器可读的规范进行命名的付费提交内容——表面是行，空占位符是一个**孔，而不是缺失**，并且会检查两个方向（提示涵盖了规范；提示中的所有内容*都是*规范）。它会在创建输出目录**之前**，在七个有效负载构建器中的每一个内部执行，因为此仓库负责的不可逆步骤是写入有效负载。逃避机制是基于统计数据的：在具有规范的主题上，`--no-canon`会被拒绝，而不是接受——并且自从第一次通过健康检查后，它会在**每次使用时都发出强烈信号**：每个构建器都会打印`[canon] ARMED: <subject>`，并且在统计数据逃避时打印`[canon] UNGATED: <subject> — <the census row's reason>`，因此构建日志会将已批准的孔与规范从未被写入的主题区分开；并记录结果在`gates.CANON`中，因此不会留下任何关于规范是否已激活或逃避的未解答问题。 |
| 测试 | **8602 在测试环境中通过**（测量于 2026-12-04，在第 6 组 A-D 阶段的健康检查和`v0.6.0`功能测试之后——7538 在v0.4.0处，8051 在v0.5.0处），在`-O`下结果相同；CI 模拟了运行器可以真正做的事情——本地资产**明显跳过**。 |
| 状态 | **v0.6.0**——16 组 A-D 阶段的健康检查（修复了 207 个问题）以及 15 个功能`v0.6.0`测试，基于 post-v0.5.0 拍摄诊断（`shotdiag`、`measure_weights`）和路由/上传调度器（`build_uploads_payload.py`、`build_routes_payload.py`、`build_submit_payload.py`）。安装的 CLI 暴露了 11 个子命令（`check` / `modules` / `where` / `gates` / `canon` / `verify` / `spec` / `donor` / `weights` / `shot` / `routes`），8602 个测试。尚未达到 1.0.0 版本：已填充部分仍处于开放状态。 |

### 正在测量的内容（当前阶段）

- **身份保持**——驱动（E08：在拍摄中，面部看起来像双胞胎）*并且*
未锚定（E11，第 1 组：从最后一帧开始，每个特征都没有参考、没有剪辑视角、
没有驱动信号）。维护者的视角是对两者的最终判断。
- **相机遵循明确的控制，精确到单个像素**，在相机层权重上（E11，第 3 组）——
并且在没有明确指令的情况下进行推入（E11，第 1 组）。
- **密度影响信号，而不是性能**（E10）——重采样使步骤平滑了 41%，
性能提高了 8.6%；尽管如此，仍然通过视觉判断采用：更高的帧率看起来更好。
- **许可证行不是布线声明**（E11，第 2 组）——映射的 Apache 模型和一个从未加载它的图表，每次闸门都显示为绿色，产生了 65 帧的噪声。Gate PAIR 现在存在。
- **场景构图是基于种子的**（E10 / E11）——相同的文本重新构成了整个世界。**场景声明需要两个种子才能成为一个属性。**
- **一个构建的世界是稳定的**（E12）——起始帧中的真实房间在相机层上的两个种子中，一直持续到最后一帧，并且通过字段差异将一个变量属性分配给起始图像。
同一层构建了一个预览空洞，结果仍然是空洞（E11，第 3 组）：世界是构建出来的，然后被保留。
- **目录的 6.0 / uni_pc 是相机层的基线**（E12）——继承的
3.5 / euler 前提落到了它自己的级别：在目录设置中，相同的种子丢失了一个头部并长出了一个肢体，保持了图形到f80。代价是已知的——更强的附着力将**未限定的身份条款**推到了两个种子中的一个上的观众身上；基于主题的提示是推广的杠杆。
- **身份在仅由授权参考提供支持的层中得以保留**（E13）——在wan2.7的参考视频中，双臂、两个种子，风格化的木制表演者通过人类训练的模型，以维护者看来相同的角色呈现。在两个会话中，进行了三次盲预测，预计该层会覆盖非人类结构；没有一个预测是正确的——对这些模型的一种单向悲观情绪现在被记录为校准原则。
- **参考点引导模型决策的世界，并在该层上主导种子混沌**（E13）——灰色板产生了灰色的工作室，一段温暖的酒吧片段产生了温暖的内部空间，并且两个种子的手臂都一致。机制归因（板材溢出与工作室默认值）在四个世代中是诚实地开放的；一个属性级声明在设计后的后续步骤中遵循两个种子的法则。
- **构建的 VIDEO 达到 VIDEO 插槽**（E13）——没有用于剪辑的上传路径，但 81 个构建的帧在图形中组装（`CreateVideo`），并被接受到参考视频插槽中。原则上，平台上的每个 VIDEO 类型的输入都可以从构建的帧中访问。

### 不包括的内容

- **高速运动的臂和手。** 仍然在两个种子和两个设置中，在f80处失败（E12）。
杠杆被重新限定为**首先关注呈现**——腕部和相机布景，来自维护者对 GLB 的诊断（爪子是一种投影伪像，而不是网格损坏）——
网格手术作为最后的手段，而不是第一步。
- **相机对摄影世界的声明。** 在所有四个E12剪辑中，0/81 的地平线检测表明检测器需要一个这个世界没有的地缝——在提交之前已注册为盲点，从未转换为相机结果。在对真实房间进行任何相机编号读取之前，需要一个**无缝的相机仪器**。
- **叙事层**（请参阅 #7）：节拍端点、每组提示、视频时间区域条件、相机嵌入——已采用，在需要时已获得许可，尚未进行测试。

一个否定答案在这里仍然是一个完全的成功——E11的硬性失败带来了三个闸门、两个法则，以及下一个工作的确切形状，并且路线图在任何证据出现之前就说明了这一点。

## 此仓库的工作方式

- [docs/engineering-rules.md](docs/engineering-rules.md)——代码强制执行的工程规则（许可证闸门、受限的积分、闸门是提升而不是断言，以及视觉身份判断）。
- [docs/ROADMAP.md](docs/ROADMAP.md)——整个构建，按会话划分，并提前命名了漂移触发器。
- `docs/experiments/`——每个非平凡的更改都作为编号的实验运行：
**先进行规范，然后进行工作→报告之后→顾问做出最终裁决。**
- `docs/license-map.md`——经过验证的商业用途地图。如果没有检索到的许可证文档，任何内容都不能进入流水线。

该方法是从 [facet](https://github.com/mcp-tool-shop-org/facet) 继承而来，其中它被用于：在 facet 的初始会话中，有六个继承的声明被伪造，每个声明都在几分钟内完成，因为每个声明都位于可执行代码旁边。armature 是 facet 的下游——facet 雕刻并绘制图形；armature 搭建并呈现它。

## 运行它

`armature_core` 从 PyPI（上方）安装；**实验记录和渲染工具**是这个仓库，克隆并运行——没有服务，没有守护进程。每个工具都直接调用：

```
python tools/<name>.py --help                       # the 58 CPython instruments: measurement, sheets, payload builders
blender -b -P tools/<name>.py -- <args>             # the 22 Blender-reaching instruments (stage_render, the rig_* tools, the
                                                    # 3D renderers): headless only; `python tools/<name>.py` on the 21 `bpy`
                                                    # scripts fails with `No module named 'bpy'`
pwsh -NoProfile -File .\verify.ps1                  # tests, tests under -O, package build + two clean installs (wheel + sdist), site build
```

每个工具，通过其运行方式，都有其自己的一行描述：[docs/tools.md](docs/tools.md)（由所有 80 个工具的文档字符串生成，2026-12-04）。

### 读取一个停止信号

每个 CPython 工具在完成其任务时返回 **0**，在明确拒绝时返回 **2**（一个门被触发，一个前提失败，一个参数被拒绝），在崩溃时返回 **1**。拒绝或崩溃会精确地打印一行，格式为 `<TOOL>_HALT {json}`，其记录包含六个键——`tool`、`outcome`、`gate`、`error`、`message`、`evidence`——其中 `outcome` 是三个句子之一（`HALTED — a gate fired`、`REFUSED — the tool declined to proceed`，`FAILED — an unhandled error`), `message` 是拒绝的文本），并且 `evidence.clause` 是调用者可以基于其进行分支的机器可读的词；该词汇表由套件（`tests/test_refusal_clauses.py`）保存。成功是一种工具通过某种效果（`BUILD_PAYLOAD_OK`、`RIG_OK`、`ENCODE_OK`、……）获得的信号，而不是单独的退出代码——`blender -b -P` 在脚本的异常传播时返回 0，这就是为什么 Blender 端的工具通过本地处理程序传递相同的停止信号，并且五个渲染工具也会在它们没有生成的输出旁边写入一个 `halt.json`。CPython 合同的唯一实现是 `armature_core.parts.run_tool_main`；其文档字符串是规范。该记录以严格的 JSON 格式打印，工具自身的散文保持为散文；如果终端的编码无法显示某个字符，则该行将回退到该字符的 `\uXXXX` 转义序列，而不是停止打印，并且退出代码也不会受到影响。

三个拒绝类别与 Stage C 阶段（2026-09-06）一起出现，并且在所有地方都读取相同的内容：

- **一个工具会覆盖先前运行的工件**——构建的图表和记录，渲染的帧——拒绝时使用 `output_already_exists` 并且命名它们（构建命名两个文件和两个摘要）；`--overwrite` 替换它们，然后成功记录会包含 `out_dir_pre_existed` 和 `overwrote`。位于 Gate CANON 的 `out_dir_not_empty` 下方的唯一构建器拒绝一个非空的 `--out`，并且不接受任何标志。
- **一个等待的工具**——编码、解码、渲染、下载——在等待之前和之后（以及在工作可以计数的情况下，每个项目）将小写进度行打印到 stderr，即 `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`；stdout 仍然只包含一个成功或停止信号。每个子进程都包含一个基于工作量的限制，并且达到该限制即表示拒绝（`ffmpeg_exceeded_the_time_bound`、`downloader_exceeded_the_time_bound`），该拒绝会命名磁盘上的部分工作，并且不会重试——在付费路径中，重试会消耗没有补偿的积分。
- **一个在输出目录存在后触发的门**会说明这一点：拒绝会命名该目录，说明它包含部分工作，而不是结果，并且说明支持的下一步。

### 运行套件

```
.venv\Scripts\python.exe -m pytest -q                           # from the repo root, on the repo venv — never the system Python
```

六个可选的环境变量：`PYTHONPATH=<repo>/../record-index`（或`ARMATURE_RECORD_INDEX`，索引测试导入的同级工作副本；如果没有，则这些测试将按名称跳过），`ARMATURE_BLENDER`（Blender 可执行文件，Blender 测试框架运行该文件；如果没有，或者未在此环境中运行，则这些测试将明显跳过），`ARMATURE_GIT`（打包测试调用的 Git），`ARMATURE_FFMPEG`（在`tools/encode_control.py`中，在`imageio-ffmpeg`和`PATH`之前，覆盖FFmpeg的二进制解析），`ARMATURE_TWIN_PROMPT_JSON`（指向 facet 的E33双提示 JSON 文件的路径，由`build_animate_payload.identity_clause`读取；默认为`<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`），以及`ARMATURE_E09_PROVENANCE`（指向E09预览`render_provenance.json`测试框架的路径；默认为`outputs/E09/b2-a3-render-lifted/render_provenance.json`）。CI 的确切配置是`.github/workflows/ci.yml`中的`python-tests`作业；`verify.ps1`会运行相同的测试套件两次（一次在`-O`下），然后构建软件包并将其安装到两个干净的环境中（wheel 和 sdist）。

种子规范的 `ceiling` 块包含绑定数字——`submissions`，每个分支或每个波段的分割，`counted_in`、`note`。其背后的修正历史记录位于 [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md)（于 2026-09-06 从八个相同的规范内副本中移动；`specs/*.json` 从 80,321 字节减少到 45,585 字节）。

| | |
|---|---|
| 平台 | 在渲染环境（Omen 45L，RTX 5090）上的 Windows 11。在 CI 中，hermetic 测试也在 `ubuntu-latest` 上运行；如果缺少 Blender，则 Blender 依赖的测试会**明显跳过**，而不是静默通过。 |
| Python | `>=3.11,<3.15`，如包中所示；CI 运行 3.11 和 3.13，渲染环境的 venv 运行 3.14。`pip install armature-studio` 安装 numpy、opencv-python-headless、Pillow 和 matplotlib——代码实际导入的运行时依赖项（自 wave-3 健康检查通过后声明；以前，干净的安装会导入 `armature_core`，然后在第一次绘制调用时失败）。pytest 是唯一的仅测试依赖项；CI 将 opencv 固定到渲染环境的版本，因为姿势栅格测试会断言字节稳定的栅格化。 |
| Blender | 5.2，仅限无头模式。一个活动的 GUI 会话会生成没有记录参数的工件，并且一个无法重现其输出的配方就不是一个配方。 |
| Node | `armature` 启动器（`npm/`）在 CI 中测试 18 和 22；在 `site/` 下的站点使用 22 进行构建。 |
| 生成 | 在 Comfy Cloud 上运行，并由操作员提交；渲染和测量在本地运行。 |

许多工具和文档中都嵌入了绝对的渲染环境路径——它们不是秘密，但这意味着大多数工具在不进行修改的情况下无法在另一台机器上运行。

## 塑造此处所有内容的基础规则

**永远禁止使用非商业模型，包括在实验中。** CC-BY-NC，研究专用和学术专用许可证被完全禁止。如果基于禁止的模型得出结论，则该结论必须被丢弃，因此它永远不会开始。

**指标是诊断工具；由维护者进行判断。** 屏幕上显示的图形是否与原始角色相同，这是否符合设定，并且没有指标能够准确地模拟它。每次生成实验都会在引用任何数据之前，先创建一个“**控制 | 输出 | 参考 | 来源**”表格。

**云端积分在使用前是有限制的。** 已使用的积分无法撤销，因此每个规范都会提前说明每个模块的上限。

**路由会显示与之相关的组件**（由维护者决定，2026-08-12）。通过第三方服务的任何路由都会记录其提供商的数据使用和训练策略、其人工智能内容披露义务以及其水印策略，这些都基于许可地图中获取的文档。完全本地的路由会声明没有任何数据会离开系统。如果缺少披露说明，则该路由不完整——第一个应用程序使用 E13 的规范。

## 信任和威胁模型

完整的策略是 [SECURITY.md](SECURITY.md)，它会根据整个系统进行衡量，而不是简单地声明。简短版本：

- **涉及的数据**——本地磁盘上的网格、渲染、视频、图像和 JSON 文件，以及您在命令行中传递的路径，再加上 `docs/index/armature.db`，这是一个从该仓库自身的 Markdown 文件中*派生*出的 SQLite 索引。规范资产仅以只读方式从同级目录中读取，并且绝不会写入。
- **不涉及的数据**——没有任何类型的凭据存储在此仓库中：没有存储在跟踪文件中，并且对每个跟踪文件进行扫描，以查找带有提供商前缀的密钥、令牌、私钥块和内联密钥赋值，结果都为零。当您明确调用实时上传/提交功能（`build_uploads_payload.py` / `build_submit_payload.py --live`）时，您的 `COMFY_CLOUD_API_KEY` 将从环境中读取，并通过 stdin 传递到 `curl.exe -K -`（绝不会通过 argv 传递，也不会写入磁盘）。**不收集或发送任何遥测数据、分析数据或使用情况统计数据**；因为没有任何内容需要选择退出，所以不需要提供退出选项。
- **网络出口**——在 `tools/` 或 `tests/` 中的任何位置都没有导入任何 Python 网络库。只有在调用时（`fetch_run.py`、`fetch_t2v_run.py`、`build_uploads_payload.py` 和 `build_submit_payload.py --live`），四个工具才会通过 HTTPS 连接到 `curl.exe`。除此之外，没有任何内容会进行网络调用。
- **权限**——普通用户权限。没有权限提升、没有服务安装、没有注册表或系统设置写入。
- **明确披露，而不是隐瞒的潜在风险**——文件操作没有进行沙箱隔离；工具会将数据写入其参数指定的任何位置。意外错误会打印原始回溯信息。有意的拒绝不会：每个检查点都会引发一个带有触发它的测量值的类型化错误，并且**它们都不是 `assert`**——该套件会在 CI 中第二次运行 `-O`，以证明它们仍然会引发错误。
- **支持状态**——`main` 是唯一受支持的状态。存在带有标签的发布版本（`v0.6.0` 是当前版本）；没有回溯策略，也没有 SLA。

**发布门控。** [SHIP_GATE.md](SHIP_GATE.md) 包含实际存在的 A–D 门控，每一行都带有其证据或跳过原因。软门控标识项也如实列出，包括仍然开放的那个。

## 许可证

MIT——请参阅 [LICENSE](LICENSE)。通过此工具使用的任何*模型*的许可证是另一个问题，在 `docs/license-map.md` 中进行跟踪。
