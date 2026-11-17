import QtQuick
import QtQuick.Layouts

// options: [{value, label}]
Rectangle {
    id: seg
    property var options: []
    property var value
    signal picked(var value)
    implicitHeight: 36
    radius: Theme.radiusSmall + 2
    color: Theme.alpha(Theme.c.ink, 0.05)
    border.width: 1
    border.color: Theme.c.line
    Accessible.role: Accessible.PageTabList

    RowLayout {
        anchors.fill: parent
        anchors.margins: 3
        spacing: 3
        Repeater {
            model: seg.options
            delegate: Rectangle {
                id: opt
                required property var modelData
                property bool sel: seg.value === modelData.value
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: Theme.radiusSmall
                color: sel ? Theme.c.surface : (ma.containsMouse ? Theme.alpha(Theme.c.ink, 0.05) : "transparent")
                border.width: sel ? 1 : 0
                border.color: Theme.c.line
                activeFocusOnTab: true
                Accessible.role: Accessible.PageTab
                Accessible.name: modelData.label
                Accessible.checked: sel
                Keys.onSpacePressed: seg.picked(modelData.value)
                Keys.onReturnPressed: seg.picked(modelData.value)
                Behavior on color { ColorAnimation { duration: 100 } }
                Text {
                    anchors.centerIn: parent
                    text: opt.modelData.label
                    font.family: Theme.sans
                    font.pixelSize: Theme.fsSmall
                    font.weight: opt.sel ? Font.DemiBold : Font.Normal
                    color: opt.sel ? Theme.c.ink : Theme.c.ink2
                }
                Rectangle {
                    anchors.fill: parent; anchors.margins: -2; radius: parent.radius + 2
                    color: "transparent"; border.width: 2; border.color: Theme.c.focus
                    visible: opt.activeFocus
                }
                MouseArea { id: ma; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: seg.picked(opt.modelData.value) }
            }
        }
    }
}
