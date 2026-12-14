import QtQuick

Dialog {
    id: c
    property string text: ""
    property string yes: "Aceptar"
    property bool danger: false
    boxWidth: 820
    T { width: parent.width; text: c.text; size: 28; color: Theme.soft; wrapMode: Text.Wrap }
    Row {
        spacing: Theme.px(18)
        Btn { text: c.yes; primary: !c.danger; danger: c.danger; onActivated: c.done(true) }
        Btn { text: "Cancelar"; preferred: true; onActivated: c.done(undefined) }
    }
}
