import QtQuick

// El tema entero en una tira: sus partes, dónde va y qué se repite. Tocar = ir ahí; arrastrar = repetir ese pedazo.
Item {
    id: m
    readonly property var st: app.stageObj
    readonly property real dur: Math.max(1, st.duration)
    readonly property var parts: st.chordView.sections || []
    property real from: -1
    property real to: -1
    function at(x) { return Math.max(0, Math.min(1, x / width)) * dur }
    function tone(n) { // el mismo color para la misma clase de parte: Estrofa 1 y Estrofa 2 son iguales
        let h = 7
        for (const c of n.replace(/[\d\s]+$/, "")) h = (h * 31 + c.charCodeAt(0)) % 997
        return (0.52 + 0.52 * ((h * 0.618) % 1)) % 1 // sin verdes: el verde es lo que se repite
    }
    height: Theme.px(44)
    Rectangle { anchors.fill: parent; color: "#d00b0711" }
    Repeater {
        model: m.parts
        Rectangle {
            required property var modelData
            required property int index
            readonly property real t0: Math.max(0, modelData.t + m.st.lyricsOffset)
            readonly property real t1: index + 1 < m.parts.length ? m.parts[index + 1].t + m.st.lyricsOffset : m.dur
            readonly property bool on: m.st.t + m.st.lyricsOffset >= t0 && m.st.t + m.st.lyricsOffset < t1
            x: m.width * t0 / m.dur; width: Math.max(2, m.width * (t1 - t0) / m.dur - Theme.px(3)); height: m.height
            color: Qt.hsva(m.tone(modelData.n), 0.55, on ? 0.75 : 0.42, 1)
            T { anchors { fill: parent; leftMargin: Theme.px(8) } verticalAlignment: Text.AlignVCenter; text: modelData.n; size: 18; color: parent.on ? "white" : "#d0ffffff"; elide: Text.ElideRight }
        }
    }
    Rectangle { visible: m.st.loopA >= 0; x: m.width * m.st.loopA / m.dur; height: m.height; color: Qt.alpha(Theme.green, 0.35); border.width: Theme.px(3); border.color: Theme.green
        width: m.st.loopB > 0 ? m.width * (m.st.loopB - m.st.loopA) / m.dur : Theme.px(4) }
    Rectangle { visible: m.to >= 0; x: m.width * Math.min(m.from, m.to) / m.dur; width: m.width * Math.abs(m.to - m.from) / m.dur; height: m.height; color: "#60ffffff" }
    Rectangle { x: m.width * Math.max(0, Math.min(1, (m.st.t + m.st.lyricsOffset) / m.dur)) - width / 2; width: Theme.px(5); height: m.height; color: "white" }
    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        property real x0
        onPressed: e => { x0 = e.x; m.from = m.at(e.x) }
        onPositionChanged: e => { if (pressed && (m.to >= 0 || Math.abs(e.x - x0) > Theme.px(14))) m.to = m.at(e.x) }
        onReleased: { if (m.to >= 0) m.st.loopRange(m.from, m.to); else m.st.seekTo(m.from); m.to = -1 }
        onCanceled: m.to = -1
    }
}
