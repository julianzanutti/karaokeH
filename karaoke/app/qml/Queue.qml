import QtQuick

Page {
    id: p
    readonly property var q: app.roomMap.queue
    Column {
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: parent.bottom; leftMargin: Theme.px(64); rightMargin: Theme.px(64) }
        spacing: Theme.px(22)
        Row { spacing: Theme.px(20); height: Theme.px(80)
            T { text: p.q.length ? "Los que siguen" : "La cola está vacía"; title: true; size: 56; anchors.verticalCenter: parent.verticalCenter }
            Btn { preferred: true; visible: p.q.length > 0; text: "Empezar"; icon: 0xE768; primary: true; anchors.verticalCenter: parent.verticalCenter; onActivated: app.nextInQueue() }
            Btn { visible: p.q.length > 1; text: "Vaciar"; anchors.verticalCenter: parent.verticalCenter; onActivated: ui.ask("¿Vaciar la cola?", "Se sacan los " + p.q.length + " temas anotados.", "Vaciar", true, () => app.send({ type: "clear" })) } }
        Column { visible: !p.q.length; spacing: Theme.px(22)
            T { text: "Se anotan desde el celular, o desde «Cantar» con el menú de cada tema."; size: 28; color: Theme.soft }
            Btn { preferred: true; text: "Sumar celulares"; icon: 0xE8EA; primary: true; onActivated: ui.dialog("Phones") } }
        ListView {
            id: l
            width: parent.width; height: parent.height - Theme.px(190); clip: true; spacing: Theme.px(14); cacheBuffer: 2000; model: p.q.length
            delegate: Rectangle {
                id: it
                required property int index
                readonly property var e: p.q[index] || ({ song: { title: "", artist: "", cover: "", sid: 0, ready: true, progress: 0 }, players: [], modeLabel: "", qid: 0, mode: "solo" })
                width: l.width; height: Theme.px(126); radius: Theme.px(22); color: Theme.panel
                T { x: Theme.px(26); width: Theme.px(60); anchors.verticalCenter: parent.verticalCenter; text: it.index + 1; title: true; size: 44; color: Theme.gold }
                Cover { id: c; x: Theme.px(100); anchors.verticalCenter: parent.verticalCenter; width: Theme.px(170); height: Theme.px(96); source: it.e.song.cover; label: it.e.song.title; seed: it.e.song.sid }
                Column { anchors { left: c.right; leftMargin: Theme.px(24); right: b.left; rightMargin: Theme.px(16); verticalCenter: parent.verticalCenter }
                    T { text: it.e.song.title + "  ·  " + it.e.song.artist; title: true; size: 32; width: parent.width }
                    Row { spacing: Theme.px(16)
                        Repeater { model: it.e.players.length ? it.e.players : [{ name: "Cualquiera", avatar: "", color: "#b9aecb" }]; T { required property var modelData; text: modelData.avatar + " " + modelData.name; size: 25; color: modelData.color } }
                        T { visible: it.e.mode !== "solo"; text: it.e.modeLabel; size: 25; color: Theme.soft }
                        T { visible: !it.e.song.ready; text: "Preparándose " + Math.round(it.e.song.progress * 100) + " %"; size: 25; color: Theme.accent } } }
                Row { id: b; anchors { right: parent.right; rightMargin: Theme.px(22); verticalCenter: parent.verticalCenter } spacing: Theme.px(10)
                    Btn { icon: 0xE70E; enabled: it.index > 0; onActivated: app.send({ type: "move", qid: it.e.qid, delta: -1 }) }
                    Btn { icon: 0xE70D; enabled: it.index < p.q.length - 1; onActivated: app.send({ type: "move", qid: it.e.qid, delta: 1 }) }
                    Btn { icon: 0xE711; onActivated: app.send({ type: "dequeue", qid: it.e.qid }) } }
            }
        }
    }
}
