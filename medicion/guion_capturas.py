# Capturas de las pantallas principales (para ver letras e íconos en otro sistema). python medicion/banco.py <carpeta> este
def steps(T):
    yield 8
    T.shot("1-temas")
    for page in ("Inicio", "Settings", "Queue"):
        T.eval(f'ui.go("{page}")')
        yield 2
        T.shot(f"2-{page.lower()}")
    T.eval('ui.go("Songs")')
    yield 1
    T.eval('ui.dialog("Phones")')
    yield 3
    T.shot("3-celulares")
