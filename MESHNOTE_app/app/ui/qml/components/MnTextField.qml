import QtQuick
import QtQuick.Controls.Basic

TextField {
    id: f
    implicitHeight: 40
    font.family: Theme.sans
    font.pixelSize: Theme.fsBody
    color: Theme.c.ink
    placeholderTextColor: Theme.c.ink3
    selectionColor: Theme.alpha(Theme.c.accent, 0.3)
    selectedTextColor: Theme.c.ink
    leftPadding: 12; rightPadding: 12
    background: Rectangle {
        radius: Theme.radiusSmall + 2
        color: Theme.c.surface
        border.width: f.activeFocus ? 2 : 1
        border.color: f.activeFocus ? Theme.c.focus : (f.hovered ? Theme.alpha(Theme.c.ink, 0.25) : Theme.c.line)
    }
}
