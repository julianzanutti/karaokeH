import QtQuick

// Elegir el género de un tema (para el filtro del catálogo).
Dialog {
    id: g
    property int sid
    property string current: ""
    heading: "¿Qué género es?"
    boxWidth: 1100
    readonly property var list: ["Cumbia", "Cuarteto", "Romántica", "Pop latino", "Rock nacional", "Rock", "Pop", "Tropical", "Ranchera", "Folklore", "Tango", "Reggaetón", "Electrónica", "Infantil", "Otros"]
    Flow {
        width: parent.width; spacing: Theme.px(14)
        Repeater {
            model: g.list
            Btn {
                required property string modelData
                size: 26; text: modelData; on: g.current === modelData; preferred: g.current === modelData
                onActivated: { app.call("PATCH", "/api/songs/" + g.sid, { genre: modelData === "Otros" ? "" : modelData }, () => app.toast("Género: " + modelData)); g.done(modelData) }
            }
        }
    }
}
