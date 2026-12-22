import QtQuick

// Los acordes de un tema: de dónde salieron y cómo cambiarlos (otra versión del cifrado, un enlace o solo del audio).
Dialog {
    id: m
    property int sid
    property var v: app.songInfo(sid)
    property var found: null // otras versiones de Ultimate Guitar
    property bool looking: false
    heading: "Acordes de " + v.title
    boxWidth: 1000
    readonly property string state: v.chords
    T {
        width: parent.width; size: 26; color: Theme.soft; wrapMode: Text.Wrap
        text: m.state === "web" ? "Salieron de un cifrado de internet y se acomodaron a lo que suena en el tema (tono, cejilla y tiempos)."
            : m.state === "audio" ? "Se sacaron solo del audio: no se encontró el cifrado en Ultimate Guitar ni en LaCuerda. Pueden tener errores en acordes raros."
            : m.state === "none" ? "No se pudieron sacar. Probá con un cifrado elegido a mano."
            : v.ready ? "Se están sacando de fondo (unos segundos)." : "Se sacan cuando el tema termina de prepararse."
    }
    Column {
        width: parent.width; spacing: Theme.px(12)
        visible: !!m.found
        T { text: m.found && m.found.length ? "Otras versiones (la mejor arriba)" : "No se encontraron otras versiones."; size: 24; color: Theme.soft }
        Repeater {
            model: m.found || []
            Btn { required property var modelData; width: parent.width; size: 22; text: modelData.artist + " – " + modelData.title + "  ·  ★ " + modelData.rating + " (" + modelData.votes + " votos)"
                onActivated: { app.redoChords(m.sid, modelData.url, false); m.done(true) } }
        }
    }
    Field { id: link; width: parent.width; size: 23; icon: 0xE71B; hint: "O pegá el enlace de un cifrado (Ultimate Guitar o LaCuerda)"; onAccepted: go.activate() }
    Flow {
        width: parent.width; spacing: Theme.px(16)
        Btn { id: go; text: "Usar ese enlace"; primary: true; enabled: link.text.trim().startsWith("https://"); onActivated: { app.redoChords(m.sid, link.text.trim(), false); m.done(true) } }
        Btn { text: m.looking ? "Buscando…" : "Ver otras versiones"; preferred: true; enabled: !m.looking && !m.found
            onActivated: { m.looking = true; app.call("GET", "/api/songs/" + m.sid + "/chords/options", {}, (r, e) => { if (m) { m.looking = false; m.found = r || [] } }) } }
        Btn { text: "Cifrado en PDF"; icon: 0xE749; visible: !!m.v.chords && m.state !== "none"; onActivated: { app.savePdf(m.sid, 0, 0); m.done(true) } }
        Btn { text: "Solo del audio"; onActivated: { app.redoChords(m.sid, "", true); m.done(true) } }
    }
}
