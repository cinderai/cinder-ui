import numpy as np, sys
from PIL import Image, ImageFilter
src=Image.open(sys.argv[1]).convert('RGB'); a=np.asarray(src,float).copy()
H,W=a.shape[:2]; yy,xx=np.mgrid[0:H,0:W]
for cx,cy,rx,ry in ((371,482,27,31),(528,482,27,32)):
    e=((xx-cx)/rx)**2+((yy-cy)/ry)**2
    inside=e<0.86**2
    mx=a.max(2); mn=a.min(2); ch=mx-mn
    rep=inside&((ch>45)|(yy>cy-ry*0.62))
    t=np.clip((yy-(cy-ry))/(2*ry),0,1)[...,None]
    top=np.array([120,45,12.]); mid=np.array([215,120,28.]); bot=np.array([255,206,92.])
    col=np.where(t<0.5,top+(mid-top)*(t/0.5),mid+(bot-mid)*((t-0.5)/0.5))
    rim=np.clip((np.sqrt(e)-0.55)/0.35,0,1)[...,None]
    col=col*(1-0.35*rim)
    pe=((xx-cx)/(rx*0.17))**2+((yy-cy-2)/(ry*0.62))**2
    pup=np.clip((1-pe)*2.2,0,1)[...,None]*0.92
    col=col*(1-pup)+np.array([55,18,8.])*pup
    for hx,hy,hr,hs in ((-0.33,-0.3,0.3,0.95),(0.32,0.38,0.1,0.8)):
        he=((xx-cx-hx*rx)/(rx*hr))**2+((yy-cy-hy*ry)/(ry*hr*0.9))**2
        h=np.clip((1.3-he)*2,0,1)[...,None]*hs
        col=col*(1-h)+255*h
    m=np.asarray(Image.fromarray((rep*255).astype('uint8')).filter(ImageFilter.GaussianBlur(0.8)),float)[...,None]/255
    a=a*(1-m)+col*m
Image.fromarray(a.clip(0,255).astype('uint8')).save(sys.argv[2])
im=Image.fromarray(a.clip(0,255).astype('uint8')).crop((296,412,596,536)); o=src.crop((296,412,596,536))
s=Image.new('RGB',(600,496)); s.paste(o.resize((600,248)),(0,0)); s.paste(im.resize((600,248)),(0,248)); s.save(sys.argv[2] + '.check.png')
