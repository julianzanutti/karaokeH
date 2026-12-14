import QtQuick

Focusable {
    id: s
    property bool on: false
    signal toggled(bool v)
    implicitWidth: Theme.px(112)
    implicitHeight: Theme.px(58)
    onActivated: { app.sfx("toggle"); toggled(!on) }
    arrow: d => { if ((d === "left" && on) || (d === "right" && !on)) { activate(); return true } return false }
    Rectangle {
        anchors.fill: parent; radius: height / 2
        color: s.on ? Theme.accent : Theme.raised
        border.width: s.focused ? Theme.px(4) : 0; border.color: "white"
        Behavior on color { ColorAnimation { duration: Theme.fast } }
        Rectangle {
            width: height; height: parent.height - Theme.px(18); radius: height / 2; y: Theme.px(9); color: "white"
            x: s.on ? parent.width - width - Theme.px(9) : Theme.px(9)
            Behavior on x { NumberAnimation { duration: Theme.fast } }
        }
    }
    TapHandler { onTapped: { Nav.focus(s, true); s.activate() } }
}
