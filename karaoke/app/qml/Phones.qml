import QtQuick

Dialog {
    id: d
    heading: "Sumate desde el celular"
    boxWidth: 1240
    Row {
        width: parent.width; spacing: Theme.px(40)
        Repeater {
            model: [["m", "Elegir temas desde el celu", "Escaneá con la cámara. Buscás un tema, tocás ▶ y suena en la tele. También la cola, pausa, volumen y agregar temas nuevos.", app.infoMap.mobile_url || ""], ["mic", "Usarlo de micrófono", "Opcional. Tu voz sale por los parlantes. La primera vez el celular avisa que el sitio no es seguro: tocá Avanzado y Continuar.", app.infoMap.mic_url || ""]]
            Column {
                required property var modelData
                width: (parent.width - Theme.px(40)) / 2; spacing: Theme.px(16)
                Rectangle { width: Theme.px(330); height: width; radius: Theme.px(20); color: "white"; Image { anchors { fill: parent; margins: Theme.px(16) } source: app.online ? app.qr(modelData[0]) : ""; sourceSize: Qt.size(600, 600); cache: false } }
                T { text: modelData[1]; title: true; size: 34 }
                T { width: parent.width; text: modelData[2]; size: 24; color: Theme.soft; wrapMode: Text.Wrap }
                T { width: parent.width; text: modelData[3].replace(/^https?:\/\//, ""); size: 22; color: Theme.gold }
            }
        }
    }
    T { width: parent.width; text: Theme.win ? "El celular tiene que estar en el mismo wifi que esta PC. Si no abre, aceptá el aviso de Windows para redes privadas."
                         : !Theme.mac ? "El celular tiene que estar en el mismo wifi que esta PC. Si no abre, fijate que el firewall deje pasar los puertos 8765 y 8767."
                         : "El celular tiene que estar en el mismo wifi que esta Mac. Si no abre, aceptá el aviso de la Mac para conexiones entrantes y para la red local."; size: 22; color: Theme.soft; wrapMode: Text.Wrap }
    Btn { text: "Listo"; preferred: true; onActivated: d.done(undefined) }
}
