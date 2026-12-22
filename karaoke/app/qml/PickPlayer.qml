import QtQuick

// Elegir jugador. Contesta con su número, 0 si es invitado, o nada si se cancela.
Dialog {
    id: d
    boxWidth: 1320
    Flickable {
        width: parent.width; height: Math.min(contentHeight, Theme.px(830)); contentHeight: flow.implicitHeight; clip: true
        boundsBehavior: Flickable.StopAtBounds
        Flow {
            id: flow
            width: parent.width; spacing: Theme.px(18)
            Repeater {
                model: [...app.playerList, { id: 0, name: "Invitado", avatar: "👤", color: "#b9aecb" }, { id: -1, name: "Nuevo", avatar: "＋", color: "#ffffff" }]
                Focusable {
                    id: c
                    required property var modelData
                    required property int index
                    preferred: index === 0
                    width: Theme.px(192); height: Theme.px(190)
                    onActivated: if (modelData.id < 0) ui.dialog("EditPlayer", { reply: p => { if (p) d.done(p.id) } }); else d.done(modelData.id)
                    Rectangle { anchors.fill: parent; radius: Theme.px(24); color: c.focused ? Theme.text : Theme.raised }
                    Column { anchors.centerIn: parent; spacing: Theme.px(8)
                        T { anchors.horizontalCenter: parent.horizontalCenter; text: c.modelData.avatar; size: 64; color: c.focused ? Theme.ink : Theme.text }
                        T { width: c.width - Theme.px(20); horizontalAlignment: Text.AlignHCenter; text: c.modelData.name; title: true; size: 26; color: c.focused ? Theme.ink : c.modelData.color } }
                    TapHandler { onTapped: c.activate() }
                }
            }
        }
    }
}
