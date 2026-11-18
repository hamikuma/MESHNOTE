# MESHNOTE アーキテクチャ（v8：ウォーターマーク刷新・出力先を MESHNOTE.exe の隣に）

## v8 で追加・変更したもの

| 区分 | 内容 |
|---|---|
| 保護デザイン | `options.PROTECTIONS = ("image_frame", "prism_line", "cross_lattice", "topology_net", "none")`。ベクター描画の「シグネチャーリボン」「プリズムフレーム」（`ribbon` / `frame`）は廃止し、`protect.py` から描画・配置探索のコードを削除。旧値は `normalized()` で `image_frame` に戻る |
| アセット | `app/assets/protection/` に `prism_line.png`・`cross_lattice.png`・`topology_net.png` を追加（ユーザー提供の「プリズムライン」「クロスラティス」「トポロジーネット」。キャンバス全体にあった不透明度 1.2% 以下のほぼ見えないノイズのみ除去・余白を切り詰め。デザインは無変更）。`protect.ARTWORKS` に登録 |
| 配置 | 4デザインとも `render_image_frame`：対象の実際に描かれた範囲の中心に既定80%、縦横比の変更は 1.25 倍まで。線画3種（16:9）は `wants_rotation` で対象の縦横比により近くなる場合だけ 90° 回転し、`feather`（幅・高さの 6%）で端をフェード。フレームは回転・フェードなし |
| 色調 | 4デザインとも `apply_tone`（従来どおり：ランダムな色相・彩度、赤系の窓を除外、シード＝モデル・ページ・UV タイルで決定論的） |
| なし | `protection="none"`（カスタマイズのみ）：`Sheet.finalize` で保護レイヤーを描かず、`protection.reason = "turned off in customise"` |
| サムネイル | `app/assets/protection/thumbs/<design>.png`（400×240、透明。`scripts/make_protection_thumbs.py` で再生成）。`AppController.protectionDesigns`（value / label / thumb の file URL）→ QML `components/DesignPicker.qml`（2列のカード、白地にサムネイル、選択中は枠とチェック。「なし」は文字表示） |
| 出力先 | `paths.app_output_root()`：凍結時は `sys.executable` のフォルダ、ソース実行時は `MESHNOTE_app`、`MESHNOTE_OUTPUT_ROOT` で上書き。`batch.session_dir` の優先順は custom（カスタマイズの出力先）＞ **app（既定）** ＞ sibling（入力の隣）＞ fallback（ピクチャ）。結果画面で sibling / fallback の理由を表示 |
| 離れた図形ごとの保護 | `Sheet._hide_targets`：描画範囲を幅12%以上の空白で再帰的に分割し、描画画素の3%以上を占める塊ごとに保護モチーフを1つずつ置く（同じシードで色調は共通）。以前は最大の塊だけに置いていたため、離れたパーツや別の隅にある UV 島に透かしが付かなかった。指標 `clusters` / `clusters_protected` / `cluster_boxes` |
| パーツ別出力の空フォルダ | 「解析する作品をここにドロップ」（`analyze_only`）では出力フォルダ・モデルフォルダ・analysis.log を作らない。パーツを出力したときに `_write_model` が必要なフォルダだけを作る |
| 02 UV テクスチャ色 | カスタマイズ「UVの奥にテクスチャの色をつける」（`show_uv_texture`、既定オフ、「既定に戻す」で戻る／「すべて選択」の対象外）。ワーカーは各 UV グループのベースカラー画像（found / relinked のみ・UDIM 除外）をメモリ上のコピーで長辺 1024px に縮小し、sRGB の uint8 RGBA（上端＝V1）として `geo/uv_XX_tex.npz` に保存（`groups[].texture_preview`）。`sheets.paint_uv_texture` が UV 島の塗り（under レイヤー）の範囲だけに敷き、線・斜線・保護レイヤーはその上。透明な画素は従来の淡色の塗り。描いたグループは `Sheet.uv_textured` |
| 02 UV | 重なり候補の注記行（赤い見本＋「UVの重なり候補（左右で同じUVを使う場合も含む）」）を削除。赤い斜線は従来どおり描き、注記の高さは UV 区画に回す。カスタマイズの項目名は「UVの重なり表示（赤い斜線）」（`show_uv_overlap_note`、OFF で斜線なし） |
| テスト | `tests/test_output_location.py` を追加。`conftest` の autouse フィクスチャで他のテストは app フォルダなし（＝入力の隣）として従来の判定を検証 |

