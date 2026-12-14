import QtQuick

Row {
    property var items: [] // [[accion, texto], ...]
    property real size: 22
    spacing: Theme.px(30)
    Repeater {
        model: items
        Row {
            required property var modelData
            spacing: Theme.px(10)
            PadKey { action: modelData[0]; size: parent.parent.size; anchors.verticalCenter: parent.verticalCenter }
            T { text: modelData[1]; size: parent.parent.size; color: Theme.soft; anchors.verticalCenter: parent.verticalCenter }
        }
    }
}
