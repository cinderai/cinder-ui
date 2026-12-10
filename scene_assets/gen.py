import os
import subprocess, json, sys, time, os
BASE="masterpiece, best quality, "
R={
"goth":"no humans, scenery, indoors, bedroom, gothic, night, large window, rain, rain on window, city lights, bokeh, string lights, fairy lights, poster (object), candle, desk lamp, cat bed, dark, purple theme, wooden floor, empty floor",
"cozy":"no humans, scenery, indoors, bedroom, night, window, moon, stars, lamp, warm light, bed, pink blanket, pillow, stuffed toy, bookshelf, plant, cozy, dim, empty floor",
"gamer":"no humans, scenery, indoors, room, night, gaming pc, monitor, rgb lighting, led strip, neon lights, pink and cyan light, desk, shelf, figure (object), dark, hexagon wall panels, empty floor",
"morning":"no humans, scenery, indoors, bedroom, morning, sunlight, window, blue sky, curtains, light rays, potted plant, bed, bright, warm, calm, empty floor",
"sakura":"no humans, scenery, outdoors, balcony, sunset, cherry blossoms, falling petals, city, skyline, railing, orange sky, evening, pink sky",
"neon":"no humans, scenery, outdoors, rooftop, night, city, cyberpunk, neon lights, rain, wet, skyscraper, reflection, purple theme, pink and cyan neon, signs",
"fort":"no humans, scenery, indoors, blanket fort, tent, pink blanket, fairy lights, string lights, pillows, stuffed toy, warm light, cozy, dim",
"stage":"no humans, scenery, indoors, concert, stage, spotlights, stage lights, smoke, haze, light beams, pink and cyan lights, dark, audience view, empty stage",
}
only=sys.argv[1].split(",") if len(sys.argv)>1 else list(R)

last=[time.time()]
def busy():
    cmd="journalctl -u cinder-cs --since -25sec --no-pager | grep -v 'Heartbeat\\|Latency\\|activity:' | grep -c 'msg from\\|heard\\|said'; curl -s localhost:7870/health; echo; curl -s localhost:7870/progress"
    r=subprocess.run(["ssh","user@cinder-host",cmd],capture_output=True,text=True).stdout.strip().split("\n")
    try:
        n=int(r[0]); health=json.loads(r[1]); prog=json.loads(r[2])
    except Exception:
        return True
    if n>0 or prog.get("phase") not in ("idle",None):
        last[0]=time.time(); return True
    return False
burst=[0]
jobs=[]
for seed in (101,202):
    for name in only:
        for (w,h,tag) in ([(1344,768,"wide"),(768,1344,"tall")]):
            jobs.append((name,w,h,tag,seed))
for name,w,h,tag,s in jobs:
    out=f"/tmp/scn_raw/{name}-{tag}-{s}.png"
    if os.path.exists(out) and os.path.getsize(out)>1000: continue
    while busy():
        print("busy, waiting",flush=True); time.sleep(45)
    p=BASE+R[name]
    neg="lowres, bad anatomy, text, watermark, signature, people, 1girl, 1boy, solo, cluttered"
    req=json.dumps({"prompt":p,"negative":neg,"tier":"sfw","width":w,"height":h,"seed":s,"self_portrait":False})
    open("/tmp/scene_req.json","w").write(req)
    subprocess.run("scp -q /tmp/scene_req.json user@cinder-host:/tmp/req.json",shell=True)
    with open(out,"wb") as f:
        subprocess.run(["ssh","user@cinder-host","curl -s -m 600 -X POST localhost:7870/generate -H 'content-type: application/json' -d @/tmp/req.json; rm -f /tmp/req.json"],stdout=f)
    print("done",out,os.path.getsize(out),flush=True)
    burst[0]+=1
    time.sleep(45)
    if burst[0]%3==0: time.sleep(200)
