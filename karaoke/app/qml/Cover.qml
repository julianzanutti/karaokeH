import QtQuick
import QtQuick.Effects

// Portada con esquinas redondeadas; si el tema no tiene, un degradé con sus iniciales.
Item {
    id: c
    property string source: ""
    property string label: ""
    property int seed: 0
    property real radius: Theme.px(16)
    readonly property var pal: ["#ff3d7f", "#7b5cff", "#1fa8d6", "#d9a400", "#1fae66", "#e06a1f"]
    Rectangle {
        anchors.fill: parent; radius: c.radius; visible: img.status !== Image.Ready
        gradient: Gradient { GradientStop { position: 0; color: c.pal[c.seed % 6] } GradientStop { position: 1; color: Qt.darker(c.pal[(c.seed + 2) % 6], 1.6) } }
        T { anchors.centerIn: parent; title: true; size: Math.max(20, c.height / Theme.u * 0.36); text: c.label.split(/\s+/).filter(x => x).slice(0, 2).map(x => x[0]).join("").toUpperCase(); opacity: 0.85 }
    }
    Image {
        id: img
        anchors.fill: parent; source: c.source; asynchronous: true; fillMode: Image.PreserveAspectCrop; visible: false
        sourceSize.width: Math.max(320, Math.ceil(c.width / 320) * 320)
    }
    Rectangle { id: mask; anchors.fill: parent; radius: c.radius; visible: false; layer.enabled: true }
    MultiEffect { anchors.fill: parent; source: img; maskEnabled: true; maskSource: mask; visible: img.status === Image.Ready; maskThresholdMin: 0.5; maskSpreadAtMin: 1 }
}
