import QtQuick

// Con qué notas improvisar encima del tema: la pentatónica de su tono (y, apagadas, las demás de la escala).
Dialog {
    id: d
    property string instrument: "guitarra"
    property var scale: ({})
    readonly property var tuning: instrument === "bajo" ? [28, 33, 38, 43] : [40, 45, 50, 55, 59, 64]
    readonly property bool keys: instrument === "piano" || instrument === "voz"
    readonly property int frets: 15
    heading: scale.name || "Escala"
    boxWidth: 1560
    component Dot: Rectangle { property int pc; readonly property bool root: pc === d.scale.root; readonly property bool main: (d.scale.penta || []).indexOf(pc) >= 0
        visible: main || (d.scale.full || []).indexOf(pc) >= 0; opacity: main ? 1 : d.keys ? 0.55 : 0.35; radius: width / 2; color: root ? Theme.accent : main ? Theme.gold : d.keys ? "#6d6480" : "white"
        T { anchors.centerIn: parent; text: d.scale.names ? d.scale.names[parent.pc] : ""; title: true; size: 21; color: parent.root ? "white" : Theme.ink } }
    T { width: parent.width; wrapMode: Text.Wrap; size: 24; color: Theme.soft; text: "Las amarillas suenan bien en cualquier momento del tema. La rosa es la nota donde descansa. Las apagadas son de paso." }
    Item { // el diapasón
        visible: !d.keys; width: parent.width; height: Theme.px(64 * d.tuning.length + 40)
        readonly property real fw: (width - Theme.px(70)) / d.frets
        id: neck
        Rectangle { x: Theme.px(70); y: Theme.px(32); width: parent.width - x; height: Theme.px(64 * (d.tuning.length - 1)); color: "#2b1c14" }
        Repeater { model: d.frets + 1; Rectangle { required property int index; x: Theme.px(70) + index * neck.fw; y: Theme.px(32); width: Theme.px(index === 0 ? 8 : 3); height: Theme.px(64 * (d.tuning.length - 1)); color: index === 0 ? "#e8dcc8" : "#80ffffff" } }
        Repeater { model: [3, 5, 7, 9, 12, 15]; T { required property int modelData; x: Theme.px(70) + (modelData - 0.5) * neck.fw - width / 2; anchors.bottom: parent.bottom; text: modelData; size: 20; color: Theme.soft } }
        Repeater { model: d.tuning.length
            Item { id: str; required property int index
                readonly property int s: app.prefsMap.lefty ? index : d.tuning.length - 1 - index // arriba la más aguda, como en una tablatura
                y: Theme.px(32 + 64 * index); width: neck.width
                Rectangle { x: Theme.px(70); width: parent.width - x; height: Theme.px(3); y: -height / 2; color: "#c8ffffff" }
                Repeater { model: d.frets + 1; Dot { required property int index; pc: (d.tuning[str.s] + index) % 12; width: Theme.px(46); height: width; y: -height / 2; x: index === 0 ? Theme.px(8) : Theme.px(70) + (index - 0.5) * neck.fw - width / 2 } } } }
    }
    Item { // el teclado, dos octavas
        id: kb
        visible: d.keys; width: parent.width; height: Theme.px(300)
        readonly property real w: width / 14
        readonly property var white: [0, 2, 4, 5, 7, 9, 11]
        Repeater { model: 14; Rectangle { required property int index; x: index * kb.w; width: kb.w - 2; height: kb.height; radius: Theme.px(8); color: "#f4eef8"
            Dot { pc: kb.white[index % 7]; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: Theme.px(18) } width: Theme.px(56); height: width } } }
        Repeater { model: [1, 3, 6, 8, 10, 13, 15, 18, 20, 22]; Rectangle { required property int modelData; readonly property int o: Math.floor(modelData / 12)
            x: (o * 7 + ({ 1: 1, 3: 2, 6: 4, 8: 5, 10: 6 })[modelData % 12]) * kb.w - width / 2; width: kb.w * 0.62; height: kb.height * 0.6; radius: Theme.px(6); color: Theme.ink
            Dot { pc: modelData % 12; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: Theme.px(12) } width: Theme.px(52); height: width } } }
    }
    Btn { text: "Listo"; preferred: true; primary: true; onActivated: d.done(undefined) }
}
