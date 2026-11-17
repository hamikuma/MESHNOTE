pragma Singleton
import QtQuick

QtObject {
    id: theme
    property bool dark: false
    readonly property var themes: app.tokens
    readonly property var c: themes[dark ? "graphite" : "porcelain"].ui
    readonly property var t: app.text
    readonly property string sans: "Noto Sans CJK JP"
    readonly property string latin: "Inter"
    readonly property int u: 8
    readonly property int radius: 10
    readonly property int radiusSmall: 6
    // type scale
    readonly property int fsDisplay: 34
    readonly property int fsTitle: 22
    readonly property int fsBody: 14
    readonly property int fsSmall: 12
    readonly property int fsMicro: 11
    function tr(key) { return t[key] !== undefined ? t[key] : key }
    function fmt(key, params) {
        var s = tr(key)
        for (var k in params) s = s.replace("{" + k + "}", params[k])
        return s
    }
    function alpha(col, a) { var q = Qt.color(col); return Qt.rgba(q.r, q.g, q.b, a) }
    function css(col, a) {
        var q = Qt.color(col)
        return "rgba(" + Math.round(q.r * 255) + "," + Math.round(q.g * 255) + "," + Math.round(q.b * 255) + "," + (a === undefined ? q.a : a) + ")"
    }
}
