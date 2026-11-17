import QtQuick

// A quad split into two triangles: the smallest unit of a mesh.
Canvas {
    id: m
    property color ink: Theme.c.ink
    property color accent: Theme.c.accent
    width: 22; height: 22
    onInkChanged: requestPaint()
    onPaint: {
        var c = getContext("2d"); c.reset();
        var s = width, p = 2;
        c.lineWidth = 1.6; c.strokeStyle = Theme.css(m.ink, 1); c.lineJoin = "round";
        c.beginPath(); c.rect(p, p, s - 2*p, s - 2*p); c.stroke();
        c.strokeStyle = Theme.css(m.accent, 1);
        c.beginPath(); c.moveTo(p, s - p); c.lineTo(s - p, p); c.stroke();
        c.fillStyle = Theme.css(m.accent, 1);
        c.beginPath(); c.arc(s - p, p, 2.4, 0, Math.PI * 2); c.fill();
    }
}
