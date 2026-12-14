import QtQuick

// El dibujo del botón que hay que apretar: cambia solo según el mando (PlayStation, Xbox, Switch) o el teclado.
Item {
    id: k
    property string action: "ok"
    property real size: 26
    readonly property string kind: { const p = app.prefsMap.pad_icons; return !Nav.pad ? "keys" : p !== "auto" && p ? p : app.padKind || "xbox" }
    readonly property var map: ({
        ps: { ok: ["✕", "#7ea6ff"], back: ["○", "#ff7f8e"], x: ["□", "#ff9ad5"], y: ["△", "#5fe0b0"], lb: ["L1"], rb: ["R1"], lt: ["L2"], rt: ["R2"], start: ["OPTIONS"], lr: ["◂ ▸"], ud: ["▴ ▾"] },
        xbox: { ok: ["A", "#7ddb5c"], back: ["B", "#ff6f61"], x: ["X", "#5aa9ff"], y: ["Y", "#ffcf3f"], lb: ["LB"], rb: ["RB"], lt: ["LT"], rt: ["RT"], start: ["☰"], lr: ["◂ ▸"], ud: ["▴ ▾"] },
        switch: { ok: ["A"], back: ["B"], x: ["Y"], y: ["X"], lb: ["L"], rb: ["R"], lt: ["ZL"], rt: ["ZR"], start: ["+"], lr: ["◂ ▸"], ud: ["▴ ▾"] },
        keys: { ok: ["Enter"], back: ["Esc"], x: ["F3"], y: ["F2"], lb: ["Re Pág"], rb: ["Av Pág"], lt: ["Inicio"], rt: ["Fin"], start: ["Espacio"], lr: ["← →"], ud: ["↑ ↓"] }
    })
    readonly property var d: (map[kind] || map.xbox)[action] || [action]
    readonly property bool round: d[0].length === 1 && kind !== "keys"
    implicitHeight: Theme.px(size * 1.45)
    implicitWidth: round ? implicitHeight : t.implicitWidth + Theme.px(size * 0.8)
    Rectangle { anchors.fill: parent; radius: k.round ? height / 2 : Theme.px(9); color: "#33000000"; border.width: Theme.px(2.5); border.color: k.d[1] || "#ccffffff" }
    T { id: t; anchors.centerIn: parent; text: k.d[0]; size: k.size * (k.kind === "ps" && k.round ? 0.95 : 0.78); title: true; color: k.d[1] || "white"; elide: Text.ElideNone }
}
