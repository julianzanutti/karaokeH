import QtQuick

// Selector ◀ valor ▶. options: [{v, t}]
Focusable {
    id: s
    property var options: []
    property var value
    property real size: 26
    signal picked(var v)
    readonly property int at: { for (let i = 0; i < options.length; i++) if (String(options[i].v) === String(value)) return i; return 0 }
    implicitWidth: Theme.px(440)
    implicitHeight: Theme.px(size * 2.3)
    function step(d) {
        if (!options.length) return
        const i = (at + d + options.length) % options.length
        app.sfx("toggle")
        picked(options[i].v)
    }
    arrow: d => { if (d === "left" || d === "right") { step(d === "right" ? 1 : -1); return true } return false }
    onActivated: step(1)
    Rectangle {
        anchors.fill: parent; radius: Theme.px(14)
        color: s.focused ? Theme.text : Theme.raised
        Behavior on color { ColorAnimation { duration: Theme.fast } }
    }
    readonly property color ink: focused ? Theme.ink : Theme.text
    Icon {
        id: l; code: 0xE76B; size: s.size * 0.7; color: s.ink; width: parent.height; height: parent.height; opacity: s.options.length > 1 ? 0.8 : 0.15
        TapHandler { onTapped: { Nav.focus(s, true); s.step(-1) } }
    }
    T {
        anchors { left: l.right; right: r.left; verticalCenter: parent.verticalCenter }
        text: s.options.length ? s.options[s.at].t : "—"; title: true; size: s.size; color: s.ink; horizontalAlignment: Text.AlignHCenter
    }
    Icon {
        id: r; anchors.right: parent.right; code: 0xE76C; size: s.size * 0.7; color: s.ink; width: parent.height; height: parent.height; opacity: l.opacity
        TapHandler { onTapped: { Nav.focus(s, true); s.step(1) } }
    }
    WheelHandler { enabled: s.focused; onWheel: e => s.step(e.angleDelta.y < 0 ? 1 : -1) }
}
