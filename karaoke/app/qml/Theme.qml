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
    // Windows y la Mac traen estas letras. En Linux van en fonts/, igual que los íconos de Material (los usan la Mac y
    // Linux): los pone el armado de cada uno. Sin esos archivos se usa la letra común del sistema.
    readonly property bool win: Qt.platform.os === "windows"
    readonly property bool mac: ["osx", "macos"].includes(Qt.platform.os)
    readonly property string pc: mac ? "Mac" : "PC" // "la PC", "esta Mac"
    readonly property string display: win ? "Bahnschrift" : mac ? "Avenir Next Condensed" : "Roboto Condensed"
    readonly property string body: win ? "Segoe UI Variable Text" : mac ? "Helvetica Neue" : "Roboto"
    readonly property string mono: win ? "Consolas" : mac ? "Menlo" : "DejaVu Sans Mono"
    // las que se pueden elegir para la letra del tema (Ajustes)
    readonly property var faces: ({ display: display, classic: win ? "Segoe UI" : body,
        rounded: win || mac ? "Trebuchet MS" : "DejaVu Sans", serif: win || mac ? "Georgia" : "DejaVu Serif" })
    component Face: FontLoader { property string file; source: Theme.win || Theme.mac ? "" : "fonts/" + file + ".ttf" }
    readonly property list<FontLoader> linuxFonts: [
        Face { file: "Roboto-Regular" }, Face { file: "Roboto-Bold" }, Face { file: "RobotoCondensed-Regular" },
        Face { file: "RobotoCondensed-Bold" }, Face { file: "DejaVuSans" }, Face { file: "DejaVuSans-Bold" },
        Face { file: "DejaVuSansMono" }, Face { file: "DejaVuSansMono-Bold" }, Face { file: "DejaVuSerif" },
        Face { file: "DejaVuSerif-Bold" }]
    property FontLoader material: FontLoader { source: Theme.win ? "" : "fonts/MaterialIcons-Regular.ttf" }
    readonly property string icons: win ? "Segoe MDL2 Assets" : material.name
    // código de Segoe MDL2 -> el mismo dibujo en Material Icons
    readonly property var glyphs: ({
        0xE768: 0xE037, 0xE769: 0xE034, 0xE735: 0xE838, 0xE734: 0xE83A, 0xE72C: 0xE5D5, 0xE710: 0xE145,
        0xE711: 0xE5CD, 0xE712: 0xE5D3, 0xE70F: 0xE3C9, 0xE70D: 0xE5CF, 0xE70E: 0xE5CE, 0xE71B: 0xE157,
        0xE720: 0xE029, 0xE721: 0xE8B6, 0xE739: 0xE835, 0xE73E: 0xE5CA, 0xE74D: 0xE872, 0xE74E: 0xE161,
        0xE767: 0xE050, 0xE76B: 0xE5CB, 0xE76C: 0xE5CC, 0xE893: 0xE153, 0xE8A5: 0xE873, 0xE8B1: 0xE043,
        0xE8B7: 0xE2C7, 0xE8D6: 0xE405, 0xE8EA: 0xE32C, 0xE8EC: 0xE892, 0xE8EE: 0xE040, 0xE916: 0xE425,
        0xE713: 0xE8B8, 0xE71A: 0xE047, 0xE749: 0xE8AD, 0xE74A: 0xE5D8, 0xE74B: 0xE5DB, 0xE77B: 0xE7FD, 0xE7A7: 0xE166,
        0xE838: 0xE2C8, 0xE896: 0xE2C4, 0xE8FD: 0xE241 })
    function glyph(code) { return win ? code : (glyphs[code] || code) }
    function px(n) { return Math.round(n * u) }
    readonly property int fast: calm ? 0 : 140
    readonly property int mid: calm ? 0 : 260
}
