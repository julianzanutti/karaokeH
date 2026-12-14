import QtQuick

// Base de todo lo que se puede elegir.
Item {
    id: f
    property bool navigable: true
    property bool preferred: false
    property bool wantsKeys: false
    property bool hoverFocus: true
    readonly property bool focused: Nav.current === f
    property var arrow: null // function(dir): true si se ocupó de esa flecha
    signal activated()
    signal entered()
    function activate() { activated() }
    HoverHandler {
        enabled: f.hoverFocus
        onPointChanged: if (hovered && f.enabled && Nav.current !== f && Nav.inside(f)) { Nav.pad = false; Nav.focus(f, true) }
        cursorShape: Qt.PointingHandCursor
    }
}
