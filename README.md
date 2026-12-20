# KaraokeH

Karaoke y **herramienta para ensayar covers**, como aplicación de Windows (y Mac, en prueba), con IA que corre **en tu PC**.

- **Para cantantes**: sacale la voz a cualquier tema, o dejá solo la batería, o la batería y el bajo.
- **Para guitarra, piano, bajo y batería**: los acordes en pantalla sincronizados con el tema (con su forma en la
  guitarra, el teclado o el bajo), el cifrado completo que avanza solo, metrónomo enganchado al pulso del tema, repetir
  una parte, bajar la velocidad hasta 50 % sin cambiar el tono, y sacar del tema el instrumento que tocás vos.

- **Dos modos al abrir**: *Karaoke* (simple: temas por género, cantar y puntaje) y *Ensayo* (todo lo de músicos).
  Se cambia cuando quieras con el botón de arriba a la izquierda.
- **Desde el celular** (escaneando el QR): buscás un tema, tocás ▶ y suena en la tele. Si alguien se anota en la cola
  y la tele está libre, arranca sola a los 5 segundos. También pausa, volumen y agregar temas.
- **Catálogo por género** (cumbia, cuarteto, romántica, rock nacional…), con muchos temas a la vista. El género se adivina
  al bajar el tema y se puede cambiar desde sus opciones.

- **Elegís un tema de YouTube y en unos 20 segundos lo estás cantando.** La app baja el audio, saca la voz con IA y
  sincroniza la letra palabra por palabra. Lo que falta (resto del tema, batería, bajo, coros) se termina mientras cantás.
- También **archivos propios** (mp3, wav, flac, videos): arrastralos a la ventana. O listas de YouTube enteras.
- **Solo, Dueto, Batalla y Pasar el micro**, hasta 4 personas, con puntaje, notas doradas, combos, récords y ranking.
- **Mando de PlayStation, Xbox o Switch** (cable o Bluetooth), teclado o mouse. Los dibujos de los botones cambian solos.
- **Micrófonos de la PC y celulares como micrófono**, con eco, afinador, filtro de ruido y anti-acople.
- Cada tema se edita: letra, tiempos, partes del dueto, tono, velocidad, dónde empieza y termina, mezcla.
- **Pistas separadas para tu DAW**: voz principal, coros, batería, bajo y guitarras/teclados en WAV de 24 bits,
  alineadas a la grilla y con el tempo en el nombre, listas para Ableton Live, FL Studio, Logic, Reaper o Cubase. Si
  querés, también en MIDI (melodía con la letra, acordes, bajo y batería). De a un tema, de todos, o sola con cada tema
  nuevo.
- **Cola de preparación** (botón de arriba o F4, desde cualquier pantalla): los temas se preparan de a uno, enteros
  (audio, voz, letra, instrumentos y acordes), así una PC justa no se traba. Se ordenan, se pausan, se cancelan, se
  reintentan y se elige cómo se preparan.

## Ensayar con un instrumento

Al preparar un tema se elige arriba a la derecha (o con LB / RB): **Voz, Guitarra, Piano, Bajo o Batería**.

- **Acordes**: se busca el cifrado más votado en Ultimate Guitar (o en LaCuerda) y se acomoda a lo que suena: el tono
  real del tema, la cejilla y en qué momento entra cada acorde. Sin cifrado en internet, se sacan solo del audio.
  Desde las opciones del tema se puede elegir otra versión o pegar el enlace de un cifrado.
- **Qué se escucha**: voz, batería, bajo, guitarras y teclados, y coros, cada uno con su volumen. Al elegir el
  instrumento se baja solo el tuyo. También hay mezclas listas: *Solo batería*, *Batería y bajo*, *Sin bajo*…
- **Tono y cejilla**: al cambiar el tono los acordes se transportan; con cejilla se muestran las formas que se tocan.
- **Batería**: los 4 pulsos del compás bien grandes, el número de compás, las partes del tema y el tempo.
- **Cada músico ensaya distinto**: la batería arranca con metrónomo y sin la batería original; el bajo, sin el bajo y
  con el bombo más adelante; guitarra y teclado, con sus formas. Lo que cada uno deja en un tema (tono, velocidad,
  cejilla, desde dónde, metrónomo) se recuerda por tema y por instrumento: el cantante puede tenerlo un tono abajo y el
  guitarrista en el original sin pisarse.
- **Repetir una parte con cuenta**: antes de cada vuelta suena un compás de metrónomo para volver a la posición, y se
  ve en qué vuelta vas.
- **Notas del ensayo** por tema («en el puente baja», «cejilla 3»), a la vista mientras tocás.
- Cifrado americano (C D E) o latino (Do Re Mi), diagramas para zurdos: en Ajustes → Músicos.

## Instalar

**[Bajar KaraokeH-Instalador.exe](../../releases/latest/download/KaraokeH-Instalador.exe)** y abrirlo. Windows 10/11 de
64 bits; placa NVIDIA recomendada (probado con una RTX 3060). Sin placa NVIDIA anda, pero preparar cada tema tarda mucho.

- El instalador no está firmado: si Windows dice «protegió su PC», **Más información → Ejecutar de todas formas**.
- La primera vez baja las librerías y los modelos de IA que le tocan a esa PC (unos 5 GB con placa NVIDIA). Si se corta,
  al abrir de nuevo sigue desde donde quedó.
