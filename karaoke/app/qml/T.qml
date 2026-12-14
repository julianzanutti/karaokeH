import QtQuick

Text {
    property real size: 28
    property bool title: false
    color: Theme.text
    font.family: title ? Theme.display : Theme.body
    font.weight: title ? Font.Bold : Font.Normal
    font.pixelSize: Math.max(9, Theme.px(size))
    textFormat: Text.PlainText
    elide: Text.ElideRight
}
