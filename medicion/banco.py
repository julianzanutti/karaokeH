"""Banco de pruebas: la app de verdad, muda, fuera de la pantalla. python medicion/banco.py <carpeta> <guion.py>
El guion define steps(T): un generador que da segundos de espera; T tiene act(), shot(), app, ui, eval()."""
import os, sys, time, logging
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent; sys.path.insert(0,str(ROOT))
out=Path(sys.argv[1]); out.mkdir(parents=True,exist_ok=True)
os.environ["QT_MEDIA_BACKEND"]="ffmpeg"
from PySide6.QtCore import QTimer,QUrl,Qt,qInstallMessageHandler,QElapsedTimer
from PySide6.QtGui import QGuiApplication
import PySide6.QtQuick
from PySide6.QtQml import QQmlApplicationEngine,QQmlExpression
from karaoke.config import settings
settings.data_dir=ROOT/"prueba"; settings.models_dir=ROOT/"models"; settings.port=8790; settings.mic_port=8795
logging.basicConfig(level=logging.INFO,format="%(levelname)s %(name)s: %(message)s")
for n in ("httpx","karaoke.qt"): pass
msgs=[]
qInstallMessageHandler(lambda t,c,m:(msgs.append(m),print("QML:",m,flush=True)) if m not in msgs else None)
qt=QGuiApplication(sys.argv[:1])
from karaoke.app.enlace import Brain
from karaoke.app.nucleo import App
brain=Brain(settings); brain.start(); app=App(settings,brain.port)
app.motor.mix=lambda o,_f=app.motor.mix:_f({**o,"master":0.0})
app.motor.k.ke_master(0)
app.motor.metro=lambda on,eighths=False,volume=0,sound="click",_f=app.motor.metro:_f(on,eighths,0.0,sound)  # el metrónomo no obedece al volumen general
eng=QQmlApplicationEngine(); app.engine=eng; c=eng.rootContext()
c.setContextProperty("app",app); c.setContextProperty("firstPage","Songs"); c.setContextProperty("windowed",True)
eng.load(QUrl.fromLocalFile(str(ROOT/"karaoke/app/qml/Main.qml")))
if not eng.rootObjects(): brain.stop(); sys.exit("no cargó")
w=eng.rootObjects()[0]; w.setFlags(Qt.Tool|Qt.FramelessWindowHint|Qt.WindowDoesNotAcceptFocus); w.hide(); w.setProperty("visibility",2); w.setGeometry(-2600,0,1920,1080)
QTimer.singleShot(200,lambda:(w.setGeometry(-2600,0,1921,1080),w.setGeometry(-2600,0,1920,1080)))
app.start()
class T:
    app=app; ui=w; frames=[0]; t0=time.time()
    @staticmethod
    def act(a): T.eval(f'ui.act("{a}")')  # (no por app.action: con la ventana sin foco el mando no maneja nada)
    @staticmethod
    def shot(n): w.grabWindow().save(str(out/f"{n}.png")); print("captura",n,flush=True)
    @staticmethod
    def eval(js):
        e=QQmlExpression(eng.contextForObject(w),w,js); v,_=e.evaluate(); 
        if e.hasError(): print("ERROR",js,e.error().toString())
        return v
w.frameSwapped.connect(lambda:T.frames.__setitem__(0,T.frames[0]+1))
ns={}; exec(compile(Path(sys.argv[2]).read_text(encoding="utf-8"),sys.argv[2],"exec"),ns); g=ns["steps"](T)
def nxt():
    try: d=next(g)
    except StopIteration: qt.quit(); return
    except Exception:
        import traceback; traceback.print_exc(); qt.quit(); return
    QTimer.singleShot(int(d*1000),nxt)
QTimer.singleShot(300,nxt); qt.exec(); qInstallMessageHandler(lambda *a:None); app.stop(); brain.stop(); print("fin",flush=True); os._exit(0)
