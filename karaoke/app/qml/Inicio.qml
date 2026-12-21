import QtQuick

// Al abrir: ¿karaoke (cantar con amigos, simple) o ensayo (acordes, instrumentos, metrónomo)?
Page {
    id: p
    hints: [["lr", "Cambiar"], ["ok", "Entrar"], ["back", "Salir"]]
    readonly property var options: [
        { id: "karaoke", icon: "🎤", title: "Karaoke", color: "#ff3d7f",
          text: "Para cantar con amigos o en familia. Elegís el tema, cantás y suma puntos. Los celulares eligen temas y los mandan a la tele.",
          bullets: ["Temas por género", "Puntaje y ranking de la noche", "Cola desde los celulares"] },
        { id: "ensayo", icon: "🎸", title: "Ensayo", color: "#3dd6ff",
          text: "Para músicos que ensayan covers. Todo lo del karaoke más los acordes, cada instrumento por separado y metrónomo.",
          bullets: ["Acordes y cifrado sincronizados", "Sacar la voz, la guitarra o la batería", "Tono, velocidad y metrónomo"] }]
    function opened() { Nav.focus(app.appMode === "ensayo" ? cards.itemAt(1) : cards.itemAt(0), true) }
    function choose(m) { app.sfx("select"); app.setAppMode(m); ui.go("Songs") }
    Binding { target: ui; property: "tint"; value: Nav.current && Nav.current.mid ? (Nav.current.mid === "ensayo" ? "#3dd6ff" : "#ff3d7f") : Theme.accent }

    Column {
        anchors.centerIn: parent
        anchors.verticalCenterOffset: -Theme.px(40)
        spacing: Theme.px(54)
        Row { anchors.horizontalCenter: parent.horizontalCenter; spacing: Theme.px(22)
            T { text: "Karaoke"; title: true; size: 96; anchors.verticalCenter: parent.verticalCenter }
            Rectangle { width: Theme.px(104); height: Theme.px(112); radius: Theme.px(20); color: Theme.accent; rotation: -6; anchors.verticalCenter: parent.verticalCenter; T { anchors.centerIn: parent; text: "H"; title: true; size: 96 } } }
        T { anchors.horizontalCenter: parent.horizontalCenter; text: "¿Qué hacemos hoy?"; size: 38; color: Theme.soft }
        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: Theme.px(48)
            Repeater {
                id: cards
                model: p.options
                Focusable {
                    id: c
                    required property var modelData
                    readonly property string mid: modelData.id
                    width: Theme.px(720); height: Theme.px(520)
                    onActivated: p.choose(modelData.id)
                    scale: focused ? 1.04 : 1
                    Behavior on scale { NumberAnimation { duration: Theme.mid; easing.type: Easing.OutCubic } }
                    Rectangle {
                        anchors.fill: parent; radius: Theme.px(40)
                        color: c.focused ? Qt.alpha(c.modelData.color, 0.9) : Theme.panel
                        border.width: c.focused ? Theme.px(6) : Theme.px(2); border.color: c.focused ? "white" : Theme.line
                        Behavior on color { ColorAnimation { duration: Theme.mid } }
                    }
                    Column {
                        anchors { fill: parent; margins: Theme.px(48) }
                        spacing: Theme.px(18)
                        Row { spacing: Theme.px(24)
                            T { text: c.modelData.icon; size: 92; anchors.verticalCenter: parent.verticalCenter }
                            T { text: c.modelData.title; title: true; size: 80; anchors.verticalCenter: parent.verticalCenter } }
                        T { width: parent.width; text: c.modelData.text; size: 27; wrapMode: Text.Wrap; color: c.focused ? "white" : Theme.soft; maximumLineCount: 4 }
                        Item { width: 1; height: Theme.px(4) }
                        Repeater { model: c.modelData.bullets; T { required property string modelData; text: "✓  " + modelData; size: 26; title: true; width: parent.width } }
                    }
                    T { visible: app.appMode === c.modelData.id; anchors { right: parent.right; top: parent.top; margins: Theme.px(30) } text: "La última vez"; size: 20; color: c.focused ? "white" : Theme.soft }
                    TapHandler { onTapped: p.choose(c.modelData.id) }
                }
            }
        }
        T { anchors.horizontalCenter: parent.horizontalCenter; text: "Se puede cambiar cuando quieras con el botón de arriba a la izquierda."; size: 24; color: Theme.soft }
    }
    Hints { items: p.hints; anchors { left: parent.left; leftMargin: Theme.px(64); bottom: parent.bottom; bottomMargin: Theme.px(28) } }
}
