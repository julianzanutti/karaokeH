import QtQuick

Focusable {
    id: b
    property string text: ""
    property int icon: 0
    property bool primary: false
    property bool danger: false
    property bool on: false
    property real size: 26
    property color tint: danger ? Theme.bad : Theme.accent
    implicitHeight: Theme.px(size * 2.35)
    implicitWidth: row.implicitWidth + Theme.px(icon && !text ? size * 1.5 : size * 1.9)
    opacity: enabled ? 1 : 0.4
    onActivated: app.sfx(primary ? "select" : "toggle")
    Rectangle {
        anchors.fill: parent
        radius: height / 2
        color: b.focused ? (b.primary || b.danger ? b.tint : Theme.text) : b.primary ? Qt.alpha(b.tint, 0.85) : b.on ? Qt.alpha(b.tint, 0.4) : Theme.raised
        border.width: b.focused && (b.primary || b.danger) ? Theme.px(4) : 0
        border.color: "white"
        Behavior on color { ColorAnimation { duration: Theme.fast } }
    }
    scale: tap.pressed ? 0.97 : focused ? 1.03 : 1
    Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutBack } }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: Theme.px(b.size * 0.4)
        readonly property color ink: b.focused && !b.primary && !b.danger ? Theme.ink : "white"
        Icon { visible: b.icon > 0; code: b.icon; size: b.size * 0.95; color: row.ink; anchors.verticalCenter: parent.verticalCenter }
        T { visible: b.text !== ""; text: b.text; title: true; size: b.size; color: row.ink; anchors.verticalCenter: parent.verticalCenter }
    }
    TapHandler { id: tap; onTapped: { Nav.focus(b, true); b.activate() } }
}
