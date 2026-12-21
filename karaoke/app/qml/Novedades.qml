import QtQuick

// Qué hay de nuevo: aparece sola la primera vez que se abre la app después de actualizar, y desde Ajustes → Esta PC.
// La versión instalada arriba y grande; las anteriores, más abajo.
Dialog {
    id: n
    readonly property var hist: app.newsObj.history
    readonly property var cur: hist.find(x => x.version === app.newsObj.version) || hist[0] || ({ version: app.newsObj.version, titulo: "", items: [], fecha: "" })
    readonly property var older: hist.filter(x => x.version !== cur.version)  // por versión: cada lectura de hist da objetos nuevos
    heading: "Novedades de la versión " + cur.version
    boxWidth: 1240

    T { width: parent.width; text: cur.titulo; title: true; size: 30; color: Theme.gold; wrapMode: Text.Wrap; visible: text !== "" }
    Flickable {
        id: fl
        width: parent.width
        height: Math.min(contentHeight, Theme.px(600))
        contentHeight: body.implicitHeight; clip: true
        boundsBehavior: Flickable.StopAtBounds
        Column {
            id: body
            width: fl.width - Theme.px(16); spacing: Theme.px(14)
            Repeater { model: n.cur.items
                Row { required property string modelData; width: body.width; spacing: Theme.px(14)
                    Rectangle { width: Theme.px(10); height: width; radius: width / 2; color: Theme.accent; y: Theme.px(12) }
                    T { width: parent.width - Theme.px(24); text: modelData; size: 23; wrapMode: Text.Wrap } } }
            Item { width: 1; height: Theme.px(10); visible: n.older.length > 0 }
            Repeater { model: n.older
                Column { required property var modelData; width: body.width; spacing: Theme.px(8)
                    T { text: "Versión " + modelData.version + (modelData.titulo ? " · " + modelData.titulo : ""); title: true; size: 24; color: Theme.soft; width: parent.width; wrapMode: Text.Wrap }
                    Repeater { model: modelData.items
                        T { required property string modelData; width: body.width; text: "·  " + modelData; size: 19; color: Theme.soft; wrapMode: Text.Wrap } } } }
        }
        WheelHandler { onWheel: e => fl.flick(0, e.angleDelta.y * 8 * Theme.u) }
    }
    Rectangle { // barrita: hay más para leer
        visible: fl.contentHeight > fl.height; width: parent.width; height: Theme.px(4); radius: 2; color: Theme.line
        Rectangle { height: parent.height; radius: 2; color: Theme.accent; width: parent.width * Math.min(1, (fl.contentY + fl.height) / fl.contentHeight) } }
    Row { spacing: Theme.px(14)
        Btn { primary: true; preferred: true; text: "¡Buenísimo!"; onActivated: n.done(true) }
        Btn { text: "Ver más abajo"; visible: fl.contentHeight > fl.height; onActivated: fl.contentY = Math.min(fl.contentHeight - fl.height, fl.contentY + fl.height * 0.8) } }
}
