import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "../components"

// カスタマイズ (internally "detail mode"): every customisation lives here
// (never persisted; basic mode stays drop-only with every page and element).
Rectangle {
    id: panel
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
                text: "ここで変えた内容は、カスタマイズがオンの間のドロップと「直前の入力をこの設定で再出力」だけに使われます。オフにするか再起動すると基本設定（すべてのページ・フレーム（標準）・2400px・MESHNOTE.exe の隣に保存）に戻ります。"
                font.pixelSize: 12; color: Theme.c.ink3; wrapMode: Text.WordWrap; Layout.fillWidth: true; Layout.bottomMargin: 8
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
                items: [{key: "show_uv_layout", label: "UV展開"}, {key: "show_uv_overlap_note", label: "UVの重なり表示（赤い斜線）"}]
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
                text: "04 は、モデルにシェイプキーかアニメーションがある場合だけ作成されます。外した要素の場所は、残りの要素が使います。"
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
                text: panel.o.output_dir ? panel.o.output_dir + "\\MESHNOTE_Output" : "MESHNOTE.exe の隣（MESHNOTE_Output）"
                font.pixelSize: 12; color: Theme.c.ink2; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true
            }
            RowLayout {
                spacing: 8
                MnButton { kind: "secondary"; compact: true; text: "フォルダを指定"; onClicked: panel.pickOutput() }
                MnButton { kind: "ghost"; compact: true; text: "MESHNOTE.exe の隣に戻す"; visible: panel.o.output_dir !== ""; onClicked: app.setOption("output_dir", "") }
            }

            SectionLabel { text: "再解析"; Layout.topMargin: 12 }
            MnButton {
                kind: "primary"; compact: true
                text: "直前の入力をこの設定で再出力"
                enabled: panel.o.has_last && !app.busy
                onClicked: app.rerunLast()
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
}
