# KaraokeH 3.0

Karaoke para la tele, como aplicación de Windows, con IA que corre **en tu PC**.

- **Elegís un tema de YouTube y en unos 20 segundos lo estás cantando.** La app baja el audio, saca la voz con IA y
  sincroniza la letra palabra por palabra. Lo que falta (resto del tema, batería, bajo, coros) se termina mientras cantás.
- También **archivos propios** (mp3, wav, flac, videos): arrastralos a la ventana. O listas de YouTube enteras.
- **Solo, Dueto, Batalla y Pasar el micro**, hasta 4 personas, con puntaje, notas doradas, combos, récords y ranking.
- **Mando de PlayStation, Xbox o Switch** (cable o Bluetooth), teclado o mouse. Los dibujos de los botones cambian solos.
- **Micrófonos de la PC y celulares como micrófono**, con eco, afinador, filtro de ruido y anti-acople.
- Cada tema se edita: letra, tiempos, partes del dueto, tono, velocidad, dónde empieza y termina, mezcla.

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

## Cómo está hecha

```
KaraokeH.exe ─► pantalla (karaoke/app, Qt Quick por placa de video)
   │               ├─ motor de sonido en C++ (motor/motor.cpp, WASAPI): pistas, micrófonos, efectos, nota de cada voz
   │               ├─ mandos (SDL) · reglas del juego
   └─ prende ──► cerebro (karaoke/, otro proceso): IA + servidor para los celulares (web/)
```

| | |
|---|---|
| `karaoke/pipeline.py` | El camino de un tema: qué va en paralelo, qué se espera y qué se deja para después |
| `karaoke/ia/` | Las redes (RoFormer, HTDemucs, wav2vec2) escritas solo con PyTorch, y sus pesos compactos |
| `karaoke/ctc.py`, `align.py`, `lyrics.py` | Letra: buscarla, comprobar que sea la del tema, sincronizarla |
| `karaoke/app/nucleo.py`, `escenario.py`, `juego.py` | Estado de la app, el escenario, las reglas |
| `karaoke/app/qml/` | Las pantallas |
| `karaoke/preparar.py`, `actualizar.py` | Primera vez en cada PC, y versiones nuevas |
| `instalador/` | Cómo se arma y se publica el instalador |
| `motor/compilar.bat` | Compila el motor y el ejecutable (Visual Studio Build Tools) |

Los celulares pueden elegir, agregar y encolar, pero no borrar ni cambiar ajustes. Nada sale de tu red salvo las
búsquedas en YouTube y en [LRCLIB](https://lrclib.net) (letras).

Pruebas: `.venv\Scripts\python -m pytest tests`. Decisiones y mediciones: [PLAN.md](PLAN.md).

## Legal

Código MIT. HTDemucs (Meta) y las redes RoFormer, MIT; Qt, LGPL; SDL, zlib; miniaudio, dominio público. La app no trae
música, videos ni letras: los baja cada usuario para uso personal, respetando los términos de YouTube y los derechos de
autor.
