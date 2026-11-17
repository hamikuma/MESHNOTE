import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "../components"

// Detail mode: every customisation lives here (never persisted; basic mode stays drop-only).
Rectangle {
    id: panel
    signal pickOutput()
    signal pickBlender()
    color: Theme.c.surface
    Rectangle { width: 1; height: parent.height; color: Theme.c.line }
    readonly property var o: app.options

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

            Text { text: "詳細モード"; font.pixelSize: 16; font.weight: Font.DemiBold; color: Theme.c.ink }
            Text {
                text: "ここで変えた内容は、詳細モードがオンの間のドロップだけに使われます。再起動すると基本設定（シグネチャーリボン・2400px）に戻ります。"
                font.pixelSize: 12; color: Theme.c.ink3; wrapMode: Text.WordWrap; Layout.fillWidth: true; Layout.bottomMargin: 8
            }

            Text {
                text: "出力は常に transparent（透明）と white（白背景）の2つのフォルダに、同じファイル名で保存されます。"
                font.pixelSize: 12; color: Theme.c.ink2; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }

            SectionLabel { text: "公開保護レイヤーのデザイン"; Layout.topMargin: 12 }
            MnSegmented {
                Layout.fillWidth: true
                options: [{value: "image_frame", label: "フレーム（標準）"}, {value: "ribbon", label: "シグネチャーリボン"}, {value: "frame", label: "プリズムフレーム"}]
                value: panel.o.protection
                onPicked: (v) => app.setOption("protection", v)
            }
            Text {
                text: "図の上に、文字を含まない幾何学模様を1つ重ねます（一部は不透明）。無断転用の抑止が目的で、完全な保護ではありません。"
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
                text: panel.o.output_dir ? panel.o.output_dir + "\\MESHNOTE_Output" : "入力の隣（MESHNOTE_Output）"
                font.pixelSize: 12; color: Theme.c.ink2; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true
            }
            RowLayout {
                spacing: 8
                MnButton { kind: "secondary"; compact: true; text: "フォルダを指定"; onClicked: panel.pickOutput() }
                MnButton { kind: "ghost"; compact: true; text: "入力の隣に戻す"; visible: panel.o.output_dir !== ""; onClicked: app.setOption("output_dir", "") }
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
