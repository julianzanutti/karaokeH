import QtQuick

// Ventana encima de todo. Se abre con ui.dialog(url, props) y contesta por done(valor).
Item {
    id: d
    anchors.fill: parent
    property string heading: ""
    property real boxWidth: 900
    property var reply: null
    property Item back: null
    property bool navigable: false
    default property alias content: box.data
    function done(v) {
        if (gone) return
        gone = true
        app.sfx(v === undefined ? "back" : "close")
        Nav.pop(d, back)
        out.start()
        if (reply) reply(v)
    }
    property bool gone: false
    function input(a) { if (a === "back") { done(undefined); return true } return false }
    Component.onCompleted: { back = Nav.current; Nav.push(d); app.sfx("open") }
    Rectangle { anchors.fill: parent; color: "#b8060309"; MouseArea { anchors.fill: parent; hoverEnabled: true; onClicked: d.done(undefined) } }
    opacity: 0
    NumberAnimation on opacity { to: 1; duration: Theme.fast }
    NumberAnimation { id: out; target: d; property: "opacity"; to: 0; duration: Theme.fast; onFinished: d.destroy() }
    Rectangle {
        anchors.centerIn: parent
        width: Math.min(parent.width - Theme.px(80), Theme.px(d.boxWidth))
        height: col.implicitHeight + Theme.px(84)
        radius: Theme.px(34); color: "#f51d1429"; border.width: 1; border.color: Theme.line
        MouseArea { anchors.fill: parent; hoverEnabled: true }
        Column {
            id: col
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: Theme.px(42) }
            spacing: Theme.px(26)
            T { text: d.heading; title: true; size: 42; width: parent.width; wrapMode: Text.Wrap; visible: text !== "" }
            Column { id: box; width: parent.width; spacing: Theme.px(22) }
        }
    }
}
