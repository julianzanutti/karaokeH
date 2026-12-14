import subprocess,sys,time,urllib.request,os
env={**os.environ,"KARAOKE_DATA_DIR":"prueba","KARAOKE_MODELS_DIR":"../models"}
for i in range(2):
    t=time.time(); p=subprocess.Popen([sys.executable,"-X","importtime","-m","karaoke","--port","8791","--mic-port","0"],stdout=subprocess.DEVNULL,stderr=open(sys.argv[1]+"/imp.txt","w"),env=env)
    while True:
        try: urllib.request.urlopen("http://127.0.0.1:8791/api/songs",timeout=1).read(); break
        except Exception: time.sleep(.05)
    print("responde a los %.1f s"%(time.time()-t)); p.terminate(); p.wait()
L=[l.split("|") for l in open(sys.argv[1]+"/imp.txt",errors="ignore") if l.startswith("import time:") and "cumul" not in l]
for a in sorted(L,key=lambda x:-int(x[1]))[:25]: print(int(a[1])//1000,"ms",a[2].rstrip())
