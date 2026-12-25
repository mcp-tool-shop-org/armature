<p align="center">
  <a href="README.ja.md">日本語</a> | <a href="README.md">English</a> | <a href="README.es.md">Español</a> | <a href="README.fr.md">Français</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.it.md">Italiano</a> | <a href="README.pt-BR.md">Português (BR)</a>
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

# 骨架

**你挡住了镜头。模型拍摄了它。**

**[登录页面和手册 →](https://mcp-tool-shop-org.github.io/armature/)**

一个视频模型可以产生任何渲染器都无法产生的运动、光线和生命。无法判断*屏幕上是谁以及他们站在哪里*。armature 正是为此而设计的：一个规范的角色网格在无头 Blender 中进行设置和动画，渲染结果成为每一帧的**控制序列**，视频模型必须遵守该序列——因此，AI 生成的视频可以呈现一个持续存在的主要角色，并且每一帧都知道该角色的位置和姿势。

**armature 是将图像转换为视频，使用 GLB 文件而不是图像。** 所有空间元素都经过了设计，模型在其之上赋予生命。最终交付的是视频片段——电影、过场动画、角色姿势和动作，以及任何镜头。游戏只是该视频片段的众多用途之一，而不是该工具的限制。

在 Blender 中设置你的角色。渲染控制序列。让视频模型在其之上赋予生命。结构来自你拥有的几何体；生命来自模型；身份是一个命名的、版本化的事物，它存在于提示和参考堆栈中——而不是某个幸运帧的偶然结果。

```mermaid
flowchart LR
  A["GLB + .pmbank"] --> B["60 Hz IK & Zero-Clip"]
  B --> C["Blender Control Passes"]
  C --> D["Gate ROUTE / PAIR"]
  D --> E["Video Model"]
```

## 安装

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
```

可安装的软件包是 **`armature_core`**——包括门控、框架和旋转求解器、镜头规范合同、通道数学和有效负载构建器。它们都以纯 CPython 的形式导入，这使得它们可以在没有 Blender 的情况下进行测试和打包。

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**渲染脚本不是控制台入口点，这是有意的。**
`render_turnaround.py`、`stage_render.py` 及其相关组件在 **Blender 自身的解释器**内部运行——你的 Python 中的控制台脚本无法导入 `bpy`，并且会在第一行失败，因此提供一个这样的脚本是不现实的，因为该软件包无法保证这一点：

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

它们保留在仓库中，其中有效的调用方式是记录的方式。`armature_core.blender_scene` 是导入 `bpy` 的唯一模块；`armature check` 将其报告为 `needs-blender`，而不是缺陷。`check` 说明了你运行的安装的真实情况，而不仅仅是导入的内容：它还会解析函数级别的导入，因此，缺少 OpenCV、Pillow 或 matplotlib 的源代码检出或 `--no-deps` 安装会报告 `needs-cv2` / `needs-PIL` 行，打印 `UNRESOLVED:` 并退出，代码为 1——而之前，在安装时，如果绘图函数无法运行，它会打印“所有模块已解析”。失败的行会打印异常类型和消息；`--json` 在 `module_rows` 下包含相同的行。

npm 包是一个**启动器，而不是一个端口**：在第二种语言中重新实现一个阈值，会导致阈值发生漂移，因此它会转发到包含真实数据的 Python，并拒绝——以响亮、非零的方式，使用唯一可以修复它的命令——而不是代表你安装任何东西。

---

## 状态：该论点在产品级别进行衡量

成立于 **2026-08-10**。完成了 13 个实验，该论点已从*测试中* 变为 **在产品级别进行衡量**：角色在屏幕上跳舞，由其自身的骨架驱动，并且自由地活动；一个手工制作的世界保持到最后一帧，使用了两个种子（E12），并且**身份现在可以在托管的、由人类训练的层级中生存，该层级仅接收手工制作的参考**（E13）——所有这些都由维护者进行判断。创始阶段的审计位于 [docs/audit-first-arc.md](docs/audit-first-arc.md)；自 2026-08-12 以来，其姿态是一个学习型单仓库——实验证明了路径，没有路径可以通过惯性成为规范（[docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)）。

| 领域 | 摘要 |
|---|---|
| 实验 | **E01–E14 已完成**（E05 因基于虚假前提而被撤回）——控制弧线、骨架修复、第一个绘制的镜头、自由路线世界、组合身份锁定和 LoRA 对比测试。 |
| 路线 | **三种已衡量的路线**——**驱动**（已停用，已获得许可）、**自由**（6.0 / uni_pc 基线 + LoRA 杠杆）和**组合**（由 E13 毕业，在规范中披露）。 |
| 支出 | 22 个初始探测，每个探测花费 4 个积分；E08–E12 计量 **0 积分**（GPU 小时计费）；E13 在 424–844 合作伙伴积分中花费；E14 计量 **0 合作伙伴积分**。 |
| 许可地图 | 每个采用的依赖项都包含一个**检索到的许可文档**（未验证 = 否）；第三方层级添加**每个路线的披露**（维护者决定，2026-08-12）。 |
| 支出门控 | **门控 CANON 拒绝付费提交的内容，如果其主题无法与可机器读取的规范进行匹配，并且在创建输出目录之前就会触发。** |
| 测试 | 上次测量的完整套件基线（`v0.6.2`，2026-12-19）：**8631 个通过**（`78` 个跳过，在 `tools/` 中覆盖 `83.01%` 行）；CI 强制执行 Python `3.13` 和 `-O` 上的 `>=80%`。 |
| 状态 | **v0.11.0**（清单目标，等待标签剪切；`v0.10.0` 是最新的 git 标签）——18 个子命令 CLI，针对 59 个 `SURFACE` 模块（`58` CPython + `blender_scene`）。 |

- **实验详情：** 控制弧线（`E01–E06`）、模型修复 + 骨骼审核（`E07`）、**首次渲染的镜头**（`E08`）、干净的基准测试（`E09`）、密集化的驱动（`E10`）、无控制的严重故障（`E11`）、**自由路线的世界**，版本 6.0 / `uni_pc`（`E12`）、**组合路线**的身份锁定（`E13`，已分发，在零花费时停止，修复，重新武装，运行，并在同一日期内关闭；参考基础用于指导模型决策的世界），以及 **LoRA 场景级别**的烘焙测试（`E14`：两种风格 LoRAs 绑定在派生权重上；人物在 `technically_color` 上保持，但在照片级渲染中失败；获胜者获得一个无法解决的已服务文件层和一个信用义务）。
- **路线详情：** **驱动路线**（模型渲染的 AAPose 骨骼 → 动画；在镜头级别验证，暂停，获得许可以取消暂停）、**自由路线**（GLB 编写的起始帧 → 6.0 / `uni_pc` 处的摄像机层；身份保持未锚定，世界保持在两个种子点上，LoRA 场景级别在 E14 中衡量）、**组合路线**（将编写的参考资料导入到托管的身份锁定层中——身份锁定的、模型决策的摄影，世界由参考资料指导；在规范中提供披露说明）。
- **关卡规范详情：** 检查两个方向（提示涵盖规范；提示中的所有内容*都是*规范），将空占位符视为**一个孔，而不是一个缺失**，位于七个有效负载构建器中的每一个内部。 `--no-canon` 针对*具有*规范的主题将被拒绝；每次花费都会打印 `[canon] ARMED: <subject>` 或 `[canon] UNGATED: <subject> — <census row reason>`，并在 `gates.CANON` 中记录结果。
- **测试详情：** `8631` 相比 `8602` 在 `v0.6.0` 处有所提高，添加了 `v0.6.1` `fuzz/` 语料库测试和 `v0.6.2` `verify.py`，跨平台 `curl`，以及前端对等测试。在标记 `v0.11.0` 之前，通过 CI / 串行验证重新衡量后 `v0.6.2` 套件（`external_rig`、`creature_arc`、`rig_audit`、`pose_check`、`grasp`、`mocap_*`、`arachnid_mocap`、`multimorph_mocap`、`wan22_local_driver`、`review_desk` 以及 Sprint 91 碰撞测试）；模型本地资源会明显跳过。
- **状态详情：** 添加了 Sprint 91 零碰撞 GLB 碰撞套件、多变形/多足/人形运动和动作捕捉关卡、本地 Wan 2.2 驱动程序，以及 OpenSSF `#17830` / `80%` CI 覆盖率提升。尚未达到 1.0.0：`filled` 和 `shotdiag.py` 视觉校准仍在进行中。请参阅下文、[CHANGELOG.md](CHANGELOG.md) 和 [docs/tools.md](docs/tools.md)。

### 当前功能（`v0.11.0` 清单目标）

- **碰撞与服装模拟（Sprint 91）：** 所有部件的变形网格 GLB 三角形相交扫描器（`glb_clip_scanner` / `armature clip-scan`，关卡 `CLIP_SCAN`）、纯化的 24 骨骼外套/扣/褶皱悬垂 + `enforce_zero_clip_coat_over_legs`（`garment_sim`），以及 `100%` 刚性护臂/肩甲与 `SO(3)xR^3` HEMA 手腕锥体 IK（`self_collision_ik`）耦合。
- **多形态和多足运动：** 四足/蛇/翼式双足 `.pmbank` 编解码器（`1,280 B` / `1,184 B` / `1,408 B`）、轮廓视频运动学跟踪器、测地双轮廓网格编译器（`FACET-DOGFOOD-04..07`）、60 Hz 硬 IK 多片段合成器 + 变形网格 LBS 审计器（`multimorph_mocap`，关卡 `MULTIMORPH_MOCAP`），以及 8 条腿的多足运动捕捉 + `ARACHNID_PMBANK_v1`（`1,052 B`）+ 6 个关卡的径向爪 IK（`arachnid_mocap`，关卡 `ARACHNID_MOCAP`）。
- **人形动作捕捉、模型审核和烘焙：** 3 摇杆反向足部求解器和前庭眼动头部稳定器（`foot_head_stabilizer`）、关卡 `MOCAP_QUALITY` + 多周期集成 `.pmbank` 蒸馏器（`mocap_quality_gate`）、多后端角色模型分级（`rig_audit`）、LBS FK 变形应力测试（`pose_check`）、封闭形式的五指圆柱形武器抓握（`grasp`、`grasp_gltf`、关卡 `GRASP`）、C2 `SO(3)` 流动 / 60 Hz 多片段 glTF 烘焙 / `1,584 B` Troje `K=8` `.pmbank` 程序化数学（`so3_flow_and_inertializer`、`gltf_multiclip_baker`、`sprint86_pose_compiler`）、混合 UE5 / `SOMA77` 视频提升重定向（`mocap_glb_retarget`、`mocap_retarget`）、外部 GLB 模型导入（`external_rig`），以及 C1 生物/飞船运动弧线（`creature_arc`）。
- **本地工作室工具和工程卫生：** 纯标准库 Split-Expert 本地 Wan 2.2 A14B 驱动程序（`wan22_local_driver`）、localhost MP4 审查工作台，具有同步的 A/B 比较和 `B` 帧书签（`review_desk`）、统一的 7 格式 `.pmbank` 检查器/验证器（`pmbank_inspect` / `armature pmbank`，关卡 `PMBANK`）、跨平台 `curl` + 标准库 `verify.py`、OpenSSF `#17830`、`80%` CI 覆盖率提升、`fuzz/` 语料库，以及 18 个子命令 CLI，针对 59 个 `SURFACE` 模块（`58` CPython + `blender_scene`）。

### 正在衡量的内容（当前弧线）

- **身份一致性**——通过（E08：在整个镜头中，面部特征与双胞胎相似）*并且*未锚定（E11，第一组：在最后一帧，每个特征都没有参考，没有剪辑视觉，没有驱动信号）。维护者的观察是对此的最终判断。
- **相机遵循明确的控制，精确到单个像素**（相机层权重E11，第三组）——并且在没有明确指令的情况下进行调整（E11，第一组）。
- **密度影响信号，而非性能**（E10）——重新采样使步骤平滑了 41%，性能提升了 8.6%；尽管如此，仍然通过视觉判断采用：更高的帧率看起来更好。
- **许可证行不是线路声明**（E11，第二组）——映射的 Apache 模型和从未加载该模型的图表，每次门都为绿色时，都会产生 65 帧的噪声。门对现在存在。
- **场景构图具有种子敏感性**（E10 / E11）——相同的文本重新构成了整个世界，跨越不同的种子。**场景声明需要两个种子才能成为一个属性。**
- **一个构建好的世界得以保留**（E12）——起始帧中的真实房间，在相机层上的两个种子中，一直保留到最后一帧，并且通过字段差异将一个变量属性分配给起始图像。同一层构建了一个预览空场景，该空场景保留了一个空场景（E11，第三组）：世界是构建出来的，然后被保留下来。
- **目录的 6.0 / uni_pc 是相机层的基准**（E12）——继承的 3.5 / euler 前提落到了它自己的层级：在目录设置中，相同的种子，即使失去了一个头部并长出了一只肢体，也能将图像保持到f80。代价是明确的——更强的坚持将**未限定的身份条款**应用于两个种子中的一个，应用于人群；主题范围的提示是提升的杠杆。
- **身份在仅由授权参考提供信息的托管层中得以保留**（E13）——在wan2.7的参考视频中，两只手臂，两个种子，程式化的木制表演者，通过人类训练的模型，以相同的角色呈现，维护者对此进行了观察。在两个会话中进行的三个盲目预测，预计该层会覆盖非人类结构；但没有一个预测是正确的——对这些模型的一种单向悲观情绪现在被记录下来，作为校准原则。
- **参考依据引导模型决定的世界，并在该层上主导种子混沌**（E13）——灰色板产生了灰色的工作室，一段温暖的酒吧片段产生了温暖的内部空间，并且两个种子都一致。机制归因（板材溢出与工作室默认）在四个世代中是公开的；一个属性级声明在两个种子的规则下运行，并在一个设计好的后续步骤中进行。
- **构建的视频到达视频插座**（E13）——没有上传路径用于片段，但 81 个构建的帧在图表中组装在一起（`CreateVideo`），并被接受到参考视频插座中。平台上的每个 VIDEO 类型的输入，原则上都可以从构建的帧中访问。

### 什么不是

- **高速运动的手臂和手。** 仍然在两个种子和两个设置下，在f80处失败（E12）。
该杠杆被重新定义为**首先关注呈现**——腕部和相机布景，来自维护者对 GLB 的诊断（爪子是一种投影伪像，而不是网格损坏）——网格手术作为最后的手段，而不是第一步。
- **摄影世界中的相机声明。** 在所有四个E12片段中，0/81 个地平线检测，表明检测器需要一个该世界没有的缝隙——在提交之前进行注册，从未转换为相机结果。在对真实房间进行任何相机编号读取之前，需要一个**无缝的相机工具**。
- **叙事层**（请参阅 #7）：节拍端点、每个片段的提示、视频时间区域条件、相机嵌入——已采用，在需要时已获得许可，未经测试。

一个否定的答案仍然是一个完全的成功——E11的硬性失败带来了三个门、两个规则，以及下一个工作的确切形状，并且路线图在任何证据出现之前就说明了这一点。

## 这个仓库是如何工作的

- [docs/engineering-rules.md](docs/engineering-rules.md)——代码强制执行的工程规则（许可证门、有限的积分、门是增加而不是断言，以及视觉身份判断）。
- [docs/ROADMAP.md](docs/ROADMAP.md)——整个构建过程，按会话划分，并提前命名了漂移触发器。
- `docs/experiments/`——每个非平凡的更改都作为编号的实验运行：
**先进行规范，然后进行工作 → 报告之后 → 顾问进行最终裁决。**
- `docs/license-map.md`——经过验证的商业用途地图。没有任何内容可以进入流水线，除非检索到许可证文档。

该方法继承自[facet](https://github.com/mcp-tool-shop-org/facet)，在那里它得到了支付：在 facet 的初始会话中，六个继承的声明在几分钟内被证明是错误的，因为每个声明都与可运行的代码相邻。armature 是 facet 的下游——facet 剪切和绘制图形；armature 对其进行布景和表演。

## 如何运行它

`armature_core` 从 PyPI（上面）安装；**实验记录和渲染工具**是这个仓库，克隆并运行——没有服务，没有守护进程。每个工具都直接调用：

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

每个工具，通过其运行方式，以及其自己的单行描述：[docs/tools.md](docs/tools.md)（由所有 80 个顶级工具中的文档字符串生成，2026-12-25；早于 Sprint 86–91 `armature_core` 库模块）。

### 读取一个停止

每个 CPython 工具在完成其任务时输出 **0**，在明确拒绝时输出 **2**（例如，某个门被触发，某个前提条件失败，某个参数被拒绝），在崩溃时输出 **1**。拒绝或崩溃会精确地打印一行，格式为 `<TOOL>_HALT {json}`，其记录包含六个键——`tool`、`outcome`、`gate`、`error`、`message`、`evidence`——其中 `outcome` 是三个句子之一（`HALTED — a gate fired`、`REFUSED — the tool declined to proceed`，`FAILED — an unhandled error `), ` message` 是拒绝的文本，而 `evidence.clause` 是调用者用于分支的机器可读的词；词汇表由测试套件（`tests/test_refusal_clauses.py`）维护）。成功是一种标志，工具通过某种效果获得（`BUILD_PAYLOAD_OK`、`RIG_OK`、`ENCODE_OK`……），而不是仅仅通过退出代码——`blender -b -P` 在脚本的异常传播时输出 0，这就是为什么 Blender 端的工具通过本地处理程序传递相同的停止行，并且五个渲染工具也会在它们未生成的输出旁边写入 `halt.json`。CPython 合同的唯一实现是 `armature_core.parts.run_tool_main`；其文档字符串是规范。记录以严格的 JSON 格式打印，工具自身的文本则保留为文本；如果终端的编码无法显示某个字符，则该行将回退到该字符的 `\uXXXX` 转义，而不是停止打印，并且退出代码也不会受到影响。

三个拒绝类别与 Stage C 阶段（2026-09-06）一起出现，并且在所有地方都具有相同的含义：

- **一个会覆盖先前运行结果的工具**——构建的图表和记录，渲染的帧——拒绝时输出 `output_already_exists` 并命名它们（构建会命名文件和摘要）；`--overwrite` 替换它们，然后成功记录会包含 `out_dir_pre_existed` 和 `overwrote`。位于 Gate CANON 的 `out_dir_not_empty` 下方的唯一构建器拒绝一个非空的 `--out`，并且不接受任何标志。
- **一个等待的工具**——编码、解码、渲染、下载——在等待之前和之后（以及对于可计数的工作项），将小写的进度行打印到标准错误输出，即 `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s`；标准输出仍然只包含一个成功或停止行。每个子进程都包含一个基于工作量的限制，并且达到该限制即表示拒绝（`ffmpeg_exceeded_the_time_bound`、`downloader_exceeded_the_time_bound`），该拒绝会命名磁盘上的部分工作，并且不会重试——在付费路径中，重试会消耗没有补偿的积分。
- **一个在输出目录存在后触发的门**会说明这一点：拒绝会命名该目录，说明它包含部分工作，并且不是结果，并且说明支持的下一步操作。

### 运行测试套件

```bash
# Windows, from the repo root on the repo venv — never the system Python
.venv\Scripts\python.exe -m pytest -q
# Linux / macOS
.venv/bin/python -m pytest -q
```

### 可选的环境变量

| 变量 | 用途 | 默认值/回退值 |
|---|---|---|
| `PYTHONPATH` / `ARMATURE_RECORD_INDEX` | 索引测试导入的同级 `record-index` 工作副本 | 未设置（索引测试按名称跳过） |
| `ARMATURE_BLENDER` | Blender 驱动的测试工具使用的 Blender 可执行文件 | 未设置（Blender 测试会明显跳过） |
| `ARMATURE_GIT` | 打包测试调用的 `git` 可执行文件 | 系统 `git` 在 `PATH` 上 |
| `ARMATURE_FFMPEG` | FFmpeg 用于 `tools/encode_control.py` 和 `wan22_local_driver.py` 的二进制文件覆盖 | 在 `imageio-ffmpeg` 和 `PATH` 之前 |
| `ARMATURE_TWIN_PROMPT_JSON` | 由 `build_animate_payload.identity_clause` 读取的 Facet E33 双提示 JSON | `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json` |
| `ARMATURE_E09_PROVENANCE` | E09 预览 `render_provenance.json` 工具路径 | `outputs/E09/b2-a3-render-lifted/render_provenance.json` |
| `ARMATURE_WARDEN_GLB` | 用于 `tests/test_collision_aware_glb.py` 的已存储的英雄多片段 GLB | 未设置（集成测试跳过） |
| `ARMATURE_CURL_BIN` | 在 `tools/fetch_run.py` 中的本机 `curl` 可执行文件覆盖 | Windows 上为 `curl.exe`，POSIX 上为 `curl` |
| `ARMATURE_PYTHON` | 用于 `npm/bin/armature.mjs` 和 `tools/render_performer.py` 的 Python 可执行文件覆盖 | `<repo>/.venv`，然后是 `sys.executable` |
| `ARMATURE_FONT_DIR` | 在 `tools/sheet_compose.py` 中搜索的、由 `os.pathsep` 分隔的额外字体目录 | 在平台字体目录之前搜索 |
| `ARMATURE_INDEX_DB` | 在 `tools/armature_index.py` 中覆盖的 SQLite 索引路径 | `docs/index/armature.db` |

CI 的确切配方是 `.github/workflows/ci.yml` 中的 `python-tests` 作业；`verify.py`（跨平台）和 `verify.ps1`（Windows PowerShell 7.4+）两次运行相同的测试套件（一次在 `-O` 下），然后构建软件包并将其安装到两个干净的环境中（wheel 和 sdist）。

种子规范的 `ceiling` 块包含绑定数字——`submissions`，每个分支或每个波段的拆分，`counted_in`、`note`。其背后的修正历史记录有一个主页，位于 [specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md)（于 2026-09-06 从八个相同的规范内副本中移动；`specs/*.json` 从 80,321 字节减少到 45,585 字节）。

| 运行时 | 要求 |
|---|---|
| 平台 | 在测试平台（Omen 45L，RTX 5090）上的 Windows 11。在 CI 中，hermetic 测试也在 `ubuntu-latest` 上运行；如果缺少 Blender，则 Blender 依赖的测试会**明显跳过**，而不是静默通过。 |
| Python | `>=3.11,<3.15` 每个包的元数据；CI 运行 `3.11` 和 `3.13`，测试平台 venv 运行 `3.14`。运行时依赖项通过 `pip install armature-studio` 安装；开发/测试工具通过 `pip install -e ".[dev]"` 安装。 |
| Blender | 5.2，仅限无头模式。一个实时的 GUI 会话会生成没有记录参数的工件，并且一个无法重现其输出的配方就不是一个配方。 |
| 节点 | 在 CI 中，测试 `armature` 启动器（`npm/`）在 18 和 22 上；在 `site/` 下的站点在 22 上构建。 |
| 生成 | 在 Comfy Cloud 上运行，并由操作员提交；渲染和测量在本地运行。 |

- **Python 依赖项：** `pip install armature-studio` 安装 `numpy`、`opencv-python-headless`、`Pillow`、`matplotlib`、`scipy` 和 `pygltflib`——代码实际导入的运行时依赖项（自 wave-3 健康检查通过以来声明；以前的干净安装会导入 `armature_core` 并在其第一次绘制调用时失败）。
- **开发附加项（`pip install -e ".[dev]"`）：** 添加 `pytest`，固定 `opencv-python-headless==5.0.0.93` 和 `matplotlib==3.11.2` 用于字节稳定的姿势栅格测试，`build>=1.5,<2`、`requests>=2.32,<3`、`coverage>=7.6,<8`、`pip-audit>=2.7,<3` 和 `setuptools>=83.0.0,<85`。

许多工具和文档中都嵌入了绝对的测试平台路径——它们不是秘密，但这意味着大多数工具在不进行修改的情况下无法在另一台机器上运行。

## 塑造此处所有内容的基本规则

**永远不允许使用非商业模型，包括在实验中。** CC-BY-NC，禁止使用仅限研究和仅限学术用途的许可证。如果基于禁止的模型得出结论，则该结论必须被丢弃，因此它永远不会开始。

**指标是诊断工具；由维护者进行判断。** 屏幕上显示的图像是否与原始角色相同，这是否符合设定，以及是否有任何指标能够准确地反映这一点。每次生成实验都会在引用任何数据之前，先**构建一个“控制 | 输出 | 参考 | 来源”表格。**

**云端积分在使用前是有限制的。** 已使用的积分无法撤销，因此每个规范都会提前说明每个分支的上限。

**路由会显示与其一同运行的内容**（由维护者决定，2026-08-12）。任何通过第三方层级的路由都会记录其提供商的数据使用和训练策略、其人工智能内容披露义务以及其水印策略，这些都基于许可地图中获取的文档。完全本地化的路由会声明没有任何数据会离开系统。如果某个路由缺少其披露说明，则该路由不完整——第一个应用程序使用 E13 的规范。

## 信任和威胁模型

完整的策略是 [SECURITY.md](SECURITY.md)，它会根据整个代码库进行评估，而不是简单地进行声明。
简要说明：

- **涉及的数据**——本地磁盘上的网格、渲染、视频、图像和 JSON 文件，以及您在命令行中传递的路径，以及 `docs/index/armature.db`，一个从该仓库自身的 Markdown 文件中*派生*出来的 SQLite 索引。规范资产会以只读方式从同级代码库中读取，并且不会写入。
- **不涉及的数据**——此仓库中没有任何类型的凭据：没有存储在已跟踪文件中，并且对每个已跟踪文件进行扫描，以查找带有提供商前缀的密钥、令牌、私钥块和内联密钥赋值，结果都为零。当您明确调用实时上传/提交功能（`build_uploads_payload.py` / `build_submit_payload.py --live`）时，您的 `COMFY_CLOUD_API_KEY` 会从环境中读取，并通过 stdin 传递给 `curl -K -`（在 Windows 上为 `curl.exe`，在 POSIX 上为 `curl`），并且不会写入磁盘。**不收集或发送任何遥测数据、分析数据或使用量统计数据**；因为没有任何内容需要选择退出，所以不需要提供选择退出的选项。
- **网络出口**——在 `tools/` 中的任何位置都没有导入任何第三方网络库（`tests/test_packaging.py:34` 包含一个仅用于元数据的例外情况，即 `import requests.utils` 用于 `NETRC_FILES`，并且没有进行任何网络调用）。四个云端路由工具会在调用时（`fetch_run.py`、`fetch_t2v_run.py`、`build_uploads_payload.py` 和 `build_submit_payload.py --live`）通过 HTTPS 连接到本地 `curl`（在 Windows 上为 `curl.exe`，在 POSIX 上为 `curl`）。`build_routes_payload.py` 会委托给这些工具，而不会使用单独的网络路径。
两个可选的本地工作室模块（`review_desk.py` 和 `wan22_local_driver.py`）默认情况下会使用 Python 标准库 HTTP，并且在操作员明确调用时，该模块会绑定到 `127.0.0.1`。
除此之外，没有任何内容会进行网络调用。
- **权限**——普通用户权限。无需提升权限、无需安装服务、无需写入注册表或系统设置。
- **明确披露，而不是声称不存在的潜在问题**——文件操作不会进行沙箱隔离；工具会写入其参数所指示的位置。意外错误会打印原始回溯信息。有意的拒绝不会发生：每个网关都会引发一个带有触发它的度量的类型化错误，并且**其中没有一个是 `assert`**——该套件会在 CI 中第二次运行 `-O`，以证明它们仍然会引发错误。
- **支持状态**——`main` 是唯一受支持的状态。存在带有标签的发布版本（`v0.11.0` 是当前的清单目标，等待发布标签；`v0.10.0` 是最新的已发布 Git 标签）；没有回溯策略，也没有 SLA。

**治理与社区。** [GOVERNANCE.md](GOVERNANCE.md) 记录了维护者的权限、发布签名以及 OpenSSF 最佳实践（`projects/17830`）/ OSPS 基线证据图。
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) 采用贡献者公约 v2.1。

**发布门控。** [SHIP_GATE.md](SHIP_GATE.md) 包含实际存在的 A–D 门控，每一行要么都已检查并附带了证据，要么都已跳过并附带了说明。所有软门控标识项都已检查。

## 许可证

MIT——请参阅 [LICENSE](LICENSE)。通过此工具使用的任何*模型*的许可证都是一个单独的问题，并在 `docs/license-map.md` 中进行跟踪。
