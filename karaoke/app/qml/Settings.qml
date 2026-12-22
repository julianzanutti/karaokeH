import QtQuick
import QtQuick.Dialogs

Page {
    id: p
    property int tab: 0
    property string info: ""
    property var storage: null
    readonly property var pr: app.prefsMap
    readonly property var ms: v => Math.round(v * 1000) + " ms"
    readonly property var groups: [
        ["Pantalla", [
            { k: "lyrics_size", t: "Tamaño de la letra", min: 0.6, max: 1.8, i: "Para una tele lejos del sillón conviene 120 % o más. Si las líneas largas se cortan en dos, bajalo un poco." },
            { k: "lyrics_position", t: "Posición de la letra", o: [["bottom", "Abajo"], ["center", "Al centro"]], i: "Abajo deja ver el video. Al centro se lee mejor de lejos y con gente adelante de la tele." },
            { k: "lyrics_fx", t: "Efecto de la palabra", o: [["wipe", "Se pinta"], ["bounce", "Se pinta y salta"], ["glow", "Se pinta y brilla"]], i: "Cómo se marca la palabra que se está cantando." },
            { k: "lyrics_font", t: "Tipografía de la letra", o: [["display", "De juego"], ["classic", "Clásica"], ["rounded", "Redondeada"], ["serif", "Con serifa"]], i: "«De juego» es la más angosta: entran líneas largas." },
            { k: "highlight", t: "Color de la letra", o: [["player", "El del jugador"], ["#ff3d7f", "Fucsia"], ["#3dd6ff", "Celeste"], ["#ffd23d", "Amarillo"], ["#5dff9b", "Verde"], ["#b43dff", "Violeta"], ["#ff8a3d", "Naranja"]], i: "«El del jugador» pinta con el color de quien canta: en dueto, cada uno con el suyo." },
            { k: "show_next_line", t: "Mostrar la línea que sigue", i: "Debajo de la línea actual, más chica, para ir leyendo antes." },
            { k: "countdown", t: "Aviso antes de cantar", i: "Tres puntos que se apagan antes de una línea que llega después de un silencio largo." },
            { k: "next_notice", t: "Aviso de quién sigue", i: "Cerca del final de cada tema, dice quién canta después y qué." },
            { k: "show_video", t: "Video de fondo", i: "Apagado, se ve un fondo de luces que late con la música y gasta menos." },
            { k: "video_dim", t: "Oscurecer el video", min: 0, max: 0.95, i: "Más alto, la letra resalta más. En 0 % el video se ve tal cual." },
            { k: "show_pitch", t: "Carriles de notas", i: "Las barras de la melodía, con la estela de tu voz." },
            { k: "show_score", t: "Puntaje mientras se canta", i: "Apagado, el puntaje se ve recién al final." },
            { k: "show_keys", t: "Ayuda de botones abajo", i: "Qué hace cada botón mientras se canta." },
            { k: "fullscreen", t: "Pantalla completa", i: "También con F11." } ]],
        ["Modo", [
            { k: "_mode", t: "Cómo se usa", i: "Karaoke: simple, para cantar con amigos o en familia. Ensayo: suma acordes, instrumentos y metrónomo para músicos. También se cambia tocando el botón de arriba a la izquierda." } ]],
        ["Músicos", [
            { k: "instrument", t: "Instrumento de siempre", o: [["voz", "Voz (karaoke)"], ["guitarra", "Guitarra"], ["piano", "Piano"], ["bajo", "Bajo"], ["bateria", "Batería"]], i: "Con qué se abre cada tema. Igual se cambia al prepararlo, arriba a la derecha." },
            { k: "chord_names", t: "Nombre de los acordes", o: [["american", "Americano (C D E)"], ["latin", "Latino (Do Re Mi)"]], i: "Cómo se escriben los acordes en pantalla y en el cifrado." },
            { k: "chords_online", t: "Buscar el cifrado en internet", i: "En Ultimate Guitar (el más votado) y en LaCuerda. Se acomoda al tono y a los tiempos del tema. Apagado, los acordes se sacan solo del audio." },
            { k: "chords_in_karaoke", t: "Acordes al cantar", i: "Una línea con los acordes arriba de la letra, también en modo Voz: para cantar con la guitarra." },
            { k: "count_in", t: "Cuenta antes de empezar", i: "Metrónomo al tempo del tema antes de arrancar, como en un ensayo." },
            { k: "count_bars", t: "Largo de la cuenta", o: [["1", "Un compás"], ["2", "Dos compases"]], i: "Para la cuenta del comienzo y la de cada vuelta." },
            { k: "metronome_sound", t: "Sonido del metrónomo", o: [["click", "Clic"], ["madera", "Madera"], ["campana", "Campana"]], i: "El 1 del compás siempre suena más agudo." },
            { k: "metronome_eighths", t: "Marcar las corcheas", i: "Un golpe suave entre pulso y pulso." },
            { k: "metronome_volume", t: "Volumen del metrónomo", min: 0, max: 1, i: "Suena aunque los sonidos de los menús estén apagados." },
            { k: "note_lane", t: "Notas del bajo y golpes de la batería", i: "Debajo de los acordes, lo que toca cada uno: el bajo en tablatura y la batería golpe por golpe. Salen del audio, puede haber alguna de más." },
            { k: "sheet_size", t: "Tamaño del cifrado", min: 0.7, max: 1.6, i: "Para leerlo desde lejos, con la guitarra colgada." },
            { k: "lefty", t: "Diagramas para zurdos", i: "Las cuerdas de la guitarra dibujadas al revés." },
            { k: "loop_count_in", t: "Cuenta en cada vuelta", i: "Al repetir una parte, la cuenta antes de cada vuelta: da tiempo a volver a la posición." },
            { k: "daw_auto", t: "Pistas para DAW de cada tema nuevo", i: "Al terminar de preparar un tema se guardan sus pistas separadas en WAV (Música → «KaraokeH - Pistas»), listas para Ableton, FL Studio, Logic o Reaper." },
            { k: "daw_midi", t: "Sumar los MIDI a las pistas", i: "Melodía de la voz con la letra, acordes, bajo y batería, al mismo tempo que las pistas." },
            { k: "daw_sampler", t: "Sumar la carpeta para sampler", i: "Loops de 2 y 4 compases, golpes de batería, notas del bajo y frases de la voz, cortados y con el tempo en el nombre: se arrastran a Simpler, Slicex, MPC, Kontakt o una SP-404." },
            { k: "_daw", t: "Pistas de todos los temas", b: "Guardar", i: "Las pistas separadas de todo lo que ya tenías, de a uno y de fondo." },
            { k: "_chords", t: "Acordes de todos los temas", b: "Sacar de nuevo", i: "Vuelve a buscar el cifrado y a sacar los acordes de todo lo que ya tenías, de a uno y de fondo." } ]],
        ["Voz y micrófonos", [
            { k: "_mics", t: "", i: "Cantá o hablá: si la barra se mueve, anda. Al lado aparece la nota y la demora con la que te escuchás." },
            { k: "monitor", t: "Escucharse por los parlantes", i: "Lo que se canta sale por los parlantes, como en un karaoke de verdad. Apagado, el micrófono solo sirve para el puntaje." },
            { k: "monitor_volume", t: "Volumen de la voz", min: 0, max: 1.5, i: "Si se acopla (pitido) o retumba, bajalo o alejá el micrófono de los parlantes." },
            { k: "reverb", t: "Eco", min: 0, max: 1, i: "Un poco hace que la voz suene más linda. Mucho, suena a cancha." },
            { k: "autotune", t: "Afinador", o: [["off", "Apagado"], ["soft", "Suave (natural)"], ["hard", "Fuerte (robot)"]], i: "Corre tu voz hacia la nota de la canción. Solo cambia lo que se escucha: el puntaje es con tu voz real." },
            { k: "anti_feedback", t: "Cortar los pitidos solo", i: "Cuando el micrófono escucha a los parlantes se arma un pitido que crece. Esto lo detecta y lo corta sin tocar la voz." },
            { k: "noise_gate", t: "Filtro de ruido", min: 0, max: 1, f: v => v ? Math.round(v * 100) + " %" : "Apagado", i: "Baja el micrófono cuando nadie canta, para que no retumbe. Si te corta el principio de las frases, bajalo." },
            { k: "record", t: "Grabar lo que se canta", i: "Al terminar te podés escuchar, y guardarlo si te gustó. Se queda solo la última vez, en esta máquina." },
            { k: "phone_audio", t: "Voz de los celulares por los parlantes", i: "Apagado, el celular sirve solo para el puntaje." },
            { k: "mic_delay", t: "Demora de los micrófonos", min: 0, max: 0.5, s: 0.01, f: p.ms, i: "Si cantás justo y la estela de tu voz aparece tarde, subilo de a poco." },
            { k: "phone_delay", t: "Demora de los celulares", min: 0, max: 0.6, s: 0.01, f: p.ms, i: "Lo mismo para los celulares: depende del wifi de tu casa." } ]],
        ["Sonido", [
            { k: "_out", t: "Por dónde suena", i: "La música y las voces. «" + (Theme.win ? "La de Windows" : Theme.mac ? "La de la Mac" : "La del sistema") + "» sigue a la salida predeterminada si cambia." },
            { k: "tv_delay", t: "Demora de la tele", min: 0, max: 0.5, s: 0.01, f: p.ms, i: "Algunas teles y barras de sonido atrasan el sonido. Si la letra va adelantada en todos los temas, subilo." },
            { k: "guide_default", t: "Voz guía", min: 0, max: 1, i: "Cuánto se escucha la voz original de fondo. Un poquito ayuda a no perderse." },
            { k: "previews", t: "Escuchar un pedacito al elegir", i: "Al pararte sobre un tema suena el estribillo." },
            { k: "preview_volume", t: "Volumen del pedacito", min: 0, max: 1, i: "Qué tan fuerte suena ese pedacito." },
            { k: "ui_sounds", t: "Sonidos de los menús", i: "Los efectos al moverse." },
            { k: "ui_volume", t: "Volumen de los menús", min: 0, max: 1, i: "No cambia la música." } ]],
        ["Juego", [
            { k: "scoring", t: "Puntaje", i: "Apagado, se canta por cantar aunque haya micrófono." },
            { k: "difficulty", t: "Dificultad para jugadores nuevos", o: [["facil", "Fácil"], ["normal", "Normal"], ["dificil", "Difícil"], ["experto", "Experto"]], i: "Cuánto perdona el puntaje. Cada jugador puede tener la suya al preparar el tema." },
            { k: "line_ratings", t: "Cartel en cada línea", i: "¡PERFECTO!, ¡GENIAL!… y los combos." },
            { k: "golden_notes", t: "Notas doradas", i: "Las notas largas más lindas del tema valen puntos extra." },
            { k: "results_screen", t: "Resultados al terminar", i: "Estrellas, récords y el ganador." },
            { k: "pad_icons", t: "Dibujos de los botones", o: [["auto", "Según el mando"], ["ps", "PlayStation"], ["xbox", "Xbox"], ["switch", "Switch"]], i: "Los mandos de PlayStation, Xbox y Switch andan por cable o Bluetooth: se conectan y listo." },
            { k: "pad_rumble", t: "Vibración del mando", i: "Vibra con las líneas perfectas." } ]],
        ["Rendimiento", [
            { k: "separation", t: "Separación de la voz", o: [["alta", "Alta calidad"], ["rapida", "Rápida"]], i: "«Alta» casi no deja restos de voz y se puede cantar a los ~20 segundos. «Rápida» es para placas de video chicas." },
            { k: "backing_vocals", t: "Separar los coros", i: "Para sacar la voz principal y dejar los coros. Se hace de fondo, después de habilitar el tema." },
            { k: "_backing", t: "Coros de los temas que ya están", b: "Separar", i: "Lo mismo con todo lo que ya tenías, de a uno y de fondo." },
            { k: "max_height", t: "Calidad del video", o: [[480, "480p"], [720, "720p"], [1080, "1080p"]], i: "Más alta ocupa más disco." },
            { k: "process_while_singing", t: "Preparar temas mientras se canta", i: "Apagado, los retoques esperan a que termine el tema. Apagalo si se traba." },
            { k: "unload_idle", t: "Soltar la placa de video", i: "Cuando no hay nada que preparar, se libera para otros programas." },
            { k: "lite_mode", t: "Modo liviano", i: "Sin partículas ni brillos, para PCs justas." },
            { k: "animations", t: "Animaciones", o: [["full", "Completas"], ["reduced", "Mínimas"]], i: "«Mínimas» saca los movimientos de los menús." },
            { k: "bg_animated", t: "Fondo animado", i: "Las luces que se mueven detrás de los menús." } ]],
        ["Archivos", [
            { k: "_out_dir", t: "", b: "Cambiar", i: "Acá quedan las mezclas, las pistas para DAW o sampler y los cifrados en PDF, cada cosa en su carpeta. Lo que ya guardaste queda donde estaba." },
            { k: "_out_open", t: "Ver lo guardado", b: "Abrir la carpeta", i: "Abre el explorador de archivos en esa carpeta." },
            { k: "_out_reset", t: "Volver a guardar en Música", b: "Restablecer", i: "La carpeta de siempre." },
            { k: "mix_format", t: "Formato de las mezclas", o: [["mp3", "MP3 (256 kbps)"], ["mp3_320", "MP3 (320 kbps)"], ["wav", "WAV (24 bits)"], ["flac", "FLAC"], ["m4a", "M4A (AAC)"], ["ogg", "OGG"]], i: "Con qué formato se guarda la mezcla (Pausa → Mezcla). MP3 anda en todos lados; WAV y FLAC no pierden calidad y ocupan más. Las pistas para DAW van siempre en WAV." } ]],
        ["Avanzado", [
            { k: "ai_voice", t: "Separar la voz", o: [["voz", "BS-RoFormer ★"], ["voz_limpia", "Kim bleedless"], ["voz_llena", "Revive v3e"], ["voz_agil", "Kim Mel-RoFormer"]], i: "Qué IA saca la voz.\n\n★ = la recomendada, la que probamos nosotros.\nBS-RoFormer: la de siempre.\nKim bleedless: busca dejar menos restos de instrumentos.\nRevive v3e: busca una voz más entera, aunque pase algo de la banda.\nKim Mel-RoFormer: red más chica.\n\nSe baja sola la primera vez (640 a 910 MB). Vale para los temas nuevos; para uno que ya está: opciones del tema → Separar de nuevo." },
            { k: "ai_backing", t: "Separar los coros", o: [["coros", "Aufr33 y Viperx ★"], ["coros_gabox", "Gabox v2"]], i: "Qué IA parte la voz en principal y coros. Se usa si está prendido «Separar los coros» en Rendimiento. La Gabox se baja la primera vez (910 MB)." },
            { k: "ai_band", t: "Separar los instrumentos", o: [["banda", "HTDemucs ★"], ["banda_ft", "HTDemucs afinado"]], i: "Qué IA parte la banda en batería, bajo y resto. La «afinada» usa una red para cada instrumento: tarda unas 3 veces más y suele separar un poco mejor. Pesa 340 MB." },
            { k: "whisper_model", t: "Escuchar la letra", o: [["large-v3", "Whisper grande ★"], ["large-v3-turbo", "Whisper turbo"], ["medium", "Whisper mediano"], ["small", "Whisper chico"]], i: "Para temas sin letra en internet: la IA la escucha y la escribe. El grande es el que mejor entiende el canto; los demás son más rápidos y usan menos memoria." },
            { k: "ai_passes", t: "Pasadas de la separación", o: [["2", "Normal"], ["4", "Doble"]], i: "«Doble» pasa cada pedazo el doble de veces y promedia: las uniones quedan más limpias y tarda el doble." },
            { k: "ai_device", t: "Dónde corre la IA", o: [["auto", "La placa de video"], ["cpu", "Solo el procesador"]], i: "Con el procesador cada tema tarda muchísimo más. Sirve si la placa da problemas o la necesitás para otra cosa." },
            { k: "ai_reserve", t: "Memoria de video que queda libre", o: [["auto", "Según la placa"], ["1", "1 GB"], ["2", "2 GB"], ["4", "4 GB"], ["6", "6 GB"]], i: "Lo que la IA no toca, para juegos y otros programas. Si un tema queda esperando la placa, probá con menos." },
            { k: "_models", t: "Modelos bajados", b: "Ver", i: "Cuáles están en el disco, cuánto ocupan, y borrar los que no uses." },
            { k: "_ai_reset", t: "Volver a lo recomendado", b: "Restablecer", i: "Solo estas opciones avanzadas." } ]],
        ["Esta " + Theme.pc, [ { k: "_pc", t: "", i: "" }, { k: "_update", t: "", b: "Buscar", i: "La app avisa sola cuando hay una versión nueva. Los temas, jugadores y puntajes no se tocan." }, { k: "_news", t: "Novedades (versión " + app.newsObj.version + ")", b: "Ver", i: "Qué cambió en cada versión. Aparecen solas la primera vez que abrís la app después de actualizar." }, { k: "_diag", t: "Datos para pedir ayuda", b: "Copiar", i: "Copia la versión, la placa de video, los ajustes y los últimos avisos, sin tu nombre ni tus carpetas. Pegalo en un mensaje si algo no anda. Puede traer nombres de temas." }, { k: "_folder", t: "Carpeta de los temas", b: "Abrir", i: "Los videos, las pistas y las letras. Para un respaldo, copiala." }, { k: "_reset", t: "Ajustes de fábrica", b: "Restablecer", i: "Los temas, jugadores y puntajes no se tocan." } ]]
    ]
    function opened() { app.refreshDevices(); app.call("GET", "/api/storage", {}, r => { if (p) p.storage = r }) }
    function closed() { app.testMics(false) }
    function input(a) { // con el mando: Atrás vuelve primero a las categorías
        if (a !== "back" || !Nav.current) return false
        for (let i = Nav.current; i; i = i.parent) if (i === fl) { Nav.focus(sides.itemAt(tab), true); return true }
        return false
    }
    onTabChanged: { info = ""; app.testMics(p.groups[tab][0] === "Voz y micrófonos") }
    function press(k) {
        if (k === "_chords") app.call("POST", "/api/chords/all", {}, r => { if (r) app.toast("Sacando los acordes de " + r.queued + " temas, de fondo") })
        else if (k === "_backing") app.call("POST", "/api/backing/all", {}, r => { if (r) app.toast(r.queued ? "Separando los coros de " + r.queued + " temas" : "Ya están todos") })
        else if (k === "_daw") app.call("POST", "/api/daw/all", { midi: !!p.pr.daw_midi, sampler: !!p.pr.daw_sampler }, r => { if (r) app.toast("Guardando las pistas de " + r.queued + " temas en " + r.folder) })
        else if (k === "_out_dir") { outDlg.currentFolder = "file:///" + app.outDir.replace(/\\/g, "/").replace(/^\//, ""); outDlg.open() }
        else if (k === "_out_open") app.openOut("")
        else if (k === "_out_reset") app.setOutDir("")
        else if (k === "_models") ui.dialog("Modelos")
        else if (k === "_ai_reset") { app.resetAi(); app.toast("Listo: los modelos recomendados") }
        else if (k === "_diag") app.copyDiagnostics()
        else if (k === "_folder") app.openFolder("")
        else if (k === "_update") app.newsObj.press()
        else if (k === "_news") ui.dialog("Novedades")
        else if (k === "_reset") ui.ask("¿Ajustes de fábrica?", "Todos los ajustes vuelven a como venían.", "Restablecer", true, () => app.resetPrefs())
    }
    FolderDialog { id: outDlg; title: "Dónde guardar mezclas, pistas y cifrados"; onAccepted: app.setOutDir(selectedFolder) }
    Column {
        id: side
        anchors { left: parent.left; leftMargin: Theme.px(64); top: parent.top; topMargin: Theme.px(10) }
        width: Theme.px(360); spacing: Theme.px(8)
        Repeater { id: sides; model: p.groups; Focusable { id: g; required property var modelData; required property int index; preferred: index === p.tab; width: side.width; height: Theme.px(74); hoverFocus: false
            onEntered: p.tab = index
            onActivated: Nav.move("right")
            Rectangle { anchors.fill: parent; radius: Theme.px(18); color: g.focused ? Theme.text : p.tab === g.index ? Theme.raised : "transparent" }
            T { x: Theme.px(26); anchors.verticalCenter: parent.verticalCenter; text: g.modelData[0]; title: true; size: 30; color: g.focused ? Theme.ink : p.tab === g.index ? Theme.text : Theme.soft }
            TapHandler { onTapped: { Nav.focus(g, true); app.sfx("move") } } } }
    }
    Rectangle { id: help; anchors { right: parent.right; rightMargin: Theme.px(64); top: side.top } width: Theme.px(400); height: ht.implicitHeight + Theme.px(60); radius: Theme.px(26); color: Theme.panel; visible: p.info !== ""
        T { id: ht; anchors { left: parent.left; right: parent.right; top: parent.top; margins: Theme.px(30) } text: p.info; size: 25; color: Theme.soft; wrapMode: Text.Wrap; lineHeight: 1.15 } }
    Flickable {
        id: fl
        anchors { left: side.right; leftMargin: Theme.px(40); right: help.left; rightMargin: Theme.px(30); top: side.top; bottom: parent.bottom; bottomMargin: Theme.px(20) }
        contentHeight: col.implicitHeight + Theme.px(40); clip: true
        Column {
            id: col
            width: parent.width; spacing: Theme.px(8)
            Repeater {
                model: p.groups[p.tab][1]
                Item {
                    id: row
                    required property var modelData
                    readonly property var r: modelData
                    readonly property string kind: r.k === "_mics" ? "mics" : r.k === "_pc" ? "pc" : r.b ? "btn" : r.k === "_out" || r.k === "_mode" || r.o ? "spin" : r.max !== undefined ? "slide" : "tog"
                    readonly property bool hot: { for (let i = Nav.current; i; i = i.parent) if (i === row) return true; return false }
                    onHotChanged: if (hot) p.info = r.i
                    width: col.width; height: kind === "mics" ? mics.implicitHeight : kind === "pc" ? pc.implicitHeight + Theme.px(20) : Theme.px(76)
                    T { visible: row.kind !== "mics" && row.kind !== "pc"; text: row.r.k === "_update" ? app.newsObj.text : row.r.k === "_out_dir" ? "Se guarda en: " + app.outDir : row.r.t; elide: row.r.k === "_out_dir" ? Text.ElideMiddle : Text.ElideRight; size: 27; anchors.verticalCenter: parent.verticalCenter; width: parent.width - Theme.px(460); color: row.hot ? Theme.text : Theme.soft }
                    Loader {
                        anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                        sourceComponent: row.kind === "spin" ? spinC : row.kind === "slide" ? slideC : row.kind === "tog" ? togC : row.kind === "btn" ? btnC : null
                    }
                    Component { id: spinC; Spin { options: row.r.k === "_out" ? app.outputs : row.r.k === "_mode" ? [{ v: "karaoke", t: "🎤 Karaoke" }, { v: "ensayo", t: "🎸 Ensayo" }] : row.r.o.map(x => ({ v: x[0], t: x[1] })); value: row.r.k === "_out" ? app.outputId : row.r.k === "_mode" ? app.appMode : p.pr[row.r.k]; onPicked: v => row.r.k === "_out" ? app.setOutput(v) : row.r.k === "_mode" ? app.setAppMode(v) : app.setPref(row.r.k, v) } }
                    Component { id: slideC; Slide { from: row.r.min; to: row.r.max; step: row.r.s || 0.05; fmt: row.r.f || (v => Math.round(v * 100) + " %"); value: p.pr[row.r.k]; onChanged: v => app.setPref(row.r.k, v) } }
                    Component { id: togC; Toggle { on: !!p.pr[row.r.k]; onToggled: v => app.setPref(row.r.k, v) } }
                    Component { id: btnC; Btn { text: row.r.k === "_update" ? app.newsObj.button : row.r.b; primary: row.r.k === "_update" && app.newsObj.found; danger: row.r.k === "_reset"; onActivated: p.press(row.r.k) } }
                    Column {
                        id: mics
                        visible: row.kind === "mics"; width: parent.width; spacing: Theme.px(12); bottomPadding: Theme.px(20)
                        property var lv: []
                        Timer { interval: 50; repeat: true; running: mics.visible; onTriggered: mics.lv = app.micLevels() }
                        T { visible: !mics.lv.length; text: "No hay ningún micrófono conectado."; size: 26; color: Theme.gold }
                        Repeater { model: mics.lv.length; Rectangle { required property int index; readonly property var m: mics.lv[index] || ({ label: "", level: 0, note: "", ms: 0 }); width: mics.width; height: Theme.px(84); radius: Theme.px(16); color: Theme.panel
                            T { x: Theme.px(22); y: Theme.px(12); text: m.label; size: 23; width: parent.width - Theme.px(280) }
                            T { anchors { right: parent.right; rightMargin: Theme.px(22) } y: Theme.px(12); text: (m.note ? m.note + "  ·  " : "") + m.ms + " ms"; size: 21; color: Theme.soft }
                            Rectangle { x: Theme.px(22); anchors { bottom: parent.bottom; bottomMargin: Theme.px(16) } width: parent.width - Theme.px(44); height: Theme.px(12); radius: 6; color: Theme.raised; Rectangle { height: parent.height; radius: 6; width: Math.max(height, parent.width * m.level); color: Theme.green } } } }
                        Btn { text: "Usar un celular como micrófono"; icon: 0xE8EA; onActivated: ui.dialog("Phones") }
                    }
                    Column {
                        id: pc
                        visible: row.kind === "pc"; width: parent.width; spacing: Theme.px(10)
                        T { text: "KaraokeH " + (app.infoMap.version || ""); title: true; size: 44 }
                        Repeater { model: [app.infoMap.gpu === undefined ? "Mirando la placa de video…" : app.infoMap.gpu ? "Placa de video: " + app.infoMap.gpu_name + " (" + app.infoMap.vram_gb + " GB)" : "Sin placa NVIDIA: preparar cada tema va a tardar bastante",
                                p.storage ? p.storage.count + " temas · " + p.storage.songs_gb + " GB · quedan " + p.storage.free_gb + " GB libres" : "", app.padCount ? (app.padCount === 1 ? "1 mando conectado" : app.padCount + " mandos conectados") : "Ningún mando conectado",
                                "Celulares: " + (app.infoMap.mobile_url || ""), "Carpeta: " + (app.infoMap.data_dir || "")]; T { required property string modelData; visible: text !== ""; text: modelData; size: 25; color: Theme.soft; width: pc.width; wrapMode: Text.WrapAnywhere } }
                    }
                }
            }
        }
    }
}
