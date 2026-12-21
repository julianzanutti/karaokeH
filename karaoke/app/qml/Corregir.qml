import QtQuick

// Corregir lo que salió mal: el acorde que suena, el compás, dónde cae el 1 y el pulso. Queda guardado en el tema y
// no se pierde si se vuelven a sacar los acordes.
Dialog {
    id: d
    readonly property var st: app.stageObj
    property var c: st.chordHere()
    property int root: 0
    property string q: ""
    property int bass: -1
    heading: "Corregir acordes y compás"
    boxWidth: 1060
    readonly property var kinds: [["", "mayor"], ["m", "menor"], ["7", "7"], ["m7", "m7"], ["maj7", "maj7"], ["sus4", "sus4"], ["sus2", "sus2"], ["add9", "add9"], ["9", "9"], ["m9", "m9"],
        ["6", "6"], ["m6", "m6"], ["dim", "dim"], ["dim7", "dim7"], ["m7b5", "m7b5"], ["aug", "aumentado"], ["7sus4", "7sus4"], ["mmaj7", "m(maj7)"], ["madd9", "m(add9)"], ["5", "5 (quinta)"], ["11", "11"], ["13", "13"]]
    function read() { c = st.chordHere(); if (c.ok) { root = c.root; q = c.q; bass = c.bass } }
    Component.onCompleted: read()
    Connections { target: d.st; function onChordsChanged() { d.wait = false; settle.restart() } }
    Timer { id: settle; interval: 60; onTriggered: d.read() }
    property bool wait: false
    readonly property string made: (c.names || [])[root] + q + (bass >= 0 && bass !== root ? "/" + (c.names || [])[bass] : "")
    readonly property bool same: !c.ok || (root === c.root && q === c.q && bass === c.bass)
    function put(all) { wait = true; st.editChord(c.t, root, q, bass, all) }
    component Say: T { width: parent.width; size: 21; color: Theme.soft; wrapMode: Text.Wrap }

    T { visible: !d.c.ok; width: parent.width; wrapMode: Text.Wrap; size: 24; color: Theme.gold; text: "Acá no suena ningún acorde. Para corregir uno, poné pausa justo cuando suena." }
    Column { visible: !!d.c.ok; width: parent.width; spacing: Theme.px(16)
        T { text: "Donde estás parado dice " + d.c.shown; size: 26 }
        Row { spacing: Theme.px(12)
            Spin { preferred: true; width: Theme.px(230); size: 26; value: d.root; options: (d.c.names || []).map((n, i) => ({ v: i, t: n })); onPicked: v => d.root = v }
            Spin { width: Theme.px(330); size: 26; value: d.q; options: d.kinds.map(k => ({ v: k[0], t: k[1] })); onPicked: v => d.q = v }
            Spin { width: Theme.px(380); size: 26; value: d.bass; options: [{ v: -1, t: "Bajo: el mismo" }].concat((d.c.names || []).map((n, i) => ({ v: i, t: "Bajo en " + n }))); onPicked: v => d.bass = v } }
        Row { spacing: Theme.px(12)
            Btn { primary: true; enabled: !d.same && !d.wait; text: "Cambiar solo este por " + d.made; onActivated: d.put(false) }
            Btn { enabled: !d.same && !d.wait; text: "Cambiar todos los " + d.c.shown; onActivated: d.put(true) } } }

    Rectangle { width: parent.width; height: 1; color: Theme.line }
    T { text: "Compás y pulso"; title: true; size: 30 }
    Row { spacing: Theme.px(12)
        Spin { width: Theme.px(330); size: 24; value: d.c.meter; options: [2, 3, 4, 5, 6, 7].map(n => ({ v: n, t: "Compás de " + n })); onPicked: v => { d.wait = true; d.st.editBeat("meter", v) } }
        Spin { width: Theme.px(430); size: 24; value: d.c.pulse; options: [{ v: 1, t: "Pulso: " + d.c.bpm + " bpm" }, { v: 0.5, t: "La mitad: " + d.c.bpm + " bpm" }, { v: 2, t: "El doble: " + d.c.bpm + " bpm" }]; onPicked: v => { d.wait = true; d.st.editBeat("pulse", v) } } }
    Row { spacing: Theme.px(12)
        T { text: "El 1 del compás"; size: 24; anchors.verticalCenter: parent.verticalCenter }
        Btn { icon: 0xE76B; text: "Un pulso antes"; size: 23; onActivated: { d.wait = true; d.st.editBeat("shift", -1) } }
        Btn { icon: 0xE76C; text: "Un pulso después"; size: 23; onActivated: { d.wait = true; d.st.editBeat("shift", 1) } } }
    Say { text: "Prendé el metrónomo para comprobarlo: el golpe agudo tiene que caer en el 1." }
    Row { spacing: Theme.px(12)
        Btn { visible: !!d.c.edited; danger: true; icon: 0xE7A7; text: "Volver a lo original"; onActivated: { d.wait = true; d.st.editReset() } }
        Btn { icon: 0xE749; text: "Cifrado en PDF"; onActivated: app.savePdf(d.st.songInfo.id, d.st.setupInfo.key || 0, d.st.setupInfo.capo || 0) }
        Btn { text: "Cerrar"; onActivated: d.done(undefined) } }
}
