import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Dialogs
import "components"
import "screens"

ApplicationWindow {
    id: win
    width: 1280; height: 860
    minimumWidth: 960; minimumHeight: 640
    visible: true
    title: "MESHNOTE"
    color: Theme.c.bg
    font.family: Theme.sans

    Component.onCompleted: Theme.dark = (Qt.styleHints.colorScheme === Qt.ColorScheme.Dark)
    Connections {
        target: Qt.styleHints
        function onColorSchemeChanged() { Theme.dark = (Qt.styleHints.colorScheme === Qt.ColorScheme.Dark) }
    }

    FolderDialog { id: folderDlg; title: "フォルダを選ぶ"; onAccepted: app.openPath(selectedFolder.toString()) }
    FolderDialog { id: outDlg; title: "出力先フォルダ"; onAccepted: app.setOption("output_dir", selectedFolder.toString()) }
    FileDialog {
        id: blenderDlg
        title: "blender.exe を選ぶ"
        nameFilters: ["blender (blender.exe blender)"]
        onAccepted: app.setBlenderPath(selectedFile.toString())
    }
    Shortcut { sequence: "Ctrl+O"; onActivated: if (!app.busy) folderDlg.open() }
    Shortcut { sequence: "Esc"; onActivated: if (app.busy) app.cancel() }

    header: Rectangle {
        height: 56
        color: Theme.c.bg
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 24; anchors.rightMargin: 20
            spacing: 12
            LogoMark {}
            Text {
                text: "MESHNOTE"
                font.family: Theme.latin; font.pixelSize: 15; font.weight: Font.DemiBold; font.letterSpacing: 3.2
                color: Theme.c.ink
            }
            Item { Layout.fillWidth: true }
            MnSwitch {
                objectName: "customizeSwitch"
                text: "カスタマイズ"
                font.pixelSize: 12
                checked: app.detailMode
                onToggled: app.setDetailMode(checked)
                ToolTip.visible: hovered
                ToolTip.text: "画像に出力するページと情報、公開保護レイヤーのデザイン・解像度・出力先などを変更します。通常は不要です（次回起動時は元に戻ります）。"
            }
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0
        HomeScreen {
            Layout.fillWidth: true; Layout.fillHeight: true
            onPickFolder: folderDlg.open()
            onCustomizeParts: { app.setDetailMode(true); detail.partsScope = true }
            onPickBlender: blenderDlg.open()
        }
        DetailPanel {
            id: detail
            visible: app.detailMode
            Layout.preferredWidth: 340; Layout.fillHeight: true
            onPickOutput: outDlg.open()
            onPickBlender: blenderDlg.open()
        }
    }

    // Keep the customization panel outside the normal image-generation drop target.
    DropArea {
        id: drop
        anchors.fill: parent
        anchors.rightMargin: detail.visible ? detail.width : 0
        onDropped: (d) => {
            if (!d.hasUrls || !d.urls.length) return
            var a = []; for (var i = 0; i < d.urls.length; i++) a.push(d.urls[i].toString())
            app.openPaths(a)
            d.acceptProposedAction()
        }
    }
    Rectangle {
        anchors.fill: drop
        visible: drop.containsDrag
        color: Theme.alpha(Theme.c.bg, 0.86)
        Rectangle {
            anchors.fill: parent; anchors.margins: 24; radius: 18
            color: "transparent"; border.width: 2; border.color: Theme.c.accent
            Text { anchors.centerIn: parent; text: "ドロップすると全モデルを解析して保存します"; font.pixelSize: 22; color: Theme.c.ink }
        }
    }

    Rectangle {
        id: toast
        property string msg: ""
        anchors.horizontalCenter: parent.horizontalCenter
        y: parent.height - 72
        radius: 8; height: 40; width: tt.implicitWidth + 40
        color: Theme.c.ink
        opacity: 0
        Text { id: tt; anchors.centerIn: parent; text: toast.msg; color: Theme.c.bg; font.pixelSize: Theme.fsBody }
        SequentialAnimation { id: toastAnim
            NumberAnimation { target: toast; property: "opacity"; to: 1; duration: 140 }
            PauseAnimation { duration: 1800 }
            NumberAnimation { target: toast; property: "opacity"; to: 0; duration: 240 }
        }
        Connections { target: app; function onToast(m) { toast.msg = m; toastAnim.restart() } }
    }
}
