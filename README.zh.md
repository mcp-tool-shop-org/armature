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
  <a href="https://scorecard.dev/viewer/?uri=github.com/mcp-tool-shop-org/armature"><img src="https://api.scorecard.dev/projects/github.com/mcp-tool-shop-org/armature/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://www.bestpractices.dev/en/projects/17830"><img src="https://www.bestpractices.dev/projects/17830/badge" alt="OpenSSF Best Practices"></a>
</p>

# 骨架

**你挡住了镜头。模型拍摄了它。**

**[登录页面和手册 →](https://mcp-tool-shop-org.github.io/armature/)**

一个视频模型可以产生渲染器无法产生的动态、光线和生命感。它不能告诉我们*屏幕上是谁，以及他们站在哪里*。armature 正好提供了这一点：一个规范的角色网格被放置并以无头 Blender 形式进行动画处理，然后渲染结果成为每帧的**控制序列**，视频模型必须遵守该序列——因此，人工智能生成的视频可以呈现出一个持续存在的主要角色，并且每一帧都知道角色的位置和姿势。

**armature 是将图像转换为视频，使用 GLB 文件而不是图像。** 所有空间元素都经过了设计，模型在其之上赋予生命。最终交付的是素材——电影、过场动画、角色姿势和动作，以及任何镜头。游戏只是这些素材的消费者之一，而不是该工具的边界。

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

可安装的软件包是 **`armature_core`** ——包括关卡、框架和运动求解器、镜头规范合同、通道数学和有效负载构建器。它们都导入一个简单的 CPython，这使得它们可以在没有 Blender 的情况下进行测试和打包。

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**渲染脚本不是控制台入口点，这是有意的。**
`render_turnaround.py`、`stage_render.py` 及其相关模块在 **Blender 自身的解释器**中运行——如果你的 Python 中的一个控制台脚本尝试导入 `bpy`，它会在第一行就失败，因此提供这样的脚本是不切实际的：

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

它们会保留在仓库中，其中有效的调用方式是记录下来的方式。`armature_core.blender_scene` 是导入 `bpy` 的唯一模块；`armature check` 将其报告为 `needs-blender`，而不是缺陷。`check` 说明了你运行的安装版本中存在的内容，而不仅仅是导入的内容：它还会解析函数本地的导入，因此，如果缺少 OpenCV、Pillow 或 matplotlib 的源代码检出或 `--no-deps` 安装，则会报告 `needs-cv2` / `needs-PIL` 行，打印 `UNRESOLVED:` 并退出，退出代码为 1——之前，在安装过程中，如果某个安装的绘图函数无法运行，它会打印“所有模块已解析”。如果某一行测试失败，则会打印异常类型和消息；`--json` 在 `module_rows` 下包含相同的行。

npm 包是一个**启动器，而不是一个移植版本**：用第二种语言重新实现阈值会导致阈值发生漂移，因此它会转发到包含真实数据的 Python 代码，并拒绝——以响亮、非零的方式，使用唯一可以修复它的命令——而不是在你这边安装任何东西。

---

## 状态：该论点在产品层面进行衡量

成立于 **2026-08-10**。完成了 13 个实验，论文已从“测试中”阶段过渡到“产品级别测量”阶段：角色已在屏幕上跳舞，由其自身的骨骼驱动，并且自由地运动；一个手工制作的世界在最后一张画面上保持不变，基于两个种子（E12），并且**身份现在可以在托管的、由人类训练的层级中存活，该层级仅接收授权的参考资料**（E13）——所有这些都由维护者进行评估。初始阶段的审计报告位于 [docs/audit-first-arc.md](docs/audit-first-arc.md)；自 2026-08-12 以来，其姿态是一个学习型单仓库——实验证明了路径，没有路径可以通过惯性成为标准（[docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture））

| | |
|---|---|
| 实验 | **E01–E14 已关闭**（E05 因虚假前提而被撤回）——控制流程（E01–E06）、骨骼修复 + 骨架批准（E07）、**第一张渲染的镜头**（E08）、干净的链基线（E09）、密集化的驱动方式（E10）、无控制流程，三个阶段的明确失败（E11）、**自由流程获得了一个世界**和 6.0 / uni_pc 基线（E12）、**组合流程回答了其问题**（E13——已分发，在零花费时停止，由支持流程修复，重新武装，运行并关闭，所有这些都在同一日期内完成：身份在维护者的眼中保持不变；参考资料指导模型决策的世界）。**LoRA 场景级别定价已上线**（E14——烘焙测试：两种风格 LoRAs 都绑定在导数权重上；角色在 `technically_color` 上保持，但在照片级渲染对上失败；获胜者将获得一个无法解析的已服务文件层级和一个信用义务，两者都已记录）。 |
| 路线 | **三个，已测量**——**驱动流程**（骨骼渲染 AAPose 贴图 → 动画；在镜头级别上证明，已暂停，并且已清除许可以供重新使用）、**自由流程**（GLB 授权的起始帧 → 摄像机层级，位于 6.0 / uni_pc 基线；身份保持未锚定，一个手工制作的世界在两个种子上保持不变，并且 LoRA 场景级别已上线——E14）、**组合流程**（授权的参考资料输入到托管的身份锁定层级——由 E13 毕业：身份锁定的、模型决策的电影制作，世界由参考资料携带的内容进行指导；其规范中包含披露说明）。 |
| 花费 | 初始阶段的 22 个测试，每个测试花费 4 个积分；E08–E12 阶段的积分消耗为 **0 积分**（GPU 小时计费），采用每个实验的上限；**E13 的四个版本是仓库中第一个合作伙伴积分支出，其支出额在他们先前声明的 424–844 范围内；E14 的两个版本消耗了 **0 个合作伙伴积分**，达到两个版本的上限。 |
| 许可地图 | 每个采用的依赖项都包含一个**检索到的许可文档**；未验证的内容被视为“无”；通过第三方层级的流程还包含**每个流程的披露**（维护者的决定，2026-08-12）；该关卡的明确目的是发布工作室的艺术作品。 |
| 支出门控 | **CANON 门控** 拒绝提交的付费内容，该内容的标题无法与机器可读的规范对应——表面是行，空占位符是**孔，而不是缺失**，并且会检查两个方向（提示涵盖了规范；提示中的所有内容*都是*规范）。它在创建输出目录**之前**触发，位于七个有效负载构建器中的每一个内部，因为此仓库负责的不可逆步骤是写入有效负载。逃避机制是基于普查的：如果某个主题*具有*规范，则拒绝 `--no-canon`，而不是接受——并且自从第一次健康检查通过后，它会在每次支出时**发出明确的信号**：每个构建器都会打印 `[canon] ARMED: <subject>`，并且在普查逃避时打印 `[canon] UNGATED: <subject> — <the census row's reason>`，因此，构建日志可以区分已批准的孔和规范从未写入的主题；并记录结果，记录在 `gates.CANON` 下，因此，没有任何记录可以留下规范是否已激活或逃避的问题未得到解答。 |
| 测试 | **8631 个测试在骨骼上通过**（`78` 跳过，`83.01%` 行覆盖率，覆盖 `tools/`；从 `8602` 的 `v0.6.0` 开始，在添加 `v0.6.1` `fuzz/` 代码测试和 `v0.6.2` `verify.py`、跨平台 `curl` 以及前端对等测试后有所提高），在 `-O` 下保持一致；CI 强制执行 Python `3.13` 的 `>=80%` 行覆盖率，并跳过可见的骨骼本地资源。 |
| 状态 | **v0.9.0**——多后端角色骨骼分级（`rig_audit`）、LBS FK 变形压力测试（`pose_check`）、封闭形式的五指圆柱形武器抓握（`grasp`、`grasp_gltf`、关卡 `GRASP`）、C2 `SO(3)` 流 / 60 Hz 多片段 glTF 烘焙 / `1,584 B` Troje `K=8` `.pmbank` 程序化数学（`so3_flow_and_inertializer`、`gltf_multiclip_baker`、`sprint86_pose_compiler`）、混合 UE5 / `SOMA77` 视频提升重定向和 `.pmbank` 蒸馏（`mocap_glb_retarget`、`mocap_retarget`）、外部多肢/异形/英雄/插座 GLB 骨骼摄取（`external_rig`）、C1 生物/飞船运动流程（`creature_arc`）、跨平台 `curl` + stdlib `verify.py`、OpenSSF `#17830`、`80%` CI 覆盖率阈值、`fuzz/` 代码库，以及 11 个子命令的 CLI，覆盖 49 个 `SURFACE` 模块。不是 1.0.0：`filled` 和 `shotdiag.py` 视觉校准仍在进行中。 |

### 正在衡量的内容（当前的阶段）

- **身份保持**——既受到驱动（E08：在整个镜头中，面部特征与双胞胎的面部特征相似），又不受约束（E11，第一组：在最后一帧中，所有特征都没有参考、没有剪辑视觉效果、没有驱动信号）。维护者的观察结果是衡量这两个结果的标准。
- **相机服从明确的控制，精确到单个像素**，这体现在相机层级的权重上（E11，第三组），并且在没有明确指令的情况下也能进行调整（E11，第一组）。
- **密度影响信号，而非性能**（E10）——重新采样使步骤平滑了 41%，性能提升了 8.6%；尽管如此，仍然通过视觉效果进行判断：更高的帧率看起来更好。
- **许可证行并非线路声明**（E11，第二组）——一个映射的 Apache 模型和一个从未加载该模型的图，在每个门限都显示为绿色时，产生了 65 帧的噪点。门限配对现在存在。
- **场景构图对种子具有不确定性**（E10 / E11）——相同的文本重新构成了整个世界，跨越不同的种子。**场景声明需要两个种子才能成为一个属性。**
- **一个构建的世界得以保持**（E12）——在起始帧中，一个真实的房间在相机层级的两个种子中，一直持续到最后一帧，并且通过字段差异将一个变量属性分配给起始图像。相同的层级构建了一个预览空白，并保持了空白状态（E11，第三组）：世界是构建出来的，然后被保存下来。
- **目录中的 6.0 / uni_pc 是相机层级的基准**（E12）——继承的 3.5 / euler 前提最终落到了它自己的层级：在目录设置中，相同的种子，即使丢失了一个头部并长出了一只肢体，也能使图像保持到 f80。代价是明确的——更强的附着力将**未限定的身份条款**应用于两个种子中的人群；以主题为范围的提示是提升的关键。
- **身份在仅由构建的参考资料提供支持的层级中得以保留**（E13）——在 wan2.7 的参考视频中，两只手臂、两个种子，风格化的木制表演者通过经过人工训练的模型，以相同的角色出现在维护者的眼中。在两个会话中，进行了三次盲预测，预计该层级会覆盖非人类结构；但没有一个预测是正确的——对这些模型的一种单向悲观情绪现在被记录下来，作为校准原则。
- **参考基础引导模型决定的世界，并在该层级上控制种子混乱**（E13）——灰色板产生了灰色的工作室，一段温暖的酒吧片段产生了温暖的内部环境，并且两个种子在每个手臂上都一致。机制归因（板材溢出与工作室默认）在四个世代中都清晰可见；一个具有属性级别的声明遵循两个种子的规则，并在设计的后续步骤中进行。
- **构建的视频到达视频接口**（E13）——没有上传路径用于片段，但 81 个构建的帧在图表中组装在一起（`CreateVideo`），并在参考视频接口处被接受。平台上的每个 VIDEO 类型的输入原则上都可以从构建的帧中访问。

### 不符合要求的是什么

- **快速摆动手臂和手。** 在两种设置（E12）下，两种种子都无法通过 f80 这一关。 现在，我们重新调整了操作杆的使用方式，更加注重**从视觉效果出发**——调整手腕和摄像机的角度，并根据维护人员对 GLB 模型的诊断（即，出现的问题是投影伪影，而非模型损坏）进行操作——如果无法通过调整角度解决问题，则采取模型修复作为最后的手段，而不是首先采取的措施。
- **相机在摄影世界中的作用。** 在所有四个 E12 视频片段中，共检测到 0/81 个地平线，这表明检测器试图寻找该世界中并不存在的边界——在提交之前，它就已经“失明”，并且从未将其转化为相机结果。 在实际环境中读取任何摄像机编号之前，必须先使用**无缝拼接的摄像设备**。
——**叙述模块**（请参考第 7 条）：包括以下功能：确定关键帧、为每个片段提供提示、根据视频时间进行调整、使用相机嵌入信息——这些功能已采用，并在必要时获得了授权，但尚未经过测试。

一个否定的答案仍然是一个完全的成功——E11 的彻底失败带来了三个闸门、两个规则，以及下一个作品的确切形状，并且路线图在任何证据出现之前就说明了这一点。

## 这个仓库的工作方式

- [docs/engineering-rules.md](docs/engineering-rules.md）——代码强制执行的工程规则（许可证闸门、受限的积分、闸门是提升而不是断言，以及视觉身份判断）。
- [docs/ROADMAP.md](docs/ROADMAP.md）——整个构建过程，按会话划分，并提前命名了漂移触发器。
- `docs/experiments/`——每个非平凡的更改都作为编号的实验运行：
**先进行规范，然后进行工作 → 之后进行报告 → 最后由顾问进行裁决。**
- `docs/license-map.md`——经过验证的商业用途地图。如果没有检索到的许可证文档，任何内容都不能进入流水线。

该方法继承自 [facet](https://github.com/mcp-tool-shop-org/facet)，在那里它得到了支付：在 facet 的初始会话中，六个继承的声明在几分钟内被证明是错误的，因为每个声明都与可运行的代码相邻。armature 是 facet 的下游——facet 剪切和绘制人物；armature 进行布景和表演。

## 如何运行它

`armature_core` 从 PyPI（上方）安装；**实验记录和渲染工具**是这个仓库，克隆并运行——没有服务，没有守护进程。每个工具都直接调用：

```
python tools/<name>.py --help                       # the 58 CPython instruments: measurement, sheets, payload builders
blender -b -P tools/<name>.py -- <args>             # the 22 Blender-reaching instruments (stage_render, the rig_* tools, the
                                                    # 3D renderers): headless only; `python tools/<name>.py` on the 21 `bpy`
                                                    # scripts fails with `No module named 'bpy'`
python verify.py                                    # cross-platform (Linux/macOS/Windows): tests, -O leg, package clean rooms, site build
pwsh -NoProfile -File .\verify.ps1                  # Windows PowerShell 7.4+ equivalent
```

每个工具，通过其运行方式，以及它自己的一行描述：[docs/tools.md](docs/tools.md)（由所有 80 个工具中的文档字符串生成，2026-12-04）。

### 读取停止信号

每个 CPython 个工具在完成其任务时会返回 **0**，在明确拒绝时（例如，某个门被触发，某个前提失败，某个参数被拒绝）会返回 **2**，在崩溃时会返回 **1**。拒绝或崩溃会精确地打印一行，格式为 `<TOOL>_HALT {json}`，其记录包含六个键——`tool`、`outcome`、`gate`、`error`、`message`、`evidence`——其中 `outcome` 是三个句子之一（`HALTED — a gate fired`、`REFUSED — the tool declined to proceed`，`FAILED — an unhandled error`), `message` 是拒绝的文本），而 `evidence.clause` 是调用者可以基于其进行分支的机器可读的词；该词汇表由测试套件（`tests/test_refusal_clauses.py`）维护。成功是一种通过某种效果（`BUILD_PAYLOAD_OK`、`RIG_OK`、`ENCODE_OK`……）获得的标志，而不是单独的退出代码——`blender -b -P` 在脚本的异常传播时返回 0，这就是为什么 Blender 端的工具通过本地处理程序传递相同的停止行，并且五个渲染工具也会在它们未生成的输出旁边写入一个 `halt.json`。CPython 合约的唯一实现是 `armature_core.parts.run_tool_main`；其文档字符串是规范。该记录以严格的 JSON 格式打印，工具自身的文本则保留为文本；如果终端的编码无法显示某个字符，则该行将回退到该字符的 `\uXXXX` 转义，而不是停止打印，并且退出代码也不会受到影响。

三个拒绝类别是在阶段 C 通过（2026-09-06）时出现的，并且在所有地方都读取相同的内容：

- **一个工具会覆盖先前运行的工件**——构建的图形和记录、渲染的帧——拒绝时使用子句 `output_already_exists` 并命名它们（构建会命名两个文件和两个摘要）；`--overwrite` 替换它们，然后成功记录会包含 `out_dir_pre_existed` 和 `overwrote`。位于 CANON 门控的 `out_dir_not_empty` 下的唯一支出构建器，会在提前一个门控处拒绝一个非空的 `--out`，并且不接受任何标志。
- **一个工具会等待**——编码、解码、渲染、下载——在等待之前和之后（以及在可以计数的工作项中），将小写进度行打印到标准错误输出，打印 `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`；标准输出仍然只包含一个成功或停止信号。每个子进程都包含一个基于工作量的边界，并且达到该边界会因名称而导致拒绝（`ffmpeg_exceeded_the_time_bound`、`downloader_exceeded_the_time_bound`），该拒绝会命名磁盘上的部分工作，并且不会重试——在付费路径中，重试会消耗没有补偿的积分。
- **一个门控在输出目录存在后触发**，它会说明这一点：拒绝会命名该目录，说明它包含部分工作，并且不是结果，并且说明支持的下一步操作。

### 运行测试套件

```
.venv\Scripts\python.exe -m pytest -q                           # from the repo root, on the repo venv — never the system Python
```

六个环境变量，均为可选：`PYTHONPATH=<repo>/../record-index`（或 `ARMATURE_RECORD_INDEX`，索引测试导入的辅助工作副本；如果没有它，这些测试将按名称跳过），`ARMATURE_BLENDER`（Blender 驱动的测试运行的 Blender 可执行文件；如果没有它，或者不在该渲染配置中，这些测试将明显跳过），`ARMATURE_GIT`（打包测试调用的 git），`ARMATURE_FFMPEG`（在 `tools/encode_control.py` 之前覆盖 FFmpeg 的二进制解析，并在 `imageio-ffmpeg` 和 `PATH` 之后），`ARMATURE_TWIN_PROMPT_JSON`（指向 facet 的 E33 孪生提示 JSON，由 `build_animate_payload.identity_clause` 读取；默认为 `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`），以及 `ARMATURE_E09_PROVENANCE`（指向 E09 预览 `render_provenance.json` 测试的路径；默认为 `outputs/E09/b2-a3-render-lifted/render_provenance.json`）。
CI 的确切配方是 `.github/workflows/ci.yml` 中的 `python-tests` 作业；`verify.ps1` 运行相同的测试套件两次（一次在 `-O` 下），然后构建软件包并将其安装到两个干净的环境中（wheel 和 sdist）。

种子规范的 `ceiling` 块包含绑定数字——`submissions`，每个分支或每个波次的拆分，`counted_in`，`note`。其背后的修正历史记录只有一个来源，位于 [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md)（于 2026-09-06 从八个相同的规范内副本中移动；`specs/*.json` 从 80,321 字节减少到 45,585 字节）。

| | |
|---|---|
| 平台 | 在机器上使用 Windows 11（Omen 45L，RTX 5090）。hermetic 测试也在 `ubuntu-latest` 中以 CI 的形式运行；依赖于 Blender 的测试会在没有 Blender 时**明显跳过**，而不是静默地通过。 |
| Python | `>=3.11,<3.15` 针对每个软件包；CI 运行 3.11 和 3.13，渲染配置的 venv 运行 3.14。`pip install armature-studio` 安装 `numpy`、`opencv-python-headless`、`Pillow`、`matplotlib`、`scipy` 和 `pygltflib`——代码实际导入的运行时依赖项（自 wave-3 健康检查通过后声明；以前的干净安装会导入 `armature_core`，然后在第一次绘制调用时失败）。pytest 是唯一的仅测试依赖项；CI 将 opencv 固定到渲染配置的版本，因为姿势渲染测试断言字节稳定的渲染。 |
| Blender | 5.2，仅限无头模式。一个实时的 GUI 会话会产生没有记录参数的伪像，并且无法重现其输出的配方就不是一个配方。 |
| Node | `armature` 启动器（`npm/`）在持续集成中分别在 18 和 22 上进行测试；位于 `site/` 的站点在 22 上进行构建。 |
| 生成 | 在 Comfy Cloud 上运行，并由操作员提交；渲染和测量在本地进行。 |

许多工具和文档都使用了绝对路径——这些不是秘密，但这意味着大多数程序在其他机器上运行时都需要进行修改。

## 所有内容都遵循既定的规则

**永远不使用非商业模型，包括在实验中。** CC-BY-NC，仅研究和仅学术用途的许可证被完全禁止。如果基于禁止的模型得出的结论，则该结论必须被丢弃，因此它永远不会开始。

**指标是诊断工具；维护者进行判断。** 屏幕上显示的图像是否是相同的角色才是标准，没有指标可以近似地表示它。每个生成实验在引用任何数字之前，都会构建一个 **控制 | 输出 | 参考 | 来源** 表格。

**云端积分在使用前会被限制。** 已使用的积分无法撤销，因此每个配置都预先规定了每个分支的上限。

**路由会披露与其一起运行的内容**（维护者的决定，2026-08-12）。任何通过第三方层级的路由都会记录其提供商的数据使用和训练策略、其 AI 内容披露义务及其水印策略，这些都基于许可证映射中获取的文档。完全本地的路由声明没有任何内容会离开渲染配置。如果某个路由没有其披露说明，则该路由是不完整的——第一个应用程序使用 E13 的规范。

## 信任和威胁模型

完整的策略是 [SECURITY.md](SECURITY.md)，相对于树进行衡量，而不是断言。简而言之：

- **访问的数据**——本地磁盘上的网格、渲染、视频、图像和 JSON，路径由您在命令行中传递。此外还有 `docs/index/armature.db`，一个 SQLite 索引，*派生* 自此仓库自身的 markdown。规范资产以只读方式从辅助树中读取，并且绝不会写入。
- **未访问的数据**——此仓库中不存在任何类型的凭据：没有存储在跟踪文件中，并且对每个跟踪文件进行扫描，以查找提供商前缀的密钥、令牌、私钥块和内联密钥分配，结果为零。当您显式调用实时上传/提交（`build_uploads_payload.py` / `build_submit_payload.py --live`）时，您的 `COMFY_CLOUD_API_KEY` 将从环境变量中读取，并通过 stdin 传递给 `curl -K -`（在 Windows 上为 `curl.exe`，在 POSIX 上为 `curl`）（绝不会通过 argv 传递，绝不会写入磁盘）。**不收集或发送任何遥测、分析或使用量统计**；因为没有需要选择退出，所以根本没有提供选择退出的选项。
- **网络出口**——在 `tools/` 或 `tests/` 中的任何位置都没有导入任何 Python 网络库。四个工具在被调用时，会通过 HTTPS 方式调用到本地 `curl`（在 Windows 上为 `curl.exe`，在 POSIX 上为 `curl`）（`fetch_run.py`、`fetch_t2v_run.py`、`build_uploads_payload.py` 和 `build_submit_payload.py --live`）。`build_routes_payload.py` 会委托给这些工具，并且不会添加任何单独的网络路径。此处没有任何内容会进行网络调用。
- **权限**——普通用户权限。没有权限提升、没有服务安装、没有注册表或系统设置写入。
- **公开的边缘情况，而不是声称不存在**——文件操作不会被沙箱化；工具会写入其参数指示的位置。意外的故障会打印原始的回溯。明确的拒绝不会：每个门都会引发一个带有触发它的测量的类型化错误，并且**它们都不是 `assert`**——测试套件会在 CI 中第二次运行 `-O`，以证明它们仍然会引发错误。
- **支持状态**——`main` 是唯一受支持的状态。存在带有标签的发布版本（`v0.9.0` 是当前版本）；没有回溯策略，也没有 SLA。

**治理和社区。** [GOVERNANCE.md](GOVERNANCE.md) 记录了维护者的权限、发布签名以及 OpenSSF 最佳实践（`projects/17830`）/OSPS 基线证据映射。 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) 采用 Contributor Covenant v2.1。

**闸门。**[SHIP_GATE.md](SHIP_GATE.md) 记录了 A 到 D 闸门的实际状态，其中每一行都经过验证，并附有相应的证据，或者根据其合理性进行了跳过。所有软闸门的标识项都已检查完毕。

## 许可协议

麻省理工学院——请参阅 [LICENSE](LICENSE)。通过此工具使用的任何*模型*的许可协议是另一个问题，相关信息记录在 `docs/license-map.md` 中。
