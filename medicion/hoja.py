import sys,glob
from PIL import Image
d,o=sys.argv[1],sys.argv[2]; fs=[f for k in sys.argv[3:] for f in sorted(glob.glob(f"{d}/{k}*.png"))]
ims=[Image.open(f).convert("RGB").resize((960,540)) for f in fs]
W=Image.new("RGB",(1920,540*((len(ims)+1)//2)))
for i,m in enumerate(ims): W.paste(m,(960*(i%2),540*(i//2)))
W.save(f"{d}/{o}.jpg",quality=85); print(ims and Image.open(fs[0]).size,len(fs))
