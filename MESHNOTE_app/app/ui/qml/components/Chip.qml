import QtQuick

Rectangle {
    id: chip
    property string text: ""
    property color tone: Theme.c.ink2
    implicitWidth: label.implicitWidth + 16
    implicitHeight: 22
    radius: 11
    color: Theme.alpha(tone, 0.10)
    Text { id: label; anchors.centerIn: parent; text: chip.text; color: chip.tone; font.family: Theme.sans; font.pixelSize: Theme.fsMicro; font.weight: Font.Medium }
}
