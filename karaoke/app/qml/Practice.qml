import QtQuick

// Lo que ve un músico mientras ensaya: el acorde que va y cómo se toca, los que vienen en una línea de tiempo,
// el pulso del compás, la parte del tema y el cifrado completo que avanza solo.
Item {
    id: pv
    readonly property var st: app.stageObj
    readonly property var cv: st.chordView
    readonly property string inst: st.instrument
    readonly property bool sheetMode: showSheet && (cv.sheet || []).length > 0
    property bool showSheet: false
    readonly property var segs: cv.segs || []
    readonly property var cur: st.chord >= 0 && st.chord < segs.length ? segs[st.chord] : null
    readonly property var nextSeg: { for (let i = Math.max(0, st.chord + 1); i < segs.length; i++) if (segs[i].n !== "—") return segs[i]; return null }
    readonly property real t: st.t + st.lyricsOffset // tiempo del tema (los acordes no se corren con la letra)
    readonly property bool drums: inst === "bateria"
    readonly property color hot: Theme.gold
    // cuántos pulsos faltan para el acorde que viene: un músico cuenta en tiempos, no en segundos
    readonly property int beatsLeft: {
        const b = cv.beats || [], to = nextSeg ? nextSeg.t - 0.06 : -1
        if (!nextSeg || b.length < 8 || to <= t) return -1
        let lo = 0, hi = b.length  // primer pulso después de ahora
        while (lo < hi) { const m = (lo + hi) >> 1; if (b[m] <= t) lo = m + 1; else hi = m }
        let n = 0
        for (let i = lo; i < b.length && b[i] < to; i++) if (++n > 16) return -1
        return n + 1
    }
    readonly property bool soon: beatsLeft === 1 || (beatsLeft < 0 && !!nextSeg && nextSeg.t - t < 0.5)

    // ---------------------------------------------------------------- arriba a la derecha: tono, tempo, compás
    Row {
        id: info
        visible: pv.st.practicing
        anchors { right: parent.right; top: parent.top; rightMargin: Theme.px(56); topMargin: Theme.px(34) }
        spacing: Theme.px(14)
        component Chip: Rectangle { property alias text: ct.text; property color tint: "#b30b0711"; width: ct.implicitWidth + Theme.px(36); height: Theme.px(54); radius: height / 2; color: tint; T { id: ct; anchors.centerIn: parent; title: true; size: 25 } }
        Chip { visible: pv.st.section !== ""; text: pv.st.section; tint: Qt.alpha(Theme.accent, 0.85) }
        Chip { visible: (pv.cv.key || "") !== ""; text: "Tono " + pv.cv.key }
        Chip { visible: !!pv.cv.bpm; text: Math.round(pv.cv.bpm * (pv.st.setupInfo.tempo || 1)) + " bpm" + ((pv.st.setupInfo.tempo || 1) !== 1 ? "  (" + Math.round((pv.st.setupInfo.tempo || 1) * 100) + " %)" : "") }
        Chip { visible: (pv.st.setupInfo.capo || 0) > 0 && pv.inst === "guitarra"; text: "Cejilla " + pv.st.setupInfo.capo }
        Chip { visible: pv.st.metroOn; text: "Metrónomo"; tint: Qt.alpha(Theme.cyan, 0.7) }
        Chip { visible: pv.st.trainer.to !== undefined; text: "Sube hasta " + Math.round((pv.st.trainer.to || 1) * 100) + " %"; tint: Qt.alpha(Theme.gold, 0.45) }
        Chip { visible: pv.st.asking; text: pv.st.hushed ? "Te toca a vos" : "Escuchá"; tint: pv.st.hushed ? Qt.alpha(Theme.accent, 0.85) : Qt.alpha(Theme.cyan, 0.6) }
        Chip { visible: pv.st.loopB > 0; text: pv.st.loopPass > 0 ? "Repitiendo · vuelta " + (pv.st.loopPass + 1) : "Repitiendo"; tint: Qt.alpha(Theme.green, 0.6) }
    }
    Row { // los pulsos del compás
        id: beats
        visible: pv.st.practicing && (pv.cv.bars || []).length > 0
        anchors { right: parent.right; top: info.bottom; rightMargin: Theme.px(56); topMargin: Theme.px(16) }
        spacing: Theme.px(pv.drums ? 22 : 12)
        Repeater { model: pv.cv.meter || 4; Rectangle {
            required property int index
            readonly property bool on: pv.st.beat === index
            width: Theme.px(pv.drums ? 74 : 26); height: width; radius: width / 2
            color: on ? (index === 0 ? pv.hot : "white") : "#40ffffff"
            scale: on ? 1.15 : 1; Behavior on scale { NumberAnimation { duration: 80 } }
            T { visible: pv.drums; anchors.centerIn: parent; text: index + 1; title: true; size: 38; color: parent.on ? Theme.ink : "white" } } }
    }
    T { visible: pv.drums && pv.st.bar >= 0; anchors { right: parent.right; top: beats.bottom; rightMargin: Theme.px(56); topMargin: Theme.px(10) } text: "Compás " + (pv.st.bar + 1); size: 28; color: "#d9ffffff"; style: Text.Outline; styleColor: "#80000000" }

    // ---------------------------------------------------------------- el acorde que suena y el que viene
    Row {
        id: now
        visible: pv.st.practicing && !pv.drums && !pv.sheetMode && pv.cv.ok
        anchors { left: parent.left; leftMargin: Theme.px(56); top: parent.top; topMargin: Theme.px(150) }
        spacing: Theme.px(40)
        Rectangle {
            width: Math.max(Theme.px(300), big.implicitWidth + Theme.px(60)); height: Theme.px(pv.inst === "voz" ? 150 : 330); radius: Theme.px(30); color: "#c80b0711"
            border.width: Theme.px(3); border.color: pv.hot
            Column { anchors.centerIn: parent; spacing: Theme.px(4)
                T { anchors.horizontalCenter: parent.horizontalCenter; text: "AHORA"; size: 19; color: Theme.soft }
                ChordShape { id: big; visible: pv.inst !== "voz"; anchors.horizontalCenter: parent.horizontalCenter; instrument: pv.inst; lefty: app.prefsMap.lefty; shape: pv.cur ? (pv.cv.shapes[pv.cur.n] || { name: pv.cur.n }) : null; unit: 1.0; dot: pv.hot }
                T { visible: pv.inst === "voz"; anchors.horizontalCenter: parent.horizontalCenter; text: pv.cur ? pv.cur.n : ""; title: true; size: 80; color: pv.hot }
            }
        }
        Rectangle {
            visible: !!pv.nextSeg
            width: Math.max(Theme.px(240), nx.implicitWidth + Theme.px(50)); height: Theme.px(pv.inst === "voz" ? 150 : 330); radius: Theme.px(30); color: "#a00b0711"
            opacity: pv.soon ? 1 : 0.85
            border.width: Theme.px(3); border.color: pv.soon ? "#5fb8ff" : "transparent"  // se prende justo antes del cambio
            Behavior on border.color { ColorAnimation { duration: Theme.fast } }
            Column { anchors.centerIn: parent; spacing: Theme.px(4)
                T { anchors.horizontalCenter: parent.horizontalCenter
                    text: !pv.nextSeg ? "" : pv.beatsLeft > 0 ? "DESPUÉS · " + (pv.beatsLeft === 1 ? "ya" : "en " + pv.beatsLeft + " tiempos")
                                                             : "DESPUÉS · " + Math.max(0, pv.nextSeg.t - pv.t).toFixed(1) + " s"
                    size: 19; color: pv.soon ? "#5fb8ff" : Theme.soft }
                ChordShape { id: nx; visible: pv.inst !== "voz"; anchors.horizontalCenter: parent.horizontalCenter; instrument: pv.inst; lefty: app.prefsMap.lefty; shape: pv.nextSeg ? (pv.cv.shapes[pv.nextSeg.n] || { name: pv.nextSeg.n }) : null; unit: 0.8; dot: "#5fb8ff" }
                T { visible: pv.inst === "voz"; anchors.horizontalCenter: parent.horizontalCenter; text: pv.nextSeg ? pv.nextSeg.n : ""; title: true; size: 64 }
            }
        }
    }
    T {
        visible: !pv.cv.ok && pv.inst !== "voz" && pv.inst !== "bateria"
        anchors { left: parent.left; leftMargin: Theme.px(56); top: parent.top; topMargin: Theme.px(160) }
        width: Theme.px(900); wrapMode: Text.Wrap; size: 30; color: Theme.gold; style: Text.Outline; styleColor: "#80000000"
        text: "Este tema todavía no tiene acordes: se están sacando de fondo. Mientras tanto se puede tocar de oído."
    }

    // ---------------------------------------------------------------- línea de tiempo: acordes y compases
    Item {
        id: lane
        visible: pv.cv.ok && !pv.sheetMode || (pv.drums && (pv.cv.bars || []).length > 0)
        anchors { left: parent.left; right: parent.right; leftMargin: Theme.px(56); rightMargin: Theme.px(56) }
        y: pv.inst === "voz" ? parent.height - Theme.px(470) : Theme.px(510)
        height: Theme.px(pv.drums ? 70 : 96)
        clip: true
        readonly property real span: 12 // segundos a la vista
        readonly property real head: width * 0.18
        readonly property real pps: width / span
        function xOf(time) { return head + (time - pv.t) * pps }
        Rectangle { anchors.fill: parent; radius: Theme.px(18); color: "#900b0711" }
        // todo el tema en una tira que se corre: por cuadro cambia un solo número (antes se rearmaba la lista)
        Item {
            id: strip
            x: lane.head - pv.t * lane.pps
            height: lane.height
            Repeater { // pulsos (para la batería)
                model: pv.drums ? (pv.cv.beats || []) : []
                Rectangle { required property real modelData; x: modelData * lane.pps; y: lane.height * 0.35; width: Theme.px(2); height: lane.height * 0.3; color: "#33ffffff" }
            }
            Repeater { // compases
                model: pv.cv.bars || []
                Rectangle { required property real modelData; x: modelData * lane.pps; width: Theme.px(2); height: lane.height; color: "#55ffffff" }
            }
            Repeater {
                model: pv.drums ? [] : pv.segs
                Rectangle {
                    required property var modelData
                    required property int index
                    readonly property bool on: index === pv.st.chord
                    visible: modelData.n !== "—"
                    x: modelData.t * lane.pps + Theme.px(3); width: Math.max(Theme.px(8), (modelData.e - modelData.t) * lane.pps - Theme.px(6))
                    y: Theme.px(10); height: lane.height - Theme.px(20); radius: Theme.px(12)
                    color: on ? pv.hot : "#33ffffff"; border.width: on ? 0 : Theme.px(2); border.color: "#55ffffff"
                    T { anchors { left: parent.left; leftMargin: Theme.px(12); verticalCenter: parent.verticalCenter } text: modelData.n; title: true; size: 34; color: parent.on ? Theme.ink : "white"; width: parent.width - Theme.px(16); elide: Text.ElideRight }
                }
            }
            Repeater { // partes del tema
                model: pv.cv.sections || []
                T { required property var modelData; x: (modelData.t + pv.st.lyricsOffset) * lane.pps + Theme.px(6); y: Theme.px(2); text: modelData.n; size: 16; color: Theme.gold }
            }
            Rectangle { // repetir de A a B
                visible: pv.st.loopA >= 0
                x: pv.st.loopA * lane.pps; width: pv.st.loopB > 0 ? (pv.st.loopB - pv.st.loopA) * lane.pps : Theme.px(4); height: lane.height
                color: Qt.alpha(Theme.green, 0.18); border.width: Theme.px(2); border.color: Theme.green
            }
        }
        Rectangle { x: lane.head - width / 2; width: Theme.px(4); height: lane.height; color: "white" }
    }

    // ---------------------------------------------------------------- notas del ensayo (las que escribió el músico)
    Rectangle {
        readonly property string txt: (pv.st.songInfo.options || {}).notes || ""
        visible: pv.st.practicing && txt !== "" && !pv.sheetMode
        anchors { right: parent.right; rightMargin: Theme.px(56); top: parent.top; topMargin: Theme.px(330) }
        width: Math.min(Theme.px(560), nt.implicitWidth + Theme.px(40)); height: nt.implicitHeight + Theme.px(28); radius: Theme.px(18); color: "#c80b0711"
        T { id: nt; anchors.centerIn: parent; width: Math.min(implicitWidth, Theme.px(520)); text: "📝 " + parent.txt; size: 22; wrapMode: Text.Wrap; maximumLineCount: 4; elide: Text.ElideRight }
    }

    // ---------------------------------------------------------------- cifrado completo
    Rectangle {
        id: sheet
        visible: pv.sheetMode
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: parent.bottom; leftMargin: Theme.px(56); rightMargin: Theme.px(56); topMargin: Theme.px(170); bottomMargin: Theme.px(80) }
        radius: Theme.px(26); color: "#e60b0711"
        T { id: src; anchors { right: parent.right; top: parent.top; margins: Theme.px(18) } text: pv.cv.source && pv.cv.source.site ? "Cifrado: " + pv.cv.source.site + (pv.cv.source.votes ? " · " + pv.cv.source.votes + " votos" : "") : ""; size: 18; color: Theme.soft }
        ListView {
            id: sl
            anchors { fill: parent; margins: Theme.px(30); topMargin: Theme.px(46) }
            clip: true
            model: pv.cv.sheet || []
            interactive: true
            readonly property int at: pv.st.sheetLine
            onAtChanged: if (at >= 0 && !moving) { anim.stop(); anim.from = contentY; positionViewAtIndex(at, ListView.Center); anim.to = contentY; contentY = anim.from; anim.start() }
            NumberAnimation { id: anim; target: sl; property: "contentY"; duration: Theme.calm ? 0 : 450; easing.type: Easing.InOutQuad }
            delegate: Item {
                id: row
                required property var modelData
                required property int index
                readonly property bool on: index === sl.at
                readonly property real cw: mono.advanceWidth
                width: sl.width
                height: modelData.kind === "section" ? Theme.px(62) : modelData.kind === "blank" ? Theme.px(18) : modelData.kind === "sung" ? Theme.px(84) : Theme.px(46)
                opacity: index < sl.at ? 0.45 : 1
                TextMetrics { id: mono; font.family: Theme.mono; font.pixelSize: Theme.px(30); text: "M" }
                Rectangle { visible: row.on; anchors { fill: parent; leftMargin: -Theme.px(14); rightMargin: -Theme.px(14) } radius: Theme.px(12); color: "#26ffffff" }
                T { visible: row.modelData.kind === "section"; anchors.bottom: parent.bottom; text: row.modelData.text; title: true; size: 30; color: Theme.accent }
                Repeater { // los acordes, en la columna donde caen
                    model: row.modelData.kind === "sung" || row.modelData.kind === "chords" || row.modelData.kind === "mixed" ? row.modelData.chords : []
                    Text { required property var modelData; x: modelData.col * row.cw; y: 0; text: modelData.n; color: pv.hot; font { family: Theme.mono; pixelSize: Theme.px(30); bold: true } }
                }
                Text {
                    visible: row.modelData.kind === "sung" || row.modelData.kind === "lyric"
                    y: row.modelData.kind === "sung" ? Theme.px(40) : Theme.px(4)
                    text: row.modelData.text; color: row.on ? "white" : "#e6ffffff"; font { family: Theme.mono; pixelSize: Theme.px(30) }
                }
                Text { // renglón con acordes sueltos (intro, solo): se muestra tal cual menos los acordes
                    visible: row.modelData.kind === "chords" || row.modelData.kind === "mixed"
                    text: row.modelData.bare
                    color: Theme.soft; font { family: Theme.mono; pixelSize: Theme.px(30) }
                }
            }
        }
    }
}
