# MESHNOTE

**作品フォルダ・ZIP・.unitypackage・モデルファイルを MESHNOTE（ウィンドウ、または MESHNOTE.exe／ショートカットのアイコン）にドロップするだけ。** 含まれる全モデルを解析し、BOOTH 掲載用の透過 PNG を自動で保存します。モデル選択・解析開始・保存の操作はありません。

---

3Dモデル（アバター・衣装・小物・家具など形を問いません）の **内部構造** を、実データから 2400×2400 の PNG にします。各ページは **`transparent\`（透明 RGBA、余白 alpha=0）と `white\`（白背景 #FFFFFF）のフォルダに同じファイル名で** 必ず同時に保存されます（白版は完成した透明版を白に合成したもので、数値・位置・保護レイヤーは同一）。

```
MESHNOTE_Output\〈入力名〉\〈モデル〉\
    transparent\01_topology.png  02_uv.png  (02_uv_02.png …)  03_rig_structure.png
    white\      01_topology.png  02_uv.png  (02_uv_02.png …)  03_rig_structure.png
    analysis.json
```

| ページ | 内容 |
|---|---|
| `01_topology.png` | 1つの大きなワイヤーフレーム＋メッシュ階層（オブジェクト/メッシュの親子）＋ Triangles / Vertices / Mesh Objects |
| `02_uv.png`（`02_uv_02.png` …） | 実データの UV 展開を **2×2 で最大4つ／1ページ**（4つ未満は数に合わせて最大化、5つ以上は4つずつ次ページへ。省略なし）。各区画に UV グループ名・UV マップ名・アイランド数・メッシュ名・テクスチャ解像度（取得できた場合）。重なり候補の注記はページに1回 |
| `03_rig_structure.png` | **ボーン配置図をページ全体の背景**にし、その上に **ボーン階層ツリー（全ボーン・親子関係）** を重ねた1枚。補助情報は Bones / Deform Bones のみ。メッシュ階層・スキン参照は 01 と重複するため載せません。ボーンなしは「Bones 0」とモデルの淡い形 |
| `analysis.json`（モデルごと）／`analysis.log`（入力ごと） | 全件の名前・関係・統計、除外したもの、判断の記録（掲載用ではありません） |

- 画像内の文字は技術情報のみ（ロゴ・宣伝文・フッター・時刻なし）。見出し・統計値は 600×600 に縮小しても読めます。長いツリーは原寸での可読性を優先します。
- 公開保護レイヤー：各画像に1つだけ重ねます。基本モードは **フレーム画像**（`app/assets/protection/frame.png`：角を落としたプリズム調の枠＋対角線）。ページが示す構造（ワイヤーフレーム図／UV の 2×2 ブロック全体／ボーン配置図）のうち **実際に描かれている範囲の中心に、幅・高さとも約70%** で置きます（縦横比の変更は 1.25 倍まで。極端に縦長の対象では、面積は 70%×70% のまま幅をやや広く・高さをやや低く調整）。RIG ページではボーン構造（ボーンの線・関節）と文字をフレームより上に描きます。詳細モードでは、ベクターで描く **シグネチャーリボン** と **プリズムフレーム** も選べます。文字・ロゴは含みません。※無断転用の抑止が目的で、画像編集や生成AIによる除去を完全に防ぐものではありません。
- 出力先：フォルダ／ZIP／ファイルの隣に `MESHNOTE_Output\〈入力名〉\〈モデル〉\`。既にあれば `〈入力名〉_002`。書き込めない場合は `ピクチャ\MESHNOTE\MESHNOTE_Output\`。
- 入力：フォルダ、`.zip`（安全に一時展開）、`.unitypackage`（中のモデルとテクスチャ画像だけを安全に一時展開。フォルダ／ZIP の中にある場合は、そこに FBX などのモデルが無いときだけ展開）、`.blend` / `.fbx` / `.glb` / `.gltf` / `.vrm`（0.x・1.0）/ `.obj`。複数まとめてドロップ可。`.vroid` は VRoid Studio から VRM を書き出してから。
- 見つかったモデルは **すべて** 処理します。1件失敗しても残りを続け、成功／一部成功／失敗を表示します。
- ネットワーク通信・アカウント・生成AIは使いません（例外：Blender が無い PC で、ユーザーが押した場合のみの初回エンジン準備）。

## 必要なもの

| 項目 | 内容 |
|---|---|
| OS | Windows 11 x64（実機確認済み）。Windows 10 は未検証 |
| 解析エンジン | Blender 4.2 以降。**インストール済みなら自動検出**（Program Files / Steam / LocalAppData / .blend 関連付け / PATH）。無い場合はアプリ内の「準備する」を一度押すと、公式サイトから Blender 4.5.9 LTS（約400MB）を取得し、固定の SHA-256 と照合して `%LOCALAPPDATA%\MESHNOTE\engine` に展開します。Blender アドオンの手動登録は不要です |

## 詳細モード（任意）

右上の「詳細モード」をオンにした間だけ、公開保護レイヤーのデザイン（シグネチャーリボン／プリズムフレーム）、解像度、カメラ、除外ファイル、出力先、直前の入力の再出力、Blender の場所を変更できます。設定は保存されず、次回起動時はドロップだけの基本モード（シグネチャーリボン）に戻ります。

## 開発・テスト・ビルド（Windows / PowerShell）

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe app\main.py <フォルダやZIP>     # 引数で渡すとドロップと同じく自動処理
.\.venv\Scripts\python.exe -m pytest -q tests             # Blender があれば実ファイル解析も実行
powershell -ExecutionPolicy Bypass -File .\build.ps1      # PyInstaller one-folder → dist\MESHNOTE\MESHNOTE.exe
```

| スクリプト | 内容 |
|---|---|
| `scripts/make_fixtures.py` | 権利クリアな合成テストデータ（人型・小物・UV異常・壊れたファイル・VRM・2リグ同居など）を生成 |
| `scripts/record_sample.py` | Blender なしテスト用のモックデータを実ワーカー出力から再記録 |
| `scripts/cli_batch.py` | GUI なしで同じバッチ処理を実行 |
| `scripts/preview_backgrounds.py` | 出力 PNG を白・黒・写真背景に重ねた確認用画像を作成（出力 PNG には含めません） |
| `scripts/check_outputs.py` | 出力の全数検査（`transparent\` と `white\` のファイル名一致、アルファ、白＝透明の白合成、保護レイヤーの指標、ボーン階層のページ数） |
| `scripts/review_600.py` | 出力フォルダの全ページを 600×600 に縮小した確認シート（白版、透明版×濃灰・写真）を作成 |

構成は [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)、テスト結果と未検証項目は [docs/TEST_REPORT.md](docs/TEST_REPORT.md)、ライセンスは [licenses/THIRD_PARTY.md](licenses/THIRD_PARTY.md)。
