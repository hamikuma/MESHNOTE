import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import "../components"

// カスタマイズ (internally "detail mode"): every customisation lives here
// (never persisted; basic mode stays drop-only with every page and element).
Rectangle {
    id: panel
    property var selected: []
    property bool partsScope: false
    Connections {
        target: app
        function onPartsChanged() { panel.partsScope = app.inventoryInput }
    }
    readonly property var currentMeshes: app.partModels[models.currentIndex]?.meshes || []
    onCurrentMeshesChanged: selected = []
    FileDialog {
        id: artworkDialog
        nameFilters: ["画像 (*.png *.webp *.jpg *.jpeg)"]
        onAccepted: app.selectArtwork(selectedFile.toString())
    }
    signal pickOutput()
    signal pickBlender()
    color: Theme.c.surface
    Rectangle { width: 1; height: parent.height; color: Theme.c.line }
    readonly property var o: app.options

    // one page: its own switch, then its elements (disabled while the page is off)
    component PageChecks: ColumnLayout {
        id: pc
        property string page: ""
        property string title: ""
        property var items: []   // [{key, label}]
        Layout.fillWidth: true
        spacing: 0
        MnCheck {
            objectName: "chk_" + pc.page
            text: pc.title
            font.weight: Font.DemiBold
            checked: !!panel.o[pc.page]
            onToggled: app.setOption(pc.page, checked)
            Layout.fillWidth: true
        }
        Repeater {
            model: pc.items
            delegate: MnCheck {
                required property var modelData
                objectName: "chk_" + modelData.key
                Layout.fillWidth: true
                Layout.leftMargin: 26
                text: modelData.label
                enabled: !!panel.o[pc.page]
                opacity: enabled ? 1 : 0.45
                checked: !!panel.o[modelData.key]
                onToggled: app.setOption(modelData.key, checked)
            }
        }
    }

    Flickable {
        anchors.fill: parent
        anchors.bottomMargin: outputBar.height
        contentHeight: dcol.implicitHeight + 48
        clip: true
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
        ColumnLayout {
            id: dcol
            x: 24; y: 24
            width: panel.width - 48
            spacing: 8

            Text { text: "カスタマイズ"; font.pixelSize: 16; font.weight: Font.DemiBold; color: Theme.c.ink }
            Text {
                text: "ここで変えた内容は、カスタマイズがオンの間のドロップと「この設定でカスタマイズ出力」だけに使われます。オフにするか再起動すると基本設定（すべてのページ・フレーム（標準）・2400px・MESHNOTE.exe の隣に保存）に戻ります。"
                font.pixelSize: 12; color: Theme.c.ink3; wrapMode: Text.WordWrap; Layout.fillWidth: true; Layout.bottomMargin: 8
            }

            SectionLabel { text: "パーツ別出力" }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: instructions.implicitHeight + 32
                radius: Theme.radiusSmall
                color: Theme.alpha(Theme.c.accent, analysisDrop.containsDrag ? 0.16 : 0.05)
                border.color: Theme.c.accent
                border.width: analysisDrop.containsDrag ? 2 : 1
                ColumnLayout {
                    id: instructions
                    anchors.centerIn: parent
                    width: parent.width - 28
                    spacing: 5
                    Text {
                        text: "解析する作品をここにドロップ"
                        Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter
                        color: Theme.c.ink; font.pixelSize: 15; font.weight: Font.DemiBold
                    }
                    Text {
                        text: "メッシュ一覧を取得します。画像にするパーツは解析後に選べます。"
                        Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter
                        color: Theme.c.ink2; font.pixelSize: 12; wrapMode: Text.Wrap
                    }
                }
                DropArea {
                    id: analysisDrop
                    objectName: "partsAnalysisDrop"
                    anchors.fill: parent
                    onEntered: (event) => { event.accepted = event.hasUrls }
                    onDropped: (event) => {
                        if (!event.hasUrls || !event.urls.length) return
                        app.analyzeParts(Array.from(event.urls, url => url.toString()))
                        event.acceptProposedAction()
                    }
                }
            }
            MnSegmented {
                objectName: "exportScope"
                visible: app.partModels.length > 0
                Layout.fillWidth: true
                options: [{value: false, label: "作品全体"}, {value: true, label: "選択パーツ"}]
                value: panel.partsScope
                onPicked: v => panel.partsScope = v
            }
            ColumnLayout {
                visible: panel.partsScope && app.partModels.length > 0
                Layout.fillWidth: true
                ComboBox { id: models; objectName: "partModels"; Layout.fillWidth: true; model: app.partModels; textRole: "label" }
                RowLayout {
                    MnButton { objectName: "selectAllParts"; text: "すべて選択"; compact: true; onClicked: panel.selected = panel.currentMeshes.map(m => m.name) }
                    MnButton { objectName: "clearPartSelection"; text: "すべて解除"; compact: true; onClicked: panel.selected = [] }
                }
                MnTextField {
                    id: meshSearch
                    visible: panel.currentMeshes.length > 8
                    Layout.fillWidth: true
                    placeholderText: "メッシュ名・コレクション名を検索"
                }
                Repeater {
                    model: panel.currentMeshes
                    MnCheck {
                        required property var modelData
                        Layout.fillWidth: true
                        visible: !meshSearch.visible || (modelData.name + " " + modelData.collection).toLowerCase().includes(meshSearch.text.toLowerCase())
                        objectName: "partMesh_" + modelData.name
                        text: modelData.name + "  ·  " + modelData.vertices + " 頂点"
                        checked: panel.selected.includes(modelData.name)
                        ToolTip.visible: hovered
                        ToolTip.text: modelData.name
                        onToggled: panel.selected = checked ? panel.selected.concat([modelData.name]) : panel.selected.filter(n => n !== modelData.name)
                    }
                }
                MnCheck { id: individual; text: "各メッシュを個別に出力" }
                MnTextField { id: partLabel; visible: !individual.checked; Layout.fillWidth: true; placeholderText: "グループ名（任意）" }
                Text { text: panel.selected.length + " 件選択 · " + (individual.checked ? panel.selected.length : Math.min(1,panel.selected.length)) + " セットを出力"; color: Theme.c.ink }
                Text { visible: meshSearch.visible && !!meshSearch.text && panel.selected.length > 0; text: panel.selected.join("、"); wrapMode: Text.WrapAnywhere; Layout.fillWidth: true; color: Theme.c.ink }
                Text { text: "RIG は選択メッシュが参照するアーマチュアの全ボーンを表示します。"; wrapMode: Text.Wrap; Layout.fillWidth: true; color: Theme.c.ink3 }
            }
            SectionLabel { text: "画像に出力する情報"; Layout.topMargin: 4 }
            PageChecks {
                page: "export_topology"; title: "01 TOPOLOGY を出力"
                items: [{key: "show_wireframe", label: "ワイヤーフレーム"}, {key: "show_mesh_tree", label: "メッシュ階層"},
                        {key: "show_topology_stats", label: "基本統計（Triangles / Vertices / Mesh Objects）"},
                        {key: "show_material_count", label: "マテリアル数"}]
            }
            PageChecks {
                page: "export_uv"; title: "02 UV を出力"
                items: [{key: "show_uv_layout", label: "UV展開"}, {key: "show_uv_overlap_note", label: "UVの重なり表示（赤い斜線）"},
                        {key: "show_uv_texture", label: "UVの奥にテクスチャの色をつける"}]
            }
            PageChecks {
                page: "export_rig"; title: "03 RIG を出力"
                items: [{key: "show_bone_diagram", label: "ボーン配置図"}, {key: "show_bone_tree", label: "ボーン階層"},
                        {key: "show_rig_stats", label: "ボーン数などの統計"}]
            }
            PageChecks {
                page: "export_features"; title: "04 SHAPE KEYS & ANIMATIONS を出力"
                items: [{key: "show_shape_keys", label: "シェイプキー名"}, {key: "show_animations", label: "アニメーション名"}]
            }
            Text {
                text: "04 は、モデルにシェイプキーかアニメーションがある場合だけ作成されます。外した要素の場所は、残りの要素が使います。「テクスチャの色」は初期状態ではオフで、ベースカラーのテクスチャが見つからない UV は従来どおり無色で描きます。"
                font.pixelSize: 11; color: Theme.c.ink3; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            Rectangle {
                objectName: "noPagesWarning"
                visible: !!panel.o.no_pages
                Layout.fillWidth: true
                implicitHeight: npt.implicitHeight + 16
                radius: 6
                color: Theme.alpha(Theme.c.warn, 0.12)
                border.color: Theme.alpha(Theme.c.warn, 0.5)
                Text {
                    id: npt
                    anchors.fill: parent; anchors.margins: 8
                    text: "出力するページがありません。上のチェックで1つ以上のページ（と、その中の情報）を選んでください。このままではドロップしても画像は作成されません。"
                    font.pixelSize: 12; color: Theme.c.ink; wrapMode: Text.WordWrap
                }
            }
            RowLayout {
                spacing: 8
                MnButton { objectName: "btnSelectAll"; kind: "secondary"; compact: true; text: "すべて選択"; onClicked: app.selectAllOutputs() }
                MnButton { objectName: "btnResetOutputs"; kind: "ghost"; compact: true; text: "既定に戻す"; onClicked: app.resetOutputs() }
            }

            Text {
                text: "出力は常に transparent（透明）と white（白背景）の2つのフォルダに、同じファイル名で保存されます。"
                font.pixelSize: 12; color: Theme.c.ink2; wrapMode: Text.WordWrap; Layout.fillWidth: true; Layout.topMargin: 8
            }

            SectionLabel { text: "公開保護レイヤーのデザイン"; Layout.topMargin: 16 }
            DesignPicker {
                objectName: "designPicker"
                Layout.fillWidth: true
                options: app.protectionDesigns
                value: panel.o.protection
                onPicked: (v) => app.setOption("protection", v)
            }
            Text {
                text: "図の上に、文字を含まない模様を1つ重ねます。色合いは画像ごとにランダムに変わります（サムネイルは元の色）。無断転用の抑止が目的で、完全な保護ではありません。文字だけの 04 には重ねません。「なし」を選ぶと透かしを入れずに出力します。"
                font.pixelSize: 11; color: Theme.c.ink3; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }

            ColumnLayout {
                visible: panel.o.protection === "custom_image"
                Layout.fillWidth: true
                MnButton { text: "画像を選択"; onClicked: artworkDialog.open() }
                Text { text: panel.o.custom_name; Layout.fillWidth: true; wrapMode: Text.WrapAnywhere; color: Theme.c.ink }
                Image { source: panel.o.custom_url; sourceSize.width: 160; Layout.preferredHeight: 60; Layout.fillWidth: true; fillMode: Image.PreserveAspectFit }
                MnCheck { text: "色相をランダムに変更"; checked: panel.o.hue_randomize; onToggled: app.setOption("hue_randomize", checked) }
                Text { text: "画像の色合いを出力ごとにランダムに変更します。形状や透明度は維持されます。"; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.c.ink3 }
                MnSegmented { visible: panel.o.hue_randomize; options: [{value:"weak",label:"弱"},{value:"medium",label:"中"},{value:"strong",label:"強"}]; value: panel.o.hue_strength; onPicked: v => app.setOption("hue_strength",v) }
            }
            ColumnLayout {
                visible: panel.o.protection !== "none"
                Layout.fillWidth: true
                Text { text: "大きさ " + panel.o.protection_size + "%"; color: Theme.c.ink }
                Slider {
                    objectName: "protectionSize"; Layout.fillWidth: true
                    from: 10; to: 100; stepSize: 1; value: panel.o.protection_size
                    onMoved: app.setOption("protection_size", value)
                }
                Text { text: "不透明度 " + panel.o.opacity + "%"; color: Theme.c.ink }
                Slider { objectName: "protectionOpacity"; Layout.fillWidth: true; from: 0; to: 100; stepSize: 1; value: panel.o.opacity; onMoved: app.setOption("opacity", value) }
            }
            SectionLabel { text: "解像度"; Layout.topMargin: 12 }
            MnSegmented {
                Layout.fillWidth: true
                options: [{value: 2400, label: "2400"}, {value: 3000, label: "3000"}]
                value: panel.o.resolution
                onPicked: (v) => app.setOption("resolution", v)
            }

            SectionLabel { text: "カメラ（ワイヤーフレーム）"; Layout.topMargin: 12 }
            MnSegmented {
                Layout.fillWidth: true
                options: [{value: "auto", label: "自動"}, {value: "three_quarter", label: "斜め3/4"}, {value: "front", label: "正面"}]
                value: panel.o.camera
                onPicked: (v) => app.setOption("camera", v)
            }

            SectionLabel { text: "除外するファイル"; Layout.topMargin: 12 }
            MnTextField {
                Layout.fillWidth: true
                placeholderText: "例: Mobile/*, *_old.fbx"
                text: panel.o.exclude_patterns
                onEditingFinished: app.setOption("exclude_patterns", text)
            }

            SectionLabel { text: "出力先"; Layout.topMargin: 12 }
            Text {
                text: panel.partsScope ? "解析したモデルの出力フォルダ内の parts に保存します" : panel.o.output_dir ? panel.o.output_dir + "\\MESHNOTE_Output" : "MESHNOTE.exe の隣（MESHNOTE_Output）"
                font.pixelSize: 12; color: Theme.c.ink2; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true
            }
            RowLayout {
                visible: !panel.partsScope
                spacing: 8
                MnButton { kind: "secondary"; compact: true; text: "フォルダを指定"; onClicked: panel.pickOutput() }
                MnButton { kind: "ghost"; compact: true; text: "MESHNOTE.exe の隣に戻す"; visible: panel.o.output_dir !== ""; onClicked: app.setOption("output_dir", "") }
            }

            SectionLabel { text: "解析エンジン"; Layout.topMargin: 12 }
            Text { text: app.blender.path || "—"; font.pixelSize: 11; color: Theme.c.ink3; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
            MnButton { kind: "ghost"; compact: true; text: "blender.exe を指定"; onClicked: panel.pickBlender() }

            RowLayout {
                Layout.topMargin: 16
                spacing: 8
                MnButton { kind: "ghost"; compact: true; text: "すべて既定に戻す"; onClicked: app.resetOptions() }
                MnButton { kind: "ghost"; compact: true; text: "ライセンス"; onClicked: app.openLicenses() }
            }
            Text { text: "MESHNOTE " + app.version; font.pixelSize: 11; color: Theme.c.ink3; Layout.topMargin: 6 }
        }
    }
    Rectangle {
        id: outputBar
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        height: footer.implicitHeight + 20
        color: Theme.c.surface
        Rectangle { width: parent.width; height: 1; color: Theme.c.line }
        ColumnLayout {
            id: footer
            anchors.centerIn: parent; width: parent.width - 48
            Text {
                Layout.fillWidth: true; elide: Text.ElideMiddle; color: Theme.c.ink2; font.pixelSize: 12
                text: !app.inputNames.length ? "作品をドロップしてください"
                    : panel.partsScope ? (models.currentText + " · " + panel.selected.length + " パーツ選択")
                    : ("作品全体 · " + app.inputNames.join("、"))
            }
            MnButton {
                objectName: "customExport"
                kind: "primary"; Layout.fillWidth: true
                text: "この設定でカスタマイズ出力"
                enabled: !app.busy && !panel.o.no_pages && app.inputNames.length > 0
                         && (!panel.partsScope || (models.currentIndex >= 0 && panel.selected.length > 0))
                onClicked: app.exportCustomized(panel.partsScope, models.currentIndex, panel.selected, individual.checked, partLabel.text)
            }
        }
    }
}
