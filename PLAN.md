# KaraokeH: decisiones y mediciones

Medido en: i3-8100 (4 núcleos), 16 GB, RTX 3060, programa en un disco mecánico. Tema de 3:30.

## De elegir a cantar

| Etapa | 2.1 | 3.0 |
|---|---|---|
| Importar librerías (PC recién prendida) | 256 s | en segundo plano, después de abrir |
| Audio de YouTube | 11 s, después del video | ~5 s, antes y en paralelo con el video |
| Voz (BS-RoFormer) | 58 s + 17 s de carga | 40 s + 2 s; **alcanzan los primeros 28 s de tema** |
| Batería, bajo, resto | 28 s | ~8 s, de fondo |
| Coros | 28 s + 11 s de carga | ~16 s, de fondo |
| Whisper | 16 s + 33 s de carga, siempre | solo si no hay letra en internet o hay dudas |
| Alinear la letra | 2 s + 50 s de carga | 0,5 s + 1,3 s |
| Notas | 14 s (pYIN) | 3 s |
| **Hasta cantar** | **~3 min (10 min en frío)** | **15 a 23 s; sin letra en internet, ~1:50** |

- La calidad de la separación es la misma: mismos pesos y superposición (la salida en 16 bits difiere −64 dB de la de 32).
  Achicar la superposición de 4 s a 2 s ahorraba 30 % pero empeoraba el resultado: no se hace.
- La voz se separa a ~5 veces tiempo real: `can_start` habilita el tema solo si la separación nunca queda atrás.
- Audio en formato 234 (HLS): YouTube no le pone la espera de 5 s del 140. Con 6 pedazos a la vez y 5 s de paciencia.
- ¿La letra de internet es la del tema? Lo dice la confianza de la alineación: correcta −0,1 a −1,4; de otro −1,6 a −5.

## Por qué así

- **Dos procesos**: la IA ocupa el procesador y Python no reparte bien; separada, la pantalla no se traba.
- **Primero la pantalla, después la IA**: cargar PyTorch al abrir dejaba 36 s en negro; ahora abre en ~5 s.
- **Motor en C++**: el sonido no puede esperar a Python. Retorno de 40–48 ms, 1,6 % de un núcleo con 4 voces afinadas.
- **Celulares por WebSocket (PCM)**: más simple que WebRTC y la nota la mide el motor. 110–135 ms con la IA trabajando.
- Los micrófonos se abren solo para preparar, cantar o probar.

## Acordes (3.2)

- **Cifrado de internet + audio**: el cifrado dice qué acordes tiene el tema; el audio, cuándo suena cada uno. Se prueba
  el cifrado en los 12 tonos y se queda el que mejor explica el croma (así se corrige la cejilla o un cifrado escrito en
  otro tono). Si un cifrado explica el audio peor que una lista genérica, se descarta.
- **Pulso con la batería separada** (flujo espectral + programación dinámica): sin la voz ni la guitarra es mucho más
  limpio. El 1 del compás es donde más cambian los acordes.
- **Croma por medio pulso** con el bajo aparte (pesa la fundamental) y Viterbi para que no salte de acorde a cada rato.
- Medido con la biblioteca de Julián: De música ligera (Bm G D A), Lamento boliviano (Em Bm Am Em B7) y Juguetes perdidos
  (E A B G) salen como el cifrado; Hasta que me olvides se corrige solo de Re a Mi bemol. **~4–5 s por tema**, en el
  procesador y de fondo, sin tocar la placa de video; el tema que se abre pasa primero.
- Sin cifrado (solo audio) confunde a veces mayor y menor con la misma fundamental: por eso se prefiere el de internet.
- La línea de acordes se mueve corriendo una sola tira (un número por cuadro): 60 cuadros por segundo con el cifrado.

## Cola de a un tema y pistas para DAW (3.4)

