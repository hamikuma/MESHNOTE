import QtQuick
import QtQuick.Controls.Basic

CheckBox {
    id: cb
    font.family: Theme.sans
    font.pixelSize: Theme.fsSmall + 1
    spacing: 10
    indicator: Rectangle {
        implicitWidth: 18; implicitHeight: 18
        x: cb.leftPadding; y: parent.height / 2 - height / 2
        radius: 4
        color: cb.checked ? Theme.c.accent : Theme.c.surface
        border.width: cb.visualFocus ? 2 : 1
        border.color: cb.visualFocus ? Theme.c.focus : (cb.checked ? Theme.c.accent : Theme.alpha(Theme.c.ink, 0.3))
        Text { anchors.centerIn: parent; text: "✓"; visible: cb.checked; color: Theme.c.accentInk; font.pixelSize: 12; font.bold: true }
    }
    contentItem: Text {
        text: cb.text; font: cb.font; color: Theme.c.ink
        leftPadding: cb.indicator.width + cb.spacing
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
}