---

# MESHNOTE アーキテクチャ（v7：マテリアル数・シェイプキー・アニメーション・カスタマイズ）

## v7 で追加・変更したもの

| 区分 | 内容 |
|---|---|
| 解析 JSON | `schema_version` 1.0 → **1.1**（追加のみ。既存フィールドは不変）。`material_usage`・`shape_keys`・`animations` を追加。1.0 の JSON も読み込める（`Analysis.shape_key_groups` / `animation_names` は `None`＝未取得。`[]`＝取得済みで0件。マテリアル数は 1.0 では `materials[].faces > 0` の件数＝実測値から） |
| マテリアル数 | `analyze.material_usage`：解析対象メッシュの各面の `material_index`（Blender と同じく範囲外は最後のスロットに丸める）で実際に使われたスロットのマテリアルを重複なしで集計。空スロット（`empty_slots`）・面のないスロット（`unused_slots`）・`bpy.data` にあるだけのものは数えない。例外時は `count: null`（画像では「—」） |
| シェイプキー | `analyze.shape_key_info`：Key データブロック単位（同じメッシュデータを共有するオブジェクトは1件にまとめ `objects` に併記）。基準キーは `Key.reference_key` で判定（名前の比較ではない）。名前は記録どおり。基準キーのみのメッシュは `basis_only`。インポーターが付けた `Body.001`（データ名 `Body`）は `label` で元の名前を表示（他の名前と衝突する場合は使わない） |
| アニメーション | `analyze.animation_info`。`.blend`：解析対象のオブジェクト・そのデータ・シェイプキーの AnimData が使う Action（アクティブ＋NLA ストリップ、メタストリップ内も）。Action ごとに重複なし（NLA ストリップ名は `clips[].nla_strips` に記録、表示は Action 名）。未割り当て（フェイクユーザー）の Action は、ボーン／シェイプキーのチャンネルがすべて解析対象のアーマチュア／メッシュに存在し、かつ解析対象外のものと一致しない場合だけ（`association: channels_match`）。F カーブはレイヤー化 Action（4.4+：layers/strips/channelbags）と旧 API の両方。`.fbx`：Blender 同梱 `io_scene_fbx.parse_fbx` で AnimationStack（テイク）名を読み、インポーターが作る `<ID名>|<テイク名>` の Action が解析対象の ID のものかで関連付け（解析対象外だけを動かすテイクは除外、静止ポーズのテイクは掲載）。`.glb/.gltf/.vrm`：ファイルの `animations[].name`、チャンネルの対象ノード（またはそのメッシュ）が解析対象のオブジェクト／ボーンになったものだけ。VRM の表情設定は扱わない。`.obj`：`not_supported`。読めない場合は `error`（「存在しない」と断定しない）。取り込めなかったテイクがあれば `unverified` |
| Unity `.anim` | `app/services/unity_anim.py`。テキスト形式の AnimationClip を読み（`m_Name`、各カーブの `path`/`attribute`/`classID`。`\uXXXX` を復元。バイナリ形式は読めないとして除外）、**確認できる全バインディング**（blendShape：そのメッシュにそのシェイプキーがある／Transform：ボーンかオブジェクトがある／m_IsActive・Renderer：オブジェクトがある）が解析結果に存在する場合だけモデルに関連付け（`animations.unity`）。Humanoid のマッスルカーブや Unity 専用コンポーネントは確認対象外。確認できるものが0件なら掲載しない。ファイル名は使わない。.unitypackage は `.anim` も展開対象（`KEEP_EXT`）。フォルダ／ZIP にモデルが別にあり展開しない .unitypackage からは `.anim` だけを読む（`keep=ANIM_ONLY`）。分割リグの再解析にも同じ判定を適用 |
| 04 ページ | `sheets.page_features`。セクション（SHAPE KEYS：メッシュ名の見出し＋名前／ANIMATIONS：名前）。1枚のレイアウト `fit_features`：28〜56px を大きい順、列数 1〜8 を少ない順に、各セクションに必要な最少列数を求め、余った列は文字量の多いセクションへ。列内は二分探索で高さを均等化。名前はまず1行（40px 以上）、次に折り返し可（ぶら下げインデント。区切り `_ . - 空白 / （` 優先、文字は落とさない）。グリフ幅はキャッシュ（`_FeatMeasure`）。見出しを列の途中で切らない（グループ見出しは最初の名前と同じ列）。続きの列の先頭に「〈メッシュ〉（続き）」。1枚に入らない場合のみ `paginate_features`（28px での最少ページ数を求め、そのページ数で入る最大の文字）。セクション見出しはページ内で同じ大きさ。保護レイヤーなし（`Sheet.no_protection`） |
| 01 | `topology_stats` に Materials。要素の ON/OFF：ツリーなし→ワイヤーフレームを拡大（数値欄は文字幅だけ）／ワイヤーフレームなし→数値とツリーでページ全体（保護なし）／ワイヤーフレームのみ→全面 |
| 02 | 注記 OFF で注記と重なりの斜線を描かない。UV 展開 OFF でページなし |
| 03 | 配置図 OFF→ボーン階層をページ全体に（`_tree_on_text_page`、2〜5列、保護なし）／ツリー OFF→配置図のみ（保護は従来どおり）／統計 OFF→Bones 行なし |
| オプション | `ComposeOptions` に `export_topology/uv/rig/features` と各 `show_*`（`show_uv_layout` を追加）。`normalized()` で bool に正規化、`page_enabled()`（ページ ON かつ要素が1つ以上）、`any_page_enabled()`、`with_outputs()`。`compose_pages` は無効なページを呼ばない。`analysis.json` の `meshnote.options` に記録 |
| UI | 「詳細モード」→「カスタマイズ」（内部名 `detailMode`・`DetailPanel` は互換のため維持）。`DetailPanel` に `PageChecks`（`MnCheck`）を追加し `app.setOption` に直結、`app.options` から状態を反映。`selectAllOutputs()` / `resetOutputs()`。全ページ OFF は `options.no_pages` で案内を表示し、`openPaths` / `rerunLast` で開始しない。基本モードは常に `ComposeOptions()` |
| 結果画面 | サムネイルは保存された `white/*.png` を列挙（04・続きページ・固定数を前提にしない）、透明版も同名で。保存枚数はモデルフォルダの PNG 実数。行は `Flow` で折り返し |