- **De a un tema, entero** (audio → voz → letra y notas → batería/bajo/resto → acordes) y recién ahí el siguiente: medido
  con 3 temas reales a la vez, cada uno ~3 a 3,3 min hasta quedar completo y se puede cantar a los 7–87 s. Antes se
  bajaban varios a la vez y la placa se repartía entre la voz de uno y los retoques de otro.
- El **cifrado se busca mientras baja el audio** (antes, al final): los acordes salen ~5 s después de los instrumentos.
- Pausar o "Ahora" cortan en el próximo aviso de avance (2–5 s). Lo terminado queda en el disco; una voz a medio separar
  se separa de nuevo (no hay forma de retomar la red a la mitad sin perder calidad).
- **Pistas para DAW**: WAV 24 bits con silencio al principio para que el primer 1 caiga en el compás 2, todo a tempo
  fijo (lo lee cualquier DAW; un mapa de tempo no lo respeta Ableton). 4 s por tema; con MIDI, 8 s. La batería en MIDI:
  los golpes fuertes caen todos en el tiempo o el contratiempo del pulso detectado; el bajo: ~71 % de las notas son
  del acorde que suena (el resto, pasos).

## El motor en vivo (4.0)

- **Tono y velocidad se calculan en el motor mientras suena** (`motor/estirar.h`), no en un archivo aparte: antes cada
  cambio rearmaba las pistas y cortaba el tema. Cuesta cerca del 6 % de un núcleo del i3-8100, y en las mediciones
  ensucia menos que rubberband. Para guardar una mezcla se sigue armando el archivo.
- **Todos los tiempos son del tema original.** El motor traduce: la letra, las notas, el puntaje, las partes y las
  grabaciones no saben a qué velocidad va. De ahí salían varios errores (bajar la velocidad daba más puntaje).
- **Repetir, contar y el metrónomo los hace el motor, a la muestra.** Con relojes de la pantalla el clic llegaba tarde
  (lo que demora la salida de sonido) y la cuenta era despareja.
- **La grabación guarda la voz y la música por separado** y se corrige con la demora del micrófono; queda solo la última.
- **Bajo y batería en pantalla** (`toques.py`): los mismos detectores que los MIDI de las pistas para DAW, sin red
  neuronal. Van donde sonaron, no acomodados a la grilla.
- **El pulso se mide en el ataque de cada golpe** (pasos de 5 ms, ventanas centradas) y no en cuadros de 46 ms: en 14 temas
  con batería el pulso pasó de caer 38–53 ms antes del golpe a menos de 6. Los temas viejos se vuelven a analizar solos
  con la app quieta (~9 s cada uno, sin placa), y lo corregido a mano se muda a los tiempos nuevos.
- Un tema de 4:26 de un archivo propio: se canta a los 21 s y queda completo a los 2:12 (RTX 3060).
- Un celular que se va del wifi ya no frena a los demás: cada uno tiene su propia cola de salida.

## Instalador y actualizaciones

- **Instalador chico (25 MB)** y lo pesado se baja en cada PC: PyTorch depende de la placa (cu128 para GTX 16 y RTX, cu126
  para GTX 900 y 1000, o sin placa) y GitHub no acepta archivos de más de 2 GB.
- **En la carpeta del usuario**: no pide administrador, así que actualizar es correr el mismo instalador encima.
- Librerías con versión y huella fijas (`requisitos.lock`): en todas las PC queda lo mismo que se probó. Si una versión
  no cambia el lock, actualizar son 25 MB.
- La actualización se comprueba con la huella SHA-256 que publica GitHub antes de ejecutarla.
- yt-dlp va aparte porque YouTube cambia seguido: se renueva solo y se prueba antes de usarlo. Deno reemplaza a Node.

## Falta

- Probar en una Mac y en un Linux de verdad: las dos versiones las arma y las prueba GitHub, sin placa de video ni sonido.
- Temas sin letra en internet: escuchar la letra de a tramos para no esperar a toda la separación.
