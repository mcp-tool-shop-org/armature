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

**[登陆页面和手册 →](https://mcp-tool-shop-org.github.io/armature/)**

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
armature review --help
armature arachnid --help
armature mocap-gate --help
armature wan22 --help
```

可安装的软件包是 **`armature_core`**——包括关卡、框架和回转求解器、镜头规范协议、通道数学和有效负载生成器。它们都以纯 CPython 导入，这使得它们可以在没有 Blender 的情况下进行测试和打包。

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**渲染脚本不是控制台入口点，这是有意的。**
`render_turnaround.py`、`stage_render.py` 及其相关模块在 **Blender 自身的解释器**中运行——你的 Python 中的控制台脚本无法导入 `bpy`，并且会在第一行失败，因此提供一个这样的脚本将违背软件包的承诺：

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

它们保留在仓库中，其中有效的调用方式是记录的方式。`armature_core.blender_scene` 是导入 `bpy` 的唯一模块；`armature check` 将其报告为 `needs-blender`，而不是作为缺陷。`check` 说明了你运行的安装的真实情况，而不仅仅是导入的内容：它还会解析函数级别的导入，因此从源代码检出或缺少 OpenCV、Pillow 或 matplotlib 的 `--no-deps` 安装会报告 `needs-cv2` / `needs-PIL` 行，打印 `UNRESOLVED:` 并退出，代码为 1——而之前，在安装过程中，如果绘图函数无法运行，它会打印“所有模块已解析”。失败的行会打印异常类型和消息；`--json` 在 `module_rows` 下包含相同的行。

npm 包是一个**启动器，而不是一个端口**：在第二种语言中重新实现一个阈值，会导致阈值发生漂移，因此它会转发到包含真实数据的 Python，并拒绝——以响亮、非零的方式，并使用唯一可以修复它的命令——而不是代表你安装任何东西。

---

## 状态：该论点在产品级别进行衡量

成立于 **2026-08-10**。完成了 13 个实验，该论点已从*测试中*发展到**在产品级别进行衡量**：角色在屏幕上跳舞，由其自身的骨架驱动，并且自由地活动；一个手工制作的世界在最后一帧保持不变，使用了两个种子（E12），并且**身份现在可以在托管的、由人类训练的层级中生存，该层级仅接收人工创作的参考**（E13）——所有这些都由维护者进行判断。创始阶段的审计位于 [docs/audit-first-arc.md](docs/audit-first-arc.md)；自 2026-08-12 以来，其姿态是一个学习型单仓库——实验证明了路径，没有路径可以通过惯性成为规范（[docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)）。

| | |
|---|---|
| 实验 | **E01–E14 已关闭**（E05 因虚假前提而被撤回）——控制阶段（E01–E06）·骨架修复 + 骨骼批准（E07）·**第一个绘制的镜头**（E08）·干净链基线（E09）·密集化驱动采用（E10）·无控制路线，三个阶段导致明确的失败（E11）·**自由路线获得了一个世界**，以及 6.0 / uni_pc 基线（E12）·**组合路线回答了其问题**（E13——已发布，在零花费下停止，由支持阶段修复、重新武装、运行并在一天的范围内关闭；身份在维护者的眼中保持不变；参考基础引导模型决策的世界）·**LoRA 场景杠杆定价**（E14——烘焙测试：两种风格 LoRAs 都绑定在导数权重上；角色在 `technically_color` 上保持不变，但在照片级配对上失败；获胜者拥有一个无法解析的已服务文件层级和一个信用义务，两者都已记录） |
| 路线 | **三个，已衡量**——**驱动路线**（渲染骨架 AAPose 坚持 → 动画；在镜头级别证明，已暂停，并且已清除许可以供重新使用）·**自由路线**（GLB 创作的起始帧 → 6.0 / uni_pc 基线上的相机层级；身份保持未锚定，一个手工制作的世界在两个种子上保持不变，并且 LoRA 场景杠杆被实时衡量——E14）·**组合路线**（人工创作的参考进入托管的身份锁定层级——由 E13 毕业：身份锁定、模型决策的电影制作，世界由参考所携带的内容引导；其规范中包含披露说明） |
| 花费 | 创始阶段的 22 个探测，每个探测花费 4 个积分；E08–E12 阶段的实验花费**0 积分**（GPU 小时计费），在每个实验的上限内；**E13 的四个版本是仓库中第一个合作伙伴积分花费，在他们事先声明的 424–844 范围内**；E14 的两个版本花费**0 个合作伙伴积分**，达到两个版本的上限。 |
| 许可地图 | 每个采用的依赖项都包含一个**检索到的许可文档**；未验证的内容被视为“无”；通过第三方层级的路线还包含**每个路线的披露**（维护者的决定，2026-08-12）；该关卡声明的目的在于发布工作室的艺术作品。 |
| 花费关卡 | **Gate CANON** 拒绝接受无法与机器可读的规范对应的主题的付费提交——表面是行，空占位符是**一个孔，而不是一个缺失**，并且会检查两个方向（提示涵盖了规范；提示中的所有内容*都是*规范）。它会在创建输出目录**之前**，在七个有效负载构建器中的每一个内部执行，因为这个仓库负责的不可逆步骤是写入有效负载。逃避机制是基于统计数据的：在*具有*规范的主题上，`--no-canon`会被拒绝，而不是接受——并且自从第一次健康检查通过后，它在**每次使用时都会发出强烈信号**：每个构建器都会打印`[canon] ARMED: <subject>`，并且在统计数据逃避时打印`[canon] UNGATED: <subject> — <the census row's reason>`，因此构建日志会将已批准的孔与规范从未被写入的主题区分开；并记录结果在`gates.CANON`中，因此不会有任何记录无法回答规范是否已激活或逃避的问题。 |
| 测试 | **8631：通过测试**（`78` 已跳过，在 `tools/` 中覆盖 `83.01%` 行代码；相比于在 `v0.6.0` 时为 `8602`，新增了 `v0.6.1` `fuzz/` 语料库测试以及 `v0.6.2` `verify.py` 跨平台 `curl` 测试和前端一致性测试），在 `-O` 下结果相同；CI 强制执行 Python `3.13` 的 `>=80%` 行代码覆盖率，并跳过本地测试所需的资源。 |
| 状态 | **v0.10.0** — 类人三摇轴逆向足部求解器与前庭眼反射头部稳定（`foot_head_stabilizer`）、Gate `MOCAP_QUALITY` + 多周期集成 `.pmbank` 蒸馏器（`mocap_quality_gate`）、纯标准库 Split-Expert 本地 Wan 2.2 A14B 驱动器（`wan22_local_driver`）、8 足蛛形纲动捕 + `ARACHNID_PMBANK_v1`（`1,052 B`）+ 6 关卡径向爪部 IK（`arachnid_mocap`、Gate `ARACHNID_MOCAP`）、本地 MP4 审阅台（`review_desk`）、多后端角色骨骼评级（`rig_audit`）、LBS FK 形变压力测试（`pose_check`）、闭式五指圆柱武器抓握（`grasp`、`grasp_gltf`、Gate `GRASP`）、C2 `SO(3)` 流 / 60 Hz 多片段 glTF 烘焙 / `1,584 B` Troje `K=8` `.pmbank` 程序化数学（`so3_flow_and_inertializer`、`gltf_multiclip_baker`、`sprint86_pose_compiler`）、混合 UE5 / `SOMA77` 视频提取重定向（`mocap_glb_retarget`、`mocap_retarget`）、外部 GLB 骨骼导入（`external_rig`）、C1 生物/船舰运动弧（`creature_arc`）、跨平台 `curl` + 标准库 `verify.py`、OpenSSF `#17830`、`80%` CI 覆盖率门限、`fuzz/` 语料库，以及覆盖 54 个 `SURFACE` 模块的 15 子命令 CLI。尚未达到 1.0.0：`filled` 与 `shotdiag.py` 视觉标定仍处于开放状态。 |

### 正在测量的内容（当前阶段）

- **身份保持**——由驱动（E08：在整个镜头中，面部看起来像双胞胎）*并且*
未锚定（E11 第一波：每个特征都保留到最后一帧，没有参考，没有剪辑视觉，
没有驱动信号）。维护者的视角是对这两者的最终裁决。
- **相机遵循明确的控制，精确到单个像素**，作用于相机层权重（E11 第三波）——
并且在没有明确指令的情况下进行推入（E11 第一波）。
- **密度影响信号，而不是性能**（E10）——重采样使步骤平滑了 41%，
性能提高了 8.6%；尽管如此，仍然通过视觉判断采用：更高的帧率看起来更好。
- **许可证行不是布线声明**（E11 第二波）——一个映射的 Apache 模型和一个从未加载它的图，在每个门都为绿色时，产生了 65 帧的噪声。Gate PAIR 现在存在。
- **场景构成是基于种子的**（E10 / E11）——相同的文本重新构成了整个世界。**场景声明需要两个种子才能成为一个属性。**
- **一个连贯的世界是存在的**（E12）——起始帧中的真实房间在两个种子上，在相机层上，一直存在到最后一帧，并且通过字段差异将其归因于起始图像。
在相同的层中，一个先前存在的空虚世界保持了空虚（E11 第三波）：世界是创作出来的，然后被保留。
- **目录的 6.0 / uni_pc 是相机层的基线**（E12）——继承的
3.5 / euler 前提落到了它自己的层级：在目录设置下，相同的种子，原本会失去一个头部并长出一个肢体，现在可以保持人物到 f80。代价是已知的——更强的附着力将**未限定的身份条款**推到了一个种子上的观众身上；主题范围的提示是推广的杠杆。
- **身份在仅由授权参考喂养的层中得以保留**（E13）——在 wan2.7 的参考视频中，双臂，两个种子，风格化的木制表演者通过人类训练的模型，以维护者看来是相同的人物。在两个会话中，进行了三次盲预测，预计该层会覆盖非人类结构；但没有一个预测是正确的——现在将对这些模型的一种单向悲观情绪记录下来，作为校准原则。
- **参考点引导模型决策的世界，并在该层上主导种子混沌**（E13）——灰色板产生了灰色的工作室，一个温暖的酒吧片段产生了温暖的内部，并且两个种子上的手臂都一致。机制归因（板材溢出与工作室默认值）在四个世代中是公开的；属性级声明在设计后的后续步骤中，遵循两个种子的规则。
- **构建的 VIDEO 达到 VIDEO 插座**（E13）——没有上传路径用于片段，但
81 个授权的帧在图中组装（`CreateVideo`），并被接受到参考视频插座。原则上，平台上的每个 VIDEO 类型的输入都可以从授权的帧中访问。

### 不测量的内容

- **高速运动的臂部和手部。** 仍然在两个种子和两种设置下，在 f80 上失败（E12）。
杠杆被重新限定为**首先关注呈现**——腕部和相机布景，来自维护者对 GLB 的诊断（爪子是投影伪像，而不是网格损坏），
网格手术作为最后的手段，而不是第一步。
- **摄影世界的相机声明。** 在所有四个 E12 片段中，0/81 个水平线检测，表明检测器需要一个这个世界没有的缝隙——在提交之前已注册为盲点，从未转换为相机结果。在读取真实房间中的任何相机编号之前，需要一个**无缝的相机仪器**。
- **叙事层**（请参阅 #7）：节拍端点、每片段的提示、视频时间区域条件、相机嵌入——已采用，在需要时已获得许可，但尚未进行测试。

一个否定的答案在这里仍然是完全的成功——E11的强制失败促成了三个关卡、两项规则，
以及下一个作品的确切形式，并且路线图在任何证据出现之前就说明了这一点。

## 这个仓库的工作方式

- [docs/engineering-rules.md](docs/engineering-rules.md)——代码强制执行的工程规则（许可证关卡、
有限的配额、触发而不是断言的关卡，以及视觉身份判断）。
- [docs/ROADMAP.md](docs/ROADMAP.md)——整个构建过程，按会话划分，并提前命名了
触发点。
- `docs/experiments/`——每个非平凡的更改都作为编号的实验运行：
**先进行规范，然后进行工作→之后进行报告→最后由顾问做出裁决。**
- `docs/license-map.md`——经过验证的商业用途地图。如果没有检索到的许可证文档，任何内容都不能进入流水线。

该方法继承自[facet](https://github.com/mcp-tool-shop-org/facet)，在那里它得到了应用：在facet的初始
会话中，六个继承的声明在几分钟内被证明是错误的，因为每个声明都与可运行的
代码相邻。armature是facet的下游——facet切割并绘制图形；armature进行分阶段处理并
执行。

## 运行它

`armature_core`从PyPI（上面）安装；**实验记录和渲染工具**是这个仓库，克隆并运行——没有服务，没有守护进程。每个工具都直接调用：

```
python tools/<name>.py --help                       # the 58 CPython instruments: measurement, sheets, payload builders
blender -b -P tools/<name>.py -- <args>             # the 22 Blender-reaching instruments (stage_render, the rig_* tools, the
                                                    # 3D renderers): headless only; `python tools/<name>.py` on the 21 `bpy`
                                                    # scripts fails with `No module named 'bpy'`
python verify.py                                    # cross-platform (Linux/macOS/Windows): tests, -O leg, package clean rooms, site build
pwsh -NoProfile -File .\verify.ps1                  # Windows PowerShell 7.4+ equivalent
```

每个工具，通过其运行方式，都有其自己的一行描述：[docs/tools.md](docs/tools.md)
（从所有80个工具的文档字符串中生成，2026-12-04）。

### 读取停止信号

每个CPython工具在完成其任务时退出代码**0**，在明确拒绝时（触发了一个关卡，一个前提失败，一个参数被拒绝）退出代码**2**，在崩溃时退出代码**1**。拒绝或崩溃会精确地打印一行，格式为`<TOOL>_HALT {json}`，其记录包含六个键——`tool`、`outcome`、`gate`、`error`、`message`、`evidence`——
其中`outcome`是三个句子之一（`HALTED — a gate fired`、`REFUSED — the tool declined to proceed`、`FAILED — an
unhandled error`), `message`是拒绝的文本，
并且`evidence.clause`是调用者可以根据其进行分支的机器可读的词；该词汇表由套件（`tests/test_refusal_clauses.py`）保存。成功是一种工具通过某种效果（`BUILD_PAYLOAD_OK`、`RIG_OK`、
`ENCODE_OK`、……）获得的信号，而不是单独的退出代码——`blender -b -P`在脚本的异常传播时退出代码为0，这就是为什么Blender端的工具将相同的停止信号通过本地处理程序传递，并且五个构件工具也会在它们没有生成的输出旁边写入一个`halt.json`。CPython合同的唯一实现是
`armature_core.parts.run_tool_main`；其文档字符串是规范。记录以严格的JSON格式打印，工具自身的散文保持为散文；如果终端的编码无法承载某个字符，则该行将回退到该字符的`\uXXXX`转义，而不是停止打印，并且退出代码也不会受到影响。

三个拒绝类别与Stage C阶段（2026-09-06）一起出现，并且在所有地方都读取相同的内容：

- **一个工具会覆盖先前运行的工件**——构建的图表和记录、渲染的帧——拒绝
并使用条款`output_already_exists`命名它们（构建命名两个文件和两个摘要）；`--overwrite`
替换它们，然后成功记录会包含`out_dir_pre_existed`和`overwrote`。唯一一个位于Gate CANON的`out_dir_not_empty`下方的构建器，拒绝一个非空的`--out`，提前一个关卡，并且不接受任何标志。
- **一个等待的工具**——编码、解码、渲染、下载——在等待之前和之后（以及在工作
可以计数的情况下，每个项目）将小写进度行打印到标准错误输出，
`<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`；标准输出仍然只包含一个成功或停止信号。每个子进程都具有一个从工作派生的限制，并且达到该限制即为按名称拒绝（`ffmpeg_exceeded_the_time_bound`、
`downloader_exceeded_the_time_bound`），该拒绝命名磁盘上的部分工作，并且不会重试——在付费路径中，重试会消耗没有补偿的配额。
- **一个在输出目录存在后触发的关卡**会说明这一点：拒绝会命名该目录，说明它包含
部分工作，而不是结果，并说明支持的下一步。

### 运行套件

```
.venv\Scripts\python.exe -m pytest -q                           # from the repo root, on the repo venv — never the system Python
```

六个可选的环境变量：`PYTHONPATH=<repo>/../record-index`（或`ARMATURE_RECORD_INDEX`，索引测试导入的同级工作副本；如果没有，这些测试将按名称跳过），`ARMATURE_BLENDER`（Blender 可执行文件，Blender 测试框架运行该文件；如果没有，或者未在此环境中运行，这些测试将明显跳过），`ARMATURE_GIT`（打包测试调用的 Git），`ARMATURE_FFMPEG`（在`tools/encode_control.py`中，在`imageio-ffmpeg`和`PATH`之前覆盖FFmpeg的二进制解析），`ARMATURE_TWIN_PROMPT_JSON`（指向 facet 的E33双提示 JSON 文件的路径，由`build_animate_payload.identity_clause`读取；默认为`<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json`），以及`ARMATURE_E09_PROVENANCE`（指向E09预览`render_provenance.json`测试框架的路径；默认为`outputs/E09/b2-a3-render-lifted/render_provenance.json`）。CI 的确切配置是`.github/workflows/ci.yml`中的`python-tests`任务；`verify.ps1`会运行相同的测试套件两次（一次在`-O`下），然后构建软件包并将其安装到两个干净的环境中（wheel 和 sdist）。

种子规范的`ceiling`块包含绑定数字——`submissions`，每个臂或每个波段的分割，
`counted_in`、`note`。其背后的修正历史只有一个来源，位于
[specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md)（于2026-09-06从八个相同的
规范内副本中移动；`specs/*.json`从80,321字节减少到45,585字节）。

| | |
|---|---|
| 平台 | 构件上的Windows 11（Omen 45L，RTX 5090）。hermetic测试也在CI中的`ubuntu-latest`上运行；Blender依赖的测试在Blender不存在时会**明显跳过**，而不是静默地通过。 |
| Python | `>=3.11,<3.15`，如包中所述；CI运行3.11和3.13，构件venv运行3.14。`pip install armature-studio`安装`numpy`、`opencv-python-headless`、`Pillow`、`matplotlib`、`scipy`和`pygltflib`——代码实际导入的运行时依赖项（自wave-3健康检查通过以来声明；以前的干净安装会导入`armature_core`，然后在第一次绘制调用时失败）。pytest是唯一的仅测试依赖项；CI将opencv固定到构件的版本，因为姿势栅格测试断言字节稳定的栅格化。 |
| Blender | 5.2，仅限无头模式。一个活动的GUI会话会产生没有记录参数的工件，并且一个不能重现其输出的配方就不是一个配方。 |
| Node | `armature` 启动器（`npm/`）在 CI 中于 18 日和 22 日进行测试；位于 `site/` 的站点于 22 日进行构建。 |
| 生成 | 在 Comfy Cloud 上运行，并由操作员提交；渲染和测量在本地运行。 |

许多工具和文档中都包含绝对的设备路径——它们不是秘密，但这意味着大多数工具在另一台机器上无法直接运行。

## 塑造此处一切的既定规则

**绝对禁止任何非商业模型，包括在实验中使用。** CC-BY-NC、仅限研究和仅限学术的许可被完全禁止。如果基于被禁止的模型得出的结论，则该结论必须被抛弃，因此它永远不会开始。

**指标是诊断工具；维护者进行判断。** 屏幕上显示的图像是否为同一角色，才是关键，没有任何指标可以近似地表示这一点。每个生成实验都会在引用任何数字之前，构建一个 **控制 | 输出 | 参考 | 来源** 表格。

**云端积分在使用前是有限制的。** 已使用的积分无法撤销，因此每个规范都提前说明了每个分支的上限。

**路由会显示与其一起运行的内容**（维护者的决定，2026-08-12）。通过第三方层级的任何路由都会记录其提供商的数据使用和训练策略、其 AI 内容披露义务以及其水印策略，这些都基于许可地图中获取的文档。完全本地的路由会说明没有任何内容会离开设备。如果缺少披露说明的路由是不完整的——第一次应用程序会使用 E13 的规范。

## 信任和威胁模型

完整的策略是 [SECURITY.md](SECURITY.md)，它会根据整个代码库进行衡量，而不是简单地声明。
简要说明：

- **涉及的数据**——本地磁盘上的网格、渲染、视频、图像和 JSON 文件，位于您在命令行中指定的路径中，以及`docs/index/armature.db`，这是一个从该仓库自身的 Markdown 文件中*派生*出的SQLite索引。标准资源以只读方式从同级目录读取，绝不会写入。
- **不涉及的数据**——此仓库中不存储任何类型的凭据：没有凭据存储在跟踪的文件中，并且对每个跟踪的文件进行扫描，以查找带有提供商前缀的密钥、令牌、私钥块和内联密钥赋值，结果均为零。当您明确调用实时上传/提交功能（`build_uploads_payload.py` / `build_submit_payload.py --live`）时，您的`COMFY_CLOUD_API_KEY`将从环境中读取，并通过标准输入（stdin）传递给`curl -K -`（在 Windows 上为`curl.exe`，在 POSIX 上为`curl`），绝不会通过命令行参数（argv）传递，也不会写入磁盘。**不收集或发送任何遥测数据、分析数据或使用情况统计数据**；由于没有任何内容需要选择退出，因此无需提供选择退出的选项。
- **网络流量**——在`tools/`或`tests/`的任何位置都没有导入任何第三方网络库。四个云路由工具仅在调用时（`fetch_run.py`、`fetch_t2v_run.py`、`build_uploads_payload.py`和`build_submit_payload.py --live`）才会通过 HTTPS 调用本地`curl`（在 Windows 上为`curl.exe`，在 POSIX 上为`curl`）。`build_routes_payload.py`会将任务委托给这些工具，而无需单独的网络路径。两个可选的本地工作室模块（`review_desk.py`和`wan22_local_driver.py`）默认情况下使用 Python 标准库 HTTP，并绑定到`127.0.0.1`，仅当操作员明确调用时才会使用。除此之外，没有任何内容会发起网络调用。
- **权限**——普通用户权限。无需提升权限、无需安装服务、无需写入注册表或系统设置。
- **明确说明的潜在风险，而不是试图掩盖**——文件操作没有进行沙箱隔离；工具会将数据写入其参数指定的任何位置。意外的错误会打印原始的回溯信息。明确的拒绝操作不会打印信息：每个检查点都会引发一个带有触发该检查点信息的类型化错误，并且**其中没有一个是`assert`**——该套件会在 CI 中第二次运行于`-O`环境下，以证明它们仍然会引发错误。
- **支持状态**——`main`是唯一受支持的状态。存在带有标签的发布版本（`v0.10.0`是当前版本）；没有回溯策略，也没有 SLA。

**治理和社区。** [GOVERNANCE.md](GOVERNANCE.md) 记录了维护者的权限、发布签名以及 OpenSSF 最佳实践（`projects/17830`）/ OSPS 基线证据图。 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) 采用 Contributor Covenant v2.1。

**发布门。** [SHIP_GATE.md](SHIP_GATE.md) 包含实际存在的 A–D 严格门槛，每一行都经过检查，并附带其证据，或者根据其优点进行跳过。所有软门槛标识项都经过检查。

## 许可证

MIT——请参阅 [LICENSE](LICENSE)。通过此工具使用的任何 *模型* 的许可证都是一个单独的问题，并在 `docs/license-map.md` 中进行跟踪。
