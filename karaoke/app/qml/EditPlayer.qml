import QtQuick

// Crear o editar un jugador.
Dialog {
    id: d
    property var player: null
    property string av: player ? player.avatar : "🎤"
    property string col: player ? player.color : "#ff3d7f"
    heading: player ? "Editar a " + player.name : "Jugador nuevo"
    boxWidth: 1060
    readonly property var avatars: ["🎤", "🎸", "🥁", "🎹", "🎷", "🦊", "🐱", "🐸", "🦄", "🐙", "👽", "🤖", "🔥", "⭐", "🌈", "💎"]
    readonly property var colors: ["#ff3d7f", "#3dd6ff", "#ffd23d", "#5dff9b", "#b43dff", "#ff8a3d", "#3dffb4", "#ff3df2"]
    function save() {
        const name = n.text.trim()
        if (!name) { app.sfx("error"); app.toast("Falta el nombre"); Nav.focus(n); return }
        const put = id => app.call("PATCH", "/api/players/" + id, { name: name, avatar: d.av, color: d.col }, (p, e) => { if (!e) { app.reloadPlayers(); d.done(p) } })
        if (player) put(player.id)
        else app.call("POST", "/api/players", { name: name }, (p, e) => { if (!e) put(p.id) })
    }
    Field { id: n; width: parent.width; preferred: true; hint: "¿Cómo te llamás?"; max: 24; text: d.player ? d.player.name : ""; onAccepted: d.save() }
    Flow {
        width: parent.width; spacing: Theme.px(12)
        Repeater { model: d.avatars; Focusable { id: a; required property string modelData; width: Theme.px(104); height: Theme.px(92); onActivated: { app.sfx("toggle"); d.av = modelData }
            Rectangle { anchors.fill: parent; radius: Theme.px(18); color: d.av === a.modelData ? Qt.alpha(d.col, 0.55) : Theme.raised; border.width: a.focused ? Theme.px(4) : 0; border.color: "white" }
            T { anchors.centerIn: parent; text: a.modelData; size: 46 } TapHandler { onTapped: { Nav.focus(a, true); a.activate() } } } }
    }
    Row {
        spacing: Theme.px(14)
        Repeater { model: d.colors; Focusable { id: c; required property string modelData; width: Theme.px(74); height: width; onActivated: { app.sfx("toggle"); d.col = modelData }
            Rectangle { anchors { fill: parent; margins: d.col === c.modelData ? 0 : Theme.px(10) } radius: width / 2; color: c.modelData; border.width: c.focused ? Theme.px(5) : 0; border.color: "white" }
            TapHandler { onTapped: { Nav.focus(c, true); c.activate() } } } }
    }
    Row {
        spacing: Theme.px(18)
        Btn { text: "Guardar"; primary: true; onActivated: d.save() }
        Btn { text: "Cancelar"; onActivated: d.done(undefined) }
        Btn { visible: !!d.player; text: "Borrar"; danger: true; onActivated: { const p = d.player; d.done(undefined); ui.ask("¿Borrar a " + p.name + "?", "Sus puntajes quedan como «Invitado».", "Borrar", true, () => app.call("DELETE", "/api/players/" + p.id, {}, () => app.reloadPlayers())) } }
    }
}