---

# MESHNOTE アーキテクチャ（v6：保護レイヤー刷新・出力フォルダ分離・UV 2×2・RIG 重ね合わせ）

## v6.1：フレーム画像を既定の保護レイヤーに

- 既定の `protection` を `image_frame` に変更（`options.PROTECTIONS = ("image_frame", "ribbon", "frame")`）。詳細モードの選択肢は「フレーム（標準）／シグネチャーリボン／プリズムフレーム」。
- アセット `app/assets/protection/frame.png`（ユーザー提供の `frame.png` を取り込み。キャンバス全体にあった不透明度 1.5% 以下のほぼ見えないノイズのみ除去し、余白を切り詰めた。デザインは無変更）。PyInstaller は `app/assets` ごと同梱。
- 配置（`protect.render_image_frame` / `image_frame_box`）：対象＝`Sheet.hide_area`（03：ボーン配置図全体）または `protect_area`（02：2×2 ブロック）または `figures[0]`（01）。その中で実際に描かれている範囲（`Sheet._hide_target`、内容マスク。小さすぎる場合は 2400px 換算 520px 四方を下限）の中心に、幅・高さ既定80%（10〜100%で変更可）。縦横比の変更は 1.25 倍まで（面積は維持）。プレマルチプライドで縮小（縁に暗いにじみなし）。乱数なし＝決定論的。
- 重なり順：01・02 は「図 → フレーム → 文字」、03 は「淡いシルエット → フレーム → ボーン構造とツリー線 → 文字」（`Sheet.structure_above_motif`）。
- 指標：`frame_box`、`size_of_target`、`on_content`、`content_covered`、`text_overlap`（03 ではフレームが文字の下を通る画素数。文字は常にフレームより上）。

