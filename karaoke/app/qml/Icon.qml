import QtQuick

Text {
    property int code: 0
    property real size: 30
    text: code ? String.fromCharCode(Theme.glyph(code)) : ""
    color: Theme.text
    font.family: Theme.icons
    font.pixelSize: Math.max(8, Theme.px(size))
    verticalAlignment: Text.AlignVCenter
    horizontalAlignment: Text.AlignHCenter
}
