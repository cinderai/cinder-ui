(function(root){
"use strict";
var NAMES=["goth","cozy","gamer","morning","sakura","neon","fort","stage","plain"];
var TRANSITIONS=["fade","cut","dip"];
var ALIASES={default:"goth",rain:"goth",rainy:"goth",dark:"goth",bedroom:"cozy",night:"cozy",gaming:"gamer",rgb:"gamer",sunny:"morning",day:"morning",balcony:"sakura",dusk:"sakura",
  city:"neon",rooftop:"neon",cyber:"neon",blanket:"fort",nest:"fort",stream:"stage",streaming:"stage",none:"plain",transparent:"plain",chroma:"plain",blank:"plain"};
var MAX_TILT=0.09,TILT_SCALE=0.5,DEFAULT_LINE=0.74,COVER_AT=0.99,KEEP_AT=0.975;
var TAU=Math.PI*2;

function clamp(x,a,b){return x<a?a:x>b?b:x}
function smooth(a,b,x){if(!(b>a))return x>=a?1:0;var t=clamp((x-a)/(b-a),0,1);return t*t*(3-2*t)}
function seeded(seed){var a=seed>>>0;return function(){a=a+0x6D2B79F5|0;var t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return ((t^t>>>14)>>>0)/4294967296}}
function hash(s){s=String(s||"");var h=2166136261;for(var i=0;i<s.length;i++){h^=s.charCodeAt(i);h=Math.imul(h,16777619)}return h>>>0}

function resolve(name){
  var hit=one(name);if(hit)return hit;
  var words=String(name==null?"":name).toLowerCase().split(/[\s,._-]+/);
  for(var i=0;i<words.length;i++)if(words[i]&&(hit=one(words[i])))return hit;
  return null;
}
function one(name){
  var k=String(name==null?"":name).toLowerCase().replace(/[^a-z]/g,"");
  if(k.length>4&&/room$/.test(k)&&NAMES.indexOf(k)<0&&!ALIASES[k])k=k.slice(0,-4);
  k=ALIASES[k]||k;
  return NAMES.indexOf(k)>=0?k:null;
}

function clean(ev){
  if(!ev||typeof ev!=="object"||ev.type!=="scene")return null;
  var s=NAMES.indexOf(ev.scene)>=0?ev.scene:null;if(!s)return null;
  var tr=TRANSITIONS.indexOf(ev.transition)>=0?ev.transition:"fade";
  var ms=isFinite(+ev.ms)?clamp(+ev.ms,0,6000):1600;
  if(tr==="cut")ms=0;
  return {scene:s,transition:tr,ms:ms};
}

function edgePoints(alpha,w,h,step,band,min){
  step=step||4;band=band||2;min=min==null?40:min;
  var out=[];
  function at(x,y){return alpha[(y*w+x)]}
  for(var y=0;y<h;y+=step)for(var b=0;b<band;b++){if(at(b,y)>min)out.push([b,y]);if(at(w-1-b,y)>min)out.push([w-1-b,y])}
  for(var x=0;x<w;x+=step)for(b=0;b<band;b++)if(at(x,h-1-b)>min)out.push([x,h-1-b]);
  return out;
}

function lineFor(points,anchor,H,maxTilt,margin){
  maxTilt=maxTilt==null?MAX_TILT:maxTilt;margin=margin==null?H*0.012:margin;
  if(!points||!points.length)return Math.round(H*DEFAULT_LINE);
  var ax=anchor[0],ay=anchor[1],best=Infinity;
  for(var i=0;i<points.length;i++){
    var dx=points[i][0]-ax,dy=points[i][1]-ay;
    for(var k=-4;k<=4;k++){var a=maxTilt*k/4,y=ay+dx*Math.sin(a)+dy*Math.cos(a);if(y<best)best=y}
  }
  return Math.round(clamp(best-margin,H*0.45,H));
}

function boundsFor(alpha,w,h,line,step,min){
  step=step||2;min=min==null?40:min;
  var x0=w,x1=-1,y0=h;
  for(var y=0;y<Math.min(h,line);y+=step)for(var x=0;x<w;x+=step)if(alpha[y*w+x]>min){if(x<x0)x0=x;if(x>x1)x1=x;if(y<y0)y0=y}
  return x1<0?null:[x0,y0,x1,Math.min(h,line)];
}

function tilt(t){return clamp(t*TILT_SCALE,-MAX_TILT,MAX_TILT)}

var LAYOUTS=[{ar:858/430,sc:0.765,cx:-0.0444,top:0.1992,fade:1.05,flen:0.154},{ar:390/844,sc:0.8,cx:-0.049,top:0.0848,fade:0.9672,flen:0.134}];
function layoutFor(bw,bh){
  var a=bw/bh,hi=LAYOUTS[0],lo=LAYOUTS[1];
  if(a>=hi.ar)return hi;
  if(a<=lo.ar)return lo;
  var t=(Math.log(a)-Math.log(lo.ar))/(Math.log(hi.ar)-Math.log(lo.ar)),r={};
  ["sc","cx","top","fade","flen"].forEach(function(n){r[n]=lo[n]+(hi[n]-lo[n])*t});
  return r;
}

function frame(bw,bh,W,H,line,o){
  o=o||{};
  if(!(bw>0&&bh>0&&W>0&&H>0))return {k:0,x:0,y:0,cover:0,coverH:0,cut:0};
  line=line>0?line:H*DEFAULT_LINE;
  if(!o.legacy){
    var l=layoutFor(bw,bh),kk=l.sc*bh/H,yy=bh*l.top,fb=yy+line*kk,fa=fb-(o.fadePx||10);
    return {k:kk,x:bw/2-W*kk/2+l.cx*bw,y:yy,cover:bh,coverH:0,cut:Math.round(line*COVER_AT),fadeA:fa,fadeB:fb};
  }
  var tall=bh>bw*1.05,cut=Math.round(line*(o.coverAt!=null?o.coverAt:COVER_AT));
  var strip=bw>bh*2.5,coverH=Math.round(bh*(o.cover!=null?o.cover:tall?0.22:strip?0.13:0.2));
  var top=bh-coverH,room=bh*(o.top!=null?o.top:tall?0.13:0.05);
  var b=o.bounds||[W*0.05,H*0.025,W*0.95,line],ax=o.anchor?o.anchor[0]:W/2,ay=o.anchor?o.anchor[1]:H/3;
  var slop=Math.max(ay-b[1],b[3]-ay)*Math.sin(MAX_TILT)+W*(o.pad!=null?o.pad:0.02);
  var half=Math.max(ax-b[0],b[2]-ax)+slop;
  var kc=Math.round(line*KEEP_AT),k=Math.min((top-room)/Math.max(1,kc-b[1]),bw*0.49/half,(top-room*0.5)/Math.max(1,kc-b[1]+Math.abs(W/2)*Math.sin(MAX_TILT)));
  k=Math.max(k,0.01);
  var low=bh-Math.round(bh*0.13),keep=Math.round(line*KEEP_AT),y=low-keep*k,edge=y+cut*k;
  return {k:k,x:bw/2-ax*k,y:y,cover:edge,coverH:bh-edge,cut:cut};
}

function maskFor(soft,coverY,h){
  if(!(h>0))return null;
  var a=soft?coverY-h*0.012:coverY+h*0.008,b=soft?coverY+h*0.004:coverY+h*0.04;
  return [clamp(a/h,0,1),clamp(b/h,0,1)];
}

function budget(o){
  o=o||{};
  var area=clamp(Math.sqrt((o.w||1280)*(o.h||720)/1e6),0.5,1.4),k=(o.coarse?0.45:1)*area;
  if(o.reduce)return {motion:false,rain:0,drops:12,dust:0,petals:0,bulbs:16,fps:4,k:k};
  return {motion:true,rain:Math.round(150*k),drops:Math.round(34*k),dust:Math.round(60*k),petals:Math.round(42*k),bulbs:o.coarse?18:28,fps:o.coarse?24:30,k:k};
}

function bufferFor(cssW,cssH,dpr,maxPx){
  dpr=isFinite(dpr)&&dpr>0?Math.min(dpr,2):1;maxPx=maxPx||1200000;
  if(!(cssW>0&&cssH>0))return {w:1,h:1,q:1};
  var q=Math.min(dpr,Math.sqrt(maxPx/(cssW*cssH)));
  return {w:Math.max(1,Math.round(cssW*q)),h:Math.max(1,Math.round(cssH*q)),q:q};
}

function mixAt(tr,now){
  if(!tr||!(tr.ms>0)||now>=tr.start+tr.ms)return {to:tr?tr.to:null,from:null,b:1,black:0,done:true};
  var p=clamp((now-tr.start)/tr.ms,0,1);
  if(tr.kind==="dip")return p<0.5?{to:null,from:tr.from,b:0,black:smooth(0,0.5,p),done:false}:{to:tr.to,from:null,b:1,black:1-smooth(0.5,1,p),done:false};
  return {to:tr.to,from:tr.from,b:smooth(0,1,p),black:0,done:false};
}

function flashAt(dt,peaks){
  if(!(dt>=0)||dt>1200)return 0;
  var a=(dt<40?dt/40:1)*Math.exp(-dt/95);
  if(peaks>1&&dt>=230){var d=dt-230;a=Math.max(a,0.75*(d<30?d/30:1)*Math.exp(-d/120))}
  return clamp(a,0,1);
}

function storm(s,now,rng,reduce){
  if(reduce)return {flash:0,dip:1};
  if(s.next==null)s.next=now+5000+rng()*12000;
  if(now>=s.next){s.at=now;s.peaks=rng()<0.55?2:1;s.next=now+9000+rng()*22000;s.thunder=now+800+rng()*2200;s.count=(s.count||0)+1}
  var flash=s.at!=null?flashAt(now-s.at,s.peaks):0;
  var dip=1;
  if(s.thunder!=null){var d=now-s.thunder;if(d>=0&&d<900)dip=1-0.28*Math.sin(Math.PI*d/900)*(0.7+0.3*Math.sin(d/37))}
  return {flash:flash,dip:dip};
}

function flicker(t,seed){return 0.86+0.07*Math.sin(t*0.013+seed)+0.05*Math.sin(t*0.031+seed*1.7)+0.02*Math.sin(t*0.097+seed*3.1)}

var FLAT={goth:[11,9,16],cozy:[38,24,32],gamer:[9,10,16],morning:[236,220,196],sakura:[150,92,120],neon:[14,8,28],fort:[48,30,42],stage:[8,6,14],plain:[16,17,21]};
var KINDS=["flame","lamp","neon","fairy"];
var CAP=250*1024;

function pick(w,h){return h>w*1.05?"tall":"wide"}

function place(pw,ph,w,h,m,focus){
  if(!(pw>0&&ph>0&&w>0&&h>0))return {s:1,x:0,y:0,dw:w,dh:h};
  m=m||0;focus=focus||[0.5,0.5];
  var bw=w+2*m,bh=h+2*m,s=Math.max(bw/pw,bh/ph),dw=pw*s,dh=ph*s;
  var x=clamp(w/2-focus[0]*dw,w+m-dw,-m),y=clamp(h/2-focus[1]*dh,h+m-dh,-m);
  return {s:s,x:x,y:y,dw:dw,dh:dh};
}

function unit(x,d){x=+x;return isFinite(x)?clamp(x,0,1):d}
function rect(r){
  if(!Array.isArray(r)||r.length!==4)return null;
  var x=unit(r[0],0),y=unit(r[1],0),w=unit(r[2],0),h=unit(r[3],0);
  w=Math.min(w,1-x);h=Math.min(h,1-y);
  return w>0.01&&h>0.01?[x,y,w,h]:null;
}
function rgb(c,d){
  if(!Array.isArray(c)||c.length<3)return d;
  return [0,1,2].map(function(i){var v=+c[i];return isFinite(v)?Math.round(clamp(v,0,255)):d[i]});
}
function rects(list){return (Array.isArray(list)?list:[]).map(rect).filter(Boolean).slice(0,6)}

function side(raw,room){
  if(!raw||typeof raw!=="object")return null;
  var file=typeof raw.file==="string"&&/^scene-[a-z]+-(wide|tall)\.webp$/.test(raw.file)?raw.file:null;
  if(!file)return null;
  var f=Array.isArray(raw.focus)?[unit(raw.focus[0],0.5),unit(raw.focus[1],0.5)]:[0.5,0.5];
  var glints=(Array.isArray(raw.glints)?raw.glints:[]).slice(0,24).map(function(g){
    if(!Array.isArray(g)||g.length<3)return null;
    var x=+g[0],y=+g[1],r=+g[2];if(!(isFinite(x)&&isFinite(y)&&isFinite(r)))return null;
    return {x:clamp(x,0,1),y:clamp(y,0,1),r:clamp(r,0.005,0.3),c:rgb(g[3],[255,190,120]),kind:KINDS.indexOf(g[4])>=0?g[4]:"lamp"};
  }).filter(Boolean);
  var steam=(Array.isArray(raw.steam)?raw.steam:[]).slice(0,3).map(function(p){return Array.isArray(p)&&p.length>=3?[unit(p[0],0.5),unit(p[1],0.5),clamp(+p[2]||0.05,0.01,0.2)]:null}).filter(Boolean);
  var beams=(Array.isArray(raw.beams)?raw.beams:[]).slice(0,10).map(function(p){return Array.isArray(p)&&p.length>=2?[unit(p[0],0.5),unit(p[1],0.1),rgb(p[2],[255,200,255])]:null}).filter(Boolean);
  return {file:file,focus:f,tone:rgb(raw.tone,FLAT[room]||[16,16,20]),rim:rgb(raw.rim,[200,160,140]),cover:clamp(+raw.cover||0.2,0.12,0.3),
    rain:rects(raw.rain),flash:rects(raw.flash),bokeh:rects(raw.bokeh),glints:glints,steam:steam,beams:beams,
    dust:!!raw.dust,petals:!!raw.petals,fullRain:!!raw.fullRain};
}

function cleanPlates(json){
  var out={},rooms=json&&typeof json==="object"&&json.rooms&&typeof json.rooms==="object"?json.rooms:null;
  if(!rooms)return out;
  NAMES.forEach(function(n){
    if(n==="plain"||!rooms[n])return;
    var wide=side(rooms[n].wide,n),tall=side(rooms[n].tall,n);
    if(wide||tall)out[n]={wide:wide,tall:tall};
  });
  return out;
}

var api={NAMES:NAMES,TRANSITIONS:TRANSITIONS,MAX_TILT:MAX_TILT,TILT_SCALE:TILT_SCALE,DEFAULT_LINE:DEFAULT_LINE,COVER_AT:COVER_AT,KEEP_AT:KEEP_AT,clamp:clamp,smooth:smooth,seeded:seeded,hash:hash,resolve:resolve,clean:clean,
  edgePoints:edgePoints,lineFor:lineFor,boundsFor:boundsFor,tilt:tilt,frame:frame,LAYOUTS:LAYOUTS,layoutFor:layoutFor,maskFor:maskFor,budget:budget,bufferFor:bufferFor,mixAt:mixAt,flashAt:flashAt,storm:storm,flicker:flicker,FLAT:FLAT,CAP:CAP,pick:pick,place:place,cleanPlates:cleanPlates};

if(typeof document!=="undefined"){

function canvas(w,h){var c=document.createElement("canvas");c.width=Math.max(1,Math.round(w));c.height=Math.max(1,Math.round(h));return c}
function rr(g,x,y,w,h,r){r=Math.min(r,w/2,h/2);g.beginPath();g.moveTo(x+r,y);g.arcTo(x+w,y,x+w,y+h,r);g.arcTo(x+w,y+h,x,y+h,r);g.arcTo(x,y+h,x,y,r);g.arcTo(x,y,x+w,y,r);g.closePath()}
function lin(g,x0,y0,x1,y1,stops){var gr=g.createLinearGradient(x0,y0,x1,y1);stops.forEach(function(s){gr.addColorStop(s[0],s[1])});return gr}
function rad(g,x,y,r0,r1,stops){var gr=g.createRadialGradient(x,y,r0,x,y,Math.max(r1,r0+0.01));stops.forEach(function(s){gr.addColorStop(s[0],s[1])});return gr}
function rgba(c,a){return "rgba("+Math.round(c[0])+","+Math.round(c[1])+","+Math.round(c[2])+","+clamp(a,0,1).toFixed(3)+")"}
function glow(g,x,y,r,c,a){if(!(a>0.003)||!(r>0))return;g.fillStyle=rad(g,x,y,0,r,[[0,rgba(c,a)],[0.4,rgba(c,a*0.45)],[1,rgba(c,0)]]);g.fillRect(x-r,y-r,r*2,r*2)}
function hsl(h,s,l,a){return "hsla("+(((h%360)+360)%360).toFixed(1)+","+s+"%,"+l+"%,"+(a==null?1:clamp(a,0,1).toFixed(3))+")"}

function Box(R){
  var m=R.m,c=canvas(R.w+2*m,R.h+2*m),g=c.getContext("2d");g.translate(m,m);return {c:c,g:g};
}

function steam(g,x,y,s,t,a){
  g.lineCap="round";
  for(var i=0;i<3;i++){
    var ph=t*0.0011+i*2.1,p=(t*0.00035+i/3)%1,yy=y-s*0.9-p*s*2.2,al=a*Math.sin(Math.PI*p)*0.5;
    if(al<0.01)continue;
    g.strokeStyle="rgba(230,225,240,"+al.toFixed(3)+")";g.lineWidth=s*(0.08+p*0.16);
    g.beginPath();g.moveTo(x+(i-1)*s*0.14,yy+s*0.5);g.bezierCurveTo(x+Math.sin(ph)*s*0.3,yy+s*0.25,x-Math.sin(ph*1.3)*s*0.3,yy,x+Math.sin(ph*0.7)*s*0.25,yy-s*0.3);g.stroke();
  }
}

function rainSystem(r,n,rnd,angle,len,speed){
  var s={r:r,list:[],angle:angle,len:len,speed:speed};
  for(var i=0;i<n;i++)s.list.push({x:r.x-r.w*0.2+rnd()*r.w*1.4,y:r.y+rnd()*r.h,v:0.7+rnd()*0.6,l:0.6+rnd()*0.8});
  return s;
}
function rainDraw(g,s,dt,color,width){
  var r=s.r,dx=Math.sin(s.angle),dy=Math.cos(s.angle);
  g.save();g.beginPath();g.rect(r.x,r.y,r.w,r.h);g.clip();
  g.strokeStyle=color;g.lineWidth=width;g.beginPath();
  for(var i=0;i<s.list.length;i++){
    var p=s.list[i];p.y+=s.speed*p.v*dt;p.x+=s.speed*p.v*dt*dx/dy;
    if(p.y>r.y+r.h){p.y=r.y-s.len;p.x=r.x-r.w*0.2+((p.x*7919)%(r.w*1.4)+r.w*1.4)%(r.w*1.4)}
    var L=s.len*p.l;g.moveTo(p.x,p.y);g.lineTo(p.x-dx*L,p.y-dy*L);
  }
  g.stroke();g.restore();
}

function glassBeads(r,rnd,count){
  var c=canvas(r.w,r.h),g=c.getContext("2d");
  for(var i=0;i<count;i++){var x=rnd()*r.w,y=rnd()*r.h,s=0.6+rnd()*rnd()*2.6;
    g.fillStyle="rgba(10,10,20,.28)";g.beginPath();g.arc(x,y+s*0.25,s,0,TAU);g.fill();
    g.fillStyle="rgba(200,210,235,.2)";g.beginPath();g.arc(x,y,s,0,TAU);g.fill();
    g.fillStyle="rgba(255,255,255,.45)";g.fillRect(x-s*0.4,y-s*0.5,Math.max(0.6,s*0.35),Math.max(0.6,s*0.35));}
  return c;
}

function dropsSystem(r,n,rnd,unit){
  var s={r:r,list:[],unit:unit,rnd:rnd};
  for(var i=0;i<n;i++)s.list.push(newDrop(s,true));
  return s;
}
function newDrop(s,any){var r=s.r,rnd=s.rnd;return {x:r.x+rnd()*r.w,y:r.y+(any?rnd()*r.h:rnd()*r.h*0.3),size:s.unit*(0.5+rnd()*0.9),v:0,wait:400+rnd()*5000,trail:[],seed:rnd()*10}}
function dropsDraw(g,s,dt,motion){
  var r=s.r;
  g.save();g.beginPath();g.rect(r.x,r.y,r.w,r.h);g.clip();
  for(var i=0;i<s.list.length;i++){
    var d=s.list[i];
    if(motion){
      if(d.wait>0){d.wait-=dt}else{d.v=Math.min(d.v+dt*0.00045*(0.6+d.size/s.unit),0.32);d.y+=d.v*dt;d.x+=Math.sin(d.y*0.05+d.seed)*0.12*d.size*dt*0.01;
        if(s.rnd()<0.004*dt/16){d.wait=150+s.rnd()*900;d.v=0}
        d.trail.push([d.x,d.y]);if(d.trail.length>26)d.trail.shift()}
      if(d.y>r.y+r.h+d.size*2){s.list[i]=newDrop(s,false);continue}
    }
    if(d.trail.length>1){g.strokeStyle="rgba(190,200,230,.18)";g.lineWidth=d.size*0.55;g.lineCap="round";g.beginPath();g.moveTo(d.trail[0][0],d.trail[0][1]);for(var k=1;k<d.trail.length;k++)g.lineTo(d.trail[k][0],d.trail[k][1]);g.stroke()}
    var z=d.size;
    g.fillStyle="rgba(5,5,12,.4)";g.beginPath();g.ellipse(d.x,d.y,z*0.82,z,0,0,TAU);g.fill();
    g.fillStyle=lin(g,d.x,d.y-z,d.x,d.y+z,[[0,"rgba(40,44,70,.4)"],[1,"rgba(210,220,255,.5)"]]);g.beginPath();g.ellipse(d.x,d.y,z*0.66,z*0.84,0,0,TAU);g.fill();
    g.fillStyle="rgba(255,255,255,.7)";g.beginPath();g.arc(d.x-z*0.25,d.y-z*0.35,z*0.18,0,TAU);g.fill();
  }
  g.restore();
}

function particles(n,area,rnd,kind){var out=[];for(var i=0;i<n;i++)out.push({x:area.x+rnd()*area.w,y:area.y+rnd()*area.h,s:0.5+rnd(),p:rnd()*TAU,v:0.4+rnd()*0.8,kind:kind,r:rnd()*TAU});return out}

function petalsDraw(g,list,area,dt,t,unit,motion,alpha){
  for(var i=0;i<list.length;i++){
    var p=list[i];
    if(motion){p.y+=dt*0.028*p.v*unit/10;p.x+=dt*0.018*unit/10*(0.6+Math.sin(t*0.0007+p.p));p.r+=dt*0.002*p.v;
      if(p.y>area.y+area.h){p.y=area.y-unit;p.x=area.x+((p.x*31+i*97)%area.w+area.w)%area.w-area.w*0.2}
      if(p.x>area.x+area.w+unit)p.x=area.x-unit}
    var s=unit*0.35*p.s,fl=Math.cos(p.r*1.7);
    g.save();g.translate(p.x,p.y);g.rotate(p.r);g.scale(1,0.35+0.65*Math.abs(fl));
    g.fillStyle=fl>0?"rgba(255,192,214,"+alpha+")":"rgba(240,160,190,"+alpha+")";
    g.beginPath();g.moveTo(0,-s);g.quadraticCurveTo(s*0.9,-s*0.2,0,s);g.quadraticCurveTo(-s*0.9,-s*0.2,0,-s);g.fill();g.restore();
  }
}

function dustDraw(g,list,area,dt,t,unit,motion,c,a){
  for(var i=0;i<list.length;i++){
    var p=list[i];
    if(motion){p.y-=dt*0.004*p.v*unit/10;p.x+=Math.sin(t*0.0004+p.p)*0.05*unit/10*dt*0.06;if(p.y<area.y)p.y=area.y+area.h;if(p.x>area.x+area.w)p.x=area.x;if(p.x<area.x)p.x=area.x+area.w}
    var tw=0.5+0.5*Math.sin(t*0.002*p.v+p.p);
    g.fillStyle=rgba(c,a*tw);g.beginPath();g.arc(p.x,p.y,unit*0.06*p.s,0,TAU);g.fill();
  }
}

function vignette(g,R,a){
  var w=R.w,h=R.h;g.fillStyle=rad(g,w/2,h*0.45,Math.min(w,h)*0.35,Math.hypot(w,h)*0.62,[[0,"rgba(0,0,0,0)"],[1,"rgba(0,0,0,"+a+")"]]);g.fillRect(0,0,w,h);
}

var MOOD={goth:{vig:0.4,dust:[255,200,160],storm:true,rainA:0.26},cozy:{vig:0.3,dust:[255,210,170]},gamer:{vig:0.35},morning:{vig:0.12,dust:[255,245,220]},
  sakura:{vig:0.22},neon:{vig:0.32,storm:true,rainA:0.22},fort:{vig:0.3,dust:[255,210,190]},stage:{vig:0.3}};

function glintAlpha(kind,t,seed,dip){
  if(kind==="flame")return flicker(t,seed)*dip;
  if(kind==="fairy")return (0.65+0.35*Math.sin(t*0.002+seed*1.7)*Math.sin(t*0.0013+seed))*dip;
  if(kind==="neon")return (Math.sin(t*0.002+seed)>-0.93||((t/90)|0)%2?0.95:0.3)*dip;
  return (0.9+0.08*Math.sin(t*0.0007+seed))*dip;
}

function coverFace(g,R,plate,spec){
  return;
  var w=R.w,h=R.h,y=R.cover,tone=spec?spec.tone:FLAT.goth,rim=spec?spec.rim:[160,140,150];
  g.fillStyle=lin(g,0,y,0,h,[[0,rgba([tone[0]*0.55,tone[1]*0.55,tone[2]*0.55],1)],[0.08,rgba([tone[0]*0.34,tone[1]*0.34,tone[2]*0.34],1)],[1,rgba([tone[0]*0.12,tone[1]*0.12,tone[2]*0.12],1)]]);
  g.fillRect(-R.m,y,w+2*R.m,h-y+R.m);
  if(plate){
    var tiny=canvas(24,6),t=tiny.getContext("2d"),sy=plate.img.height*0.7;
    t.drawImage(plate.img,0,sy,plate.img.width,plate.img.height-sy,0,0,24,6);
    g.save();g.globalAlpha=0.5;g.imageSmoothingEnabled=true;g.drawImage(tiny,-R.m,y,w+2*R.m,h-y+R.m);g.restore();
    g.fillStyle=lin(g,0,y,0,h,[[0,"rgba(6,5,10,.45)"],[1,"rgba(4,3,6,.82)"]]);g.fillRect(-R.m,y,w+2*R.m,h-y+R.m);
  }
  g.fillStyle=lin(g,0,y,0,y+R.coverH*0.5,[[0,rgba(rim,0.3)],[1,rgba(rim,0)]]);g.fillRect(-R.m,y,w+2*R.m,R.coverH*0.5);
  g.fillStyle=rgba(rim,0.38);g.fillRect(-R.m,y,w+2*R.m,Math.max(1.5,R.h*0.003));
  g.fillStyle=lin(g,0,y-R.h*0.022,0,y,[[0,"rgba(0,0,0,0)"],[1,"rgba(0,0,0,.35)"]]);g.fillRect(-R.m,y-R.h*0.022,w+2*R.m,R.h*0.022);
}

function plateRoom(name,R,cfg,plate,born){
  var rnd=R.rnd,w=R.w,h=R.h,u=R.u,m=R.m,b=R.b,mood=MOOD[name]||{vig:0.3};
  var spec=cfg&&plate?cfg:null,pos=plate?place(plate.img.width,plate.img.height,w,h,m,spec.focus):null;
  function px(nx){return pos.x+nx*pos.dw}
  function py(ny){return pos.y+ny*pos.dh}
  function box(r){return {x:px(r[0]),y:py(r[1]),w:r[2]*pos.dw,h:r[3]*pos.dh}}
  var tone=FLAT[name]||[16,16,20];
  var base=null;
  if(plate){base=Box(R);base.g.imageSmoothingEnabled=true;base.g.imageSmoothingQuality="high";base.g.drawImage(plate.img,pos.x,pos.y,pos.dw,pos.dh)}
  var front=Box(R);
  coverFace(front.g,R,plate,spec);
  var rains=[],area=0;
  if(spec){
    var list=spec.rain.length?spec.rain:spec.fullRain?[[0,0,1,0.78]]:[];
    list.forEach(function(r){var bx=box(r);area+=bx.w*bx.h;rains.push({r:bx,rain:null,drops:null,beads:null})});
    rains.forEach(function(k){
      var share=Math.min(1,k.r.w*k.r.h/Math.max(1,area)),full=spec.fullRain;
      k.rain=rainSystem(k.r,Math.max(6,Math.round(b.rain*(full?1:0.7)*share)),rnd,full?0.12:0.18,u*(full?1.6:1.3),u*(full?0.14:0.11));
      if(!full){k.drops=dropsSystem(k.r,Math.max(3,Math.round(b.drops*share)),rnd,Math.max(1.4,u*0.2));k.beads=glassBeads({w:Math.ceil(k.r.w),h:Math.ceil(k.r.h)},rnd,Math.round(k.r.w*k.r.h/(u*u)*0.5))}
    });
  }
  var flashRects=spec?spec.flash.map(box):[];
  var bokeh=[];
  if(spec)spec.bokeh.forEach(function(r){var bx=box(r),n=b.motion?Math.max(4,Math.round(b.bulbs*0.5)):0,grp={r:bx,list:[]};for(var i=0;i<n;i++)grp.list.push({x:bx.x+rnd()*bx.w,y:bx.y+bx.h*(0.2+rnd()*0.7),s:u*(1.6+rnd()*3.2),v:0.4+rnd()*0.9,c:[[255,190,120],[255,120,170],[130,170,255],[255,230,160]][(rnd()*4)|0],p:rnd()*TAU});if(n)bokeh.push(grp)});
  var dustArea=plate?{x:-m,y:-m,w:w+2*m,h:R.cover+m}:null,dust=spec&&spec.dust&&mood.dust?particles(b.dust,dustArea,rnd,"dust"):[];
  var petalsBack=spec&&spec.petals?particles(Math.round(b.petals*0.7),{x:-m,y:-m,w:w+2*m,h:R.cover+m},rnd,"petal"):[],petalsNear=spec&&spec.petals?particles(Math.round(b.petals*0.3),{x:-m,y:-m,w:w+2*m,h:h+m},rnd,"petal"):[];
  var glints=spec?spec.glints.map(function(g,i){return {x:px(g.x),y:py(g.y),r:g.r*pos.dw,c:g.c,kind:g.kind,seed:i*2.3+1}}):[];
  var beams=spec?spec.beams.map(function(p,i){return {x:px(p[0]),y:py(p[1]),c:p[2],p:rnd()*TAU}}):[];
  var steams=spec?spec.steam.map(function(p){return [px(p[0]),py(p[1]),p[2]*pos.dw]}):[];
  var storm=!!mood.storm&&(rains.length>0||!!(spec&&spec.flash.length));
  function fade(now){return plate?smooth(0,1,clamp((now-born)/700,0,1)):0}
  return {soft:false,far:null,wall:null,front:front.c,depth:0.35,stormy:storm,
    outside:function(g,t,dt,L){
      var cx=-m,cy=-m,cw=w+2*m,ch=h+2*m;
      g.fillStyle=rgba(tone,1);g.fillRect(cx,cy,cw,ch);
      if(!plate){g.fillStyle=lin(g,0,cy,0,cy+ch,[[0,"rgba(255,255,255,.03)"],[1,"rgba(0,0,0,.25)"]]);g.fillRect(cx,cy,cw,ch);return}
      var a=fade(t);
      g.globalAlpha=a;g.drawImage(base.c,-m,-m);g.globalAlpha=1;
      var motion=b.motion;
      rains.forEach(function(k){
        if(k.beads){g.drawImage(k.beads,k.r.x,k.r.y)}
        if(motion)rainDraw(g,k.rain,dt,"rgba(185,200,240,"+((mood.rainA||0.25)*a).toFixed(3)+")",Math.max(1,u*0.06));
        if(k.drops)dropsDraw(g,k.drops,dt,motion);
      });
      g.globalCompositeOperation="lighter";
      bokeh.forEach(function(grp){
        var r=grp.r;
        g.save();g.beginPath();g.rect(r.x,r.y,r.w,r.h);g.clip();
        grp.list.forEach(function(c){
          if(motion)c.x+=dt*0.004*c.v*u/10*(c.p>3?1:-1);
          if(c.x>r.x+r.w+c.s)c.x=r.x-c.s;if(c.x<r.x-c.s)c.x=r.x+r.w+c.s;
          glow(g,c.x,c.y,c.s,c.c,(0.05+0.04*Math.sin(t*0.0007+c.p))*a);
        });
        g.restore();
      });
      beams.forEach(function(l,i){
        var ang=motion?Math.sin(t*0.0006+l.p)*0.45:(i%2?0.25:-0.25),len=h*1.1,sp=w*0.07,ex=l.x+Math.sin(ang)*len,ey=l.y+Math.cos(ang)*len;
        g.fillStyle=lin(g,l.x,l.y,ex,ey,[[0,rgba(l.c,0.2*a)],[1,rgba(l.c,0)]]);
        g.beginPath();g.moveTo(l.x-u*0.4,l.y);g.lineTo(l.x+u*0.4,l.y);g.lineTo(ex+sp,ey);g.lineTo(ex-sp,ey);g.closePath();g.fill();
      });
      glints.forEach(function(k){
        var f=glintAlpha(k.kind,t,k.seed,L.dip);
        glow(g,k.x,k.y,k.r*(k.kind==="flame"?2.4:3)*(0.9+0.1*f),k.c,(k.kind==="fairy"?0.3:0.22)*f*a);
      });
      if(L.flash>0){
        flashRects.forEach(function(r){g.fillStyle="rgba(190,205,255,"+(L.flash*0.55).toFixed(3)+")";g.fillRect(r.x,r.y,r.w,r.h)});
        g.fillStyle="rgba(170,185,255,"+(L.flash*0.2).toFixed(3)+")";g.fillRect(-m,-m,w+2*m,h+2*m);
      }
      g.globalCompositeOperation="source-over";
      steams.forEach(function(s){steam(g,s[0],s[1],s[2],t,0.8*a)});
      if(dust.length)dustDraw(g,dust,dustArea,dt,t,u*10,motion,mood.dust,0.5*a);
      if(petalsBack.length)petalsDraw(g,petalsBack,{x:-m,y:-m,w:w+2*m,h:R.cover+m},dt,t,u*1.6,motion,"0.8");
    },
    inside:function(){},
    fore:function(g,t,dt,L){
      if(petalsNear.length)petalsDraw(g,petalsNear,{x:-m,y:-m,w:w+2*m,h:h+m},dt,t,u*2.4,b.motion,"0.9");
      vignette(g,R,mood.vig);
      if(L.flash>0){g.fillStyle="rgba(200,210,255,"+(L.flash*0.1).toFixed(3)+")";g.fillRect(0,0,w,h)}
    }};
}

var ROOMS={};
NAMES.forEach(function(n){if(n!=="plain")ROOMS[n]=function(R){return plateRoom(n,R,null,null,0)}});

ROOMS.plain=function(R){
  var w=R.w,h=R.h;
  var far=Box(R),wall=Box(R),g=wall.g;
  if(!R.transparent){g.fillStyle=rad(g,w/2,h*0.42,0,Math.hypot(w,h)*0.6,[[0,"#23252d"],[1,"#0c0d10"]]);g.fillRect(-R.m,-R.m,w+2*R.m,h+2*R.m)}
  return {soft:true,far:far.c,wall:wall.c,front:null,outside:function(){},inside:function(){},fore:function(){}};
};

function mount(stage,o){
  o=o||{};
  var reduce=!!o.reduce,coarse=!!o.coarse,transparent=!!o.transparent;
  var back=document.createElement("canvas"),front=document.createElement("canvas");
  back.id="scene-back";front.id="scene-front";back.className=front.className="scene-layer";
  back.setAttribute("aria-hidden","true");front.setAttribute("aria-hidden","true");
  stage.insertBefore(back,stage.firstChild);
  var fxc=stage.querySelector("#fx");stage.insertBefore(front,fxc&&fxc.parentNode===stage?fxc:null);
  var bg=back.getContext("2d"),fg=front.getContext("2d");
  var st={name:resolve(o.pin)||resolve(o.start)||"goth",pin:resolve(o.pin),tr:null,rooms:{},geo:null,last:-1e9,lastNow:0,storm:{},rng:seeded(o.seed!=null?o.seed:(Date.now()&0xffff)),drawn:0,errors:[],clock:0,
    cfg:null,cfgState:o.plates?"loading":"off",plates:{},born:{},gaveUp:Date.now()+(o.patience!=null?o.patience:6000)};
  var feed=o.plates||null;
  var L={flash:0,dip:1};

  function geometry(cw,ch,F,W,H,line,bufQ){
    var s=o.quality!=null?o.quality:coarse?0.6:0.8;
    var w=Math.max(1,Math.round(cw*s)),h=Math.max(1,Math.round(ch*s)),k=w/cw;
    var her={x:F.x*k,y:F.y*k,w:W*F.k*k,h:(F.cut||line)*F.k*k};her.top=her.y+H*0.02*F.k*k;
    var b=budget({coarse:coarse,reduce:reduce,w:w/Math.max(0.5,bufQ||1),h:h/Math.max(0.5,bufQ||1)});
    return {w:w,h:h,k:k,m:Math.round(Math.max(w,h)*0.03),cover:F.cover*k,coverH:F.coverH*k,her:her,tall:h>w*1.05,u:Math.max(2,Math.min(w,h)*0.012),b:b,transparent:transparent};
  }

  function room(name){
    if(st.rooms[name])return st.rooms[name];
    var R={};for(var key in st.geo)R[key]=st.geo[key];
    R.rnd=seeded(hash(name)^0x5bd1e995);
    var made;
    wantPlate(name);
    var plate=held(name);
    if(plate&&st.born[name]==null)st.born[name]=st.clock;
    try{made=plate?plateRoom(name,R,plate.spec,plate,st.born[name]):ROOMS[name](R)}catch(e){st.errors.push(name+": "+(e&&e.message||e));made=ROOMS.plain(R)}
    made.name=name;st.rooms[name]=made;return made;
  }

  function sideOf(name){var c=st.cfg&&st.cfg[name];return c?c[st.geo&&st.geo.tall?"tall":"wide"]||c[st.geo&&st.geo.tall?"wide":"tall"]:null}

  function held(name){
    var c=st.cfg&&st.cfg[name];if(!c)return null;
    var first=st.geo&&st.geo.tall?"tall":"wide",order=[c[first],c[first==="tall"?"wide":"tall"]];
    for(var i=0;i<order.length;i++){var r=order[i]&&st.plates[order[i].file];if(r&&r.state==="ok")return r}
    return null;
  }

  function wantPlate(name){
    if(!feed||name==="plain"||!st.geo||st.cfgState!=="ok")return;
    var spec=sideOf(name);if(!spec)return;
    var rec=st.plates[spec.file];if(rec)return;
    rec=st.plates[spec.file]={state:"loading",img:null,spec:spec};
    feed.image(spec.file).then(function(img){
      if(!img||!(img.width>0&&img.height>0))throw new Error("empty plate");
      rec.img=img;rec.state="ok";st.born[name]=null;st.rooms[name]=null;st.last=-1e9;
    }).catch(function(e){rec.state="bad";st.errors.push("plate "+spec.file+": "+String(e&&e.message||e).slice(0,100))});
  }

  function pending(name){
    if(!feed||name==="plain")return false;
    if(st.cfgState==="loading")return true;
    var spec=sideOf(name),rec=spec&&st.plates[spec.file];
    return !!spec&&(!rec||rec.state==="loading");
  }

  function ready(now){
    if(!feed)return true;
    if(Date.now()>st.gaveUp)return true;
    return !pending(st.name);
  }

  if(feed)feed.json("scenes.json").then(function(j){
    st.cfg=cleanPlates(j);st.cfgState=Object.keys(st.cfg).length?"ok":"bad";
    if(st.cfgState==="ok"){wantPlate(st.name);st.rooms={};st.last=-1e9}
  }).catch(function(e){st.cfgState="bad";st.errors.push("scenes.json: "+String(e&&e.message||e).slice(0,100))});

  function resize(cw,ch,F,W,H,line,bufQ){
    st.geo=geometry(cw,ch,F,W,H,line,bufQ);
    back.width=front.width=st.geo.w;back.height=front.height=st.geo.h;
    st.rooms={};st.last=-1e9;
    wantPlate(st.name);
  }

  function set(ev,now){
    var c=clean(ev);if(!c)return false;
    if(st.pin)return false;
    if(c.scene===st.name&&!st.tr)return false;
    now=now==null?performance.now():now;
    var from=st.tr&&!mixAt(st.tr,now).done?st.tr.to:st.name;
    var ms=reduce?Math.min(c.ms,400):c.ms;
    st.tr=ms>0?{from:from,to:c.scene,kind:reduce?"fade":c.transition,start:now,ms:ms}:null;
    st.name=c.scene;st.last=-1e9;
    wantPlate(c.scene);
    return true;
  }

  function shift(f,now,depth){
    if(reduce||!f)return [0,0];
    var m=st.geo.m,lx=(f.look?f.look[0]:0)*0.55+(f.tilt||0)*3+Math.sin(now*0.00007)*0.15,ly=(f.look?f.look[1]:0)*0.3+(f.bob||0)*6;
    return [clamp(lx,-1,1)*m*depth,depth>0?clamp(ly,-1,1)*m*0.5*depth:0];
  }

  function layer(g,c,s){if(c)g.drawImage(c,-st.geo.m+s[0],-st.geo.m+s[1])}

  function paintBack(g,r,now,dt,f){
    var d=r.depth,far=shift(f,now,d||1),mid=shift(f,now,d||0.45);
    g.save();g.translate(far[0],far[1]);layer(g,r.far,[0,0]);r.outside(g,now,dt,L);g.restore();
    g.save();g.translate(mid[0],mid[1]);layer(g,r.wall,[0,0]);r.inside(g,now,dt,L);g.restore();
  }
  function paintFront(g,r,now,dt,f){
    var near=shift(f,now,-0.3);
    g.save();g.translate(near[0],near[1]);layer(g,r.front,[0,0]);g.restore();
    g.save();r.fore(g,now,dt,L);g.restore();
  }

  function draw(now,f){
    if(!st.geo)return false;
    if(!st.forced&&typeof document!=="undefined"&&document.hidden)return false;
    var every=1000/st.geo.b.fps;
    if(now-st.last<every-1&&!st.tr)return false;
    var dt=clamp(now-(st.lastNow||now),0,100);st.lastNow=now;st.last=now;st.clock=now;
    var r=room(st.name);
    var mix=mixAt(st.tr,now);if(mix.done)st.tr=null;
    var old=mix.from?room(mix.from):null;
    var shown=mix.to||(mix.from?null:st.name);
    L=(r.stormy||(old&&old.stormy))?storm(st.storm,now,st.rng,reduce||!st.geo.b.motion):{flash:0,dip:1};
    var w=st.geo.w,h=st.geo.h;
    try{
      bg.setTransform(1,0,0,1,0,0);bg.globalAlpha=1;bg.clearRect(0,0,w,h);
      fg.setTransform(1,0,0,1,0,0);fg.globalAlpha=1;fg.clearRect(0,0,w,h);
      if(old){paintBack(bg,old,now,dt,f);paintFront(fg,old,now,dt,f)}
      if(shown){bg.globalAlpha=old?mix.b:1;fg.globalAlpha=old?mix.b:1;
        if(old){var tb=tmp(w,h);tb.g.clearRect(0,0,w,h);paintBack(tb.g,r,now,dt,f);bg.drawImage(tb.c,0,0);tb.g.clearRect(0,0,w,h);paintFront(tb.g,r,now,dt,f);fg.drawImage(tb.c,0,0)}
        else{paintBack(bg,r,now,dt,f);paintFront(fg,r,now,dt,f)}
        bg.globalAlpha=fg.globalAlpha=1}
      if(mix.black>0){fg.fillStyle="rgba(0,0,0,"+mix.black.toFixed(3)+")";fg.fillRect(0,0,w,h)}
      st.drawn++;
    }catch(e){st.errors.push(String(e&&e.message||e).slice(0,160));if(st.errors.length>20)st.errors.shift()}
    return true;
  }

  var scratch=null;
  function tmp(w,h){if(!scratch||scratch.c.width!==w||scratch.c.height!==h){var c=canvas(w,h);scratch={c:c,g:c.getContext("2d")}}scratch.g.setTransform(1,0,0,1,0,0);scratch.g.globalAlpha=1;return scratch}

  function soft(){return true}

  function check(){
    var out=[];if(!st.geo){out.push("scene: not sized yet");return out}
    st.forced=true;
    var keep=st.name,keepTr=st.tr,w=st.geo.w,h=st.geo.h,y=Math.min(h-1,Math.round(st.geo.cover+2));
    NAMES.forEach(function(n){
      st.name=n;st.tr=null;st.last=-1e9;
      var t0=performance.now();draw(t0,null);var ms=performance.now()-t0;
      var px=fg.getImageData(0,y,w,1).data,gaps=0;for(var i=3;i<px.length;i+=4)if(px[i]<250)gaps++;
      var bp=bg.getImageData(0,Math.round(h*0.3),w,1).data,lit=0;for(i=3;i<bp.length;i+=4)if(bp[i]>0)lit++;
      var r=st.rooms[n];
      var ok=r.soft?true:gaps===0;
      out.push((ok?"ok    ":"FAIL  ")+"scene "+n+": "+(r.soft?"soft fade, no cover":"cover "+(gaps?gaps+" see-through px at the cut line":"solid at the cut line"))+", back "+(transparent&&n==="plain"?"transparent":Math.round(lit/(bp.length/4)*100)+"% drawn")+", "+ms.toFixed(1)+" ms");
    });
    st.name=keep;st.tr=keepTr;st.last=-1e9;st.forced=false;
    if(st.errors.length)out.push("FAIL  scene errors: "+st.errors.slice(-3).join("; "));
    return out;
  }

  return {set:set,resize:resize,draw:draw,soft:soft,check:check,ready:ready,
    get name(){return st.name},get pinned(){return st.pin},get geo(){return st.geo},get errors(){return st.errors},
    info:function(){return {plates:Object.keys(st.plates).filter(function(k){return st.plates[k].state==='ok'}),cfg:st.cfgState,scene:st.name,pin:st.pin,size:st.geo?[st.geo.w,st.geo.h]:null,drawn:st.drawn,fps:st.geo?st.geo.b.fps:0,reduce:reduce,coarse:coarse,errors:st.errors.slice()}}};
}

function loader(parent,o){
  o=o||{};
  var box=document.createElement("div");box.id="loader";box.setAttribute("role","status");box.setAttribute("aria-live","polite");
  var win=document.createElement("div");win.className="ld-win";
  win.innerHTML='<div class="ld-top">cinder</div><svg viewBox="0 0 160 90" aria-hidden="true"><g class="ld-rain"><path d="M14 0v9M38 0v7M57 0v10M121 0v8M143 0v10M102 0v6"/><path d="M26 0v8M74 0v6M133 0v7"/></g><g class="ld-her"><path d="M42 90C42 64 54 54 80 54s38 10 38 36z"/><path d="M52 60L49 35L69 53z"/><path d="M108 60L111 35L91 53z" class="ld-ear"/><ellipse class="ld-eye" cx="68" cy="71" rx="4" ry="3.6"/><ellipse class="ld-eye" cx="92" cy="71" rx="4" ry="3.6"/></g><path class="ld-sill" d="M0 88.5h160"/></svg>';
  var text=document.createElement("p");text.className="ld-text";text.textContent="finding my hoodie";
  var bar=document.createElement("div");bar.className="ld-bar";var fill=document.createElement("b");bar.appendChild(fill);
  var err=document.createElement("p");err.className="ld-err";err.hidden=true;
  var again=document.createElement("button");again.type="button";again.className="ld-again";again.textContent="Try again";again.hidden=true;
  again.addEventListener("click",function(){if(o.retry)o.retry();else location.reload()});
  [win,text,bar,err,again].forEach(function(e){box.appendChild(e)});
  (parent||document.body).appendChild(box);
  var shown=0,finished=false,slow=setTimeout(function(){if(!finished){err.hidden=false;err.textContent="still here, her server is being slow";again.hidden=false}},o.slowMs||25000);
  function step(label,frac){if(finished)return;if(label)text.textContent=label;if(frac!=null){shown=Math.max(shown,clamp(frac,0,1));fill.style.width=(shown*100).toFixed(1)+"%"}}
  return {step:step,
    fail:function(msg){if(finished)return;err.hidden=false;err.textContent=String(msg||"something broke");again.hidden=false;box.classList.add("bad")},
    ok:function(){err.hidden=true;again.hidden=true;box.classList.remove("bad")},
    done:function(){if(finished)return;finished=true;clearTimeout(slow);step(null,1);box.classList.add("gone");setTimeout(function(){if(box.parentNode)box.parentNode.removeChild(box)},700)},
    get finished(){return finished},el:box};
}

api.mount=mount;
api.loader=loader;
api.ROOMS=ROOMS;
}

if(typeof module!=="undefined"&&module.exports)module.exports=api;else root.CinderScene=api;
})(this);