## v6 で変更したもの

| 区分 | v5 | v6 |
|---|---|---|
| 出力 | `01_topology_transparent.png` / `01_topology_white.png` を同じフォルダに | `transparent\01_topology.png` と `white\01_topology.png`（同じファイル名・ページ番号）。白版は完成した透明 RGBA を #FFFFFF に合成（`Sheet.finalize`）。`analysis.json` はモデルのフォルダ直下 |
| UV | 大きいグループは1ページ1つ、小さいものだけ2つ並べる（Mamehinata PC で5ページ） | 2×2 で最大4つ／ページ（`uv_grid`）。1つ＝最大1枚、2つ＝横並び、3つ＝上2・下1中央、4つ＝2×2。上段のキャプションは上、下段は下に置き、4つの UV が中央で接する1つの描画領域にする。タイルは「キャプションをその幅で測っても高さに収まる最大の正方形」を探索。注記はページに1回 |
| RIG | 配置図（左）＋数値＋メッシュとスキン参照＋別ページのボーン階層（最大3ページ） | 配置図をページ全体の背景（`bone_layout`、文字より淡い色）、その上にボーン階層（`fit_tree_channel`）。列は中央に空けた縦の帯（幅15%）の左右に置き、各列の幅は実際の描画幅から算出。続きの枝は列ごとに字下げを詰め、先頭に親を淡色で再掲（`with_parent_ref`）。文字とツリー線の直下だけ背景の濃度を下げる（`Sheet._dim_background`）。数値は Bones / Deform Bones のみ。メッシュ階層・スキン参照・Skinned Meshes は削除 |
| 保護 | 三角形のファセットを並べた帯＋不透明プレート | `protect.py` を全面改修。形状を (u, v, 面) のマップとして 2 倍で描き、色と透明度をマップから計算（継ぎ目のない滑らかなグラデーション）→ 細線 → 柔らかい接地影。リボン：ベジェ曲線の S/C カーブ、幅の抑揚、2回のねじれ（直線的に細くなって交差）、間の裏面は完全不透明の2面カット、燕尾形の端と小さな明るいファセット。フレーム：45° の角落とし（1か所大きく・対角は小さく）、帯幅が周回で 約3倍変化、切れ目1か所、内部を対角で分けるガラス面2枚、完全不透明の宝石状コーナー2つ、内側のキーライン |
| 保護の配置 | 主図（`figures[0]`）の中 | ページごとの `protect_area`（UV：全タイルの外接矩形、RIG：中央の帯）。UV は `protect_regions` で区画ごとの割合を評価し、1区画への偏り（最大割合）を減点・2区画以上にまたがるものを優先。リボン幅・長さ・角度は領域の大きさと縦横比から決定。ガラス面は「隠す面積」に数えないが文字の上には置かない |
| 指標 | — | `protection` に `largest_region_share` / `regions_touched` を追加。`uv_layout`（グループ名・タイル寸法）。`Sheet.strings`（描画した文字列。テスト用） |

---

# MESHNOTE アーキテクチャ（v5：公開保護レイヤー刷新）

## v5 で削除・変更したもの

