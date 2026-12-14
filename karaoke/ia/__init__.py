"""Las redes que usa la app, escritas acá con lo mínimo (solo PyTorch y numpy).

Por qué no se usan audio-separator, transformers ni librosa: importar esas librerías desde un disco mecánico tardaba
4 minutos (medido) y no aprovechaban la atención rápida de las placas RTX. Los modelos y los pesos
son los mismos: la salida se compara contra la de esas librerías en tests/bench_ia.py.
"""
