import QtQuick
import QtQuick.Controls.Basic

Button {
    id: b
    property string kind: "secondary" // primary | secondary | ghost | danger
    property bool compact: false
    implicitHeight: compact ? 32 : 40
    leftPadding: compact ? 12 : 18
    rightPadding: compact ? 12 : 18
    font.family: Theme.sans
    font.pixelSize: compact ? Theme.fsSmall : Theme.fsBody
    font.weight: Font.Medium
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    Accessible.name: text

    contentItem: Text {
        text: b.text
        font: b.font
        color: b.kind === "primary" ? Theme.c.accentInk
             : b.kind === "danger" ? Theme.c.danger
             : Theme.c.ink
        opacity: b.enabled ? 1 : 0.4
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: Rectangle {
        radius: Theme.radiusSmall + 2
        color: b.kind === "primary"
               ? (b.down ? Qt.darker(Theme.c.accent, 1.15) : b.hovered ? Qt.lighter(Theme.c.accent, 1.08) : Theme.c.accent)
               : b.kind === "ghost" ? (b.hovered ? Theme.alpha(Theme.c.ink, 0.06) : "transparent")
               : (b.down ? Theme.alpha(Theme.c.ink, 0.10) : b.hovered ? Theme.alpha(Theme.c.ink, 0.06) : Theme.c.surface)
        border.width: b.kind === "secondary" || b.kind === "danger" ? 1 : 0
        border.color: b.kind === "danger" ? Theme.alpha(Theme.c.danger, 0.5) : Theme.c.line
        opacity: b.enabled ? 1 : 0.55
        Behavior on color { ColorAnimation { duration: 120 } }
        Rectangle {
            anchors.fill: parent; anchors.margins: -3
            radius: parent.radius + 3
            color: "transparent"
            border.width: 2
            border.color: Theme.c.focus
            visible: b.visualFocus
        }
    }
}
