import QtQuick
import QtQuick.Layouts

// Protection design picker: a small thumbnail of every design (2 columns).
// options: [{value, label, thumb}]  (thumb: file URL of a transparent PNG, shown on white like the white output;
// "" for the "なし" card)
GridLayout {
    id: picker
    property var options: []
    property var value
    signal picked(var value)
    columns: 2
    columnSpacing: 8
    rowSpacing: 8

    Repeater {
        model: picker.options
        delegate: Rectangle {
            id: card
            required property var modelData
            property bool sel: picker.value === modelData.value
            objectName: "design_" + modelData.value
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            implicitHeight: thumbBox.height + lbl.implicitHeight + 18
            radius: Theme.radiusSmall + 2
            color: sel ? Theme.alpha(Theme.c.accent, 0.08) : (ma.containsMouse ? Theme.alpha(Theme.c.ink, 0.04) : Theme.c.surface)
            border.width: sel ? 2 : 1
            border.color: sel ? Theme.c.accent : Theme.c.line
            activeFocusOnTab: true
            Accessible.role: Accessible.RadioButton
            Accessible.name: modelData.label
            Accessible.checked: sel
            Keys.onSpacePressed: picker.picked(modelData.value)
            Keys.onReturnPressed: picker.picked(modelData.value)
            Behavior on color { ColorAnimation { duration: 100 } }

            Rectangle {
                id: thumbBox
                x: 6; y: 6
                width: card.width - 12
                height: Math.round(width * 0.6)
                radius: Theme.radiusSmall
                color: "#FFFFFF"
                border.width: 1
                border.color: Theme.alpha(Theme.c.ink, 0.08)
                clip: true
                Text {  // "なし": no artwork to show
                    anchors.centerIn: parent
                    visible: card.modelData.thumb === ""
                    text: card.modelData.value === "custom_image" ? "ユーザー画像" : "透かしなし"
                    font.family: Theme.sans
                    font.pixelSize: Theme.fsSmall
                    color: "#8A8F98"
                }
                Image {
                    visible: card.modelData.thumb !== ""
                    anchors.fill: parent
                    anchors.margins: 2
                    source: card.modelData.thumb
                    fillMode: Image.PreserveAspectFit
                    smooth: true
                    mipmap: true
                    asynchronous: true
                }
            }
            Text {
                id: lbl
                anchors.top: thumbBox.bottom; anchors.topMargin: 5
                anchors.horizontalCenter: parent.horizontalCenter
                width: card.width - 12
                horizontalAlignment: Text.AlignHCenter
                text: (card.sel ? "✓ " : "") + card.modelData.label
                font.family: Theme.sans
                font.pixelSize: Theme.fsSmall
                font.weight: card.sel ? Font.DemiBold : Font.Normal
                color: card.sel ? Theme.c.ink : Theme.c.ink2
                elide: Text.ElideRight
            }
            Rectangle {
                anchors.fill: parent; anchors.margins: -3; radius: parent.radius + 3
                color: "transparent"; border.width: 2; border.color: Theme.c.focus
                visible: card.activeFocus
            }
            MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: picker.picked(card.modelData.value) }
        }
    }
}
