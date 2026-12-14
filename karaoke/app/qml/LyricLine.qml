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
    implicitHeight: flow.implicitHeight
    Flow {
        id: flow
        // centrado: se mide el renglón más ancho posible y, si entra en uno, se ajusta a su largo
        property real need: { let w = 0; for (let i = 0; i < rep.count; i++) { const it = rep.itemAt(i); if (it) w += it.width + spacing } return w - spacing }
        width: Math.min(l.width, need + 2)
        anchors.horizontalCenter: parent.horizontalCenter
        spacing: Theme.px(l.size * 0.24)
        Repeater {
            id: rep
            model: l.words
            Item {
                id: w
                required property var modelData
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
