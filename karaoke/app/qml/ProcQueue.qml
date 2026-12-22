import QtQuick

// Cola de preparación: se abre desde cualquier pantalla (botón de arriba o F4). Los temas se preparan de a uno, de
// punta a punta (audio, voz, letra, instrumentos y acordes); acá se ve cuál va, se ordenan, se pausan, se cancelan,
// se reintentan y se cambia cómo se preparan.
Dialog {
    id: q
    heading: "Cola de preparación"
    boxWidth: 1320
    readonly property var pv: app.procView
    readonly property var pr: app.prefsMap
    property bool showOpts: false
    // que entre en la pantalla: con los ajustes abiertos se ven menos filas (la lista de los que esperan se desplaza)
    readonly property int errMax: showOpts ? 1 : 2
    function cancel(s) {
        ui.ask("¿Cancelar «" + s.title + "»?", s.ready ? "Se borra el tema y lo que ya estaba preparado." : "Se corta la preparación y el tema se borra.", "Cancelar y borrar", true,
               () => app.call("DELETE", "/api/songs/" + s.sid, {}, () => app.toast("Cancelado: " + s.title)))
    }
    function statusText(s) {
        if (s.current) return (s.step === "Sacando los acordes" ? "Sacando los acordes" : s.stage) + " · " + Math.round(s.progress * 100) + " %"
        if (s.held) return "En pausa"
        if (s.wait > 0) return "Falló: se reintenta solo en " + s.wait + " s"
        return s.place === 2 && q.pv.current ? "Sigue después del actual" : "Esperando su turno (" + s.place + "º)"
    }
    component Mini: Btn { size: 19 }

    T { width: parent.width; wrapMode: Text.Wrap; size: 22; color: Theme.soft
        text: q.pv.count ? "Se prepara de a un tema, entero: audio, voz, letra, instrumentos y acordes. Recién ahí pasa al siguiente, así cada uno sale antes y la PC no se traba."
                         : q.pv.errors.length ? "No hay temas esperando. Abajo están los que no se pudieron preparar." : "No hay nada preparándose. Los temas que agregues aparecen acá, en orden." }

    Row { spacing: Theme.px(14)
        Btn { size: 22; primary: !q.pv.holdAll; icon: q.pv.holdAll ? 0xE768 : 0xE769; text: q.pv.holdAll ? "Seguir preparando" : "Pausar todo"; enabled: q.pv.count > 0 || q.pv.holdAll; preferred: true
            onActivated: app.procAction(q.pv.holdAll ? "resume_all" : "pause_all", 0) }
        Btn { size: 22; icon: 0xE713; text: q.showOpts ? "Ocultar ajustes" : "Cómo se prepara"; on: q.showOpts; onActivated: q.showOpts = !q.showOpts }
        Btn { size: 22; icon: 0xE710; text: "Agregar temas"; onActivated: { q.done(undefined); ui.go("Add") } }
        Btn { size: 22; icon: 0xE711; text: "Cerrar"; onActivated: q.done(undefined) }
    }

    // ---- cómo se prepara (los mismos ajustes que en Ajustes → Rendimiento y Músicos)
    Grid {
        visible: q.showOpts
        columns: 2; columnSpacing: Theme.px(40); rowSpacing: Theme.px(10); width: parent.width
        component Opt: Item { property string label; property string tip; default property alias c: hold.data; width: Theme.px(598); height: Theme.px(64)
            Column { anchors { left: parent.left; right: hold.left; rightMargin: Theme.px(12); verticalCenter: parent.verticalCenter }
                T { text: parent.parent.label; size: 21; width: parent.width }
                T { text: parent.parent.tip; size: 16; color: Theme.soft; width: parent.width; elide: Text.ElideRight } }
            Item { id: hold; anchors.right: parent.right; width: Theme.px(300); height: parent.height } }
        Opt { label: "Separación de la voz"; tip: "Rápida, para placas de video chicas"
            Spin { anchors.fill: parent; size: 19; value: q.pr.separation; options: [{ v: "alta", t: "Alta calidad" }, { v: "rapida", t: "Rápida" }]; onPicked: v => app.setPref("separation", v) } }
        Opt { label: "Reconocer la letra"; tip: "Para temas sin letra en internet"
            Spin { anchors.fill: parent; size: 19; value: q.pr.whisper_model; options: [{ v: "large-v3", t: "Preciso" }, { v: "large-v3-turbo", t: "Rápido" }]; onPicked: v => app.setPref("whisper_model", v) } }
        Opt { label: "Separar los coros"; tip: "Suma unos segundos por tema"
            Toggle { anchors { right: parent.right; verticalCenter: parent.verticalCenter } on: !!q.pr.backing_vocals; onToggled: v => app.setPref("backing_vocals", v) } }
        Opt { label: "Cifrado de internet"; tip: "De Ultimate Guitar y LaCuerda"
            Toggle { anchors { right: parent.right; verticalCenter: parent.verticalCenter } on: !!q.pr.chords_online; onToggled: v => app.setPref("chords_online", v) } }
        Opt { label: "Preparar mientras se canta"; tip: "Apagalo si la PC se traba al cantar"
            Toggle { anchors { right: parent.right; verticalCenter: parent.verticalCenter } on: !!q.pr.process_while_singing; onToggled: v => app.setPref("process_while_singing", v) } }
        Opt { label: "Calidad del video"; tip: "Más alta ocupa más disco"
            Spin { anchors.fill: parent; size: 19; value: q.pr.max_height; options: [{ v: 480, t: "480p" }, { v: 720, t: "720p" }, { v: 1080, t: "1080p" }]; onPicked: v => app.setPref("max_height", v) } }
    }

    // ---- el que se está preparando
    Rectangle {
        visible: !!q.pv.current
        width: parent.width; height: Theme.px(150); radius: Theme.px(22); color: Qt.alpha(Theme.accent, 0.18); border.width: Theme.px(2); border.color: Theme.accent
        readonly property var s: q.pv.current || ({ title: "", artist: "", cover: "", sid: 0, progress: 0, stage: "", step: "" })
        Cover { id: cc; x: Theme.px(18); anchors.verticalCenter: parent.verticalCenter; width: Theme.px(200); height: Theme.px(112); radius: Theme.px(12); source: parent.s.cover; label: parent.s.title; seed: parent.s.sid }
        Column { anchors { left: cc.right; leftMargin: Theme.px(22); right: cb.left; rightMargin: Theme.px(18); verticalCenter: parent.verticalCenter } spacing: Theme.px(6)
            T { text: "AHORA"; size: 17; color: Theme.accent }
            T { text: parent.parent.s.title + (parent.parent.s.artist ? "  ·  " + parent.parent.s.artist : ""); title: true; size: 28; width: parent.width; elide: Text.ElideRight }
            T { text: q.statusText(parent.parent.s); size: 20; color: Theme.soft; width: parent.width; elide: Text.ElideRight }
            Rectangle { width: parent.width; height: Theme.px(8); radius: 4; color: Theme.raised
                Rectangle { height: parent.height; radius: 4; width: parent.width * parent.parent.parent.s.progress; color: parent.parent.parent.s.ready ? Theme.green : Theme.accent; Behavior on width { NumberAnimation { duration: 400 } } } } }
        Row { id: cb; anchors { right: parent.right; rightMargin: Theme.px(18); verticalCenter: parent.verticalCenter } spacing: Theme.px(10)
            Mini { icon: 0xE769; text: "Pausar"; onActivated: app.procAction("pause", parent.parent.s.sid) }
            Mini { icon: 0xE711; text: "Cancelar"; danger: true; onActivated: q.cancel(parent.parent.s) } }
    }

    // ---- los que esperan
    ListView {
        id: lv
        width: parent.width
        height: Math.min(contentHeight, Theme.px(q.showOpts ? 142 : 292))
        clip: true; spacing: Theme.px(8)
        model: q.pv.items.filter(x => !x.current)
        boundsBehavior: Flickable.StopAtBounds
        // cuando cambia la cantidad de temas la lista se arma de nuevo: vuelve a donde estaba
        property real keep: 0
        onContentYChanged: hold.restart()
        onCountChanged: { hold.stop(); Qt.callLater(() => { lv.contentY = Math.max(0, Math.min(lv.keep, lv.contentHeight - lv.height)) }) }
        Timer { id: hold; interval: 150; onTriggered: lv.keep = lv.contentY }
        delegate: Rectangle {
            id: row
            required property var modelData
            required property int index
            readonly property var s: modelData
            width: lv.width; height: Theme.px(92); radius: Theme.px(16); color: Theme.raised; opacity: s.held ? 0.7 : 1
            T { id: num; x: Theme.px(16); anchors.verticalCenter: parent.verticalCenter; width: Theme.px(44); text: row.s.place; title: true; size: 28; color: Theme.soft; horizontalAlignment: Text.AlignHCenter }
            Cover { id: rc; anchors { left: num.right; leftMargin: Theme.px(10); verticalCenter: parent.verticalCenter } width: Theme.px(120); height: Theme.px(68); radius: Theme.px(10); source: row.s.cover; label: row.s.title; seed: row.s.sid }
            Column { anchors { left: rc.right; leftMargin: Theme.px(16); right: rb.left; rightMargin: Theme.px(12); verticalCenter: parent.verticalCenter } spacing: Theme.px(2)
                T { text: row.s.title + (row.s.artist ? "  ·  " + row.s.artist : ""); title: true; size: 23; width: parent.width; elide: Text.ElideRight }
                T { text: q.statusText(row.s); size: 18; width: parent.width; color: row.s.held ? Theme.gold : row.s.wait > 0 ? Theme.bad : Theme.soft; elide: Text.ElideRight } }
            Row { id: rb; anchors { right: parent.right; rightMargin: Theme.px(12); verticalCenter: parent.verticalCenter } spacing: Theme.px(8)
                Mini { icon: 0xE74A; enabled: row.index > 0; onActivated: app.procAction("up", row.s.sid) }
                Mini { icon: 0xE74B; enabled: row.index < lv.count - 1; onActivated: app.procAction("down", row.s.sid) }
                Mini { icon: 0xE768; text: "Ahora"; onActivated: app.procAction("now", row.s.sid) }
                Mini { icon: row.s.held ? 0xE768 : 0xE769; text: row.s.held ? "Seguir" : "Pausar"; onActivated: app.procAction(row.s.held ? "resume" : "pause", row.s.sid) }
                Mini { icon: 0xE711; danger: true; onActivated: q.cancel(row.s) } }
        }
    }

    // ---- pedidos sueltos sobre temas ya listos (separar coros, separar de nuevo): van cuando no queda ninguno nuevo
    Row { visible: (q.pv.jobs || []).length > 0; spacing: Theme.px(14)
        T { anchors.verticalCenter: parent.verticalCenter; size: 21; color: Theme.soft; width: Math.min(implicitWidth, Theme.px(900))
            readonly property var j: q.pv.jobs || []
            text: j.length ? "Después: " + j[0].text + " · " + (app.songInfo(j[0].song_id).title || "") + (j.length > 1 ? " y " + (j.length - 1) + " más" : "") : "" }
        Mini { icon: 0xE711; text: "Olvidar"; onActivated: app.procAction("drop_jobs", 0) } }

    // ---- los que no se pudieron
    Btn { visible: q.pv.errors.length > 1; size: 20; icon: 0xE72C; text: "Reintentar todos"; onActivated: app.procAction("retry_all", 0) }
    T { visible: q.pv.errors.length > 0; title: true; size: 28; color: Theme.bad
        text: "No se pudieron preparar" + (q.pv.errors.length > q.errMax ? " (" + q.errMax + " de " + q.pv.errors.length + ")" : "") }
    Repeater {
        model: q.pv.errors.slice(0, q.errMax)
        Rectangle {
            id: er
            required property var modelData
            readonly property var s: modelData
            width: parent.width; height: Theme.px(92); radius: Theme.px(16); color: Qt.alpha(Theme.bad, 0.14)
            Cover { id: ec; x: Theme.px(16); anchors.verticalCenter: parent.verticalCenter; width: Theme.px(120); height: Theme.px(68); radius: Theme.px(10); source: er.s.cover; label: er.s.title; seed: er.s.sid }
            Column { anchors { left: ec.right; leftMargin: Theme.px(16); right: eb.left; rightMargin: Theme.px(12); verticalCenter: parent.verticalCenter } spacing: Theme.px(2)
                T { text: er.s.title; title: true; size: 23; width: parent.width; elide: Text.ElideRight }
                T { text: er.s.error; size: 17; width: parent.width; color: Theme.soft; elide: Text.ElideRight } }
            Row { id: eb; anchors { right: parent.right; rightMargin: Theme.px(12); verticalCenter: parent.verticalCenter } spacing: Theme.px(8)
                Mini { icon: 0xE72C; text: "Reintentar"; primary: true; onActivated: app.call("POST", "/api/songs/" + er.s.sid + "/retry", {}, () => app.toast("Se reintenta primero: " + er.s.title)) }
                Mini { icon: 0xE70F; text: "Opciones"; onActivated: { const id = er.s.sid; q.done(undefined); ui.songMenu(id) } }
                Mini { icon: 0xE74D; danger: true; onActivated: q.cancel(er.s) } }
        }
    }
}
