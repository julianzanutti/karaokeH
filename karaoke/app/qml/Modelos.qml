import QtQuick

// Los modelos de IA que hay en el disco: cuánto pesan, cuáles se usan, y borrar los que sobran.
Dialog {
    id: d
    property var list: []
    heading: "Modelos de IA"
    boxWidth: 1100
    function load() { app.call("GET", "/api/models", {}, r => { if (r) d.list = r }) }
    Component.onCompleted: load()
    T { width: parent.width; size: 21; color: Theme.soft; wrapMode: Text.Wrap; text: "Corren en tu máquina. Los que no están se bajan solos la primera vez que un tema los necesita." }
    Repeater { model: d.list
        Item { id: row; required property var modelData; width: parent.width; height: Theme.px(56)
            T { text: row.modelData.label.charAt(0).toUpperCase() + row.modelData.label.slice(1); size: 24; width: Theme.px(560); anchors.verticalCenter: parent.verticalCenter }
            T { x: Theme.px(580); anchors.verticalCenter: parent.verticalCenter; size: 21; color: row.modelData.used ? Theme.green : row.modelData.ready ? Theme.text : Theme.soft
                text: (row.modelData.used ? "En uso · " : row.modelData.ready ? "Bajado · " : "Sin bajar · ") + row.modelData.mb + " MB" }
            Btn { anchors { right: parent.right; verticalCenter: parent.verticalCenter } size: 21; icon: 0xE74D; text: "Borrar"; visible: row.modelData.ready && !row.modelData.used
                onActivated: ui.ask("¿Borrar este modelo?", "Se borra del disco el " + row.modelData.label + ". Si lo volvés a elegir, se baja de nuevo.", "Borrar", true, () => app.call("DELETE", "/api/models/" + row.modelData.id, {}, () => { if (d) d.load() })) } } }
    Btn { text: "Cerrar"; preferred: true; onActivated: d.done(undefined) }
}
