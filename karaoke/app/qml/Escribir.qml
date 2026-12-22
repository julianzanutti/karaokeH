import QtQuick

// Pedir un texto corto (el nombre de una lista). Contesta con el texto, o nada si se cancela.
Dialog {
    id: d
    property string hint: ""
    property string text: ""
    property string yes: "Guardar"
    boxWidth: 860
    function ok() { const t = f.text.trim(); if (t) d.done(t); else app.sfx("error") }
    Field { id: f; width: parent.width; preferred: true; max: 60; hint: d.hint; Component.onCompleted: text = d.text; onAccepted: d.ok() }
    Row { spacing: Theme.px(18)
        Btn { text: d.yes; primary: true; onActivated: d.ok() }
        Btn { text: "Cancelar"; onActivated: d.done(undefined) } }
}
