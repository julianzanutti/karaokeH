import QtQuick

// Cómo se toca un acorde: guitarra (6 cuerdas), piano (dos octavas) o bajo (4 cuerdas).
// shape: {name, guitar: {frets, base, barre}, piano: [teclas, 0 = Do], bass: {string, fret, note}}
Item {
    id: cs
    property var shape: null
    property string instrument: "guitarra"
    property bool lefty: false
    property real unit: 1 // escala
    property color ink: "white"
    property color dot: Theme.accent
    property bool showName: true
    readonly property var g: shape && shape.guitar && shape.guitar.frets ? shape.guitar : null
    implicitWidth: instrument === "piano" ? Theme.px(330 * unit) : instrument === "bajo" ? Theme.px(330 * unit) : Theme.px(190 * unit)
    implicitHeight: (showName ? Theme.px(56 * unit) : 0) + (instrument === "piano" ? Theme.px(120 * unit) : instrument === "bajo" ? Theme.px(130 * unit) : Theme.px(230 * unit))
    width: implicitWidth; height: implicitHeight

    T { id: nm; visible: cs.showName; anchors.horizontalCenter: parent.horizontalCenter; text: cs.shape ? cs.shape.name : ""; title: true; size: 44 * cs.unit; color: cs.ink }

    // ---------------------------------------------------------------- guitarra
    Item {
        id: gt
        visible: cs.instrument !== "piano" && cs.instrument !== "bajo" && !!cs.g
        anchors { top: cs.showName ? nm.bottom : parent.top; topMargin: Theme.px(6 * cs.unit); horizontalCenter: parent.horizontalCenter }
        width: Theme.px(150 * cs.unit); height: Theme.px(220 * cs.unit)
        readonly property real sw: width / 5      // entre cuerdas
        readonly property real fh: Theme.px(36 * cs.unit) // alto de un traste
        readonly property real y0: Theme.px(30 * cs.unit)
        readonly property int base: cs.g ? cs.g.base : 1
        function sx(i) { return (cs.lefty ? 5 - i : i) * sw }
        // cejuela o número de traste
        Rectangle { visible: gt.base <= 1; x: 0; y: gt.y0 - Theme.px(5 * cs.unit); width: parent.width; height: Theme.px(7 * cs.unit); color: cs.ink; radius: 2 }
        T { visible: gt.base > 1; anchors { right: parent.left; rightMargin: Theme.px(10 * cs.unit) } y: gt.y0 + gt.fh * 0.5 - height / 2; text: gt.base + "ª"; size: 24 * cs.unit; color: cs.ink }
        Repeater { model: 6; Rectangle { required property int index; x: gt.sx(index) - width / 2; y: gt.y0; width: Theme.px((index < 3 ? 3 : 2) * cs.unit); height: gt.fh * 5; color: Qt.alpha(cs.ink, 0.75) } }
        Repeater { model: 6; Rectangle { required property int index; x: 0; y: gt.y0 + index * gt.fh; width: gt.width; height: Theme.px(2 * cs.unit); color: Qt.alpha(cs.ink, 0.45) } }
        // cejilla
        Rectangle {
            readonly property var fr: cs.g ? cs.g.frets : []
            readonly property int b: cs.g ? cs.g.barre : 0
            readonly property int first: { for (let i = 0; i < 6; i++) if (fr[i] === b) return i; return -1 }
            visible: b > 0 && first >= 0
            readonly property real x0: gt.sx(first)
            readonly property real x1: gt.sx(5)
            x: Math.min(x0, x1) - Theme.px(12 * cs.unit); width: Math.abs(x1 - x0) + Theme.px(24 * cs.unit)
            y: gt.y0 + (b - gt.base + 0.5) * gt.fh - height / 2; height: Theme.px(22 * cs.unit); radius: height / 2; color: cs.dot
        }
        Repeater {
            model: cs.g ? cs.g.frets : []
            Item {
                required property int index
                required property int modelData
                x: gt.sx(index); y: 0
                T { visible: modelData <= 0; anchors.horizontalCenter: parent.left; y: 0; text: modelData < 0 ? "×" : "○"; size: 22 * cs.unit; color: modelData < 0 ? Qt.alpha(cs.ink, 0.6) : cs.ink }
                Rectangle { visible: modelData > 0; x: -width / 2; y: gt.y0 + (modelData - gt.base + 0.5) * gt.fh - height / 2; width: Theme.px(24 * cs.unit); height: width; radius: width / 2; color: cs.dot }
            }
        }
    }

    // ---------------------------------------------------------------- piano
    Item {
        id: pn
        visible: cs.instrument === "piano"
        anchors { top: cs.showName ? nm.bottom : parent.top; topMargin: Theme.px(8 * cs.unit); horizontalCenter: parent.horizontalCenter }
        readonly property var on: cs.shape && cs.shape.piano ? cs.shape.piano : []
        readonly property int lo: on.length ? Math.floor(Math.min(...on) / 12) * 12 : 0
        // un acorde con el bajo cambiado puede ocupar más de dos octavas: se dibujan tres, más angostas
        readonly property int keys: on.length && Math.max(...on) >= lo + 24 ? 21 : 14
        readonly property real ww: Theme.px(308 * cs.unit) / keys
        width: ww * keys; height: Theme.px(110 * cs.unit)
        function lit(k) { return on.indexOf(k) >= 0 }
        readonly property var whites: [0, 2, 4, 5, 7, 9, 11]
        Repeater { model: pn.keys; Rectangle {
            required property int index
            readonly property int k: pn.lo + Math.floor(index / 7) * 12 + pn.whites[index % 7]
            x: index * pn.ww; width: pn.ww - Theme.px(2); height: pn.height; radius: Theme.px(4)
            color: pn.lit(k) ? cs.dot : "#f4f0fa" } }
        Repeater { model: pn.keys; Rectangle {
            required property int index
            readonly property int n: pn.whites[index % 7]
            readonly property int k: pn.lo + Math.floor(index / 7) * 12 + n + 1
            visible: n !== 4 && n !== 11
            x: (index + 1) * pn.ww - width / 2 - Theme.px(1); width: pn.ww * 0.62; height: pn.height * 0.62; radius: Theme.px(3)
            color: pn.lit(k) ? Qt.lighter(cs.dot, 1.25) : "#1a1424" } }
    }

    // ---------------------------------------------------------------- bajo
    Item {
        id: bs
        visible: cs.instrument === "bajo"
        anchors { top: cs.showName ? nm.bottom : parent.top; topMargin: Theme.px(10 * cs.unit); horizontalCenter: parent.horizontalCenter; horizontalCenterOffset: Theme.px(20 * cs.unit) }
        width: Theme.px(270 * cs.unit); height: Theme.px(110 * cs.unit)
        readonly property var b: cs.shape && cs.shape.bass ? cs.shape.bass : ({ string: 0, fret: 0, note: "" })
        readonly property real fw: width / 6
        readonly property real sh: height / 4
        // cuerdas: de arriba abajo Sol Re La Mi (como se ve en una tablatura)
        Repeater { model: 4; Rectangle { required property int index; y: (index + 0.5) * bs.sh; width: bs.width; height: Theme.px((1.5 + index * 0.7) * cs.unit); color: Qt.alpha(cs.ink, 0.7) } }
        Repeater { model: 7; Rectangle { required property int index; x: index * bs.fw; width: Theme.px((index === 0 ? 6 : 2) * cs.unit); height: bs.height; color: Qt.alpha(cs.ink, index === 0 ? 0.9 : 0.4) } }
        Repeater { model: 4; T { required property int index; anchors.right: bs.left; anchors.rightMargin: Theme.px(26 * cs.unit); y: (index + 0.5) * bs.sh - height / 2; text: ["Sol", "Re", "La", "Mi"][index]; size: 17 * cs.unit; color: cs.ink } }
        Rectangle {
            readonly property int row: 3 - bs.b.string
            x: (bs.b.fret === 0 ? 0 : (Math.min(6, bs.b.fret) - 0.5) * bs.fw) - width / 2; y: (row + 0.5) * bs.sh - height / 2
            width: Theme.px(34 * cs.unit); height: width; radius: width / 2; color: cs.dot
            T { anchors.centerIn: parent; text: bs.b.fret; title: true; size: 19 * cs.unit; color: "white" }
        }
    }
}