| 区分 | v4 | v5 |
|---|---|---|
| 保護 | 線の一部の色変化＋薄い所有者シンボル（分散）＋小さな黒いエンブレム（所有者名・ロゴ可） | すべて廃止。`app/services/protect.py` の幾何学モチーフを各図に1つ：シグネチャーリボン（標準）／プリズムフレーム（詳細モード）。文字・ロゴ・名前・アイコンなし。外部素材なし（ポリゴン演算のみ） |
| 配置 | 線の少ない場所に固定サイズのマーク | 内容マスクから候補（角度・中心・長さ・折れ数／フレームの大きさ・中心）を生成し、1/4 解像度で評価：内容上の割合、不透明部の内容上の割合、図の被覆率（上限15%）、文字・ツリー・統計の禁止領域、関節を不透明部が覆わない、UV重なりハッチとの重なり、中心からの距離・長さ・角度。疎な内容では内容上の割合の閾値だけ段階的に緩和。シードで決定論的 |
| 指標 | なし | 各ページの `analysis.json` → `meshnote.pages.<page>.protection`（on_content, content_covered, opaque_area_of_content, opaque_on_content, line_detail_under_motif, uv_overlap_marks_under_motif, text_overlap, placement_tier） |
| ボーン階層 | 52px 固定・2列・複数ページ（99本で3ページ） | 1ページに集約：2〜5列 × 60〜28px を探索し、1行に収まる最大サイズ→列の切れ目を動的計画法で浅い階層に寄せる（枝のまとまり）。28pxで5列でも収まらない場合のみ分割し理由を記録 |
| メッシュ階層 | 52px 固定 | 領域に収まる最大サイズ（52〜34px、1〜2列） |
| UV 注記 | 「ミラーUVなど意図的な配置を含みます」 | 「UVの重なり候補（左右で同じUVを使う場合も含む）」 |
| 詳細モード | 所有者名・ロゴ・マーク有無・強度・文字サイズ | 保護デザインの切替（リボン／フレーム）のみ追加。所有者名・ロゴ設定は削除 |

---

# （v4 時点の記述）MESHNOTE アーキテクチャ（v4：公開品質・可読性・透かし最適化）

## v4 で削除・変更したもの

| 区分 | v3 | v4 |
|---|---|---|
| 出力 | 透明 PNG のみ（`01_topology.png` …） | 各ページ **透明版＋白背景版** のペア（`…_transparent.png` / `…_white.png`）。白版は透明版を #FFFFFF に合成（別描画しない） |
| 01 | ワイヤー＋（頭部/密集部の）拡大小窓 | 拡大小窓を完全廃止。1つの大きなワイヤーフレーム。縦長は右に、横長は下にツリーと数値 |
| 視点 | 足/つま先ボーン名から正面を推定 | 名前・形状推定を廃止し、Blender の慣例（-Y が正面）からの固定の斜め3/4正投影＋全体バウンディングボックスでフレーミング |
| 文字 | 16〜34px（2400px時） | ツリー項目・ラベル・凡例 52px 以上、見出し・主要数値 64px。長い名前は折り返し、収まらない分は続きページ（自動縮小・省略なし） |
| 03 | 配置図＋2列の極小ボーンツリー | 配置図（横長の骨格は全幅）＋数値、メッシュとスキン参照（親子と別表示）、ボーン階層は専用ページ（2列・52px） |
| 透かし | 全面のパステル曲線・ドット＋図上の干渉線 | 背景装飾を全廃。線そのものの部分的な色変化＋図上の薄い所有者シンボル＋主図内の小さな不透明マーク（主図の約0.75%） |
| 詳細モード | 背景色・透かし種類・クレジット文字 | 所有者名・ロゴ（保存）、マーク有無、透かし強度、文字の大きさ、解像度など |

## 描画パイプライン（v4）
geometry（worker の線分・UV・ボーン）→ layout（Rect）→ typography（`Sheet.text/wrap`、52px 下限）→ 透かし（`watermark_art.content_tint` を線レイヤーにのみ、`make_emblem` / `place`、`faint_ids`）→ 透明 RGBA（余白は alpha=0・RGB=白でフリンジなし）→ 白合成 → PNG（メタデータなし）。

Sheet のレイヤー：`under`（シルエット・UV 塗り）→ `lines`（図の線：透かしAの対象）→ `top`（ツリー接続線・枠・ハッチ）→ 所有者マーク → 文字のハロー → 文字。

---

（以下は v3 時点の記述。v4 で変わった点は上の表を優先）

# MESHNOTE アーキテクチャ（v3：Zero-Click / Transparent Technical Sheets）

## v3 で削除・変更したもの

