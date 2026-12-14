import QtQuick

ShaderEffect {
    id: b
    property bool running: true
    property real time: 0
    property real energy: 0
    property real bass: 0
    property real aspect: width / Math.max(1, height)
    property color tintA: "#ff3d7f"
    property color tintB: "#5b3dff"
    Behavior on tintA { ColorAnimation { duration: 900 } }
    Behavior on tintB { ColorAnimation { duration: 900 } }
    fragmentShader: "fondo.frag.qsb"
    // con la mitad de los cuadros alcanza para algo que se mueve tan lento
    Timer { interval: 33; repeat: true; running: b.running && b.visible; onTriggered: { b.time += 0.033; const l = app.bands(); b.bass = (l[1] + l[2] + l[3]) / 3; b.energy = app.energy() } }
}
