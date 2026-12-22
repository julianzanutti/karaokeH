import QtQuick
import QtQuick.Effects

// Una línea de letra que se va pintando palabra por palabra. Cada palabra son dos textos: el blanco y, encima, el de
// color recortado hasta donde va la voz (lo mueve la placa de video: no se vuelve a dibujar nada).
Item {
    id: l
    property var line: null
    property real t: 0
    property real size: 84
    property color color: Theme.accent
    property string fx: "wipe"
    property string face: Theme.display
    readonly property var words: line ? line.words : []
    // Dónde va cada palabra: centradas, y si no entran en un renglón, repartidas en renglones parejos
    readonly property var spots: {
        const n = rep.count, gap = Theme.px(size * 0.24), ws = []
        for (let i = 0; i < n; i++) { const it = rep.itemAt(i); if (!it) return []; ws.push(it.width) }
        const cut = max => { const rows = [[]]; let w = 0; ws.forEach((x, i) => { if (w && w + gap + x > max) { rows.push([]); w = 0 } rows[rows.length - 1].push(i); w += (w ? gap : 0) + x }); return rows }
        let rows = cut(width)
        for (let lo = 0, hi = width, k = rows.length, i = 0; k > 1 && i < 9; i++) { const m = (lo + hi) / 2, r = cut(m); if (r.length === k) { hi = m; rows = r } else lo = m }
        const out = [], h = n && rep.itemAt(0) ? rep.itemAt(0).height : 0
        rows.forEach((r, y) => { let x = (width - r.reduce((s, i) => s + ws[i] + gap, -gap)) / 2; for (const i of r) { out[i] = [x, y * h]; x += ws[i] + gap } })
        out.high = rows.length * h
        return out
    }
    implicitHeight: spots.high || 0
    Item {
        anchors.fill: parent
        Repeater {
            id: rep
            model: l.words
            Item {
                id: w
                required property var modelData
                required property int index
                x: l.spots[index] ? l.spots[index][0] : 0; y: l.spots[index] ? l.spots[index][1] : 0
                readonly property real p: Math.max(0, Math.min(1, (l.t - modelData.start) / Math.max(0.05, modelData.end - modelData.start)))
                readonly property bool now: p > 0 && p < 1
                width: a.implicitWidth; height: a.implicitHeight
                scale: l.fx === "bounce" && now ? 1.1 : 1
                transformOrigin: Item.Bottom
                Behavior on scale { NumberAnimation { duration: 110; easing.type: Easing.OutCubic } }
                Text { id: a; text: w.modelData.w; color: "white"; style: Text.Outline; styleColor: "#e6000000"; font { family: l.face; weight: Font.Bold; pixelSize: Theme.px(l.size) } }
                Item {
                    width: parent.width * w.p; height: parent.height; clip: true; visible: w.p > 0
                    Text { text: w.modelData.w; color: l.color; style: Text.Outline; styleColor: "#e6000000"; font: a.font }
                }
                layer.enabled: l.fx === "glow" && now && !Theme.lite
                layer.effect: MultiEffect { shadowEnabled: true; shadowColor: l.color; shadowBlur: 1; shadowHorizontalOffset: 0; shadowVerticalOffset: 0; autoPaddingEnabled: true; blurMax: 48 }
            }
        }
    }
}
