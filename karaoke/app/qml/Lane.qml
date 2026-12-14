import QtQuick

// Un carril de notas. Las barras están fijas en una cinta que se corre entera: moverla no cuesta nada.
Item {
    id: lane
    property var info: ({ players: [0] })
    property var bars: ({ size: 0.07, segs: [] })
    property var colors: []
    property real t: 0
    property int who: info.players[0]
    readonly property real past: 1.6
    readonly property real ahead: 4.6
    readonly property real pps: width / (past + ahead) // píxeles por segundo
    readonly property real headX: past * pps
    readonly property real pad: height * 0.1
    readonly property real bh: Math.max(height * 0.075, (height - pad * 2) * bars.size * 0.95)
    readonly property color tone: colors[who] || "white"
    clip: true
    // solo existen las barras cercanas (se renuevan cada 8 s): un tema entero son cientos
    readonly property int win: Math.floor(t / 8)
    readonly property var near: bars.segs.filter(s => s.t1 > win * 8 - 3 && s.t0 < win * 8 + 15)
    function yOf(v) { return height - pad - v * (height - pad * 2) }
    // la estela de la voz: un puñado fijo de rayitas que se reusan
    property int ti: 0
    property real lastT: -9
    property real lastY: 0
    function voice(y01, q, k, time) {
        who = k
        if (y01 < 0) { lastT = -9; head.visible = false; return }
        const y = yOf(y01), x = time * pps
        const c = q === 1 ? colors[k] : q > 0 ? Theme.gold : "#70ffffff"
        if (time - lastT < 0.15 && time > lastT && Math.abs(y - lastY) < height * 0.2) {
            const s = trail.itemAt(ti)
            ti = (ti + 1) % trail.count
            const x0 = lastT * pps, dx = x - x0, dy = y - lastY
            s.x = x0; s.y = lastY - s.height / 2; s.width = Math.sqrt(dx * dx + dy * dy) + s.height * 0.6; s.rotation = Math.atan2(dy, dx) * 180 / Math.PI; s.color = c; s.visible = true
        }
        lastT = time; lastY = y
        head.visible = true; head.y = y - head.height / 2; head.color = c
    }
    function reset() { for (let i = 0; i < trail.count; i++) trail.itemAt(i).visible = false; lastT = -9; head.visible = false }
    Rectangle { anchors.fill: parent; radius: Math.min(Theme.px(20), height / 4); color: "#73060310" }
    Item {
        x: lane.headX - lane.t * lane.pps
        height: parent.height
        Repeater {
            model: lane.near
            Rectangle {
                required property var modelData
                readonly property bool mine: modelData.own.some(o => lane.info.players.indexOf(o) >= 0)
                readonly property bool done: modelData.t1 < lane.t
                visible: modelData.t1 > lane.t - lane.past && modelData.t0 < lane.t + lane.ahead
                x: modelData.t0 * lane.pps; width: Math.max(Theme.px(6), (modelData.t1 - modelData.t0) * lane.pps - Theme.px(3))
                height: lane.bh; y: lane.yOf(modelData.y) - height / 2; radius: height / 2
                color: !mine ? "transparent" : modelData.gold ? Theme.gold : lane.info.players.length > 1 && modelData.own.length === 1 ? Qt.lighter(lane.colors[modelData.own[0]], 1.25) : "white"
                opacity: !mine ? 0.35 : done ? 0.25 : modelData.gold ? 1 : 0.85
                border.width: mine ? 0 : Theme.px(2); border.color: "white"
                Rectangle { visible: parent.mine && parent.modelData.gold && !parent.done && !Theme.lite; anchors { fill: parent; margins: -Theme.px(7) } radius: height / 2; color: "transparent"; border.width: Theme.px(5); border.color: "#59ffd23d" }
            }
        }
        Repeater { id: trail; model: 110; Rectangle { visible: false; height: lane.bh * 0.6; radius: height / 2; transformOrigin: Item.Left; antialiasing: true } }
    }
    Rectangle { x: lane.headX - width; width: Theme.px(60); height: parent.height; gradient: Gradient { orientation: Gradient.Horizontal; GradientStop { position: 0; color: "transparent" } GradientStop { position: 1; color: Qt.alpha(lane.tone, 0.28) } } }
    Rectangle { x: lane.headX - 1; width: Theme.px(3); height: parent.height; color: lane.tone }
    Rectangle { id: head; visible: false; x: lane.headX - width / 2; width: lane.bh * 1.15; height: width; radius: width / 2 }
}
