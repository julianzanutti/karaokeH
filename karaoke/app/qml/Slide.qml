import QtQuick

Focusable {
    id: s
    property real from: 0
    property real to: 1
    property real step: 0.05
    property real value: 0
    property var fmt: v => Math.round(v * 100) + " %"
    signal changed(real v)
    implicitWidth: Theme.px(440)
    implicitHeight: Theme.px(58)
    function put(v) {
        v = Math.round(Math.max(from, Math.min(to, v)) / step) * step
        v = Math.round(v * 1000) / 1000
        if (Math.abs(v - value) > 1e-6) changed(v)
    }
    arrow: d => { if (d === "left" || d === "right") { put(value + (d === "right" ? step : -step)); app.sfx("tick"); return true } return false }
    Rectangle { anchors.fill: parent; radius: Theme.px(14); color: s.focused ? Theme.text : Theme.raised; Behavior on color { ColorAnimation { duration: Theme.fast } } }
    Item {
        id: track
        anchors { left: parent.left; right: val.left; leftMargin: Theme.px(22); rightMargin: Theme.px(8); verticalCenter: parent.verticalCenter }
        height: Theme.px(10)
        Rectangle { anchors.fill: parent; radius: height / 2; color: s.focused ? "#30000000" : "#33ffffff" }
        Rectangle { height: parent.height; radius: height / 2; color: Theme.accent; width: Math.max(height, parent.width * (s.value - s.from) / (s.to - s.from)) }
    }
    T { id: val; anchors { right: parent.right; rightMargin: Theme.px(18); verticalCenter: parent.verticalCenter } width: Theme.px(104); horizontalAlignment: Text.AlignRight; text: s.fmt(s.value); title: true; size: 25; color: s.focused ? Theme.ink : Theme.text }
    DragHandler { target: null; xAxis.enabled: true; yAxis.enabled: false; onCentroidChanged: if (active) s.put(s.from + (centroid.position.x - track.x) / track.width * (s.to - s.from)) }
    TapHandler { onTapped: p => { Nav.focus(s, true); s.put(s.from + (p.position.x - track.x) / track.width * (s.to - s.from)) } }
}
