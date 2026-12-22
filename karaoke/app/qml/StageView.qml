import QtQuick
import QtQuick.Particles
import QtMultimedia

// Cantar: video, letra, carriles, puntajes, pausa y mezcla.
Item {
    id: sv
    readonly property var st: app.stageObj
    readonly property var pr: app.prefsMap
    readonly property var players: st.playerList
    readonly property var lines: st.lineList
    readonly property int li: st.line
    readonly property var now: li >= 0 && li < lines.length ? lines[li] : null
    readonly property var next: li >= 0 && li + 1 < lines.length ? lines[li + 1] : null
    readonly property string mode: st.setupInfo.mode || "solo"
    readonly property bool multi: mode === "duo" || mode === "relay"
    readonly property bool live: st.status === "playing" || st.status === "paused"
    readonly property bool lanesOn: pr.show_pitch && st.laneList.length > 0 && st.bars.segs.length > 0
    readonly property color hl: pr.highlight !== "player" ? pr.highlight : players.length === 1 ? players[0].color : Theme.accent
    readonly property string face: Theme.faces[pr.lyrics_font] || Theme.display
    readonly property var tones: { const a = []; for (let k = -6; k <= 6; k++) a.push({ v: k, t: "Tono " + (k === 0 ? "original" : (k > 0 ? "+" + k + " más agudo" : k + " más grave")) }); return a }
    property bool navigable: false
    property int count: -1
    property bool mixing: false
    readonly property bool paused: st.status === "paused"
    readonly property bool practicing: st.practicing
    readonly property bool chordsOn: practicing || (pr.chords_in_karaoke && app.appMode === "ensayo" && !!st.chordView.ok)

    onVisibleChanged: if (visible) { Nav.push(sv); count = -1; mixing = false } else { Nav.pop(sv); video.stop() }
    onPausedChanged: if (!paused) mixing = false; else Qt.callLater(() => Nav.focus(resume, true))

    function input(a) {
        if (st.status === "loading" || st.status === "count") { if (a === "back") st.quit(); return true }
        if (mixing) { if (a === "back" || a === "y" || a === "start") { mixing = false; Qt.callLater(Nav.ensure); return true } return false }
        if (paused) { if (a === "back" || a === "start") { app.sfx("close"); st.control("resume"); return true } if (a === "y") { openMix(); return true } return false }
        if (a === "back") { app.sfx("open"); st.control("pause") }
        else if (a === "start") { if (Nav.pad) app.sfx("open"); st.control("toggle") }
        else if (practicing && (a === "lb" || a === "rb")) { st.control("section", a === "rb" ? 1 : -1); flash(a === "rb" ? "Parte siguiente" : "Parte anterior") }
        else if (practicing && a === "lt") st.control("mark")
        else if (practicing && a === "rt") st.control("loop_section")
        else if (chordsOn && a === "x") { prac.showSheet = !prac.showSheet; flash(prac.showSheet ? "Cifrado completo" : "Acordes") }
        else if (a === "left" || a === "lb") { st.control("seek", -5); flash("− 5 s") }
        else if (a === "right" || a === "rb") { st.control("seek", 5); flash("+ 5 s") }
        else if (a === "up" || a === "down") { const v = Math.max(0, Math.min(1, app.mixMap.guide + (a === "up" ? 0.05 : -0.05))); app.setKnob("guide", v); flash("Voz guía " + Math.round(v * 100) + " %") }
        else if (a === "lt" || a === "rt") nudge(a === "rt" ? 0.1 : -0.1)
        else if (a === "y") openMix()
        return true
    }
    function letter(c) {
        if (c === "]") nudge(0.1)
        else if (c === "[") nudge(-0.1)
        else if (c === "m" || c === "M") { if (mixing) { mixing = false; Qt.callLater(Nav.ensure) } else openMix() }
        else if ((c === "g" || c === "G") && live) { const v = app.mixMap.guide > 0 ? 0 : 0.3; app.setKnob("guide", v); flash(v ? "Voz guía prendida" : "Voz guía apagada") }
        else if ((c === "n" || c === "N") && live) st.control("skip")
        else if ((c === "p" || c === "P") && live) input("back")
        else if ((c === "a" || c === "A") && live) st.control("mark")
        else if ((c === "l" || c === "L") && live) st.control("loop_section")
        else if ((c === "k" || c === "K") && live) { st.control("metro"); flash(st.metroOn ? "Metrónomo prendido" : "Metrónomo apagado") }
        else if ((c === "c" || c === "C") && live) { prac.showSheet = !prac.showSheet; flash(prac.showSheet ? "Cifrado completo" : "Acordes") }
    }
    function openMix() { mixing = true; Qt.callLater(() => { Nav.current = null; Nav.ensure() }) }
    function nudge(d) { st.control("offset", d); const o = st.lyricsOffset; flash("Letra " + (o > 0 ? "+" : "") + o.toFixed(1) + " s" + (o > 0 ? " (más tarde)" : o < 0 ? " (más temprano)" : "")) }
    function flash(t) { tip.text = t; tipA.restart() }

    FrameAnimation { running: sv.visible && sv.live; onTriggered: { sv.st.frame(); sv.sync() } }

    // ---------------------------------------------------------------- video enganchado al sonido
    function sync(hard) {
        if (!video.source.toString() || !video.seekable) return
        const want = st.t + st.lyricsOffset, at = video.position / 1000, d = at - want, base = st.tempo
        if (st.status === "playing" && want >= 0) { // antes de 0 es la cuenta: el video espera
            if (want > video.duration / 1000 - 0.2) return
            if (video.playbackState !== MediaPlayer.PlayingState) video.play()
            if (hard || Math.abs(d) > 0.5) { if (Date.now() - lastSeek > 700 || hard) { lastSeek = Date.now(); video.position = want * 1000 } }
            else { const r = Math.round(base * Math.max(0.92, Math.min(1.08, 1 - d * 0.4)) * 50) / 50; if (Math.abs(r - video.playbackRate) > 0.001) video.playbackRate = r }
        } else if (video.playbackState === MediaPlayer.PlayingState) video.pause()
    }
    property real lastSeek: 0
    Connections {
        target: sv.st
        function onSyncVideo(t, playing) { sv.sync(true) }
        function onCount(n) { sv.count = n; countA.restart(); if (n === 0) for (let i = 0; i < laneRep.count; i++) laneRep.itemAt(i).reset() }
        function onFeed(i, y, q, k, t, gold) { const l = laneRep.itemAt(i); if (!l) return; l.voice(y, q, k, t); if (gold && !Theme.lite) { const p = l.mapToItem(sv, l.headX, l.yOf(y)); sparks.burst(6, p.x, p.y) } }
        function onRated(k, key, label, combo) { sv.rate(k, key, label, combo) }
        function onTurn(o) { banner.show(o) }
        function onNextUp(q) { app.toast("Después" + (q.who ? " canta " + q.who : " viene") + ": " + q.title) }
    }
    Backdrop { anchors.fill: parent; running: sv.visible && !video.hasVideo && sv.pr.bg_animated; visible: !vout.visible; tintA: sv.players.length ? sv.players[0].color : Theme.accent; tintB: sv.players.length > 1 ? sv.players[1].color : "#5b3dff" }
    MediaPlayer { id: video; source: sv.visible ? sv.st.video : ""; videoOutput: vout; onErrorOccurred: (e, s) => console.warn("video:", s) }
    VideoOutput { id: vout; anchors.fill: parent; fillMode: VideoOutput.PreserveAspectCrop; visible: sv.st.video !== "" && video.hasVideo && sv.live }
    Rectangle { anchors.fill: parent; color: "black"; opacity: vout.visible ? sv.pr.video_dim : 0 }
    Rectangle { anchors { left: parent.left; right: parent.right; bottom: parent.bottom } height: parent.height * 0.55; gradient: Gradient { GradientStop { position: 0; color: "transparent" } GradientStop { position: 1; color: "#b0000000" } } }

    // ---------------------------------------------------------------- arriba: tema y jugadores
    Column {
        id: who
        anchors { left: parent.left; top: parent.top; leftMargin: Theme.px(56); topMargin: Theme.px(34) }
        visible: sv.live
        T { text: sv.st.songInfo.track || sv.st.songInfo.title || ""; title: true; size: 32; style: Text.Outline; styleColor: "#80000000" }
        T { text: sv.st.songInfo.artist || ""; size: 24; color: "#d9ffffff"; style: Text.Outline; styleColor: "#80000000" }
    }
    Row {
        id: cards
        anchors { right: parent.right; top: parent.top; rightMargin: Theme.px(56); topMargin: Theme.px(30) }
        spacing: Theme.px(16)
        visible: sv.live && !sv.practicing
        Repeater {
            id: cardRep
            model: sv.players.length
            Rectangle {
                id: pc
                required property int index
                readonly property var p: sv.players[index] || ({ name: "", avatar: "", color: "#fff", nomic: true })
                readonly property bool turn: !sv.multi || (!!sv.now && sv.now.own.indexOf(index) >= 0)
                property int combo: 0
                width: Math.max(Theme.px(250), nm.implicitWidth + Theme.px(48)); height: Theme.px(sv.st.scoringOn && sv.pr.show_score && !p.nomic ? 124 : 70); radius: Theme.px(22)
                color: "#b30b0711"; opacity: turn ? 1 : 0.5
                border.width: Theme.px(3); border.color: turn ? p.color : "transparent"
                Behavior on opacity { NumberAnimation { duration: 250 } }
                T { id: nm; x: Theme.px(24); y: Theme.px(14); text: pc.p.avatar + " " + pc.p.name; title: true; size: 27; color: pc.p.color }
                T { visible: pc.height > Theme.px(100); x: Theme.px(24); anchors { bottom: parent.bottom; bottomMargin: Theme.px(8) } text: Number(sv.st.scores[pc.index] || 0).toLocaleString(Qt.locale("es_AR"), "f", 0); title: true; size: 50 }
                Rectangle { visible: pc.combo >= 2; anchors { right: parent.right; bottom: parent.bottom; margins: Theme.px(14) } width: cb.implicitWidth + Theme.px(22); height: Theme.px(40); radius: height / 2; color: Theme.gold; T { id: cb; anchors.centerIn: parent; text: "x" + pc.combo; title: true; size: 25; color: Theme.ink } }
                SequentialAnimation { id: pulse; NumberAnimation { target: pc; property: "scale"; to: 1.1; duration: 110 } NumberAnimation { target: pc; property: "scale"; to: 1; duration: 260; easing.type: Easing.OutBack } }
                function bump() { pulse.restart() }
            }
        }
    }

    // ---------------------------------------------------------------- carriles
    Column {
        id: laneBox
        visible: sv.live && sv.lanesOn
        anchors { left: parent.left; right: parent.right; top: cards.bottom; leftMargin: Theme.px(56); rightMargin: Theme.px(56); topMargin: Theme.px(24) }
        height: Theme.px([0, 250, 330, 400, 430][Math.min(4, sv.st.laneList.length)])
        spacing: Theme.px(12)
        Repeater {
            id: laneRep
            model: sv.st.laneList
            Lane { required property var modelData; info: modelData; bars: sv.st.bars; colors: sv.players.map(p => p.color); t: sv.st.t + sv.st.lyricsOffset; width: laneBox.width; height: (laneBox.height - laneBox.spacing * (laneRep.count - 1)) / laneRep.count }
        }
    }

    // ---------------------------------------------------------------- letra
    Column {
        id: lyr
        visible: sv.live && !prac.sheetMode
        readonly property real k: sv.pr.lyrics_size * (sv.practicing ? 0.72 : 1)
        width: parent.width - Theme.px(160)
        anchors.horizontalCenter: parent.horizontalCenter
        y: sv.practicing ? parent.height - height - Theme.px(104) : sv.pr.lyrics_position === "center" ? (sv.lanesOn ? laneBox.y + laneBox.height + (parent.height - laneBox.y - laneBox.height - height) / 2 : (parent.height - height) / 2) : parent.height - height - Theme.px(96)
        spacing: Theme.px(18)
        Row { // cuenta regresiva después de un silencio largo
            id: dots
            readonly property real togo: sv.now ? sv.now.start - sv.st.t : 99
            readonly property real gap: sv.now ? sv.now.start - (sv.li > 0 ? sv.lines[sv.li - 1].end : 0) : 0
            opacity: sv.pr.countdown && gap >= 4 && togo > 0 && togo <= 3.2 ? 1 : 0
            anchors.horizontalCenter: parent.horizontalCenter; spacing: Theme.px(20)
            Repeater { model: 3; Rectangle { required property int index; width: Theme.px(30); height: width; radius: width / 2; color: dots.togo < 3 - index ? "#40ffffff" : "white" } }
        }
        Rectangle { visible: sv.multi && !!sv.now; anchors.horizontalCenter: parent.horizontalCenter; width: wt.implicitWidth + Theme.px(44); height: Theme.px(50); radius: height / 2; color: sv.now ? sv.now.color || Theme.accent : "transparent"; T { id: wt; anchors.centerIn: parent; text: sv.now ? sv.now.who : ""; title: true; size: 27; color: Theme.ink } }
        LyricLine { id: cur; width: parent.width; line: sv.now; t: sv.st.t; size: 88 * lyr.k; fx: sv.pr.lyrics_fx; face: sv.face; color: sv.pr.highlight === "player" && sv.now && sv.now.color ? sv.now.color : sv.hl; opacity: sv.now && sv.now.start - sv.st.t > 6 ? 0.5 : 1; Behavior on opacity { NumberAnimation { duration: 200 } } }
        Text { visible: sv.pr.show_next_line; width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; maximumLineCount: 2; text: sv.next ? sv.next.text : " "; color: sv.multi && sv.next && sv.next.color ? Qt.lighter(sv.next.color, 1.3) : "#c8ffffff"; style: Text.Outline; styleColor: "#b0000000"; font { family: sv.face; weight: Font.DemiBold; pixelSize: Theme.px(50 * lyr.k) } }
    }

    Practice { id: prac; anchors.fill: parent; visible: sv.live && sv.chordsOn }

    // ---------------------------------------------------------------- barra de tiempo y ayuda
    Mapa { visible: sv.live && sv.practicing; anchors { left: parent.left; right: parent.right; bottom: parent.bottom } }
    Item {
        visible: sv.live && !sv.practicing
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: Theme.px(bh.hovered ? 18 : 8)
        HoverHandler { id: bh; margin: Theme.px(14); cursorShape: Qt.PointingHandCursor }
        TapHandler { margin: Theme.px(14); onTapped: e => sv.st.seekTo(sv.st.duration * Math.max(0, Math.min(1, e.position.x / parent.width))) }
        Rectangle { anchors.fill: parent; color: "#30ffffff" }
        Repeater { model: sv.multi ? sv.lines : []; Rectangle { required property var modelData; x: parent.width * modelData.start / Math.max(1, sv.st.duration); width: Math.max(2, parent.width * (modelData.end - modelData.start) / Math.max(1, sv.st.duration)); height: parent.height; color: modelData.color || "white"; opacity: 0.6 } }
        Rectangle { height: parent.height; width: parent.width * Math.min(1, (sv.st.t + sv.st.lyricsOffset) / Math.max(1, sv.st.duration)); color: sv.multi ? "#d0ffffff" : sv.hl }
        Rectangle { visible: sv.st.loopA >= 0; x: parent.width * sv.st.loopA / Math.max(1, sv.st.duration); width: sv.st.loopB > 0 ? parent.width * (sv.st.loopB - sv.st.loopA) / Math.max(1, sv.st.duration) : Theme.px(4); y: -Theme.px(6); height: parent.height + Theme.px(6); color: Qt.alpha(Theme.green, 0.7) }
    }
    Hints { visible: sv.live && sv.pr.show_keys && !sv.paused; opacity: 0.75; size: 18; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: Theme.px(sv.practicing ? 56 : 24) } items: sv.practicing ? [["back", "Pausa"], ["lr", "5 s"], ["lb", ""], ["rb", "Parte"], ["lt", "Marcar A / B"], ["rt", "Repetir la parte"], ["x", "Cifrado"], ["y", "Mezcla"]]
        : [["back", "Pausa"], ["lr", "5 s"], ["ud", "Voz guía"], ["y", "Mezcla"], ["lt", ""], ["rt", "Corregir la letra"]] }

    // ---------------------------------------------------------------- carteles
    function rate(k, key, label, combo) {
        const card = cardRep.itemAt(k)
        if (!card) return
        card.combo = combo
        if (key === "perfect" || key === "great") card.bump()
        let x = sv.width * 0.8, y = sv.height * 0.45
        for (let i = 0; i < laneRep.count; i++) if (sv.st.laneList[i].players.indexOf(k) >= 0 && sv.lanesOn) { const l = laneRep.itemAt(i), q = l.mapToItem(sv, l.width * 0.82, l.height / 2); x = q.x; y = q.y }
        popC.createObject(sv, { cx: x, cy: y, text: label, extra: combo >= 3 ? "combo x" + combo : "", color: ({ perfect: Theme.gold, great: Theme.green, good: "#ffffff", ok: "#c8ffffff", bad: "#90ffffff" })[key], big: key === "perfect" })
        if (key === "perfect" && !Theme.lite) sparks.burst(40, x, y)
    }
    Component {
        id: popC
        Column {
            id: pop
            property real cx; property real cy; property string text; property string extra; property color color; property bool big
            x: cx - width / 2; y: cy - height / 2
            T { anchors.horizontalCenter: parent.horizontalCenter; text: pop.text; title: true; size: pop.big ? 72 : 54; color: pop.color; style: Text.Outline; styleColor: "#c0000000" }
            T { anchors.horizontalCenter: parent.horizontalCenter; visible: text !== ""; text: pop.extra; title: true; size: 30; style: Text.Outline; styleColor: "#c0000000" }
            SequentialAnimation { running: true
                ParallelAnimation { NumberAnimation { target: pop; property: "scale"; from: 0.4; to: 1; duration: 260; easing.type: Easing.OutBack } NumberAnimation { target: pop; property: "opacity"; from: 0; to: 1; duration: 120 } }
                PauseAnimation { duration: 620 }
                ParallelAnimation { NumberAnimation { target: pop; property: "opacity"; to: 0; duration: 320 } NumberAnimation { target: pop; property: "y"; to: pop.y - Theme.px(50); duration: 320 } }
                ScriptAction { script: pop.destroy() } }
        }
    }
    ParticleSystem { id: ps; running: sv.visible && !Theme.lite }
    ItemParticle { system: ps; groups: ["s"]; delegate: Rectangle { width: Theme.px(9); height: width; radius: width / 2; color: Math.random() < 0.6 ? Theme.gold : "#fff1a8" } fade: true }
    Emitter { id: sparks; system: ps; group: "s"; enabled: false; lifeSpan: 800; lifeSpanVariation: 300; velocity: AngleDirection { angleVariation: 360; magnitude: Theme.px(260); magnitudeVariation: Theme.px(170) } acceleration: PointDirection { y: Theme.px(420) } }

    Rectangle {
        id: banner
        property var o: ({})
        function show(x) { o = x; ban.restart() }
        anchors.horizontalCenter: parent.horizontalCenter
        y: parent.height * 0.38; width: parent.width * 1.1; height: Theme.px(190); rotation: -2; opacity: 0; visible: opacity > 0 && sv.live
        color: o.color || Theme.accent
        Column { anchors.centerIn: parent
            T { anchors.horizontalCenter: parent.horizontalCenter; text: banner.o.joint ? "todos juntos" : "le toca a"; title: true; size: 34 }
            T { anchors.horizontalCenter: parent.horizontalCenter; text: banner.o.joint ? "¡A CORO!" : (banner.o.avatar || "") + " " + (banner.o.name || "").toUpperCase(); title: true; size: 96 } }
        SequentialAnimation { id: ban; ParallelAnimation { NumberAnimation { target: banner; property: "opacity"; from: 0; to: 0.95; duration: 160 } NumberAnimation { target: banner; property: "scale"; from: 1.4; to: 1; duration: 260; easing.type: Easing.OutCubic } } PauseAnimation { duration: 950 } NumberAnimation { target: banner; property: "opacity"; to: 0; duration: 260 } }
    }
    Rectangle { anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: Theme.px(40) } width: tip.implicitWidth + Theme.px(60); height: Theme.px(70); radius: height / 2; color: "#f2ffffff"; opacity: 0; id: tipBox; T { id: tip; anchors.centerIn: parent; title: true; size: 30; color: Theme.ink }
        SequentialAnimation { id: tipA; PropertyAction { target: tipBox; property: "opacity"; value: 1 } PauseAnimation { duration: 1000 } NumberAnimation { target: tipBox; property: "opacity"; to: 0; duration: 220 } } }
    T { visible: sv.live && app.stageObj.status === "playing" && waitT.slow; anchors.centerIn: parent; text: "Un segundo: se está terminando de separar…"; title: true; size: 40; style: Text.Outline; styleColor: "black"
        Timer { id: waitT; property bool slow: false; interval: 300; repeat: true; running: sv.live; onTriggered: slow = app.waiting() } }

    // ---------------------------------------------------------------- cargando y 3, 2, 1
    Rectangle {
        anchors.fill: parent; visible: (sv.st.status === "loading" || sv.st.status === "count"); color: "#a00b0711"
        Column {
            anchors.centerIn: parent; spacing: Theme.px(26); width: parent.width * 0.8
            Row { anchors.horizontalCenter: parent.horizontalCenter; spacing: Theme.px(40); Repeater { model: sv.players; T { required property var modelData; text: modelData.avatar + " " + modelData.name; title: true; size: 50; color: modelData.color } } }
            T { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: sv.st.songInfo.track || sv.st.songInfo.title || ""; title: true; size: 96; wrapMode: Text.Wrap; maximumLineCount: 2 }
            Item { width: parent.width; height: Theme.px(260)
                Column { visible: sv.st.status === "loading"; anchors.horizontalCenter: parent.horizontalCenter; spacing: Theme.px(20)
                    Rectangle { anchors.horizontalCenter: parent.horizontalCenter; width: Theme.px(560); height: Theme.px(10); radius: 5; color: Theme.raised; Rectangle { height: parent.height; radius: 5; color: Theme.accent; width: parent.width * sv.st.loadProgress } }
                    T { anchors.horizontalCenter: parent.horizontalCenter; text: sv.st.message; size: 28; color: Theme.soft } }
                T { id: cn; visible: sv.st.status === "count" && sv.count > 0; anchors.centerIn: parent; text: sv.count; title: true; size: 230; color: Theme.accent; NumberAnimation on scale { id: countA; from: 1.7; to: 1; duration: 420; easing.type: Easing.OutCubic } } }
        }
    }

    // la cuenta de compás (al empezar y en cada vuelta): solo el número, sin tapar los acordes
    T { visible: sv.live && sv.st.counting > 0; anchors { right: parent.right; bottom: parent.bottom; rightMargin: Theme.px(70); bottomMargin: Theme.px(90) }
        text: sv.st.counting; title: true; size: 150; color: Theme.gold; style: Text.Outline; styleColor: "#a0000000" }

    // ---------------------------------------------------------------- pausa
    Rectangle {
        anchors.fill: parent; visible: sv.paused && !sv.mixing; color: "#b8060309"
        MouseArea { anchors.fill: parent; hoverEnabled: true }
        Row {
            anchors { left: parent.left; leftMargin: Theme.px(130); verticalCenter: parent.verticalCenter }
            spacing: Theme.px(60)
            component Opt: Btn { width: parent.width; size: 31 }
            Column {
                spacing: Theme.px(16); width: Theme.px(620)
                T { text: "Pausa"; title: true; size: 110 }
                Opt { id: resume; text: "Seguir"; icon: 0xE768; primary: true; preferred: true; onActivated: sv.st.control("resume") }
                Opt { text: "Empezar de nuevo"; icon: 0xE72C; onActivated: sv.st.control("restart") }
                Opt { text: sv.practicing ? "Mezcla" : "Mezcla y voz"; icon: 0xE767; onActivated: sv.openMix() }
                Spin { visible: !sv.practicing; width: parent.width; size: 27; options: [{ v: 0, t: "Letra " + (sv.st.lyricsOffset > 0 ? "+" : "") + sv.st.lyricsOffset.toFixed(1) + " s" }]; arrow: d => { if (d !== "left" && d !== "right") return false; app.sfx("tick"); sv.st.control("offset", d === "right" ? 0.1 : -0.1); return true } }
                Spin { visible: !sv.practicing; width: parent.width; size: 27; value: sv.st.toneKey; options: sv.tones; onPicked: v => sv.st.control("key", v) }
                Opt { visible: !sv.practicing; text: "Terminar y ver el puntaje"; icon: 0xE893; onActivated: sv.st.control("skip") }
                Opt { text: "Salir del tema"; icon: 0xE711; onActivated: sv.st.quit() }
            }
            Column { // lo de ensayar, aparte
                visible: app.appMode === "ensayo"
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.px(16); width: Theme.px(620)
                Spin { visible: sv.practicing; width: parent.width; size: 27; value: sv.st.toneKey; options: sv.tones; onPicked: v => sv.st.control("key", v) }
                Spin { width: parent.width; size: 27; value: sv.st.tempo; options: { const a = []; for (let t = 50; t <= 130; t += 5) a.push({ v: t / 100, t: "Velocidad " + (t === 100 ? "normal" : t + " %") }); return a } onPicked: v => sv.st.control("tempo", v) }
                Opt { text: sv.st.metroOn ? "Apagar el metrónomo" : "Prender el metrónomo"; icon: 0xE916; onActivated: sv.st.control("metro") }
                Opt { text: sv.st.loopB > 0 ? "Dejar de repetir" : "Repetir esta parte"; icon: 0xE8EE; onActivated: { if (sv.st.loopB > 0) sv.st.control("loop_clear"); else sv.st.control("loop_section"); sv.st.control("resume") } }
                Opt { text: "Practicar una parte…"; icon: 0xE8EE; onActivated: ui.dialog("Practicar") }
                Opt { visible: sv.chordsOn && (sv.st.chordView.sheet || []).length > 0; text: prac.showSheet ? "Ver los acordes" : "Ver el cifrado completo"; icon: 0xE8A5; onActivated: { prac.showSheet = !prac.showSheet; sv.st.control("resume") } }
                Opt { visible: sv.chordsOn && !!sv.st.chordView.ok || sv.practicing && (sv.st.chordView.beats || []).length > 0; text: "Corregir acordes y compás…"; icon: 0xE70F; onActivated: ui.dialog("Corregir") }
                Row { visible: sv.practicing; width: parent.width; spacing: Theme.px(12)
                    Btn { width: (parent.width - parent.spacing) / 2; size: 26; icon: 0xE720; text: "Afinador"; onActivated: ui.dialog("Afinador", { instrument: sv.st.instrument, cents: (sv.st.chordView.cents || 0) + sv.st.toneCents }) }
                    Btn { width: (parent.width - parent.spacing) / 2; size: 26; text: "Escala"; enabled: !!(sv.st.chordView.scale || {}).name; onActivated: ui.dialog("Escala", { instrument: sv.st.instrument, scale: sv.st.chordView.scale }) } }
            }
        }
    }
    // ---------------------------------------------------------------- mezcla
    Rectangle {
        visible: sv.mixing && sv.live
        anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
        width: Theme.px(760); color: "#f0140d1d"
        MouseArea { anchors.fill: parent; hoverEnabled: true }
        Column {
            anchors { fill: parent; margins: Theme.px(44) }
            spacing: Theme.px(13)
            T { text: "Mezcla"; title: true; size: 54 }
            Spin { preferred: true; width: parent.width; value: app.mixMap.preset; options: [...app.presets.filter(x => x.v !== "con_coros" || app.hasBacking), ...(app.mixMap.preset === "custom" ? [{ v: "custom", t: "A mi gusto" }] : [])]; onPicked: v => { if (v !== "custom") app.setPreset(v) } }
            Repeater {
                model: [["guide", "Voz principal", 1.2], ["backing", "Coros", 1.2], ["drums", "Batería", 1.5], ["bass", "Bajo", 1.5], ["other", "Guitarras y resto", 1.5], ["master", "Volumen general", 1.5]]
                Row { required property var modelData; visible: modelData[0] !== "backing" || app.hasBacking; spacing: Theme.px(14)
                    T { width: Theme.px(218); text: modelData[1]; size: 24; color: Theme.soft; anchors.verticalCenter: parent.verticalCenter }
                    Slide { width: Theme.px(440); to: modelData[2]; value: app.mixMap[modelData[0]]; onChanged: v => app.setKnob(modelData[0], v) } } }
            Item { width: 1; height: Theme.px(4) }
            T { text: "Tu voz"; title: true; size: 34 }
            Row { spacing: Theme.px(14); T { width: Theme.px(218); text: "Volumen"; size: 24; color: Theme.soft; anchors.verticalCenter: parent.verticalCenter } Slide { width: Theme.px(440); to: 1.5; value: sv.pr.monitor_volume; onChanged: v => app.setPref("monitor_volume", v) } }
            Row { spacing: Theme.px(14); T { width: Theme.px(218); text: "Eco"; size: 24; color: Theme.soft; anchors.verticalCenter: parent.verticalCenter } Slide { width: Theme.px(440); value: sv.pr.reverb; onChanged: v => app.setPref("reverb", v) } }
            Row { spacing: Theme.px(14); T { width: Theme.px(218); text: "Afinador"; size: 24; color: Theme.soft; anchors.verticalCenter: parent.verticalCenter } Spin { width: Theme.px(440); size: 24; value: sv.pr.autotune; options: [{ v: "off", t: "Apagado" }, { v: "soft", t: "Suave" }, { v: "hard", t: "Robot" }]; onPicked: v => app.setPref("autotune", v) } }
            Row { spacing: Theme.px(12)
                Spin { width: Theme.px(300); size: 22; value: sv.pr.mix_format || "mp3"; options: [{ v: "mp3", t: "MP3" }, { v: "mp3_320", t: "MP3 a 320" }, { v: "wav", t: "WAV" }, { v: "flac", t: "FLAC" }, { v: "m4a", t: "M4A" }, { v: "ogg", t: "OGG" }]; onPicked: v => app.setPref("mix_format", v) }
                Btn { text: "Carpeta"; icon: 0xE838; size: 22; onActivated: app.openOut("mix") } }
            Btn { text: "Guardar esta mezcla"; icon: 0xE74E; size: 24; onActivated: app.exportMix(sv.st.songInfo.id, sv.st.toneKey, sv.st.tempo, sv.st.toneCents) }
            Hints { items: [["lr", "Ajustar"], ["back", "Cerrar"]] }
        }
    }
    Rectangle { visible: sv.live && sv.practicing && app.takeObj.recording; x: Theme.px(56); y: Theme.px(106); width: rec.implicitWidth + Theme.px(30); height: Theme.px(36); radius: height / 2; color: "#c0d03030"; T { id: rec; anchors.centerIn: parent; text: "● Grabando"; size: 18 } }
    HoverHandler { id: hov; onPointChanged: { hide.restart(); sv.mouse = true } }
    property bool mouse: false
    Timer { id: hide; interval: 2200; onTriggered: sv.mouse = false }
    Row { visible: sv.mouse && sv.live && !sv.paused && !sv.mixing; anchors { left: parent.left; bottom: parent.bottom; margins: Theme.px(40) } spacing: Theme.px(14)
        Btn { navigable: false; icon: 0xE769; size: 28; onActivated: sv.st.control("pause") } Btn { navigable: false; icon: 0xE767; size: 28; onActivated: sv.openMix() } }
}
