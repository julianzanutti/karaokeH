import QtQuick

Page {
    id: p
    property var stats: ({})
    function opened() { app.reloadPlayers(); app.call("GET", "/api/ranking?all_time=true", {}, r => { if (!p || !r) return; const m = {}; for (const x of r) m[x.player_id] = x; p.stats = m }) }
    T { id: t; anchors { left: parent.left; leftMargin: Theme.px(64); top: parent.top } text: "Jugadores"; title: true; size: 56 }
    GridView {
        id: g
        anchors { left: t.left; right: parent.right; top: t.bottom; bottom: parent.bottom; topMargin: Theme.px(26); rightMargin: Theme.px(40) }
        cellWidth: Theme.px(360); cellHeight: Theme.px(260); clip: true; cacheBuffer: 2000
        model: [...app.playerList, null]
        delegate: Focusable {
            id: c
            required property var modelData
            required property int index
            readonly property var st: modelData ? p.stats[modelData.id] : null
            preferred: index === 0
            width: g.cellWidth - Theme.px(24); height: g.cellHeight - Theme.px(24)
            onActivated: ui.dialog("EditPlayer", { player: modelData })
            Rectangle { anchors.fill: parent; radius: Theme.px(26); color: c.focused ? Theme.text : Theme.panel }
            Column { anchors.centerIn: parent; spacing: Theme.px(4)
                T { anchors.horizontalCenter: parent.horizontalCenter; text: c.modelData ? c.modelData.avatar : "＋"; size: 72; color: c.focused ? Theme.ink : Theme.text }
                T { width: c.width - Theme.px(32); horizontalAlignment: Text.AlignHCenter; text: c.modelData ? c.modelData.name : "Jugador nuevo"; title: true; size: 34; color: c.focused ? Theme.ink : c.modelData ? c.modelData.color : Theme.text }
                T { anchors.horizontalCenter: parent.horizontalCenter; visible: !!c.modelData; text: c.st ? c.st.songs + " temas · mejor " + Number(c.st.best).toLocaleString(Qt.locale("es_AR"), "f", 0) : "Todavía no cantó"; size: 21; color: c.focused ? "#555" : Theme.soft } }
            TapHandler { onTapped: c.activate() }
        }
    }
}
