import QtQuick

Item {
    id: sp
    property int size: 18
    property color color: Theme.c.accent
    width: size; height: size
    Canvas {
        id: cv
        anchors.fill: parent
        onPaint: {
            var ctx = getContext("2d"); ctx.reset();
            ctx.lineWidth = Math.max(2, sp.size / 9); ctx.lineCap = "round";
            ctx.strokeStyle = Theme.css(sp.color, 0.18);
            ctx.beginPath(); ctx.arc(width/2, height/2, width/2 - ctx.lineWidth, 0, Math.PI*2); ctx.stroke();
            ctx.strokeStyle = Theme.css(sp.color, 1);
            ctx.beginPath(); ctx.arc(width/2, height/2, width/2 - ctx.lineWidth, 0, Math.PI*0.6); ctx.stroke();
        }
        RotationAnimator on rotation { from: 0; to: 360; duration: 900; loops: Animation.Infinite; running: sp.visible }
    }
}
