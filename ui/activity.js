var ActivityPure=(function(){
"use strict";
var ART=[896,1152],MAX_PIXELS=1000000;
function clamp(x,a,b){return x<a?a:x>b?b:x}
function layoutMode(w,h){
  if(!(w>0&&h>0))return "stack";
  if(h<=240||w<=240)return "pip";
  if(w>h&&h<=480)return "rail";
  return "stack";
}
function fitBox(boxW,boxH,aw,ah){
  if(!(boxW>0&&boxH>0&&aw>0&&ah>0))return {w:0,h:0};
  var k=Math.min(boxW/aw,boxH/ah);
  return {w:Math.floor(aw*k),h:Math.floor(ah*k)};
}
function capDpr(dpr){return clamp(isFinite(dpr)&&dpr>0?dpr:1,1,2)}
function bufferScale(cssH,dpr,artW,artH){
  artW=artW||ART[0];artH=artH||ART[1];
  var s=(cssH>0?cssH:artH)*capDpr(dpr)/artH;
  s=Math.min(s,1,Math.sqrt(MAX_PIXELS/(artW*artH)));
  return Math.floor(clamp(s,0.25,1)*20+1e-9)/20;
}
function fpsFor(o){
  if(o.reduce)return 15;
  if(o.tile||o.coarse||o.mode==="pip")return 30;
  return 60;
}
function shouldRender(hidden,tab,tile){return !hidden&&(tab==="face"||!!tile)}
function camEligible(tab,mode){return (tab==="screen"||tab==="chat")&&mode!=="pip"}
function camClamp(x,y,bw,bh,tw,th){return {x:clamp(Math.round(x),0,Math.max(0,bw-tw)),y:clamp(Math.round(y),0,Math.max(0,bh-th))}}
function camPlace(pos,bw,bh,tw,th,margin){
  if(!pos||typeof pos.fx!=="number"||typeof pos.fy!=="number")return camClamp(margin,margin,bw,bh,tw,th);
  return camClamp(clamp(pos.fx,0,1)*(bw-tw),clamp(pos.fy,0,1)*(bh-th),bw,bh,tw,th);
}
function camFrac(x,y,bw,bh,tw,th){
  var rw=bw-tw,rh=bh-th;
  return {fx:rw>0?clamp(x/rw,0,1):0,fy:rh>0?clamp(y/rh,0,1):0};
}
function frameDelay(hidden,tab,screen,full){
  if(hidden||tab!=="screen")return null;
  if(screen!=="live"&&screen!=="hidden")return null;
  return full?500:700;
}
function splitNals(u8){
  var out=[],n=u8.length,i=0,at=-1;
  while(i+3<n){
    if(u8[i]===0&&u8[i+1]===0&&u8[i+2]===1){
      if(at>=0)out.push({type:u8[at]&31,start:at,end:u8[i-1]===0&&i-1>at?i-1:i});
      at=i+3;i+=3;
    }else i++;
  }
  if(at>=0&&at<n)out.push({type:u8[at]&31,start:at,end:n});
  return out;
}
function hex2(n){return (n<16?"0":"")+n.toString(16)}
function codecOf(sps){return sps&&sps.length>=4?"avc1."+hex2(sps[1])+hex2(sps[2])+hex2(sps[3]):""}
function auInfo(u8){
  var nals=splitNals(u8),info={key:false,sps:null,codec:""};
  nals.forEach(function(x){
    if(x.type===5)info.key=true;
    if(x.type===7&&!info.sps){info.sps=u8.subarray(x.start,x.end);info.codec=codecOf(info.sps)}
  });
  return info;
}
function unpackFrame(buf){
  var u8=buf instanceof Uint8Array?buf:new Uint8Array(buf);
  if(u8.length<5)return null;
  return {key:u8[0]===1,au:u8.subarray(1)};
}
function wantStream(hidden,tab,screen){return !hidden&&tab==="screen"&&(screen==="live"||screen==="hidden")}
function backoff(n){return Math.min(8000,500*Math.pow(2,Math.max(0,n)))}
function closeAction(code,fails,everLive){
  if(code===4401)return "refresh";
  if(code===4403)return "give up";
  if(fails>=4&&!everLive)return "give up";
  return "retry";
}
function minTap(mode){return mode==="pip"?32:44}
function tapProblems(items,mode){
  var m=minTap(mode),out=[];
  items.forEach(function(it){if(Math.round(it.w)<m||Math.round(it.h)<m)out.push(it.name+" is "+Math.round(it.w)+"x"+Math.round(it.h)+", needs "+m)});
  return out;
}
function inside(r,vw,vh){return r.left>=-1&&r.top>=-1&&r.right<=vw+1&&r.bottom<=vh+1}
function overlap(a,b){return a.left<b.right-1&&b.left<a.right-1&&a.top<b.bottom-1&&b.top<a.bottom-1}
function memo(clock){
  var keep={};
  return {
    keep:function(ev){
      if(!ev||typeof ev!=="object")return;
      if(ev.type==="mood"||ev.type==="scene"||ev.type==="outfit")keep[ev.type]=ev;
      else if(ev.type==="idle"||ev.type==="thinking"||ev.type==="listening"||ev.type==="speak")keep.last=ev;
      else if(ev.type==="emotion")keep.emotion={ev:ev,at:clock()};
    },
    replay:function(feed){
      var now=clock(),out=[];
      if(keep.mood)out.push(keep.mood);
      if(keep.scene)out.push(keep.scene);
      if(keep.outfit)out.push(keep.outfit);
      if(keep.emotion&&now-keep.emotion.at<(+keep.emotion.ev.ms||3500))out.push(keep.emotion.ev);
      if(keep.last&&keep.last.type!=="speak")out.push(keep.last);
      out.forEach(function(ev){try{feed(ev)}catch(e){}});
      return out;
    }
  };
}
return {ART:ART,MAX_PIXELS:MAX_PIXELS,memo:memo,layoutMode:layoutMode,fitBox:fitBox,capDpr:capDpr,bufferScale:bufferScale,fpsFor:fpsFor,shouldRender:shouldRender,camEligible:camEligible,camClamp:camClamp,camPlace:camPlace,camFrac:camFrac,frameDelay:frameDelay,splitNals:splitNals,codecOf:codecOf,auInfo:auInfo,unpackFrame:unpackFrame,wantStream:wantStream,backoff:backoff,closeAction:closeAction,minTap:minTap,tapProblems:tapProblems,inside:inside,overlap:overlap};
})();
if(typeof module!=="undefined"&&module.exports)module.exports=ActivityPure;
if(typeof document!=="undefined")(function(){
"use strict";
var B=document.body,Q={},P=ActivityPure;
location.search.replace(/^\?/,"").split("&").forEach(function(p){if(!p)return;var i=p.indexOf("=");try{Q[decodeURIComponent(i<0?p:p.slice(0,i))]=i<0?"":decodeURIComponent(p.slice(i+1).replace(/\+/g," "))}catch(e){}});
var TEST=B.dataset.test==="1",CLIENT=B.dataset.client||"",NONCE=(document.currentScript&&document.currentScript.nonce)||"";
var path=location.pathname;if(TEST)path=path.replace(/selftest\/?$/,"");
var base=/\/$/.test(path)?path:path+"/";
var mock=Q.mock==="1";
var sdk=null,sdkName="",tok=null,exp=0,user=null,timer=null,status={},hello=null,feeds=[],onlines=[],tab="face",polling=false,shotUrl=null,streaming=false,vs={ws:null,dec:null,codec:"",fails:0,ever:false,dead:false,timer:null,ping:null,ctx:null,live:false,needKey:true,ts:0,errs:0,drawn:false,pend:null,raf:0,gotBin:false,guard:null},begun=false,full=false,mode="stack",scaleNow=0,scaleTimer=null;
var NOTES={starting:"loading...",error:"the screen stream broke, using still pictures",locked:"her screen is off",off:"she isn't showing her screen right now",hidden:"hidden for a moment, something private is open",live:"loading..."};
var started,ready=new Promise(function(ok){started=ok});

function $(id){return document.getElementById(id)}
function each(sel,fn){Array.prototype.forEach.call(document.querySelectorAll(sel),fn)}
function wait(ms){return new Promise(function(ok){setTimeout(ok,ms)})}
function gate(text){$("gate-text").textContent=text||"";$("gate").hidden=!text}

function fakeSdk(){
  var id=/^\d{1,20}$/.test(Q.user||"")?Q.user:"1001",name=(Q.name||"tester").slice(0,32);
  return {ready:function(){return Promise.resolve()},commands:{authorize:function(){return Promise.resolve({code:"mock:"+id+":"+name})}}};
}

function loadSdk(){
  if(mock){sdkName="mock";return Promise.resolve(fakeSdk())}
  if(!Q.frame_id)return Promise.reject(new Error("Open this from the Activities button in her voice channel."));
  return new Promise(function(ok,bad){
    var s=document.createElement("script");s.src=base+"sdk.js";s.nonce=NONCE;
    s.onload=function(){if(!window.DiscordSDK)return bad(new Error("The Discord SDK didn't load."));sdkName="discord";ok(new window.DiscordSDK(CLIENT))};
    s.onerror=function(){bad(new Error("The Discord SDK didn't load."))};
    document.head.appendChild(s);
  });
}

function reply(r){return r.json().catch(function(){return {}}).then(function(j){if(!r.ok){var e=new Error(j.error||"http "+r.status);e.status=r.status;throw e}return j})}
function post(p,body,auth){var h={"Content-Type":"application/json"};if(auth)h.Authorization="Bearer "+tok;return fetch(base+p,{method:"POST",headers:h,body:JSON.stringify(body||{}),cache:"no-store"}).then(reply)}
function get(p){return fetch(base+p,{headers:{Authorization:"Bearer "+tok},cache:"no-store"})}

function keep(j){
  tok=j.token;exp=j.exp;user=j.user;clearTimeout(timer);
  timer=setTimeout(refresh,Math.max(30000,exp*1000-j.now-120000));
}

function login(){
  return (sdk?Promise.resolve(sdk):loadSdk().then(function(s){return s.ready().then(function(){sdk=s;return s})}))
    .then(function(s){return s.commands.authorize({client_id:CLIENT,response_type:"code",state:"",prompt:"none",scope:["identify"]})})
    .then(function(a){return post("api/token",{code:a&&a.code})}).then(keep);
}

function refresh(){
  return post("api/refresh",{},true).then(keep).catch(function(e){
    if(e.status===401||e.status===403)return login().catch(fail);
    setTimeout(refresh,15000);
  });
}

var loading=!TEST&&window.CinderScene&&window.CinderScene.loader?window.CinderScene.loader(document.body,{retry:function(){begin()}}):null;
function step(label,frac){if(loading)loading.step(label,frac)}
function fail(e){var m=(e&&e.message)||"something broke";if(loading&&!loading.finished)loading.fail(m);else gate(m)}
function revealed(){
  if(!loading||loading.finished)return;
  requestAnimationFrame(function(){requestAnimationFrame(function(){layoutStage();setTimeout(function(){loading.done()},150)})});
}

var onlineNow=false;
function setOnline(on){onlineNow=on;if(on)step("yawning, one sec",0.28);onlines.forEach(function(f){f(on)})}

function block(text){
  var kind="message",data=[];
  text.split("\n").forEach(function(l){if(l.indexOf("event:")===0)kind=l.slice(6).trim();else if(l.indexOf("data:")===0)data.push(l.slice(5).replace(/^ /,""))});
  if(!data.length)return;
  var j;try{j=JSON.parse(data.join("\n"))}catch(e){return}
  if(kind==="status")show(j);
  else if(kind==="asks")drawAsk(j.asks);
  else if(kind==="hello")hello=j;
  else if(kind==="message"){memo.keep(j);feeds.forEach(function(f){f(j)})}
}

var asks=[],askEnd=0,askTick=null;
function drawAsk(list){
  asks=list||[];var first=asks[0],box=$("ask");
  clearInterval(askTick);askTick=null;
  each("#tabs button",function(b){if(b.dataset.tab==="screen")b.classList.toggle("ping",!!first&&tab!=="screen")});
  box.hidden=!first;
  if(!first)return;
  box.dataset.id=first.id;
  $("ask-text").textContent=(first.asker||"someone")+" wants Cinder to play "+first.name+" on Roblox. Let her?"+(asks.length>1?" ("+(asks.length-1)+" more waiting)":"");
  each("#ask-btns button",function(b){b.disabled=false});
  askEnd=Date.now()+(first.left||0)*1000;
  function left(){var s=Math.max(0,Math.round((askEnd-Date.now())/1000));$("ask-left").textContent=s>0?"runs out in "+Math.floor(s/60)+":"+("0"+s%60).slice(-2):"ran out of time";if(s<=0){clearInterval(askTick);askTick=null}}
  left();askTick=setInterval(left,1000);
}
each("#ask-btns button",function(b){b.addEventListener("click",function(){
  var id=$("ask").dataset.id;each("#ask-btns button",function(x){x.disabled=true});
  post("api/roblox/answer",{id:id,decision:b.dataset.d},true).then(function(j){drawAsk(j.asks)}).catch(function(e){$("ask-left").textContent=e.message;each("#ask-btns button",function(x){x.disabled=false})});
})});

var memo=P.memo(Date.now);
function stream(){
  if(streaming)return;streaming=true;
  get("api/events").then(function(r){
    if(!r.ok||!r.body){var e=new Error("http "+r.status);e.status=r.status;throw e}
    setOnline(true);
    var rd=r.body.getReader(),dec=new TextDecoder(),buf="";
    function pump(){return rd.read().then(function(x){if(x.done)return;buf+=dec.decode(x.value,{stream:true});var i;while((i=buf.indexOf("\n\n"))>=0){block(buf.slice(0,i));buf=buf.slice(i+2)}return pump()})}
    return pump();
  }).catch(function(e){return e}).then(function(e){
    streaming=false;setOnline(false);
    if(e&&e.status===401)return refresh().then(function(){setTimeout(stream,500)});
    if(e&&e.status===503)return fail(e);
    setTimeout(stream,e&&e.status===429?10000:3000);
  });
}

function show(s){
  status=s||{};
  $("doing").textContent="Cinder is "+(status.doing||"around")+(status.mood?" · "+status.mood:"");
  $("dot").className=status.talking?"talk":status.in_voice?"":"off";
  $("facts").textContent=(status.in_voice?"In voice":"Not in voice")+(status.mood?", feeling "+status.mood:"")+". Screen: "+(status.screen==="live"?"live":status.screen==="hidden"?"hidden":"off")+".";
  var ol=$("said");ol.replaceChildren();
  (status.said||[]).forEach(function(x){var li=document.createElement("li"),t=document.createElement("time");t.textContent=new Date(x.t).toLocaleTimeString([],{hour:"2-digit",minute:"2-digit"});li.appendChild(t);li.appendChild(document.createTextNode(x.text));ol.appendChild(li)});
  if(vs.drawn&&status.screen!=="live")onState(status.screen||"locked");
  else if(!shotUrl&&!vs.drawn)screenNote();
  poll();
}

function clearShot(){if(shotUrl){URL.revokeObjectURL(shotUrl);shotUrl=null}$("shot").removeAttribute("src")}
function clearVid(){
  vs.drawn=false;
  var c=$("vid");if(vs.ctx)vs.ctx.clearRect(0,0,c.width,c.height);c.hidden=true;
}
function shown(){return !$("shot").hidden||!$("vid").hidden}
function screenNote(state){
  state=state||status.screen||"locked";
  var live=state==="live"&&(!!shotUrl||vs.drawn);
  $("shot").hidden=!(live&&!vs.drawn);$("vid").hidden=!(live&&vs.drawn);
  $("screen-note").hidden=live;$("screen-note").textContent=NOTES[state]||NOTES.locked;
  $("fill").hidden=!live;
}
function watching(){return P.frameDelay(document.hidden,tab,status.screen,full)!==null}
function canStream(){return !!(window.WebSocket&&window.VideoDecoder&&window.EncodedVideoChunk)&&!vs.dead}
function streamUp(){return !!vs.ws&&!vs.dead}

function dropDecoder(){
  if(vs.pend){vs.pend.close();vs.pend=null}
  clearTimeout(vs.guard);vs.guard=null;vs.gotBin=false;
  if(vs.dec){try{vs.dec.close()}catch(e){}}
  vs.dec=null;vs.codec="";vs.needKey=true;
}
function vclose(){
  clearTimeout(vs.timer);vs.timer=null;clearInterval(vs.ping);vs.ping=null;
  var ws=vs.ws;vs.ws=null;
  if(ws){ws.onopen=ws.onmessage=ws.onclose=ws.onerror=null;try{ws.close()}catch(e){}}
  dropDecoder();clearVid();vs.live=false;
}
function paint(){
  vs.raf=0;var f=vs.pend;vs.pend=null;if(!f)return;
  if(!vs.ws){f.close();return}
  var c=$("vid");
  if(c.width!==f.displayWidth||c.height!==f.displayHeight){c.width=f.displayWidth;c.height=f.displayHeight}
  if(!vs.ctx)vs.ctx=c.getContext("2d",{alpha:false,desynchronized:true});
  vs.ctx.drawImage(f,0,0);
  f.close();
  if(!vs.drawn){clearTimeout(vs.guard);vs.guard=null;vs.drawn=true;vs.live=true;vs.fails=0;vs.ever=true;clearShot();screenNote("live")}
}
function drawFrame(f){
  if(vs.pend)vs.pend.close();
  vs.pend=f;
  if(!vs.raf)vs.raf=requestAnimationFrame(paint);
}
function giveUp(){vs.dead=true;vclose();poll()}
function openDecoder(info){
  var cfg={codec:info.codec,optimizeForLatency:true};
  return VideoDecoder.isConfigSupported(cfg).then(function(r){
    if(!r||!r.supported)throw new Error("codec "+info.codec+" not supported");
    dropDecoder();
    vs.dec=new VideoDecoder({output:drawFrame,error:function(){
      vs.errs++;dropDecoder();
      if(vs.errs>=3)giveUp()
    }});
    vs.dec.configure(r.config||cfg);vs.codec=info.codec;
  });
}
function onVideo(buf){
  var f=P.unpackFrame(buf);if(!f||!vs.sayLive)return;
  if(!vs.gotBin){vs.gotBin=true;vs.guard=setTimeout(function(){if(vs.ws&&!vs.drawn)giveUp()},6000)}
  var info=f.key?P.auInfo(f.au):null;
  if(f.key&&info.codec&&info.codec!==vs.codec){
    if(vs.opening)return;
    vs.opening=true;
    openDecoder(info).then(function(){vs.opening=false;feed(f)},function(){vs.opening=false;giveUp()});
    return;
  }
  feed(f);
}
function feed(f){
  var d=vs.dec;if(!d||d.state!=="configured")return;
  if(f.key)vs.needKey=false;
  else if(vs.needKey)return;
  if(!f.key&&d.decodeQueueSize>2){vs.needKey=true;return}
  vs.ts+=33333;
  try{d.decode(new EncodedVideoChunk({type:f.key?"key":"delta",timestamp:vs.ts,data:f.au}))}catch(e){dropDecoder()}
}
function onState(state){
  if(state==="starting")return;
  vs.sayLive=state==="live";
  if(state==="error"){giveUp();screenNote("error");return}
  if(state==="live"){screenNote("live");return}
  dropDecoder();clearVid();vs.live=false;screenNote(state);
}
function vconnect(){
  if(vs.ws||vs.dead||!tok||!canStream()||!P.wantStream(document.hidden,tab,status.screen))return;
  var ws;
  try{ws=new WebSocket((location.protocol==="https:"?"wss://":"ws://")+location.host+base+"api/stream")}catch(e){vs.dead=true;poll();return}
  ws.binaryType="arraybuffer";vs.ws=ws;vs.sayLive=false;vs.heard=false;
  setTimeout(function(){if(vs.ws===ws&&!vs.heard)ws.close()},6000);
  ws.onopen=function(){ws.send(JSON.stringify({token:tok}));vs.ping=setInterval(function(){try{ws.send("{}")}catch(e){}},20000)};
  ws.onmessage=function(e){
    vs.heard=true;
    if(typeof e.data==="string"){var j;try{j=JSON.parse(e.data)}catch(x){return}if(j&&j.state)onState(j.state);return}
    onVideo(e.data);
  };
  ws.onerror=function(){};
  ws.onclose=function(e){
    if(vs.ws!==ws)return;
    vclose();vs.fails++;
    var act=P.closeAction(e.code,vs.fails,vs.ever);
    if(act==="give up"){vs.dead=true;poll();return}
    function again(){clearTimeout(vs.timer);vs.timer=null;vsync()}
    if(act==="refresh"){vs.timer=setTimeout(again,300000);poll();refresh().then(again,again)}
    else{vs.timer=setTimeout(again,P.backoff(vs.fails-1));poll()}
  };
}
function vsync(){
  if(!canStream())return;
  if(P.wantStream(document.hidden,tab,status.screen)){if(!vs.ws&&!vs.timer)vconnect()}
  else if(vs.ws||vs.timer){vclose();screenNote()}
}

function poll(){
  if(!tok)return;
  vsync();
  if(polling)return;
  if(streamUp()){if(shotUrl)clearShot();return}
  if(!watching()){clearShot();screenNote();return}
  polling=true;
  get("api/frame").then(function(r){
    if(streamUp())return;
    if(r.status===429)return wait(1000);
    if(r.status===401)return refresh();
    if(!r.ok)return wait(3000);
    if((r.headers.get("Content-Type")||"").indexOf("image/jpeg")===0)return r.blob().then(function(b){
      var old=shotUrl,img=$("shot");shotUrl=URL.createObjectURL(b);
      return new Promise(function(ok){img.onload=img.onerror=function(){if(old)URL.revokeObjectURL(old);screenNote("live");ok()};img.src=shotUrl});
    });
    return r.json().then(function(j){clearShot();screenNote(j.state)});
  }).catch(function(){return wait(3000)}).then(function(){
    polling=false;
    if(streamUp())return;
    var d=P.frameDelay(document.hidden,tab,status.screen,full);if(d!==null)setTimeout(poll,d);else{clearShot();screenNote()}
  });
}

function pick(name){
  tab=name;if(name!=="screen")setFull(false);else each("#tabs button",function(b){b.classList.remove("ping")});
  each("#tabs button",function(b){b.classList.toggle("on",b.dataset.tab===name)});
  each(".tab",function(t){t.classList.toggle("on",t.id==="tab-"+name)});
  poll();syncCam();
}
each("#tabs button",function(b){b.addEventListener("click",function(){pick(b.dataset.tab)})});

function avatar(){return window.AvatarApp||null}
function media(q){return !!(window.matchMedia&&window.matchMedia(q).matches)}
function setFull(on){
  on=!!on;if(full===on)return;
  full=on;B.classList.toggle("full",on);
  if(on)poll();
}
function syncRun(){
  var a=avatar();
  if(a&&a.pause)a.pause(!P.shouldRender(document.hidden,tab,!$("cam").hidden));
}
var CAM_KEY="cinder.cam",camPos=null,camHidden=false,camDrag=null,camTap=0;
function camLoad(){
  try{
    var j=JSON.parse(localStorage.getItem(CAM_KEY)||"null");
    if(j&&typeof j==="object"){camHidden=!!j.hide;if(typeof j.fx==="number"&&typeof j.fy==="number")camPos={fx:j.fx,fy:j.fy}}
  }catch(e){}
}
function camSave(){try{localStorage.setItem(CAM_KEY,JSON.stringify({fx:camPos?camPos.fx:null,fy:camPos?camPos.fy:null,hide:camHidden}))}catch(e){}}
function camApply(){
  var cam=$("cam"),m=document.querySelector("main");
  if(cam.hidden)return;
  var p=P.camPlace(camPos,m.clientWidth,m.clientHeight,cam.offsetWidth,cam.offsetHeight,8);
  cam.style.left=p.x+"px";cam.style.top=p.y+"px";
}
function syncCam(){
  var ok=P.camEligible(tab,mode),on=ok&&!camHidden,cam=$("cam"),st=$("stage"),a=avatar();
  cam.hidden=!on;$("cam-show").hidden=!(ok&&camHidden);
  var home=on?$("cam-view"):$("tab-face");
  if(st.parentNode!==home){
    if(on){st.style.width="";st.style.height="";home.appendChild(st)}else home.insertBefore(st,home.firstChild);
  }
  if(on){
    camApply();
    if(a){
      a.set("fps",P.fpsFor({reduce:media("(prefers-reduced-motion: reduce)"),coarse:media("(pointer: coarse)"),mode:mode,tile:true}));
      if(!a.scened&&a.atlas){scaleNow=0.25;a.set("scale",0.25)}
    }
  }else if(tab==="face")layoutStage();
  syncRun();
}
function camReset(){camPos=null;camSave();camApply()}
function wireCam(){
  var cam=$("cam");
  camLoad();
  cam.addEventListener("pointerdown",function(e){
    if(e.button>0||(e.target.closest&&e.target.closest("button")))return;
    try{cam.setPointerCapture(e.pointerId)}catch(x){}
    camDrag={id:e.pointerId,sx:e.clientX,sy:e.clientY,ox:cam.offsetLeft,oy:cam.offsetTop,moved:false};
    cam.classList.add("drag");
  });
  cam.addEventListener("pointermove",function(e){
    if(!camDrag||e.pointerId!==camDrag.id)return;
    var dx=e.clientX-camDrag.sx,dy=e.clientY-camDrag.sy;
    if(!camDrag.moved&&Math.abs(dx)+Math.abs(dy)<6)return;
    camDrag.moved=true;
    var m=document.querySelector("main"),p=P.camClamp(camDrag.ox+dx,camDrag.oy+dy,m.clientWidth,m.clientHeight,cam.offsetWidth,cam.offsetHeight);
    cam.style.left=p.x+"px";cam.style.top=p.y+"px";
  });
  function end(e){
    if(!camDrag||e.pointerId!==camDrag.id)return;
    var d=camDrag;camDrag=null;cam.classList.remove("drag");
    if(d.moved){
      var m=document.querySelector("main");
      camPos=P.camFrac(cam.offsetLeft,cam.offsetTop,m.clientWidth,m.clientHeight,cam.offsetWidth,cam.offsetHeight);camSave();camTap=0;
    }else{
      var now=Date.now();
      if(now-camTap<350){camTap=0;camReset()}else camTap=now;
    }
  }
  cam.addEventListener("pointerup",end);
  cam.addEventListener("pointercancel",function(e){if(camDrag&&e.pointerId===camDrag.id){camDrag=null;cam.classList.remove("drag");camApply()}});
  $("cam-reset").addEventListener("click",camReset);
  $("cam-hide").addEventListener("click",function(){camHidden=true;camSave();syncCam()});
  $("cam-show").addEventListener("click",function(){camHidden=false;camSave();syncCam()});
}
function wantedScale(h){return P.bufferScale(h,window.devicePixelRatio)}
function layoutStage(){
  var vw=window.innerWidth,vh=window.innerHeight,m=P.layoutMode(vw,vh);
  var changed=m!==mode;
  if(changed||B.dataset.mode!==m){mode=m;B.dataset.mode=m}
  if(changed)syncCam();
  camApply();
  var box=$("tab-face"),st=$("stage"),a=avatar();
  if(st.parentNode!==box)return;
  var W=a&&a.atlas?a.atlas.size[0]:P.ART[0],H=a&&a.atlas?a.atlas.size[1]:P.ART[1];
  var bw=box.clientWidth,bh=box.clientHeight;
  if(!(bw>0&&bh>0)){return}
  if(a&&a.scened){
    st.style.width=bw+"px";st.style.height=bh+"px";
    a.set("fps",P.fpsFor({reduce:media("(prefers-reduced-motion: reduce)"),coarse:media("(pointer: coarse)"),mode:m}));
    return;
  }
  var f=P.fitBox(bw,bh,W,H);
  st.style.width=f.w+"px";st.style.height=f.h+"px";
  if(a){
    a.set("fps",P.fpsFor({reduce:media("(prefers-reduced-motion: reduce)"),coarse:media("(pointer: coarse)"),mode:m}));
    var want=wantedScale(f.h);
    if(a.atlas&&want!==scaleNow){
      clearTimeout(scaleTimer);
      scaleTimer=setTimeout(function(){scaleNow=want;a.set("scale",want)},250);
    }
  }
}
function initAvatar(){
  var a=avatar();if(!a)return;
  layoutStage();
  var f=P.fitBox($("tab-face").clientWidth,$("tab-face").clientHeight,P.ART[0],P.ART[1]);
  scaleNow=wantedScale(f.h);a.view.scale=scaleNow;
  if(media("(prefers-reduced-motion: reduce)"))a.set("nomotion",true);
  syncRun();
  var tries=0,kicks=0,dog=setInterval(function(){
    var b=avatar();tries++;
    if(!b||tries>40){clearInterval(dog);return}
    if(!b.atlas)return;
    if(kicks>=3||tab!=="face"){clearInterval(dog);return}
    kicks++;
    var box=$("tab-face");
    box.classList.remove("on");void box.offsetWidth;box.classList.add("on");
    layoutStage();
    scaleNow=wantedScale(P.fitBox(box.clientWidth,box.clientHeight,b.atlas.size[0],b.atlas.size[1]).h);
    b.set("scale",scaleNow);
    b.pause(true);b.pause(!P.shouldRender(document.hidden,tab));
  },700);
}
function lockZoom(){
  if(window.top===window)return;
  var v=$("vp");if(v)v.setAttribute("content","width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover");
  ["gesturestart","gesturechange","gestureend"].forEach(function(n){document.addEventListener(n,function(e){e.preventDefault()})});
  document.addEventListener("touchmove",function(e){if(e.touches&&e.touches.length>1)e.preventDefault()},{passive:false});
}
function wireLayout(){
  lockZoom();
  var tick=null;
  function soon(){clearTimeout(tick);tick=setTimeout(layoutStage,60)}
  if(window.ResizeObserver){var ro=new ResizeObserver(soon);ro.observe($("tab-face"));ro.observe(document.querySelector("main"))}
  window.addEventListener("resize",soon);
  window.addEventListener("orientationchange",function(){soon();setTimeout(layoutStage,350)});
  if(window.visualViewport)window.visualViewport.addEventListener("resize",soon);
  document.addEventListener("visibilitychange",function(){syncRun();poll()});
  window.addEventListener("pagehide",function(){var a=avatar();if(a&&a.pause)a.pause(true)});
  window.addEventListener("pageshow",syncRun);
  $("tab-screen").addEventListener("click",function(e){if(e.target.closest&&e.target.closest("#ask"))return;if(full||shown())setFull(!full)});
  document.addEventListener("keydown",function(e){if(e.key==="Escape")setFull(false)});
  layoutStage();
}

function measure(){
  var vw=window.innerWidth,vh=window.innerHeight,m=P.layoutMode(vw,vh),out=[],keep=tab;
  var de=document.documentElement;
  function r(id){return $(id).getBoundingClientRect()}
  if(de.scrollWidth>vw+1)out.push("page is "+de.scrollWidth+" wide in a "+vw+" window");
  if(de.scrollHeight>vh+1)out.push("page is "+de.scrollHeight+" tall in a "+vh+" window");
  var btns=[];each("#tabs button",function(b){var q=b.getBoundingClientRect();btns.push({name:"tab "+b.textContent,w:q.width,h:q.height})});
  out=out.concat(P.tapProblems(btns,m));
  var camKeep=camHidden;camHidden=false;
  if(!P.inside(r("tabs"),vw,vh))out.push("tab bar is off screen");
  if(m!=="pip"&&!P.inside(r("line"),vw,vh))out.push("header is off screen");
  if(P.overlap(r("tabs"),r("tab-face")))out.push("tab bar covers the content");
  ["face","screen","chat"].forEach(function(n){
    pick(n);
    var box=r("tab-"+n);
    if(!(box.width>40&&box.height>40))out.push(n+" tab is only "+Math.round(box.width)+"x"+Math.round(box.height));
    if(n==="face"){
      layoutStage();
      var q=r("stage");
      if(!P.inside(q,vw,vh))out.push("face is off screen");
      if(q.width>box.width+1||q.height>box.height+1)out.push("face is bigger than its tab");
      var av=avatar();
      if(av&&av.scened){if(Math.abs(q.width-box.width)>2||Math.abs(q.height-box.height)>2)out.push("room doesn't fill the face tab")}
      else if(q.height>0&&Math.abs(q.width/q.height-P.ART[0]/P.ART[1])>0.02)out.push("face is squashed");
    }
    if(n!=="face"&&!$("cam").hidden){
      var cr=r("cam"),mr=document.querySelector("main").getBoundingClientRect(),cb=[];
      if(cr.left<mr.left-1||cr.top<mr.top-1||cr.right>mr.right+1||cr.bottom>mr.bottom+1)out.push("camera tile is outside the "+n+" view");
      if(P.overlap(cr,r("tabs")))out.push("camera tile covers the tab bar");
      each("#cam-btns button",function(b){var q=b.getBoundingClientRect();cb.push({name:"camera button "+b.id,w:q.width,h:q.height})});
      out=out.concat(P.tapProblems(cb,m));
    }
    if(n==="screen"){var note=r("screen-note");if(!$("screen-note").hidden&&!P.inside(note,vw,vh))out.push("screen note is off screen")}
    if(n==="chat"){var oy=getComputedStyle($("tab-chat")).overflowY;if(oy!=="auto"&&oy!=="scroll")out.push("chat can't scroll")}
  });
  camHidden=camKeep;
  pick(keep);
  return {mode:m,w:vw,h:vh,problems:out};
}
window.ActivityLayout={measure:measure};

function layoutChecks(line){
  var sizes=[[320,568],[360,640],[390,844],[568,320],[844,390],[768,1024],[1280,720],[1920,1080],[480,200],[220,160]];
  var shown=document.createElement("div");
  shown.style.cssText="position:fixed;left:-12000px;top:0;width:0;height:0;overflow:hidden";
  document.body.appendChild(shown);
  var blocked=false;
  document.addEventListener("securitypolicyviolation",function(e){if(e.violatedDirective.indexOf("frame")===0)blocked=true});
  function one(sz){
    return new Promise(function(ok){
      var f=document.createElement("iframe"),done=false,t;
      f.style.cssText="width:"+sz[0]+"px;height:"+sz[1]+"px;border:0";
      function finish(res){if(done)return;done=true;clearTimeout(t);shown.removeChild(f);ok(res)}
      f.onload=function(){setTimeout(function(){
        try{finish(f.contentWindow.ActivityLayout.measure())}catch(e){finish(null)}
      },400)};
      t=setTimeout(function(){finish(null)},5000);
      f.src=base+"?mock=1&layout="+sz[0]+"x"+sz[1];
      shown.appendChild(f);
    });
  }
  var own=measure();
  line(!own.problems.length,"layout here "+own.w+"x"+own.h+" ("+own.mode+")"+(own.problems.length?": "+own.problems.join("; "):""));
  return sizes.reduce(function(p,sz){
    return p.then(function(){
      if(blocked)return;
      return one(sz).then(function(res){
        var tag=sz[0]+"x"+sz[1];
        if(!res){blocked=true;line(false,"layout "+tag+": frame didn't load, the csp probably blocks frames (selftest page needs frame-src 'self' and frame-ancestors 'self'), only the layout of this window was checked");return}
        line(!res.problems.length,"layout "+tag+" ("+res.mode+")"+(res.problems.length?": "+res.problems.join("; "):""));
      });
    });
  },Promise.resolve()).then(function(){document.body.removeChild(shown)});
}

function asset(name){return get("api/face/"+encodeURIComponent(name)).then(function(r){if(!r.ok)throw new Error(r.status===404?"no avatar art yet":"couldn't load "+name);return r})}

window.AvatarHost={
  ready:ready,
  json:function(n){return asset(n).then(function(r){return r.json()})},
  image:function(n){return asset(n).then(function(r){return r.blob()}).then(function(b){return new Promise(function(ok,bad){var i=new Image();i.onload=function(){ok(i)};i.onerror=function(){bad(new Error("couldn't load "+n))};i.src=URL.createObjectURL(b)})})},
  progress:function(label,frac){step(label,frac)},
  problem:function(msg){if(loading&&!loading.finished)loading.fail("couldnt load her face: "+msg)},
  firstFrame:revealed,
  touch:function(part,kind,a){return post("api/touch",{part:part,kind:kind,a:a},true)},
  listen:function(feed,online){feeds.push(feed);onlines.push(online);memo.replay(feed);online(onlineNow)}
};

function selftest(){
  pick("test");
  var out=[];
  function line(ok,text){out.push((ok?"ok    ":"FAIL  ")+text);$("results").textContent=out.join("\n")}
  var steps=[
    function(){line(!!tok,"session token "+(tok?"ok":"missing")+", sdk "+sdkName+", user "+(user?user.name:"?"))},
    function(){return get("api/status").then(function(r){return r.json().then(function(j){line(r.ok&&"screen" in j,"status endpoint "+r.status)})})},
    function(){return fetch(base+"api/status",{headers:{Authorization:"Bearer forged.token"}}).then(function(r){line(r.status===401,"forged token refused ("+r.status+")")})},
    function(){return fetch(base+"api/frame").then(function(r){line(r.status===401,"frame without a token refused ("+r.status+")")})},
    function(){return wait(500).then(function(){return get("api/frame")}).then(function(r){line(r.ok,"frame endpoint "+r.status+" "+(r.headers.get("Content-Type")||""))})},
    function(){
      if(!window.WebSocket)return line(true,"no websockets here, stream test skipped");
      return new Promise(function(ok){
        var w,t=setTimeout(function(){line(false,"stream socket without a token wasn't refused in time");try{w.close()}catch(e){}ok()},6000);
        try{w=new WebSocket((location.protocol==="https:"?"wss://":"ws://")+location.host+base+"api/stream")}catch(e){clearTimeout(t);line(true,"stream socket not available here");return ok()}
        w.onopen=function(){w.send("{}")};
        w.onclose=function(e){clearTimeout(t);line(e.code===4401,e.code===4401?"stream socket without a token refused (4401)":"stream endpoint answered "+e.code+" instead of refusing, stills only");ok()};
      });
    },
    function(){line(true,"video decoder "+(window.VideoDecoder&&window.EncodedVideoChunk?"available":"missing, using still frames")+(vs.dead?", stream gave up":vs.ever?", stream has played":""))},
    function(){return asset("atlas.json").then(function(){line(true,"face art loads")},function(e){line(false,"face art: "+e.message)})},
    function(){var t=Date.now();return (function w(){var a=avatar();if(a&&a.atlas){if(!a.scened)return line(false,"scenes: not running, the room script didn't load");pick("face");layoutStage();a.layout();var i=a.info();line(true,"scenes: showing "+i.scene.scene+(i.scene.pin?" (pinned)":"")+", bust cut at art y "+i.bust.line);a.sceneCheck().forEach(function(l){line(l.indexOf("FAIL")!==0,l.replace(/^(ok|FAIL)\s+/,""))});pick("test");return}if(Date.now()-t>8000)return line(false,"scenes: face art never loaded");return wait(200).then(w)})()},
    function(){var t=Date.now();return (function w(){if(hello)return line(true,"event stream said hello");if(Date.now()-t>6000)return line(false,"no hello from the event stream");return wait(200).then(w)})()},
    function(){try{(0,eval)("1");line(false,"eval is allowed, csp is missing")}catch(e){line(true,"csp blocks eval")}},
    function(){line(true,(window.top!==window?"running inside a frame":"not framed")+", base "+base)},
    function(){return layoutChecks(line)}
  ];
  steps.reduce(function(p,f){return p.then(f).catch(function(e){line(false,String((e&&e.message)||e))})},Promise.resolve()).then(function(){line(true,"done");window.selftestResult=out.slice()});
}

function begin(){
  gate("");if(loading){loading.ok();step("finding my hoodie",0.05)}
  login().then(function(){
    step("yawning, one sec",0.2);
    if(!begun){begun=true;initAvatar();started();stream();if(TEST)selftest()}
  }).catch(fail);
}
$("retry").addEventListener("click",begin);
wireCam();
wireLayout();
begin();
})();
