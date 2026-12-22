import QtQuick

Page {
    id: p
    property bool all: false
    property var rank: all ? allRank : app.roomMap.ranking
    property var recent: all ? allRecent : app.roomMap.recent
    property var allRank: []
    property var allRecent: []
    function n(v) { return Number(v || 0).toLocaleString(Qt.locale("es_AR"), "f", 0) }
    function load() { app.call("GET", "/api/ranking?all_time=true", {}, r => { if (p && r) p.allRank = r }); app.call("GET", "/api/recent?all_time=true&limit=12", {}, r => { if (p && r) p.allRecent = r.map(x => Object.assign({}, x, { track: x.track || x.title })) }) }
    function opened() { load() }
    Row {
        id: top
        anchors { left: parent.left; leftMargin: Theme.px(64); top: parent.top; topMargin: Theme.px(10) }
        spacing: Theme.px(14)
        Btn { preferred: true; text: "Esta noche"; on: !p.all; onActivated: p.all = false }
        Btn { text: "De siempre"; on: p.all; onActivated: p.all = true }
        Btn { text: "Empezar noche nueva"; onActivated: ui.ask("¿Noche nueva?", "El ranking de esta noche vuelve a cero. Los puntajes quedan guardados en «De siempre».", "Empezar", false, () => app.send({ type: "new_night" })) }
    }
    T { visible: !p.rank.length; anchors.centerIn: parent; text: p.all ? "Todavía no hay puntajes" : "Esta noche todavía no cantó nadie"; title: true; size: 54; color: Theme.soft }
    Row {
        visible: p.rank.length > 0
        anchors { left: parent.left; leftMargin: Theme.px(64); bottom: parent.bottom; bottomMargin: Theme.px(50) }
        spacing: Theme.px(18)
        Repeater {
            model: [1, 0, 2]
            Column {
                required property int modelData
                required property int index
                readonly property var r: p.rank[modelData] || null
                visible: !!r
                anchors.bottom: parent.bottom
                T { anchors.horizontalCenter: parent.horizontalCenter; text: r ? r.avatar : ""; size: modelData === 0 ? 110 : 80 }
                T { width: Theme.px(250); horizontalAlignment: Text.AlignHCenter; text: r ? r.name : ""; title: true; size: 36; color: r ? r.color : "white" }
                T { anchors.horizontalCenter: parent.horizontalCenter; text: r ? p.n(r.total) : ""; title: true; size: 30 }
                Item { width: 1; height: Theme.px(14) }
                Rectangle { width: Theme.px(250); height: Theme.px([360, 240, 170][modelData]); radius: Theme.px(22); color: r ? Qt.alpha(r.color, 0.85) : "transparent"; transformOrigin: Item.Bottom
                    T { anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: Theme.px(14) } text: modelData + 1; title: true; size: 100; color: "#b0000000" }
                    NumberAnimation on scale { from: 0; to: 1; duration: Theme.calm ? 0 : 500 + modelData * 150; easing.type: Easing.OutBack } }
            }
        }
    }
    Column {
        visible: p.rank.length > 0
        anchors { right: parent.right; rightMargin: Theme.px(64); top: top.top }
        width: Theme.px(860); spacing: Theme.px(8)
        Repeater { model: p.rank.slice(0, 8); Rectangle { required property var modelData; required property int index; width: parent.width; height: Theme.px(62); radius: Theme.px(14); color: Theme.panel
            T { x: Theme.px(20); text: (index + 1) + "   " + modelData.avatar + "  " + modelData.name; title: true; size: 27; width: Theme.px(400); color: modelData.color; anchors.verticalCenter: parent.verticalCenter }
            T { x: Theme.px(430); text: modelData.songs + (modelData.songs === 1 ? " tema" : " temas"); size: 23; color: Theme.soft; anchors.verticalCenter: parent.verticalCenter }
            T { anchors { right: parent.right; rightMargin: Theme.px(20); verticalCenter: parent.verticalCenter } text: p.n(modelData.total); title: true; size: 28 } } }
        Item { width: 1; height: Theme.px(14) }
        T { text: "Lo último"; title: true; size: 30 }
        Repeater { model: p.recent.slice(0, Math.max(3, 10 - p.rank.length)); Item { required property var modelData; width: parent.width; height: Theme.px(40)
            T { text: (modelData.avatar || "👤") + " " + (modelData.name || "Invitado"); size: 24; color: modelData.color || Theme.soft; width: Theme.px(240) }
            T { x: Theme.px(250); text: modelData.track; size: 24; color: Theme.soft; width: Theme.px(430) }
            T { anchors.right: parent.right; text: p.n(modelData.score); title: true; size: 24 } } }
    }
}
