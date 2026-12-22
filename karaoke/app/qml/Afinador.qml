import QtQuick

// Afinador: escucha un micrófono y dice qué cuerda es y para dónde girar la clavija.
Dialog {
    id: d
    property string instrument: "guitarra"
    property int cents: 0 // lo corrido que está el tema respecto de La 440
    property bool follow: false // afinar con el tema, no con el 440
    property var now: ({ midi: -1, level: 0 })
    property real shown: 0 // cents, suavizado
    property int note: -1
    readonly property real a4: app.prefsMap.tuner_a4 || 440
    readonly property var strings: ({ guitarra: [40, 45, 50, 55, 59, 64], bajo: [28, 33, 38, 43] })[instrument] || []
    readonly property var names: app.prefsMap.chord_names === "latin" ? ["Do", "Do#", "Re", "Re#", "Mi", "Fa", "Fa#", "Sol", "Sol#", "La", "La#", "Si"] : ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    readonly property bool inTune: note >= 0 && Math.abs(shown) < 5
    heading: "Afinador"
    boxWidth: 1000
    Component.onCompleted: app.tunerStart()
    Component.onDestruction: app.tunerStop()
    function feed(x) {
        now = x
        if (x.midi < 0) { quiet.start(); return }
        quiet.stop()
        const m = x.midi - 12 * Math.log2(a4 / 440) - (follow ? cents / 100 : 0)
        let n = Math.round(m)
        if (strings.length) { n = strings.reduce((b, s) => Math.abs(s - m) < Math.abs(b - m) ? s : b, strings[0]); if (Math.abs(n - m) > 4) n = Math.round(m) } // lejos de toda cuerda: se dice la nota que es
        const c = Math.max(-50, Math.min(50, (m - n) * 100))
        shown = n === note ? shown + (c - shown) * 0.3 : c
        note = n
    }
    Timer { interval: 40; repeat: true; running: true; onTriggered: d.feed(app.tunerRead()) }
    Timer { id: quiet; interval: 900; onTriggered: d.note = -1 }

    T { width: parent.width; horizontalAlignment: Text.AlignHCenter; title: true; size: 150; color: d.note < 0 ? Theme.line : d.inTune ? Theme.green : Theme.text; text: d.note < 0 ? "–" : d.names[d.note % 12] }
    Item { // la aguja
        width: parent.width; height: Theme.px(96)
        Rectangle { anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter } height: Theme.px(10); radius: 5; color: Theme.raised }
        Rectangle { anchors.centerIn: parent; width: parent.width * 0.1; height: Theme.px(44); radius: Theme.px(12); color: Qt.alpha(Theme.green, d.inTune ? 0.7 : 0.25) }
        Repeater { model: 11; Rectangle { required property int index; x: parent.width * index / 10 - width / 2; anchors.verticalCenter: parent.verticalCenter; width: Theme.px(2); height: Theme.px(index === 5 ? 60 : 26); color: Theme.line } }
        Rectangle { visible: d.note >= 0; x: parent.width * (0.5 + d.shown / 100) - width / 2; anchors.verticalCenter: parent.verticalCenter; width: Theme.px(14); height: Theme.px(84); radius: 7; color: d.inTune ? Theme.green : Theme.gold }
    }
    T { width: parent.width; horizontalAlignment: Text.AlignHCenter; size: 30; color: d.inTune ? Theme.green : Theme.soft
        text: d.note < 0 ? "Tocá una cuerda, de a una" : d.inTune ? "¡Afinada!" : d.shown < 0 ? "Está baja: apretá la clavija (" + Math.round(d.shown) + ")" : "Está alta: aflojá la clavija (+" + Math.round(d.shown) + ")" }
    Row { visible: d.strings.length > 0; anchors.horizontalCenter: parent.horizontalCenter; spacing: Theme.px(14)
        Repeater { model: d.strings; Rectangle { required property int modelData; width: Theme.px(92); height: width; radius: width / 2; color: d.note === modelData ? (d.inTune ? Theme.green : Theme.gold) : Theme.raised
            T { anchors.centerIn: parent; text: d.names[modelData % 12]; title: true; size: 34; color: d.note === modelData ? Theme.ink : Theme.text } } } }
    Row { spacing: Theme.px(14)
        Spin { width: Theme.px(560); size: 22; value: app.tunerSource; options: app.sources.filter(x => x.kind === "dev").map(x => ({ v: x.key, t: x.label })); onPicked: v => app.tunerPick(v) }
        Spin { width: Theme.px(320); size: 22; value: d.a4; options: { const a = []; for (let f = 430; f <= 446; f++) a.push({ v: f, t: "La = " + f + " Hz" }); return a } onPicked: v => app.setPref("tuner_a4", v) } }
    Row { visible: Math.abs(d.cents) >= 4; spacing: Theme.px(18)
        Toggle { on: d.follow; onToggled: v => d.follow = v }
        T { anchors.verticalCenter: parent.verticalCenter; size: 23; text: "Afinar con el tema (está " + Math.abs(d.cents) + " centésimas más " + (d.cents > 0 ? "agudo" : "grave") + ")" } }
    T { visible: !app.sources.some(x => x.kind === "dev"); width: parent.width; wrapMode: Text.Wrap; size: 23; color: Theme.gold; text: "No hay ningún micrófono conectado a la PC." }
    Btn { text: "Listo"; preferred: true; primary: true; onActivated: d.done(undefined) }
}
