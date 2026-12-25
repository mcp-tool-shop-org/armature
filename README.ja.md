<p align="center">
  <a href="README.md">English</a> | <a href="README.zh.md">中文</a> | <a href="README.es.md">Español</a> | <a href="README.fr.md">Français</a> | <a href="README.hi.md">हिन्दी</a> | <a href="README.it.md">Italiano</a> | <a href="README.pt-BR.md">Português (BR)</a>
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

# アームチュア

**あなたはショットをブロックします。モデルがそれを撮影します。**

**[ランディングページとハンドブック →](https://mcp-tool-shop-org.github.io/armature/)**

ビデオモデルは、どのレンダラーも再現できないモーション、光、生命を生み出すことができます。画面に誰がいて、どこに立っているのかを区別することはできません。アームチュアはまさにそれを提供します。標準的なキャラクターメッシュをヘッドレスBlenderで配置し、アニメーションを作成し、レンダリングをフレームごとの**制御シーケンス**にすることで、ビデオモデルが従う必要があります。これにより、AIによって生成されたビデオは、すべてのフレームで位置とポーズがわかっている、一貫した主要キャラクターを表示できます。

**アームチュアは、画像ではなくGLBを使用してビデオを作成するものです。** すべての空間的な要素は作成され、モデルがその上に生命を吹き込みます。最終的な成果物は、映像です。映画、カットシーン、キャラクターのポーズと動き、あらゆるショットです。ゲームは、その映像の消費者の一つであり、ツールの境界ではありません。

Blenderでキャラクターを配置します。制御シーケンスをレンダリングします。ビデオモデルがその上に生命を吹き込ませます。構造は、あなたが所有するジオメトリから生まれます。生命はモデルから生まれます。アイデンティティは、プロンプトと参照スタックに格納された、名前付きでバージョン管理されたものです。偶然の幸運なフレームによって生まれるものではありません。

```mermaid
flowchart LR
  A["GLB + .pmbank"] --> B["60 Hz IK & Zero-Clip"]
  B --> C["Blender Control Passes"]
  C --> D["Gate ROUTE / PAIR"]
  D --> E["Video Model"]
```

## インストール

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

インストール可能なパッケージは**`armature_core`**です。ゲート、フレーミング、ターンアラウンドソルバー、ショット仕様契約、チャンネル数学、ペイロードビルダーが含まれます。これらはすべて、プレーンなCPythonの下にインポートされます。これにより、Blenderが存在しなくても、テストおよびパッケージ化できます。

```python
from armature_core import turnaround, framing

plan = turnaround.projection_plan(ortho=True, ortho_scale=1.1235359256161628)
```

**レンダリングスクリプトは、コンソールエントリポイントではありません。これは意図的なものです。**
`render_turnaround.py`、`stage_render.py`、およびそれらの関連モジュールは、**Blender自身のインタープリター**内で実行されます。Pythonのコンソールスクリプトでは、`bpy`をインポートすることはできず、最初の行でエラーが発生します。したがって、それを配布することは、パッケージが守ることができない約束になります。

```bash
blender -b -P tools/render_turnaround.py -- --glb subject.glb --out renders --ortho
```

それらはここにリポジトリに残り、ここで動作する呼び出しは、記述されたものです。`armature_core.blender_scene`は、`bpy`をインポートする単一のモジュールです。`armature check`は、それを欠陥としてではなく、`needs-blender`として報告します。`check`は、インストール時に実行されたものについて、単にインポートされたものだけでなく、真実を記述します。また、関数ローカルのインポートも解決するため、ソースのチェックアウトや、OpenCV、Pillow、またはmatplotlibが欠落している`--no-deps`インストールでは、`needs-cv2` / `needs-PIL`行が報告され、`UNRESOLVED:`が出力され、1で終了します。以前は、描画関数が実行できないインストールで、「すべてのモジュールが解決されました」と出力していました。失敗した行は、例外のタイプとメッセージを出力します。`--json`は、`module_rows`の下で同じ行を持ちます。

npmパッケージは、**移植ではなく、ランチャーです。** 2番目の言語で閾値を再実装すると、閾値がずれる可能性があります。そのため、真実を保持するPythonに転送し、拒否します。これは、あなたの代わりに何かをインストールするのではなく、大きな音で、ゼロ以外の値で、それを修正する唯一のコマンドで拒否します。

---

## 状態：仮説は製品レベルで測定されます

**2026年8月10日に設立。** 13件の実験が終了し、仮説は*テスト中*から**製品レベルで測定**へと移行しました。キャラクターが自身のリグから駆動され、自由に画面上で踊り、手作りの世界が最後のフレームまで2つのシード（E12）で維持され、**アイデンティティは、作成された参照のみを供給された、ホストされ、人間がトレーニングした階層で生き残ります**（E13）。すべては、メンテナンス担当者の目で判断されます。設立時の監査は[docs/audit-first-arc.md](docs/audit-first-arc.md)にあります。2026年8月12日以降の姿勢は、学習型のモノリポジトリです。実験はパスを証明し、慣性によってカノンが決定されることはありません（[docs/engineering-rules.md#scope-and-posture](docs/engineering-rules.md#scope-and-posture)）。

| 領域 | 概要 |
|---|---|
| 実験 | **E01–E14が終了**（E05は、誤った前提に基づいて却下されました）。制御アーク、リグの修復、最初のレンダリングされたショット、自由経路の世界、合成されたアイデンティティロック、およびLoRAのベイクオフ。 |
| 経路 | **3つの測定された経路** — **駆動**（保留、ライセンスクリア）、**自由**（6.0 / uni_pcベースライン + LoRAレバー）、および**合成**（E13によって卒業し、仕様で開示）。 |
| 費用 | 22件の初期プローブ、それぞれ4クレジット。E08–E12は、**0クレジット**（GPU時間課金）で測定されました。E13は、424〜844のパートナークレジット内で使用されました。E14は、**0パートナークレジット**で測定されました。 |
| ライセンスマップ | 採用されたすべての依存関係には、**取得されたライセンスドキュメント**（検証されていない = いいえ）が付属しています。サードパーティの階層には、**経路ごとの開示**（メンテナンス担当者の決定、2026年8月12日）が追加されます。 |
| 費用ゲート | **ゲートCANONは、その対象を機械可読なカノンと照合できない有料の送信を拒否し、**出力ディレクトリが作成される前に**実行されます。 |
| テスト | 最後に測定された完全なスイートベースライン（`v0.6.2`、2026年12月19日）：**8631個が合格**（`78`個がスキップ、`tools/`個にわたる`83.01%`行のコードカバレッジ）。CIは、Python `3.13`と`-O`のパリティで`>=80%`を強制します。 |
| 状態 | **v0.11.0**（マニフェストターゲット、タグカット待ち。`v0.10.0`は最新のgitタグです）。59個の`SURFACE`モジュールをターゲットとする18個のサブコマンドCLI（`58` CPython + `blender_scene`）。 |

- **実験の詳細:** コントロールアーク（`E01–E06`）、リグの修理＋スケルトンの承認（`E07`）、**最初のペイントされたショット**（`E08`）、クリーンチェーンのベースライン（`E09`）、高密度化された駆動（`E10`）、コントロールなしの致命的なエラー（`E11`）、6.0 / `uni_pc`における**フリールートワールド**（`E12`）、**構成されたルート**のアイデンティティロック（`E13`、送信、ゼロ消費で停止、修理、再アーム、実行、および1つの日付内に終了。参照グラウンドはモデルによって決定されたワールドを制御）、および**LoRAシーンレバー**の比較テスト（`E14`：両方のスタイルLoRAsが派生ウェイトにバインド；フィギュアは`technically_color`で保持され、フォトリアルなペアで失敗；勝者は解決できない配信ファイル層とクレジット義務を担う）。
- **ルートの詳細:** **駆動されたルート**（リグレンダリングされたAAPoseのスティック→アニメート；ショットレベルで実証済み、一時停止、非一時停止のライセンスを取得）、**フリールート**（GLBで作成された開始フレーム→6.0 / `uni_pc`のカメラ層；アイデンティティはアンカーされていない状態で保持、ワールドは2つのシードで保持、LoRAシーンレバーはE14で測定）、**構成されたルート**（ホストされたアイデンティティロック層への参照の作成—アイデンティティロック、モデルによって決定されたシネマトグラフィー、参照によって制御されるワールド；仕様における開示メモ）。
- **ゲートCANONの詳細:** 両方の方向をチェック（プロンプトはカノンを網羅；プロンプト内のすべてのものがカノンである）、7つのペイロードビルダーのそれぞれにおいて、空の占有者を**欠如ではなく穴**として扱う。`--no-canon`はカノンを持つ対象に対して拒否される；すべての消費は`[canon] ARMED: <subject>`または`[canon] UNGATED: <subject> — <census row reason>`を出力し、その結果を`gates.CANON`に記録する。
- **テストの詳細:** `8631`は、`v0.6.1` `fuzz/`のコーパステストと`v0.6.2` `verify.py`、クロスプラットフォームの`curl`、およびフロントドアのパリティテストを追加した後、`8602`から`v0.6.0`に増加。`v0.6.2`以降のスイート（`external_rig`、`creature_arc`、`rig_audit`、`pose_check`、`grasp`、`mocap_*`、`arachnid_mocap`、`multimorph_mocap`、`wan22_local_driver`、`review_desk`、およびスプリント91の衝突テスト）は、`v0.11.0`をタグ付けする前に、CI / シリアル検証によって再測定される；リグローカルのアセットは目に見えてスキップされる。
- **ステータスの詳細:** スプリント91のゼロクリップGLB衝突スイート、マルチモーフィング/クモ/ヒューマノイドの移動およびモーションキャプチャゲート、ローカルのWan 2.2ドライバー、およびOpenSSF `#17830` / `80%`のCIカバレッジラチェットを追加。1.0.0ではない：`filled`と`shotdiag.py`の視覚的なキャリブレーションは未解決。下記、[CHANGELOG.md](CHANGELOG.md)、および[docs/tools.md](docs/tools.md)を参照。

### 現在の機能（`v0.11.0`マニフェストターゲット）

- **衝突と衣服シミュレーション（スプリント91）：** すべてのパーツの変形メッシュGLB三角形交差スキャナー（`glb_clip_scanner` / `armature clip-scan`、ゲート`CLIP_SCAN`）、精製された24ボーンのコート/バックル/クリースドレープ+`enforce_zero_clip_coat_over_legs`（`garment_sim`）、および`100%`の剛性ブレイサー/ポールドロンと結合された`SO(3)xR^3`HEMA手首コーンIK（`self_collision_ik`）。
- **マルチモーフィロジーとクモの移動：** 四脚/ヘビ/翼のある二足歩行の`.pmbank`コーデック（`1,280 B` / `1,184 B` / `1,408 B`）、シルエットビデオキネマティクス追跡器、測地線デュアルコンツーリングリグコンパイラ（`FACET-DOGFOOD-04..07`）、60 HzのハードIKマルチクリップシンセサイザー+変形メッシュLBS監査器（`multimorph_mocap`、ゲート`MULTIMORPH_MOCAP`）、および8脚のクモモーションキャプチャ+`ARACHNID_PMBANK_v1`（`1,052 B`）+ 6ゲートの放射状の爪IK（`arachnid_mocap`、ゲート`ARACHNID_MOCAP`）。
- **ヒューマノイドモーションキャプチャ、リグ監査、およびベイク：** 3ロッカ逆足ソルバーと前庭眼球頭部安定化（`foot_head_stabilizer`）、ゲート`MOCAP_QUALITY`+マルチサイクルアンサンブル`.pmbank`蒸留器（`mocap_quality_gate`）、マルチバックエンドキャラクターリググレーディング（`rig_audit`）、LBS FK変形ストレステスト（`pose_check`）、閉形式の五指円筒形武器グリップ（`grasp`、`grasp_gltf`、ゲート`GRASP`）、C2 `SO(3)`フロー/ 60 Hzマルチクリップ glTFベイク/ `1,584 B`トロイ `K=8` `.pmbank`手続き数学（`so3_flow_and_inertializer`、`gltf_multiclip_baker`、`sprint86_pose_compiler`）、ハイブリッド UE5 / `SOMA77`ビデオリフトリターゲティング（`mocap_glb_retarget`、`mocap_retarget`）、外部GLBリグの取り込み（`external_rig`）、およびC1のクリーチャー/船のモーションアーク（`creature_arc`）。
- **ローカルスタジオツールとエンジニアリング衛生：** 純粋なstdlib Split-ExpertローカルWan 2.2 A14Bドライバー（`wan22_local_driver`）、同期されたA / B比較と`B`フレームブックマークを備えたlocalhost MP4レビューデスク（`review_desk`）、統一された7形式の`.pmbank`インスペクター/ベリファイアー（`pmbank_inspect` / `armature pmbank`、ゲート`PMBANK`）、クロスプラットフォームの`curl`+ stdlib `verify.py`、OpenSSF `#17830`、`80%`のCIカバレッジラチェット、`fuzz/`コーパス、および59 `SURFACE`モジュールをターゲットとする18サブコマンドCLI（`58` CPython + `blender_scene`）。

### 測定対象（現在のアーキテクチャ）

- **アイデンティティを際立たせる** — 印象的な映像（E08：ショット全体を通して、顔が双子の特徴を際立たせている）
アンカーなし（E11、ウェーブ1：参照なしで、最後のフレームまですべての機能を適用。クリップビジョンは使用しません）。
（運転信号は表示されません）。どちらの状況についても、保守担当者の判断が最終的な記録となります。
- カメラは、カメラ側の重み（E11、第3ウェーブ）において、1ピクセル単位での明示的な制御に従います。
そして、指示なしに勝手に押し込まれてくる（E11、波1）。
- **信号の処理において重要なのは密度であり、処理速度ではない**（E10）。リサンプリングによって、段階的な処理が41％スムーズになる。
パフォーマンスは8.6％向上。それでも、視覚的な判断では、より高いフレームレートの方が優れていると評価される。
- **ライセンスに関する紛争は、配線に関する問題ではありません**（E11、第2段階）— マッピングされたApacheモデルとグラフです。
一度も読み込まなかった状態で、ゲートが緑色になった際に毎回65フレームのノイズが発生しました。ゲートペアが作成されました。
- **シーンの構成は、シード値に大きく依存する**（E10 / E11）— 同じテキストを再構成すると、世界が同じになる。
種子をまとめて卸売りします。**シーンの主張を成立させるには、2つの種子が必要です。**
- **手で操作できる世界**（E12）—開始フレームで存在する実際の部屋が、最後のフレームまでそのまま残る。
カメラの階層にある2つのシードについて、一方のシードは、フィールドの差分に基づいて初期画像に帰属するものとして設定されている。
同じレベルの段階で、プレビズの空きスロットに空きスロットが割り当てられました（E11、ウェーブ3）：ワールドが作成され、その後保持されます。
- **カタログの6.0/uni_pcは、カメラの性能レベルの基準**（E12）です。これは、継承されたモデルです。
3.5 / オイラーの仮説は、その矛盾によって自滅した：カタログ設定において、同じシード値が損失を引き起こした。
頭部と、そこから生えた手足を使って、その人物をf80に固定します。そのための費用は、より強固な固定を可能にするためのものです。
2つの種のうちの1つに、**範囲指定のない同一性条項**を適用し、その結果、対象範囲が限定される。
プロンプトは、強化されたレバーである。
- **IDは、作成者が指定した参照のみに基づいて構築されたホスト環境でも維持される**（E13）。これは、wan2.7上で確認できる。
ビデオを参照し、両腕と両方の種を使って、様式化された木製のパフォーマーが登場した。
開発者が同じキャラクターとして認識する、人間が訓練したモデル。3回のブラインドテストによる予測。
2回のセッションを通じて、上位層が非人間的な構造を上書きすることを期待したが、いずれも的中しなかった。
これらのモデルに対する一方的な悲観論は、現在ではキャリブレーションの原則として体系化されている。
- **参照元となるデータが、モデルによって生成される世界の方向性を決定し、そのレベルにおける初期状態のランダム性を抑制する。**
（E13）—灰色の板材から灰色のスタジオが生まれ、温かみのあるバーの映像から温かみのある内装が生まれ、それら二つが
アームごとのシード値は合意済み。メカニズムの特定（プレート・ブリードか、スタジオのデフォルト設定か）については、率直に議論する。
4世代にわたる権利；設計された範囲内で、2つの種子に関する法律に基づいて、物件の等級に関する請求が認められる。
フォローアップ。
- **構築されたビデオがビデオソケットに到達する**（E13）。クリップをアップロードするパスは存在しない。
グラフ内で組み立てられた81個のフレーム（`CreateVideo`）が、参照ビデオとして採用されました。
ソケット。プラットフォーム上のすべての VIDEO 形式の入力は、原則として、コンテンツ作成者からアクセス可能です。
フレーム。

### 何がそうではないか

- **高速で動く腕と手。** どちらのシードでも、どちらの設定でも、まだf80で失敗している（E12）。
レバーは、**プレゼンテーションを最優先とする**ように再設定される—手首とカメラの配置、
メンテナンス担当者自身によるGLBの診断（爪はメッシュの損傷ではなく、投影アーティファクトである）—
メッシュ手術をフォールバックとして使用し、最初に行うことは決してない。
- **写真の世界におけるカメラの主張。** すべての4つのE12クリップで、0/81の地平線検出は、
この世界には存在しないシームを検出器が求めていることを示している—提出前に登録され、カメラの結果に変換されることはない。**シームのないカメラ機器**は、実際の部屋でカメラ番号を読み取る前に、提供されるべきである。
- **ナレーションの棚**（#7を参照）：ビートの終点、チャンクごとのプロンプト、ビデオ時間の領域条件付け、カメラの埋め込み—採用され、必要に応じてライセンス供与され、テストされていない。

否定的な答えが、ここでは完全な成功となる—E11の決定的な失敗により、3つのゲート、2つの法則、
そして次の作業の正確な形状が実現され、ロードマップは、証拠が到着する前に、それがそうなるだろうと述べていた。

## このリポジトリの仕組み

- [docs/engineering-rules.md](docs/engineering-rules.md)— コードが適用するエンジニアリングルール（ライセンスゲート、
制限されたクレジット、ゲートが主張するのではなく、ゲートが上昇すること、および視覚的なアイデンティティの判断）。
- [docs/ROADMAP.md](docs/ROADMAP.md)— 各セッションでのビルド全体と、事前に名前が付けられたドリフトトリップワイヤ。
- `docs/experiments/` — すべての重要でない変更は、番号付きの実験として実行される：
**作業の前に仕様を記述 → 作業後にはレポートを作成 → 最後にアドバイザーが判断する。**
- `docs/license-map.md` — 検証済みの商用利用マップ。パイプラインに何も入力される前に、取得されたライセンスドキュメントが必要である。

この方法は、[facet](https://github.com/mcp-tool-shop-org/facet)から継承されており、そこで費用が支払われた：facetの最初のセッションでは、
6つの継承された主張が数分で偽であることが判明した。なぜなら、それぞれが実行可能なコードの隣に存在したからである。armatureはfacetの下流にある—facetは図を切り取り、ペイントする。armatureは、図をステージングし、実行する。

## 実行方法

`armature_core`は、PyPI（上記）からインストールされる。**実験記録とレンダリング機器**は、このリポジトリであり、クローンされ、実行される—サービスやデーモンは必要ない。すべての機器は、直接呼び出される：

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

各ツールは、その実行方法と、独自の1行の説明を持つ：[docs/tools.md](docs/tools.md)
（すべての80の最上位レベルの機器のドキュメント文字列から生成され、2026年12月25日。スプリント86–91の`armature_core`ライブラリモジュールよりも古い）。

### 停止の読み取り

すべての CPython のツールは、指示されたとおりに動作した場合に **0** を、意図的な拒否（ゲートがトリガーされた、前提条件が満たされなかった、引数が拒否された）の場合に **2** を、クラッシュした場合に **1** を終了コードとして返します。拒否またはクラッシュが発生した場合、正確に 1 行の `<TOOL>_HALT {json}` という形式の行が出力され、そのレコードには 6 つのキー（`tool`、`outcome`、`gate`、`error`、`message`、`evidence`）が含まれます。ここで、`outcome` は 3 つの文（`HALTED — a gate fired`、`REFUSED — the tool declined to proceed`、`FAILED — 未処理のエラー`), `メッセージ`）のいずれかであり、これは拒否自体のテキストです。また、`evidence.clause` は、呼び出し元がブランチに使用する、機械可読の単語です。句の語彙は、スイート（`tests/test_refusal_clauses.py`）によって保持されます。成功は、ツールが効果（`BUILD_PAYLOAD_OK`、`RIG_OK`、`ENCODE_OK`、…）によって獲得するシグナルであり、終了コードだけではありません。たとえば、`blender -b -P` は、スクリプトの例外が伝播した場合に 0 を返します。そのため、Blender 側のツールは、ローカルハンドラーを通じて同じ終了行を保持し、リグツールのうち 5 つも、出力しなかったものに加えて `halt.json` を出力します。CPython コントラクトの唯一の実装は `armature_core.parts.run_tool_main` です。そのドキュメント文字列は仕様です。レコードは、厳密な JSON として出力され、ツールの独自の文章は文章のまま残されます。ターミナルのエンコーディングで特定の文字を表現できない場合、その行は、出力の失敗ではなく、その文字のエスケープシーケンス `\uXXXX` にフォールバックし、終了コードもどちらの場合も影響を受けません。

ステージ C パス（2026-09-06）で 3 つの拒否ファミリーが追加され、どこでも同じように動作します。

- **以前の実行の成果物を上書きするツール** — ビルドのグラフとレコード、レンダリングのフレーム — は、句 `output_already_exists` で拒否し、それらに名前を付けます（ビルドは、両方のファイルと両方のダイジェストに名前を付けます）。`--overwrite` がそれらを置き換え、成功レコードには `out_dir_pre_existed` と `overwrote` が含まれます。ゲート CANON の `out_dir_not_empty` の下にある唯一のビルドツールは、1 つ前のゲートで空でない `--out` を拒否し、フラグは受け取りません。
- **待機するツール** — エンコード、デコード、レンダリング、ダウンロード — は、待機の前と後に（および、作業がカウント可能な項目ごとに）、標準エラー出力に小文字の進行状況行 `<tool> <stage> <done>/<total>  elapsed <e>s  bound <b>s` を出力します。標準出力には、依然として 1 つの成功または終了行のみが出力されます。すべてのサブプロセスは、作業から派生した境界を持ち、その境界に達した場合、名前による拒否（`ffmpeg_exceeded_the_time_bound`、`downloader_exceeded_the_time_bound`）が発生し、ディスク上の部分的な作業に名前を付け、再試行は行われません。有料パスでは、再試行は、補償がないクレジットを消費します。
- **出力ディレクトリが存在した後にトリガーされるゲート** は、その旨を伝えます。拒否は、ディレクトリに名前を付け、部分的な作業が含まれており、結果ではないこと、およびサポートされている次のステップを伝えます。

### スイートの実行

```bash
# Windows, from the repo root on the repo venv — never the system Python
.venv\Scripts\python.exe -m pytest -q
# Linux / macOS
.venv/bin/python -m pytest -q
```

### オプションの環境レバー

| 変数 | 目的 | デフォルト値 / フォールバック |
|---|---|---|
| `PYTHONPATH` / `ARMATURE_RECORD_INDEX` | インデックステストによってインポートされる、関連する `record-index` の作業コピー | 未設定（インデックステストは名前でスキップ） |
| `ARMATURE_BLENDER` | Blender を駆動するテストフィクスチャで使用される Blender 実行ファイル | 未設定（Blender テストは目に見えてスキップ） |
| `ARMATURE_GIT` | パッケージングテストによって呼び出される `git` 実行ファイル | システム `git` on `PATH` |
| `ARMATURE_FFMPEG` | `tools/encode_control.py` および `wan22_local_driver.py` の FFmpeg バイナリオーバーライド | `imageio-ffmpeg` および `PATH` より前 |
| `ARMATURE_TWIN_PROMPT_JSON` | `build_animate_payload.identity_clause` によって読み取られる、Facet E33 のツインプロンプト JSON | `<repo>/../facet/docs/experiments/E33-twin-prompts-r3.json` |
| `ARMATURE_E09_PROVENANCE` | E09 のプレビズ `render_provenance.json` フィクスチャパス | `outputs/E09/b2-a3-render-lifted/render_provenance.json` |
| `ARMATURE_WARDEN_GLB` | `tests/test_collision_aware_glb.py` のバンクされたヒーローマルチクリップ GLB | 未設定（統合テストはスキップ） |
| `ARMATURE_CURL_BIN` | `tools/fetch_run.py` のネイティブ `curl` 実行ファイルのオーバーライド | Windows では `curl.exe`、POSIX では `curl` |
| `ARMATURE_PYTHON` | `npm/bin/armature.mjs` および `tools/render_performer.py` の Python 実行ファイルのオーバーライド | `<repo>/.venv`、次に `sys.executable` |
| `ARMATURE_FONT_DIR` | `tools/sheet_compose.py` で検索される、`os.pathsep` で区切られた追加のフォントディレクトリ | プラットフォームのフォントディレクトリの前に検索 |
| `ARMATURE_INDEX_DB` | `tools/armature_index.py` の SQLite インデックスパスのオーバーライド | `docs/index/armature.db` |

CI の正確なレシピは、`.github/workflows/ci.yml` の `python-tests` ジョブです。`verify.py`（クロスプラットフォーム）と `verify.ps1`（Windows PowerShell 7.4+）は、同じスイートを 2 回実行します（1 回は `-O` の下で）。その後、パッケージをビルドし、2 つのクリーンな環境（ホイールと sdist）にインストールします。

シード仕様の `ceiling` ブロックには、バインドする数値が含まれます。`submissions`（アームごとまたはウェーブごとの分割）、`counted_in`、`note` です。それらの背後にある修正履歴は、[specs/ceiling-why-machine-readable.md](specs/ceiling-why-machine-readable.md) に 1 つの場所があります（2026-09-06 に、8 つの同一の仕様内のコピーから移動されました。`specs/*.json` は 80,321 バイトから 45,585 バイトに減少しました）。

| 実行時 | 要件 |
|---|---|
| プラットフォーム | リグ上の Windows 11（Omen 45L、RTX 5090）。ハーメチックテストも CI の `ubuntu-latest` で実行されます。Blender に依存するテストは、Blender が存在しない場合に、サイレントに成功するのではなく、目に見えてスキップされます。 |
| Python | `>=3.11,<3.15` はパッケージごとのメタデータを持ちます。CI は `3.11` と `3.13` を実行し、リグの venv は `3.14` を実行します。実行時の依存関係は `pip install armature-studio` を介してインストールされ、開発/テストツールは `pip install -e ".[dev]"` を介してインストールされます。 |
| Blender | 5.2、ヘッドレスモードのみ。ライブ GUI セッションでは、記録されたパラメータなしで成果物が生成され、出力を再現できないレシピはレシピではありません。 |
| Node | `armature` ランチャー（`npm/`）は、CI で 18 と 22 でテストされます。`site/` のサイトは 22 でビルドされます。 |
| 生成 | Comfy Cloud で実行され、オペレーターによって送信されます。レンダリングと測定はローカルで実行されます。 |

- **Python 依存関係:** `pip install armature-studio` は、コードが実際にインポートする実行時の依存関係（ウェーブ 3 の健全性パス以降に宣言されました。クリーンなインストールでは、以前は `armature_core` をインポートし、最初の描画呼び出しで失敗していました）である `numpy`、`opencv-python-headless`、`Pillow`、`matplotlib`、`scipy`、および `pygltflib` をインストールします。
- **開発用エクストラ（`pip install -e ".[dev]"`）:** `pytest`、バイト安定性のポーズラスタテスト用の固定された `opencv-python-headless==5.0.0.93` と `matplotlib==3.11.2`、`build>=1.5,<2`、`requests>=2.32,<3`、`coverage>=7.6,<8`、`pip-audit>=2.7,<3`、および `setuptools>=83.0.0,<85` を追加します。

絶対的なリグパスは、多くのツールとドキュメントに組み込まれています。これらは秘密ではありませんが、ほとんどのツールは、変更せずに別のマシンで実行できないことを意味します。

## ここに存在するすべてのものを形作る、確立されたルール

**非営利モデルは一切使用しません。実験を含むすべてのケースで。** CC-BY-NC、研究専用および学術専用のライセンスは、完全に禁止されています。禁止されたモデルで得られた結論は破棄する必要があるため、最初から開始されません。

**指標は診断ツールであり、判断はメンテナンス担当者が行う。** 画面に表示されるものが、公式に定められたキャラクターと同じであるかどうかは、指標では判断できない。すべての生成実験では、数値が引用される前に、**コントロール | 出力 | 参照 | 出所** のシートが作成される。

**クラウドクレジットは、使用される前に上限が設定される。** 一度使用されたクレジットは元に戻せないため、各仕様では、事前に各コンポーネントの上限が明記されている。

**ルートは、それと連携するものが何であるかを示す**（メンテナンス担当者の判断、2026年8月12日）。サードパーティの層を経由するすべてのルートは、プロバイダーのデータ使用方法とトレーニング方針、AIコンテンツの開示義務、およびウォーターマークポリシーを文書化する。これらの情報は、ライセンスマップから取得した文書に基づいて決定される。完全にローカルのルートでは、データが外部に送信されない。開示に関する注記がないルートは、不完全である。最初のアプリケーションは、E13の仕様に従う。

## 信頼と脅威モデル

完全なポリシーは、[SECURITY.md](SECURITY.md)に記載されており、ツリー全体に対して測定される。
簡潔な説明：

- **アクセスされるデータ** — ローカルディスク上のメッシュ、レンダリング、ビデオ、画像、および JSON。コマンドラインで指定されたパスに保存され、さらに、このリポジトリ自身のマークダウンから派生した、`docs/index/armature.db` と SQLite というインデックスが含まれます。標準的なアセットは、関連するツリーから読み取り専用でアクセスされ、書き込まれることはありません。
- **アクセスされないデータ** — どのような種類の認証情報もこのリポジトリには存在しません。追跡対象のファイルには保存されず、プロバイダーのプレフィックスが付いたキー、トークン、秘密鍵ブロック、およびインラインの秘密情報の割り当てについて、すべての追跡対象ファイルをスキャンしても、一致するものはありません。明示的にライブアップロード/送信を呼び出す場合（`build_uploads_payload.py` / `build_submit_payload.py --live`）、あなたの `COMFY_CLOUD_API_KEY` は環境から読み取られ、stdin 経由で `curl -K -` に渡されます（`curl.exe`（Windowsの場合）、`curl`（POSIXの場合）。argv には渡されず、ディスクに書き込まれることもありません）。**テレメトリ、分析、または使用状況の追跡は行われず、送信もされません。**オプトアウトの機能もありません。なぜなら、オプトアウトする対象が存在しないからです。
- **ネットワークへのデータ送信** — どこでも、サードパーティのネットワークライブラリはインポートされません（`tools/`）。ただし、1つの例外として、メタデータのみを扱う `tests/test_packaging.py:34` があり、これは `NETRC_FILES` のために `import requests.utils` を使用しますが、ネットワークへの呼び出しは行いません。4つのクラウドルーティングツールは、呼び出された場合にのみ、HTTPS経由でネイティブの `curl`（Windowsの場合は `curl.exe`、POSIXの場合は `curl`）に接続します（`fetch_run.py`、`fetch_t2v_run.py`、`build_uploads_payload.py`、および `build_submit_payload.py --live`）。
`build_routes_payload.py` は、これらのツールに委譲しますが、別のネットワークパスは使用しません。
2つのオプションのローカルスタジオモジュール（`review_desk.py` と `wan22_local_driver.py`）は、オペレーターによって明示的に呼び出された場合に、デフォルトで `127.0.0.1` にバインドされた Python の標準ライブラリ HTTP を使用します。
それ以外のものは、ネットワークへの接続を行いません。
- **権限** — 通常のユーザー権限。権限昇格、サービスインストール、レジストリまたはシステム設定への書き込みは行いません。
- **潜在的な問題点（隠蔽するのではなく、明らかにすること）** — ファイル操作はサンドボックス化されていません。ツールは、引数で指定された場所に書き込みます。予期しないエラーが発生した場合、生のトレースバックが出力されます。意図的な拒否は行いません。すべてのゲートは、トリガーされた測定値を含む型付きのエラーを発生させ、**それらのどれも `assert` ではありません**。スイートは、CI で `-O` の下で 2 回実行され、それらが引き続きエラーを発生させることを確認します。
- **サポート状況** — `main` が唯一サポートされている状態です。タグ付きのリリースは存在します（`v0.11.0` が現在のマニフェストターゲットであり、タグの切り出しを待機中。`v0.10.0` が最新の git タグです）。バックポートポリシーや SLA はありません。

**ガバナンスとコミュニティ。** [GOVERNANCE.md](GOVERNANCE.md)には、メンテナンス担当者の権限、リリース署名、およびOpenSSFのベストプラクティス（`projects/17830`）/ OSPSベースラインの証拠マップが記載されている。[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)では、Contributor Covenant v2.1を採用している。

**出荷ゲート。** [SHIP_GATE.md](SHIP_GATE.md)には、実際の状態にあるA〜Dの厳格なゲートが記載されており、各行は、証拠とともにチェックされるか、その理由とともにスキップされる。ソフトゲートの識別項目はすべてチェックされる。

## ライセンス

MIT — [LICENSE](LICENSE)を参照。このツールで使用されるすべての*モデル*のライセンスは、別の問題であり、`docs/license-map.md`で追跡される。
