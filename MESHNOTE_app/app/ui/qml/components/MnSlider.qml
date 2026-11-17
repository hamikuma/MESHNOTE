import QtQuick
import QtQuick.Controls.Basic

Slider {
    id: sl
    implicitHeight: 28
    background: Rectangle {
        x: sl.leftPadding; y: sl.topPadding + sl.availableHeight / 2 - height / 2
        width: sl.availableWidth; height: 4; radius: 2
        color: Theme.alpha(Theme.c.ink, 0.12)
        Rectangle { width: sl.visualPosition * parent.width; height: parent.height; radius: 2; color: Theme.c.accent }
    }
    handle: Rectangle {
        x: sl.leftPadding + sl.visualPosition * (sl.availableWidth - width)
        y: sl.topPadding + sl.availableHeight / 2 - height / 2
        width: 18; height: 18; radius: 9
        color: Theme.c.surface
        border.width: sl.visualFocus ? 3 : 1.5
        border.color: sl.visualFocus ? Theme.c.focus : Theme.c.accent
    }
}