- **Se actualiza desde la app**: avisa cuando hay una versión nueva (Ajustes → Esta PC). Los temas y puntajes no se tocan.
  Lo que baja de YouTube se renueva solo.
- Si algo queda mal: **Reparar KaraokeH**, en el menú Inicio.
- Los temas y modelos quedan en `%LOCALAPPDATA%\KaraokeH`.

### Mac (en prueba)

**[Bajar KaraokeH-Mac.dmg](../../releases/latest/download/KaraokeH-Mac.dmg)**, abrirlo y arrastrar KaraokeH a
Aplicaciones. Mac con chip de Apple (M1 o más nuevo) y macOS 12 o posterior; la IA usa la placa de la Mac.

- No está firmada por Apple: la primera vez, **Ajustes del Sistema → Privacidad y seguridad → Abrir igual** (en macOS 14 o
  anterior alcanza con clic derecho → Abrir).
- Todo viene adentro; el primer tema baja los modelos de IA (unos 2 GB). Los temas quedan en
  `~/Library/Application Support/KaraokeH`.
- Para actualizar, la app abre el disco de la versión nueva: se arrastra otra vez a Aplicaciones.

### Desde el código

`Instalar.bat` arma el entorno (hace falta [Node.js](https://nodejs.org) para YouTube), `motor\compilar.bat` compila el motor
y `KaraokeH.exe` abre la app. `Publicar.bat` controla que no se suba nada privado, arma el instalador y publica la versión.

## Controles

| | PlayStation | Xbox | Teclado |
|---|---|---|---|
| Elegir / volver | ✕ / ○ | A / B | Enter / Esc |
| Cambiar de pestaña | L1 R1 | LB RB | Re Pág / Av Pág |
| Buscar, borrar letra | □ | X | F3, o escribir directo |
| Opciones del tema, mezcla | △ | Y | F2 (M cantando) |
| ¡A cantar!, pausa rápida | Options | Menú | Espacio |
| Cantando: 5 s atrás / adelante | ◂ ▸ | ◂ ▸ | ← → |
| Cantando: voz guía | ▴ ▾ | ▴ ▾ | ↑ ↓ |
| Cantando: letra antes / después | L2 R2 | LT RT | [ ] |
| Pantalla completa | | | F11 |
| Preparando: cambiar de instrumento | L1 R1 | LB RB | Re Pág / Av Pág |
| Ensayando: parte anterior / siguiente | L1 R1 | LB RB | Re Pág / Av Pág |
| Ensayando: marcar desde / hasta (repetir) | L2 | LT | A |
| Ensayando: repetir la parte | R2 | RT | L |
| Ensayando: acordes o cifrado completo | □ | X | C |
| Ensayando: metrónomo | | | K (o en la pausa) |

## Cómo está hecha

```
KaraokeH.exe ─► pantalla (karaoke/app, Qt Quick por placa de video)
   │               ├─ motor de sonido en C++ (motor/motor.cpp, WASAPI): pistas, micrófonos, efectos, nota de cada voz
   │               ├─ mandos (SDL) · reglas del juego
   └─ prende ──► cerebro (karaoke/, otro proceso): IA + servidor para los celulares (web/)
```

| | |
|---|---|
| `karaoke/pipeline.py` | El camino de un tema y la cola de a uno: qué va en paralelo, qué se espera, pausar y reintentar |
| `karaoke/daw.py` | Pistas separadas en WAV y MIDI para llevar a un DAW |
| `karaoke/ia/` | Las redes (RoFormer, HTDemucs, wav2vec2) escritas solo con PyTorch, y sus pesos compactos |
| `karaoke/ctc.py`, `align.py`, `lyrics.py` | Letra: buscarla, comprobar que sea la del tema, sincronizarla |
| `karaoke/acordes.py`, `teoria.py` | Acordes: cifrado de internet + pulso y armonía del audio; transportar y dibujar |
| `karaoke/app/musico.py` | Ensayar: qué acorde va, metrónomo, repetir de A a B |
| `karaoke/app/nucleo.py`, `escenario.py`, `juego.py` | Estado de la app, el escenario, las reglas |
| `karaoke/app/qml/` | Las pantallas |
| `karaoke/preparar.py`, `actualizar.py` | Primera vez en cada PC, y versiones nuevas |
| `instalador/` | Cómo se arma y se publica el instalador |
| `motor/compilar.bat` | Compila el motor y el ejecutable (Visual Studio Build Tools) |

Los celulares pueden elegir, agregar y encolar, pero no borrar ni cambiar ajustes. Nada sale de tu red salvo las
búsquedas en YouTube, en [LRCLIB](https://lrclib.net) (letras) y en Ultimate Guitar y LaCuerda (cifrados; se puede apagar
en Ajustes → Músicos). La app no tiene cuentas, no junta datos y no manda nada tuyo a ningún lado.

Pruebas: `.venv\Scripts\python -m pytest tests`. Decisiones y mediciones: [PLAN.md](PLAN.md).

## Legal

Código MIT. HTDemucs (Meta) y las redes RoFormer, MIT; Qt, LGPL; SDL, zlib; miniaudio, dominio público. La app no trae
música, videos ni letras: los baja cada usuario para uso personal, respetando los términos de YouTube y los derechos de
autor. Los cifrados se leen de las páginas públicas para uso personal y no se redistribuyen.
