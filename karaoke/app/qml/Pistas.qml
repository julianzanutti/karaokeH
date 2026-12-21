import QtQuick

// Llevarse un tema a Ableton (o cualquier DAW): las pistas separadas en WAV, alineadas a la grilla, y si se quiere
// también los MIDI (melodía con la letra, acordes, bajo y batería).
Dialog {
    id: d
    property int sid
    property var v: app.songInfo(sid)
    property bool midi: !!app.prefsMap.daw_midi
    readonly property var st: app.dawState
    readonly property bool mine: st.sid === sid
    readonly property bool busy: mine && !st.folder && !st.error && st.p !== undefined
    property bool chop: !!app.prefsMap.daw_sampler
    property bool started: false
    heading: "Pistas para un DAW o un sampler"
    boxWidth: 980

    T { width: parent.width; wrapMode: Text.Wrap; size: 23; color: Theme.soft
        text: "«" + (d.v ? d.v.title : "") + "» separado en pistas WAV de 24 bits: voz principal, coros, batería, bajo y guitarras y teclados. Todas del mismo largo y alineadas: se arrastran al principio de un proyecto de Ableton, FL Studio, Logic, Reaper o Cubase y suenan juntas, con la grilla en el tempo del tema." }
    Row { spacing: Theme.px(20)
        Toggle { on: d.midi; onToggled: v => { d.midi = v; app.setPref("daw_midi", v) } }
        Column { anchors.verticalCenter: parent.verticalCenter
            T { text: "Sumar los MIDI"; size: 24 }
            T { text: "Melodía de la voz (con la letra), acordes, bajo y batería. Unos segundos más."; size: 18; color: Theme.soft } } }
    Row { spacing: Theme.px(20)
        Toggle { on: d.chop; onToggled: v => { d.chop = v; app.setPref("daw_sampler", v) } }
        Column { anchors.verticalCenter: parent.verticalCenter
            T { text: "Sumar una carpeta para sampler"; size: 24 }
            T { text: "Loops cortados en el compás, golpes de batería, notas del bajo y frases de la voz."; size: 18; color: Theme.soft } } }
    T { visible: !!d.v && !d.v.ready || (!!d.v && d.v.refining); width: parent.width; wrapMode: Text.Wrap; size: 21; color: Theme.gold
        text: "El tema todavía se está preparando: las pistas se pueden guardar cuando termine de separar los instrumentos." }
    Column { visible: d.mine && (d.started || d.busy); width: parent.width; spacing: Theme.px(10)
        T { text: d.st.error ? d.st.error : d.st.folder ? "Listo: " + d.st.folder : (d.st.text || "") ; size: 21; width: parent.width; wrapMode: Text.Wrap; color: d.st.error ? Theme.bad : d.st.folder ? Theme.green : Theme.soft }
        Rectangle { visible: !d.st.error; width: parent.width; height: Theme.px(10); radius: 5; color: Theme.raised
            Rectangle { height: parent.height; radius: 5; width: parent.width * (d.st.folder ? 1 : (d.st.p || 0)); color: d.st.folder ? Theme.green : Theme.accent; Behavior on width { NumberAnimation { duration: 300 } } } } }
    Row { spacing: Theme.px(14)
        Btn { primary: true; preferred: true; icon: 0xE74E; text: d.busy ? "Guardando…" : "Guardar las pistas"; enabled: !!d.v && d.v.ready && !d.v.refining && !d.busy
            onActivated: { d.started = true; app.exportDaw(d.sid, d.midi, d.chop) } }
        Btn { icon: 0xE838; text: "Abrir la carpeta"; visible: d.mine && !!d.st.folder; onActivated: app.openFolder(d.st.folder) }
        Btn { icon: 0xE711; text: "Cerrar"; onActivated: d.done(undefined) } }
    T { width: parent.width; wrapMode: Text.Wrap; size: 18; color: Theme.soft
        text: "Se guardan en Música → «KaraokeH - Pistas», una carpeta por tema con el tempo en el nombre y un LEEME con cómo abrirlo. En Ajustes → Músicos se puede hacer solo con cada tema nuevo, o con todos los que ya tenés." }
}
