pragma Singleton
import QtQuick

// Colores, letras y medidas. Todo se piensa para una tele de 1920x1080 y se escala con `u`.
QtObject {
    property real u: 1
    property bool lite: false
    property bool calm: false // animaciones mínimas
    readonly property color ink: "#0b0711"
    readonly property color panel: "#e61a1226"
    readonly property color raised: "#26ffffff"
    readonly property color line: "#2effffff"
    readonly property color text: "#fbf7ff"
    readonly property color soft: "#b9aecb"
    readonly property color accent: "#ff3d7f"
    readonly property color gold: "#ffd23d"
    readonly property color cyan: "#3dd6ff"
    readonly property color green: "#5dff9b"
    readonly property color bad: "#ff6b6b"
    readonly property string display: "Bahnschrift"
    readonly property string body: "Segoe UI Variable Text"
    readonly property string icons: "Segoe MDL2 Assets"
    function px(n) { return Math.round(n * u) }
    readonly property int fast: calm ? 0 : 140
    readonly property int mid: calm ? 0 : 260
}
