import numpy as np, sys
from PIL import Image, ImageDraw, ImageFilter
src=Image.open(sys.argv[1]).convert('RGB')
polys=[[(145,25),(160,90),(190,200),(215,300),(250,292),(300,230),(352,168),(300,120),(220,60)],
       [(751,25),(736,90),(706,200),(681,300),(646,292),(596,230),(544,168),(596,120),(676,60)]]
m=Image.new('L',src.size,0); d=ImageDraw.Draw(m)
for p in polys: d.polygon(p,fill=255)
m=np.asarray(m.filter(ImageFilter.GaussianBlur(2)),float)[...,None]/255
a=np.asarray(src,float); mx=a.max(2,keepdims=True); mn=a.min(2,keepdims=True); chroma=mx-mn
L=a.mean(2,keepdims=True)
gray=np.clip(1-(chroma-12)/14,0,1)
dark=np.clip(L*0.2+14,0,255)*np.array([1,1,1.08])
new=a*(1-gray)+dark*gray
out=a*(1-m)+new*m
Image.fromarray(out.astype('uint8')).save(sys.argv[2])
im=Image.fromarray(out.astype('uint8')); dr=ImageDraw.Draw(im)
for p in polys: dr.line(p+[p[0]],fill=(0,255,0))
im.crop((100,0,800,450)).save(sys.argv[2] + '.check.png')
