import QtQuick
import QtQuick.Controls.Basic

Switch {
    id: s
    font.family: Theme.sans
    font.pixelSize: Theme.fsBody
    spacing: 10
    indicator: Rectangle {
        implicitWidth: 38; implicitHeight: 22
        x: s.leftPadding
        y: parent.height / 2 - height / 2
        radius: 11
        color: s.checked ? Theme.c.accent : Theme.alpha(Theme.c.ink, 0.16)
        Behavior on color { ColorAnimation { duration: 120 } }
        Rectangle {
            width: 16; height: 16; radius: 8
            y: 3
            x: s.checked ? parent.width - width - 3 : 3
            color: s.checked ? Theme.c.accentInk : Theme.c.surface
            Behavior on x { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
        }
        Rectangle { anchors.fill: parent; anchors.margins: -3; radius: 14; color: "transparent"; border.width: 2; border.color: Theme.c.focus; visible: s.visualFocus }
    }
    contentItem: Text {
        text: s.text
        font: s.font
        color: Theme.c.ink
        verticalAlignment: Text.AlignVCenter
        leftPadding: s.indicator.width + s.spacing
        wrapMode: Text.WordWrap
    }
}