| 区分 | v2 | v3 |
|---|---|---|
| 対象モデル | 候補から自動で1つ（最大4）を選択、残りは生成しない | 見つかった **全モデル** を処理（.blend と .fbx も別々）。選択という概念を削除 |
| 入力 | フォルダ／モデルファイル | ＋ **ZIP**（安全な一時展開）。複数入力は順番に処理、処理中のドロップは待ち行列へ |
| 出力 | `01_TOPOLOGY.png` / `02_UV_RIG.png`（不透明の地色・板・見出し・フッター付き） | `01_topology.png` / `02_uv.png` / `03_rig_structure.png`（**透過 RGBA**、地色・カード・見出し・フッター・ブランド文字なし）。読めない場合のみ `_02` 等を追加 |
| 画像内容 | 背面ワイヤー、SKIN BINDING（推定部位色）、スペック表、「主要チェーン：名前から推定」 | 背面図を削除。メッシュ親子ツリー、ボーンツリー、メッシュ↔アーマチュア（親子とスキン参照を区別）を追加。推定部位の色分けは削除 |
| 透かし | 隅の「作品名 / MESHNOTE」 | 文字なしの淡い多色抽象模様（流線干渉縞・ギョーシェ・微小ドット）を **線の上に** 合成＋図の上に細かい干渉線 |
| 保存先 | 入力の隣 `<名前>_MESHNOTE` | 入力の隣 `MESHNOTE_Output\<入力名>\<モデルID>\`。既存なら `<入力名>_002` |
| 画面 | ホーム＋結果、詳細モードで旧編集画面（候補・UV選択・テーマ等） | ホーム（ドロップ・進捗・結果のみ）＋詳細モードの設定パネル。編集画面・候補画面・保存ボタンは削除 |

## 全体像

```
QML (app/ui/qml: Main, HomeScreen, DetailPanel)  ── AppController.openPaths ──┐
MESHNOTE.exe の引数（エクスプローラーのドロップ／ショートカット／プログラムから開く） ─┘
                                   │ 1 本のバッチ（スレッド）
                         services/batch.run_batch
          ┌──────────────┬─────────┴───────────┬──────────────────────┐
   safe_zip.extract   find_models/model_ids   blender_runner.run_worker   sheets.compose_all
   (ZIP の検査と展開)   (全モデル列挙・除外理由)  (blender --background …     (透過 3 種＋続きページ)
                                                analyze.py)                watermark_art (線の上)
                                   │
         <入力の親>\MESHNOTE_Output\<入力名>\<モデルID>\*.png, analysis.json ／ analysis.log
