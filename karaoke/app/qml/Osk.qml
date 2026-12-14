import QtQuick

// Teclado en pantalla para el mando: la cruceta se mueve, □/X borra, △/Y espacio, Start termina.
Item {
    id: k
    anchors.fill: parent
    property Item field: null
    property Item back: null
    property bool caps: false
    readonly property var rows: ["1234567890", "qwertyuiop", "asdfghjklñ", "zxcvbnm,.-"]
    function type(c) { field.text += caps ? c.toUpperCase() : c; app.sfx("tick") }
    function erase() { field.text = field.text.slice(0, -1); app.sfx("tick") }
    function finish(send) { Nav.pop(k, back); if (send) field.accepted(); k.destroy() }
    function input(a) {
        if (a === "back") finish(false)
        else if (a === "x") erase()
        else if (a === "y") type(" ")
        else if (a === "start") finish(true)
        else if (a === "lb" || a === "rb") caps = !caps
        else return false
        return true
    }
    Component.onCompleted: { back = Nav.current; Nav.push(k); app.sfx("open") }
    MouseArea { anchors.fill: parent; onClicked: k.finish(false) }
    Rectangle {
        anchors { bottom: parent.bottom; horizontalCenter: parent.horizontalCenter; bottomMargin: Theme.px(30) }
        width: Theme.px(1180); height: col.implicitHeight + Theme.px(60); radius: Theme.px(34); color: "#fa1d1429"; border.width: 1; border.color: Theme.line
        MouseArea { anchors.fill: parent }
        Column {
            id: col
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: Theme.px(30) }
            spacing: Theme.px(10)
            Rectangle {
                width: parent.width; height: Theme.px(70); radius: Theme.px(16); color: "white"
                T { anchors { fill: parent; leftMargin: Theme.px(20); rightMargin: Theme.px(20) } verticalAlignment: Text.AlignVCenter; text: k.field ? k.field.text + "▏" : ""; size: 32; color: Theme.ink; elide: Text.ElideLeft }
            }
            Repeater {
                model: k.rows
                Row {
                    id: line
                    required property string modelData
                    required property int index
                    spacing: Theme.px(10)
                    anchors.horizontalCenter: parent.horizontalCenter
                    Repeater {
                        model: line.modelData.split("")
                        Focusable {
                            id: key
                            required property string modelData
                            preferred: modelData === "g"
                            width: Theme.px(102); height: Theme.px(70)
                            onActivated: k.type(modelData)
                            Rectangle { anchors.fill: parent; radius: Theme.px(14); color: key.focused ? Theme.accent : Theme.raised }
                            T { anchors.centerIn: parent; text: k.caps ? key.modelData.toUpperCase() : key.modelData; title: true; size: 32 }
                            TapHandler { onTapped: key.activate() }
                        }
                    }
                }
            }
            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: Theme.px(14)
                Btn { text: "Mayús"; on: k.caps; onActivated: k.caps = !k.caps }
                Btn { text: "Espacio"; width: Theme.px(360); onActivated: k.type(" ") }
                Btn { text: "Borrar"; onActivated: k.erase() }
                Btn { text: "Listo"; primary: true; onActivated: k.finish(true) }
            }
            Hints { anchors.horizontalCenter: parent.horizontalCenter; items: [["x", "Borrar"], ["y", "Espacio"], ["start", "Listo"], ["back", "Cerrar"]] }
        }
    }
}
