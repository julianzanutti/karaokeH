import QtQuick

// Una pantalla. `input(accion)` devuelve true si se ocupó de ese botón.
Item {
    property var params: ({})
    property var hints: [["ok", "Elegir"], ["back", "Volver"]]
    function input(a) { return false }
    function opened() {}
    function closed() {}
}