```

## 処理の流れ

1. **入力**：フォルダ・ZIP・モデルファイル（複数可）。`.vroid` 単独は案内のみ。ZIP は `safe_zip` で検査（`..`・絶対パス・ドライブ・ADS・シンボリックリンク・暗号化・破損・展開総量 8GB・1 エントリ 4GB・圧縮率 200 倍超・20,000 エントリ・深さ 24）。CP932 の日本語名を復元。一時フォルダは処理後に削除し、ZIP 自体は読み取りのみ（前後のハッシュを比較）。
2. **列挙**：対応拡張子（.blend .fbx .glb .gltf .vrm .obj）を全件。`MESHNOTE_Output` などの出力フォルダ・リンクは辿らない。対象外（.vroid / .unitypackage / ZIP 内 ZIP / .blend1 / 詳細モードの除外パターン）は理由付きで `analysis.log` に記録。
3. **モデルID**：`<名前>_<拡張子>`。同名が別フォルダにあれば親フォルダ名を前に足して衝突を防ぐ。
4. **Blender ワーカー**（`blender_worker/analyze.py`）：v2 の解析（REST ポーズ・テクスチャはフォルダ内のみ・UV・ウェイト等）に加え、
   - `hierarchy`：解析対象メッシュ／アーマチュアとその祖先の親子（`parent`, `parent_type`, `parent_bone`）、メッシュごとの三角形数・頂点数、Armature モディファイアの参照先（`skin_armatures`）、ウェイト頂点数。親子とスキンは別フィールド。
   - `model_groups`：1ファイル内のアーマチュアごとのメッシュ集合。各メッシュが1つのアーマチュアだけに属するときに限り `separable`。曖昧なら分割しない。
   - ビュー：主図（斜め3/4、詳細モードで正面）、局所拡大（人型は頭部、他は最も密な部分）、リグ用正面。背面・側面・SHADED は無し。Workbench の出力は **アルファ（シルエット）だけ** を使う。
   - UV：マテリアル単位の三角形・島境界・内部辺と、重なり候補のラスタ（512px）。
5. **画像**（`sheets.py`）：透明キャンバスに、淡いシルエット（局所的な半透明の下地）→線・文字（文字は柔らかい明色の縁取り）→透かし（全面の淡い模様＋図の上の干渉線）の順で合成。ツリーは実データの親子のみ。行が収まらなければ上位階層を残し、全量を続きのページに出す。
6. **保存**：モデルごとに一時フォルダ（`.<id>.partial-xxxx`）に書いて rename。中止しても完成済みのモデルは残る。`analysis.json` は相対パスのみ。PNG はメタデータなし。
7. **グループ**：`model_groups.separable` のとき、全体の画像に加えて各アーマチュアのメッシュだけを対象に再解析し `<モデルID>\<アーマチュア名>\` に出力。
8. **集計**：モデルごとに 成功（警告なし）／一部成功（画像は出たが warn 級の注意あり、または一部グループ失敗）／失敗／中止。

## 透かし（`watermark_art.py`）
- 層：流線の族（わずかに周波数・位相をずらして干渉縞）、ギョーシェのロゼット、微小ドットと短い線分。パステル（水色・薄紫・ミント・薄桃・ピーチ・アクア）のグラデーション。
- 作品ごとの安定シード：`sha256(相対パス | ファイルサイズ | ページ名)`。
- 合成順：図面の **上**。さらにシルエット/UV/ボーンの領域だけに細かい干渉線（`content_layer`）を重ねる。透かしは同じ RGBA 画素に焼き込み、別レイヤー・無透かし版は作らない。
- 透かしは除去・盗用を完全には防げない（抑止目的）。

## 安全性

| 項目 | 対策 |
|---|---|
| コマンド実行 | `subprocess.Popen(list)`、`shell=True` 不使用 |
| 不審な .blend | `--factory-startup --disable-autoexec`、`use_scripts=False`、ユーザー設定を空の一時フォルダへ、`PYTHON*` 除去 |
| ZIP | 上記の検査。違反した ZIP だけ失敗にし、他の入力は継続 |
| 資源 | ワーカーのタイムアウト（30分）・キャンセル、ワイヤーは 150万辺まで（超えたら明記） |
| プライバシー | 通信コードなし（初回エンジン準備を除く）。ログ・JSON は相対パス |
| 原本 | 書き込みなし。モデル・ZIP の前後ハッシュを比較し、変化があればログに警告 |

## VRM
Blender 同梱の glTF インポーター＋自前の VRM JSON パーサー（0.x `VRM.humanoid.humanBones` / 1.0 `VRMC_vrm.humanoid.humanBones`）。ボーンツリーには実ボーン名を表示し、Humanoid 名は別欄に併記（両者を混同しない）。サードパーティの VRM アドオンは使っていません。

## パーツ別の再解析

通常出力の `ModelResult` がモデル識別子、初回のメッシュ一覧、入力内容のハッシュをセッション中だけ保持する。追加出力では同じ探索・展開処理で元入力から相対パスを解決し、ハッシュを照合してから Blender に明示スコープを渡す。ワーカーは全指定名が通常の解析対象に含まれることを確認し、呼び出し側も返されたスコープと照合する。個別出力はメッシュごとにワーカーを起動し、成功したセットから順に `parts/` 以下へ保存する。

カスタム画像はページ合成開始時に検証して読み込む。ページごとのシードから色相の回転角を1つ決め、同じUVページの各区画で共有する。透明版を合成してから白背景版を作る。ページの保護レイヤー情報にはファイル名、SHA-256、不透明度、実際の色相回転角を記録する。
