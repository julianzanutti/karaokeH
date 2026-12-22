import QtQuick

// La última grabación: escucharse, con la voz y la música por separado, y guardarla si gustó.
Rectangle {
    id: g
    readonly property var tk: app.takeObj
    property int sid
    property string what: "Tu voz"
    readonly property bool mine: tk.songId === sid && tk.working !== "armando"
    visible: tk.songId === sid || tk.working === "armando"
    width: row.implicitWidth + Theme.px(48); height: Theme.px(82); radius: Theme.px(24); color: Theme.panel
    Rectangle { visible: g.tk.isPlaying; anchors { left: parent.left; bottom: parent.bottom; leftMargin: Theme.px(24) } height: Theme.px(5); radius: 3; color: Theme.accent; width: (parent.width - Theme.px(48)) * g.tk.position / Math.max(1, g.tk.duration) }
    Row {
        id: row
        anchors.centerIn: parent; spacing: Theme.px(16)
        T { visible: !g.mine; text: "Armando tu grabación…"; size: 24; color: Theme.soft; anchors.verticalCenter: parent.verticalCenter }
        Btn { visible: g.mine; size: 24; icon: g.tk.isPlaying ? 0xE71A : 0xE768; text: g.tk.isPlaying ? "Parar" : "Escucharme"; onActivated: g.tk.play() }
        T { visible: g.mine; text: g.what; size: 21; color: Theme.soft; anchors.verticalCenter: parent.verticalCenter }
        Slide { visible: g.mine; width: Theme.px(230); height: Theme.px(50); to: 1.5; value: g.tk.voiceLevel; onChanged: v => g.tk.setLevel("voice", v) }
        T { visible: g.mine; text: "Música"; size: 21; color: Theme.soft; anchors.verticalCenter: parent.verticalCenter }
        Slide { visible: g.mine; width: Theme.px(230); height: Theme.px(50); to: 1.5; value: g.tk.musicLevel; onChanged: v => g.tk.setLevel("music", v) }
        Btn { visible: g.mine; size: 24; icon: 0xE74E; enabled: g.tk.working === ""; text: g.tk.working === "guardando" ? "Guardando…" : "Guardar"; onActivated: g.tk.saveFile() }
    }
}
