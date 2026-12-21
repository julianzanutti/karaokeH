import QtQuick

// Ensayar una parte: repetirla, subirle la velocidad de a poco, tocarla solo en vueltas alternadas y guardarla.
Dialog {
    id: d
    readonly property var st: app.stageObj
    readonly property bool looping: st.loopB > 0
    readonly property bool training: st.trainer.to !== undefined
    readonly property bool still: st.status === "paused" || st.status === "playing"
    property real from: 0.7
    property real to: 1
    property int every: 2
    heading: "Practicar una parte"
    boxWidth: 1060
    function mmss(t) { return Math.floor(t / 60) + ":" + String(Math.floor(t % 60)).padStart(2, "0") }
    function go() { d.done(undefined); if (st.status === "paused") st.control("resume") }
    component Say: T { width: parent.width; size: 21; color: Theme.soft; wrapMode: Text.Wrap }

    T { width: parent.width; size: 25; wrapMode: Text.Wrap; color: d.looping ? Theme.green : Theme.text
        text: d.looping ? "Se repite de " + d.mmss(d.st.loopA) + " a " + d.mmss(d.st.loopB) + (d.st.section ? " · " + d.st.section : "") : "Todavía no hay una parte marcada" + (d.st.section ? ": se usa «" + d.st.section + "», donde estás parado." : ".") }
    Row { spacing: Theme.px(14)
        Btn { preferred: true; primary: !d.looping; icon: 0xE8EE; text: d.looping ? "Dejar de repetir" : "Repetir esta parte"; onActivated: { if (d.looping) d.st.control("loop_clear"); else { d.st.control("loop_section"); d.go() } } }
        Btn { visible: d.looping; icon: 0xE74E; text: "Guardar la parte"; onActivated: d.st.saveLoop(nm.text) }
        Field { id: nm; visible: d.looping; width: Theme.px(360); height: Theme.px(60); size: 22; max: 30; hint: d.st.section || "Nombre (ej.: solo)" } }
    Say { visible: !d.looping; text: "Para elegir el principio y el final justos: tecla Inicio (LT o L2 en el mando) al empezar y otra vez al terminar. Se acomoda solo al pulso." }

    Flow { width: parent.width; spacing: Theme.px(10); visible: d.st.loops.length > 0
        Repeater { model: d.st.loops
            Row { required property var modelData; required property int index; spacing: Theme.px(2)
                Btn { size: 22; text: modelData.n + "  " + d.mmss(modelData.a); onActivated: { d.st.useLoop(index); d.go() } }
                Btn { size: 22; icon: 0xE711; onActivated: d.st.deleteLoop(index) } } } }

    Rectangle { width: parent.width; height: 1; color: Theme.line }
    T { text: "Subir la velocidad de a poco"; title: true; size: 30 }
    Say { text: "Arranca lento y sube 5 % cada tantas vueltas, sin cortar. Si la velocidad que sigue todavía se está preparando, da una vuelta más a la misma." }
    Row { spacing: Theme.px(14)
        Spin { width: Theme.px(300); size: 23; value: d.from; options: { const a = []; for (let t = 50; t <= 95; t += 5) a.push({ v: t / 100, t: "Desde " + t + " %" }); return a } onPicked: v => d.from = v }
        Spin { width: Theme.px(300); size: 23; value: d.to; options: { const a = []; for (let t = 80; t <= 120; t += 5) a.push({ v: t / 100, t: "Hasta " + t + " %" }); return a } onPicked: v => d.to = v }
        Spin { width: Theme.px(340); size: 23; value: d.every; options: [1, 2, 3, 4, 6, 8].map(n => ({ v: n, t: n === 1 ? "Cada vuelta" : "Cada " + n + " vueltas" })); onPicked: v => d.every = v } }
    Btn { icon: d.training ? 0xE71A : 0xE768; text: d.training ? "Dejar de subir" : "Empezar a " + Math.round(d.from * 100) + " %"; enabled: d.training || d.from < d.to
        onActivated: { if (d.training) d.st.stopTrainer(); else { d.st.startTrainer(d.from, d.to, d.every); if (d.st.trainer.to !== undefined) d.done(undefined) } } }

    Rectangle { width: parent.width; height: 1; color: Theme.line }
    Row { spacing: Theme.px(20)
        Toggle { on: d.st.asking; onToggled: v => d.st.setAsk(v) }
        Column { anchors.verticalCenter: parent.verticalCenter
            T { text: "Una vuelta suena, la otra es tuya"; size: 25 }
            T { text: "En la tuya el tema se calla y queda solo el metrónomo."; size: 20; color: Theme.soft } } }
}
