import QtQuick

// Campo de texto. Con teclado se escribe directo; con mando se abre el teclado en pantalla.
Focusable {
    id: f
    property alias text: input.text
    property string hint: ""
    property int icon: 0
    property int max: 300
    property bool multi: false
    property real size: 28
    signal accepted()
    function append(s) { input.text += s; input.cursorPosition = input.length; input.forceActiveFocus() } // letras tocadas desde otra parte de la pantalla
    wantsKeys: !Nav.pad
    implicitHeight: Theme.px(68)
    implicitWidth: Theme.px(700)
    hoverFocus: false
    onFocusedChanged: if (focused && !Nav.pad) input.forceActiveFocus(); else if (!focused && input.activeFocus && Nav.keys) Nav.keys.forceActiveFocus()
    onActivated: if (Nav.pad) ui.keyboard(f); else input.forceActiveFocus()
    Rectangle {
        anchors.fill: parent; radius: Theme.px(16)
        color: f.focused ? "#f2ffffff" : Theme.raised
        border.width: f.focused ? Theme.px(3) : 0; border.color: Theme.accent
    }
    readonly property color ink: focused ? Theme.ink : Theme.text
    Icon { id: ic; visible: f.icon > 0; code: f.icon; size: 26; color: f.ink; opacity: 0.7; width: visible ? Theme.px(64) : Theme.px(22); height: Theme.px(68) }
    Flickable {
        id: fl
        anchors { fill: parent; leftMargin: ic.width; rightMargin: Theme.px(20); topMargin: f.multi ? Theme.px(16) : 0; bottomMargin: f.multi ? Theme.px(16) : 0 }
        clip: true; interactive: f.multi; contentHeight: input.height; contentWidth: width
        property bool navFree: true
        TextEdit {
            id: input
            width: fl.width
            height: f.multi ? Math.max(fl.height, implicitHeight) : fl.height
            verticalAlignment: f.multi ? TextEdit.AlignTop : TextEdit.AlignVCenter
            wrapMode: f.multi ? TextEdit.Wrap : TextEdit.NoWrap
            color: f.ink; selectionColor: Theme.accent; selectByMouse: true
            font.family: Theme.body; font.pixelSize: Theme.px(f.size)
            onTextChanged: if (!f.multi && (text.indexOf("\n") >= 0 || text.length > f.max)) text = text.replace(/[\r\n]+/g, " ").slice(0, f.max)
            onActiveFocusChanged: if (activeFocus && Nav.current !== f) { Nav.pad = false; Nav.focus(f, true) }
            onCursorRectangleChanged: if (f.multi) { if (cursorRectangle.y < fl.contentY) fl.contentY = cursorRectangle.y; else if (cursorRectangle.y + cursorRectangle.height > fl.contentY + fl.height) fl.contentY = cursorRectangle.y + cursorRectangle.height - fl.height }
            Keys.onPressed: e => {
                if (f.multi) { if (e.key === Qt.Key_Escape) { Nav.keys.forceActiveFocus(); e.accepted = true } return }
                if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { f.accepted(); e.accepted = true }
                else if (e.key === Qt.Key_Up || e.key === Qt.Key_Down) { Nav.move(e.key === Qt.Key_Up ? "up" : "down"); e.accepted = true }
            }
        }
    }
    T { visible: input.text === "" ; anchors { left: parent.left; leftMargin: ic.width; right: parent.right; rightMargin: Theme.px(16) } y: f.multi ? Theme.px(16) : (f.height - height) / 2; text: f.hint; size: f.size; color: f.ink; opacity: 0.55; wrapMode: f.multi ? Text.Wrap : Text.NoWrap }
}
