pragma Singleton
import QtQuick

// Moverse con flechas o mando, como en una consola: se busca el control más cercano en la dirección de la flecha,
// dentro de la ventana de más arriba (scopes). El mouse también mueve el foco.
QtObject {
    id: nav
    property Item current: null
    property var scopes: []      // pantallas y ventanas abiertas; manda la última
    property bool pad: false     // lo último que se tocó fue un mando
    property Item keys: null     // quien recibe el teclado cuando no se escribe
    signal moved()

    function scope() { return scopes.length ? scopes[scopes.length - 1] : null }
    function usable(it) { return it && it.navigable === true && it.enabled && shown(it) }
    function shown(it) {
        for (let p = it; p; p = p.parent) if (!p.visible || p.opacity < 0.05) return false
        return true
    }
    function collect(it, out) {
        if (!it || !it.visible || it.opacity < 0.05 || !it.enabled) return out
        if (it.navigable === true) { out.push(it); return out }
        const ch = it.children
        for (let i = 0; i < ch.length; i++) collect(ch[i], out)
        return out
    }
    function list() { return collect(scope(), []) }
    function inside(it) { const s = scope(); for (let p = it; p; p = p.parent) if (p === s) return true; return false }

    function focus(it, silent) {
        if (!it || it === current) return
        current = it
        if (keys && !it.wantsKeys) keys.forceActiveFocus()
        reveal(it)
        if (it.entered) it.entered()
        if (!silent) app.sfx("move")
        moved()
    }
    function first() {
        const l = list()
        focus(l.find(x => x.preferred === true) || l[0] || null, true)
    }
    function ensure() { if (!current || !usable(current) || !inside(current)) { current = null; first() } }

    function move(dir) {
        if (current && usable(current) && inside(current) && current.arrow && current.arrow(dir)) return true
        const all = list()
        if (!current || all.indexOf(current) < 0) { first(); return true }
        if (dir === "up" || dir === "down") { // arriba y abajo: primero dentro de la misma lista
            const g = group(current)
            if (g && pick(dir, all.filter(x => group(x) === g))) return true
        }
        return pick(dir, all)
    }
    function group(it) { for (let p = it.parent; p; p = p.parent) if (p.contentY !== undefined && p.contentHeight !== undefined) return p; return null }
    function pick(dir, els) {
        const a = box(current), ax = a.x + a.width / 2, ay = a.y + a.height / 2
        const horiz = dir === "left" || dir === "right", pos = dir === "right" || dir === "down"
        let best = null, score = 1e12
        for (const el of els) {
            if (el === current) continue
            const b = box(el), bx = b.x + b.width / 2, by = b.y + b.height / 2
            let main, cross
            if (horiz) {
                if ((pos ? bx - ax : ax - bx) <= 2) continue
                main = pos ? b.x - (a.x + a.width) : a.x - (b.x + b.width)
                cross = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y) > 0 ? 0 : Math.abs(by - ay)
            } else {
                if ((pos ? by - ay : ay - by) <= 2) continue
                main = pos ? b.y - (a.y + a.height) : a.y - (b.y + b.height)
                const over = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x) > 0
                cross = over ? Math.abs(bx - ax) * 0.15 : Math.abs(bx - ax)
            }
            const s = Math.max(0, main) + cross * 2.2
            if (s < score) { score = s; best = el }
        }
        if (best) focus(best)
        return !!best
    }
    function box(it) { return it.mapToItem(null, 0, 0, it.width, it.height) }

    function ok() {
        if (!usable(current) || !inside(current)) { first(); return }
        if (current.activate) current.activate()
    }
    function push(it) { scopes = scopes.concat([it]); current = null; Qt.callLater(ensure) }
    function pop(it, back) {
        scopes = scopes.filter(x => x !== it)
        current = null
        if (back && usable(back)) Qt.callLater(() => focus(back, true))
        else Qt.callLater(ensure)
    }

    // que lo enfocado quede a la vista
    property NumberAnimation slide: NumberAnimation { duration: Theme.mid; easing.type: Easing.OutCubic }
    function reveal(it) {
        for (let p = it.parent; p; p = p.parent) {
            if (p.contentY === undefined || p.contentHeight === undefined || p.navFree === true) continue
            const r = it.mapToItem(p.contentItem, 0, 0, it.width, it.height), pad = Theme.px(60)
            let to = p.contentY
            if (r.y < to + pad) to = r.y - pad
            else if (r.y + r.height > to + p.height - pad) to = r.y + r.height + pad - p.height
            to = Math.max(0, Math.min(to, Math.max(0, p.contentHeight - p.height)))
            if (Math.abs(to - p.contentY) > 1) { slide.stop(); slide.target = p; slide.property = "contentY"; slide.to = to; slide.start() }
            return
        }
    }
}
