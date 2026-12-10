import sys, glob, os
from PIL import Image
d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
fs = sorted(glob.glob(d + "/*.png"))
W = 640
ims = []
for f in fs:
    i = Image.open(f).convert("RGB")
    ims.append(i.resize((W, int(i.height * W / i.width))))
cols = 3
rows = (len(ims) + cols - 1) // cols
rh = max(i.height for i in ims)
sheet = Image.new("RGB", (cols * W, rows * rh), (60, 60, 60))
for k, i in enumerate(ims):
    sheet.paste(i, ((k % cols) * W, (k // cols) * rh))
sheet.save("/tmp/sheet.jpg", quality=88)
