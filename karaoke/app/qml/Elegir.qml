import QtQuick

// Elegir uno de una lista larga: se escribe para achicarla. Contesta con su valor, o nada si se cancela.
Dialog {
    id: d
    property var options: [] // [{ v, t }]
    property var value
    readonly property var shown: { const w = q.text.trim().toLowerCase(); return w ? options.filter(x => x.t.toLowerCase().indexOf(w) >= 0) : options }
    boxWidth: 1000
    function letter(c) { Nav.focus(q, true); q.append(c) }
    Field { id: q; width: parent.width; icon: 0xE721; hint: "Escribí para buscar"; onAccepted: if (d.shown.length) d.done(d.shown[0].v) }
    Flickable {
        id: fl
        width: parent.width; height: Math.min(contentHeight, Theme.px(560)); contentHeight: flow.implicitHeight; clip: true
        boundsBehavior: Flickable.StopAtBounds
        Flow { id: flow; width: parent.width; spacing: Theme.px(10)
            Repeater { model: d.shown.slice(0, 200)
                Btn { required property var modelData; required property int index; preferred: modelData.v === d.value || index === 0; size: 23; text: modelData.t; on: modelData.v === d.value; onActivated: d.done(modelData.v) } } }
    }
    T { visible: !d.shown.length; text: "No hay ninguno así."; size: 24; color: Theme.soft }
}
