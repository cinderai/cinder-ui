(function(root){
"use strict";
var FACES={
  neutral:{eyes:"open",mouth:"closed",blush:0,tilt:0,ears:0},
  happy:{eyes:"happy",mouth:"smile",blush:0.45,tilt:0.035,ears:0.3},
  smug:{eyes:"half",mouth:"smile",blush:0.15,tilt:-0.05,ears:-0.15},
  sad:{eyes:"sad",mouth:"sad",blush:0,tilt:0.045,ears:-0.85},
  surprised:{eyes:"wide",mouth:"o",blush:0.2,tilt:0,ears:0.9},
  laugh:{eyes:"happy",mouth:"laugh",blush:0.6,tilt:0.07,ears:0.5},
  sleepy:{eyes:"half",mouth:"closed",blush:0,tilt:0.06,ears:-0.5},
  annoyed:{eyes:"half",mouth:"sad",blush:0,tilt:-0.03,ears:-0.6}
};
var MOODS={hyper:"happy",smug:"smug",sleepy:"sleepy",sassy:"smug",curious:"neutral",chaotic:"happy",soft:"happy"};
var MOOD_PEP={hyper:1.7,chaotic:1.5,sassy:1.1,curious:1.1,smug:0.9,soft:1,sleepy:0.45};
var MOOD_FX={sleepy:{tilt:0.05,perk:-0.35},hyper:{perk:0.4,bounce:1},smug:{tilt:-0.04},sassy:{tilt:-0.06,perk:-0.1},curious:{tilt:0.08,perk:0.5},chaotic:{perk:0.3,bounce:0.6,jitter:1},soft:{blush:0.3,perk:-0.1}};
var FACE_PEP={laugh:1.8,happy:1.3,surprised:1.4,annoyed:1.2,sad:0.6,sleepy:0.5};
var TAG_FX={aww:"heart",giggle:"heart",laugh:"spark",gasp:"spark",sigh:"sweat"};
var FACE_FX={happy:"heart",laugh:"spark",surprised:"spark",sad:"sweat",annoyed:"sweat"};
var TAU=Math.PI*2;
var EMOTES=["heart","sweat","spark","anger"];
var VISEMES=["closed","a","i","o","e","smile","sad","laugh"];
var EYES=["open","half","closed","wide","happy","sad"];

function clamp(x,a,b){return x<a?a:x>b?b:x}
function smooth(a,b,x){if(!(b>a))return x>=a?1:0;var t=clamp((x-a)/(b-a),0,1);return t*t*(3-2*t)}
function hash(s){s=String(s||"");var h=2166136261;for(var i=0;i<s.length;i++){h^=s.charCodeAt(i);h=Math.imul(h,16777619)}return (h>>>0)/4294967295}
function ease(cur,want,dt,ms){return cur+(want-cur)*Math.min(1,dt/ms)}

function levelAt(env,start,now){
  if(!env||!env.length)return null;
  var i=(now-start)/20;
  if(i<0||i>=env.length)return null;
  var a=Math.floor(i),b=Math.min(a+1,env.length-1),f=i-a;
  return env[a]*(1-f)+env[b]*f;
}

function viseme(level,noise){
  if(level==null||level<0.08)return "closed";
  var v=level+((noise==null?0.5:noise)-0.5)*0.16;
  return v<0.22?"i":v<0.42?"e":v<0.66?"o":"a";
}

var BLINKS={normal:[["open",40],["half",50],["closed",70],["half",50],["open",40]],slow:[["half",120],["closed",260],["half",160],["open",60]]};
var GAP=900;
var DEF={thinkTilt:1,earRate:1,tailSpeed:1,tailAmp:1,hairAmp:1,breath:1,tilt:1,blinkRate:1,lipGain:1,lipSmooth:0,follow:1,noblink:false,nomotion:false};

function seeded(seed){var a=seed>>>0;return function(){a=a+0x6D2B79F5|0;var t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return ((t^t>>>14)>>>0)/4294967296}}

function startBlink(b,now,rng,kind){
  b.seq=BLINKS[kind==="slow"?"slow":"normal"].map(function(f){return [f[0],f[1]*(0.85+rng()*0.3)]});
  b.start=now;b.kind=kind;b.again=kind==="double";
}

function blinkStep(b,now,rng,sleepy,rate){
  if(!b.seq&&now>=b.next){startBlink(b,now,rng,b.queued||(sleepy?"slow":rng()<0.15?"double":"normal"));b.queued=null}
  if(!b.seq)return null;
  var t=now-b.start;
  for(var i=0;i<b.seq.length;i++){if(t<b.seq[i][1])return b.seq[i][0]==="open"?null:b.seq[i][0];t-=b.seq[i][1]}
  b.seq=null;b.last=now;
  if(b.again){b.again=false;b.queued="normal";b.next=now+80+rng()*80;return null}
  var gap=(sleepy?1300+rng()*2700:1800+rng()*4400)/(rate>0?rate:1);
  b.next=now+(rate>0?Math.max(GAP,gap):1e12);
  return null;
}

function blinkNow(s,kind,now,rng){startBlink(s.blink,now,rng||Math.random,kind==="slow"?"slow":kind==="double"?"double":"normal")}

function sayEnv(seconds,loud,speed,rng){
  rng=rng||Math.random;var n=Math.round(clamp(seconds,0.2,30)*50),out=[],ph=0,gate=1;
  for(var i=0;i<n;i++){
    ph+=clamp(speed,0.2,4)*TAU*4/50;
    if(i%17===0)gate=rng()<0.12?0:1;
    var v=Math.abs(Math.sin(ph))*(0.55+0.45*rng())*clamp(loud,0,1)*gate;
    out.push(Math.round(v*1000)/1000);
  }
  return out;
}

function sanity(px){
  var alpha=0,sum=0,bad=false;
  for(var i=0;i<px.length;i+=4){var a=px[i+3];if(a>0)alpha++;sum+=px[i]+px[i+1]+px[i+2];if(px[i]!==px[i]||a!==a)bad=true}
  var n=px.length/4;
  return {pixels:n,alpha:alpha,filled:n?alpha/n:0,sum:sum,nan:bad,ok:!bad&&alpha>0&&sum>0};
}

function fade(slot,want,dt,ms){
  if(want!==slot.cur){if(slot.mix>=0.5)slot.prev=slot.cur;slot.cur=want;slot.mix=0}
  slot.mix=Math.min(1,slot.mix+(ms>0?dt/ms:1));
  return slot;
}

function create(now,lag,cfg){
  var c={};for(var k in DEF)c[k]=DEF[k];if(cfg)for(k in cfg)if(k in DEF)c[k]=cfg[k];
  return {now:now,lag:lag||0,cfg:c,hold:{eyes:null,mouth:null},mood:null,base:"neutral",emotion:null,emoUntil:0,speak:null,thinkUntil:0,listen:0,listenUntil:0,
    blink:{next:now+1500,seq:null,start:-1,again:false,kind:null,queued:null,last:-1e9},vis:"closed",visAt:-1e9,lip:0,
    eyes:{cur:"open",prev:"open",mix:1},mouth:{cur:"closed",prev:"closed",mix:1},
    blush:0,tilt:0,look:[0,0],perk:0,flick:[-1e9,-1e9],nextFlick:now+2500,phase:0,particles:[],pull:[{a:0,v:0,hold:null},{a:0,v:0,hold:null},{a:0,v:0,hold:null}],relaxUntil:0};
}

function burst(s,kind,now,rng,n,text){
  for(var i=0;i<n;i++){
    s.particles.push({kind:kind,text:text||"",x:(rng()-0.5)*0.5,y:0,vx:(rng()-0.5)*0.14,vy:-(0.14+rng()*0.18),born:now+i*110,life:1300+rng()*700});
  }
  if(s.particles.length>40)s.particles.splice(0,s.particles.length-40);
}

function flickBoth(s,now){s.flick[0]=now;s.flick[1]=now+60}

function feel(s,emotion,now,until,rng,tag){
  if(FACES[emotion]&&emotion!=="neutral"){s.emotion=emotion;s.emoUntil=until}
  var fx=TAG_FX[tag]||FACE_FX[emotion];
  if(fx)burst(s,fx,now,rng,emotion==="laugh"?6:4);
  if(emotion==="surprised"||emotion==="laugh")flickBoth(s,now);
}

function apply(s,ev,now,rng){
  rng=rng||Math.random;
  if(!ev||typeof ev!=="object")return s;
  var t=ev.type;
  if(t==="mood"&&MOODS[ev.mood]){s.mood=ev.mood;s.base=MOODS[ev.mood]}
  else if(t==="speak"){
    var env=Array.isArray(ev.env)?ev.env.map(function(x){return clamp(+x||0,0,1)}):[];
    var gap=isFinite(+ev.start_ms)&&isFinite(+ev.t)?(+ev.start_ms)-(+ev.t):0;
    var start=now+clamp(gap,-120000,10000)+s.lag;
    s.speak={env:env,start:start};
    s.thinkUntil=0;s.listenUntil=0;
    feel(s,ev.emotion,now,start+env.length*20+1500,rng,ev.tag);
  }
  else if(t==="idle"){s.speak=null;s.thinkUntil=0}
  else if(t==="thinking"){s.thinkUntil=now+30000}
  else if(t==="listening"){s.listen=hash(ev.who)*2-1;s.listenUntil=now+4000}
  else if(t==="react"&&ev.emoji){burst(s,"emoji",now,rng,3,String(ev.emoji).slice(0,16))}
  else if(t==="emote"&&EMOTES.indexOf(ev.kind)>=0){burst(s,ev.kind,now,rng,4)}
  else if(t==="touch")touched(s,ev,now,rng);
  else if(t==="emotion"&&FACES[ev.emotion]){feel(s,ev.emotion,now,now+(+ev.ms||3500),rng,null);if(ev.emotion==="neutral"){s.emotion=null}}
  return s;
}

var PARTS=["ear_left","ear_right","tail","head","cheek_left","cheek_right","nose"];
var TOUCHES=["boop","pet","grab","tickle","pull"];
var PULL={ear_left:0,ear_right:1,tail:2};

function springStep(p,dt,max){
  if(!p)return;
  if(p.hold!=null){p.a=ease(p.a,clamp(p.hold,-max,max),dt,70);p.v=0;return}
  var t=Math.min(dt,50)/1000,acc=-70*p.a-5.5*p.v;
  p.v+=acc*t;p.a=clamp(p.a+p.v*t,-max,max);
  if(Math.abs(p.a)<1e-4&&Math.abs(p.v)<1e-3){p.a=0;p.v=0}
}

function hold(s,part,angle){var i=PULL[part];if(i==null||!s.pull)return;s.pull[i].hold=angle==null?null:angle}

function hitPart(atlas,regs,x,y){
  if(!atlas||!isFinite(x)||!isFinite(y))return null;
  var W=atlas.size?atlas.size[0]:1,H=atlas.size?atlas.size[1]:1,pad=W*0.02;
  if(regs){
    if(regs[0]&&(inside(regs[0].poly,x,y)||edgeDist(regs[0].poly,x,y)<pad))return "ear_left";
    if(regs[1]&&(inside(regs[1].poly,x,y)||edgeDist(regs[1].poly,x,y)<pad))return "ear_right";
    if(regs[2]&&(inside(regs[2].poly,x,y)||edgeDist(regs[2].poly,x,y)<pad))return "tail";
  }
  var er=(atlas.eyes||{}).rects,eyes=(atlas.eyes||{}).rect||(er&&er.left&&er.right?[Math.min(er.left[0],er.right[0]),Math.min(er.left[1],er.right[1]),Math.max(er.left[0]+er.left[2],er.right[0]+er.right[2])-Math.min(er.left[0],er.right[0]),Math.max(er.left[1]+er.left[3],er.right[1]+er.right[3])-Math.min(er.left[1],er.right[1])]:null),mouth=(atlas.mouth||{}).rect,blush=(atlas.blush||{}).rect;
  if(eyes&&mouth){
    var nx=mouth[0]+mouth[2]/2,ny=(eyes[1]+eyes[3]+mouth[1])/2;
    if(Math.hypot(x-nx,y-ny)<W*0.04)return "nose";
  }
  var cr=blush||(eyes&&mouth?[eyes[0],eyes[1]+eyes[3],eyes[2],mouth[1]-eyes[1]-eyes[3]+mouth[3]]:null);
  if(cr&&x>=cr[0]-pad&&x<=cr[0]+cr[2]+pad&&y>=cr[1]-pad&&y<=cr[1]+cr[3]+pad){
    var mid=cr[0]+cr[2]/2,gap=cr[2]*0.18;
    if(x<mid-gap)return "cheek_left";if(x>mid+gap)return "cheek_right";
  }
  if(eyes){
    var hx=eyes[0]+eyes[2]/2,top=eyes[1]+eyes[3]*0.2;
    if(y<top&&Math.abs(x-hx)<eyes[2]*0.85&&y>eyes[1]-H*0.33)return "head";
  }
  return null;
}

function classify(t){
  if(!t||PARTS.indexOf(t.part)<0)return null;
  if(t.taps>=4)return "tickle";
  if(PULL[t.part]!=null&&t.moved>12)return "grab";
  if(t.part==="head"&&t.moved>40)return "pet";
  if(t.moved>40)return null;
  return "boop";
}

function touched(s,ev,now,rng){
  var part=ev.part,kind=ev.kind,i=PULL[part];
  if(PARTS.indexOf(part)<0||TOUCHES.indexOf(kind)<0)return s;
  var a=isFinite(+ev.a)?clamp(+ev.a,-1,1):0;
  if(i!=null&&s.pull){var dir=a||(i===0?-1:1)*(rng()<0.5?1:-0.6);s.pull[i].v+=dir*(i===2?9:7);if(i<2)s.flick[i]=now}
  if(kind==="boop"){startBlink(s.blink,now,rng,"normal");flickBoth(s,now);feel(s,"surprised",now,now+900,rng,null);burst(s,"spark",now,rng,2)}
  else if(kind==="pet"){feel(s,"happy",now,now+2600,rng,null);s.relaxUntil=now+2600;burst(s,"heart",now,rng,3)}
  else if(kind==="tickle"){feel(s,"laugh",now,now+2000,rng,null)}
  else if(i!=null){feel(s,i===2?"surprised":"annoyed",now,now+1400,rng,null)}
  return s;
}

function emotionNow(s,now){return s.emotion&&now<s.emoUntil?s.emotion:s.base}

function frame(s,now,rng,mouse){
  rng=rng||Math.random;
  var c=s.cfg||DEF,still=!!c.nomotion;
  var dt=clamp(now-s.now,0,100);s.now=now;
  var emo=emotionNow(s,now),face=FACES[emo]||FACES.neutral;
  if(s.speak&&now>s.speak.start+s.speak.env.length*20+250)s.speak=null;
  var level=s.speak?levelAt(s.speak.env,s.speak.start,now):null;
  if(level!=null){var g=clamp(level*c.lipGain,0,1);s.lip=c.lipSmooth>0?ease(s.lip,g,dt,c.lipSmooth*200):g;level=s.lip}else s.lip=0;
  var talking=s.speak!=null;
  var thinking=now<s.thinkUntil&&!talking,listening=now<s.listenUntil&&!talking;
  var sleepy=emo==="sleepy"||s.mood==="sleepy"&&emo===s.base;
  var resting=!talking&&!thinking&&!listening&&!(s.emotion&&now<s.emoUntil);
  var mf=resting&&!still?MOOD_FX[s.mood]||{}:{};
  if(s.mood==="sleepy"&&resting&&!still){
    if(!s.nextYawn)s.nextYawn=now+15000+rng()*20000;
    if(now>=s.nextYawn){s.yawnAt=now;s.nextYawn=now+18000+rng()*24000}
    if(!s.nextZ)s.nextZ=now+3000;
    else if(now>=s.nextZ){s.nextZ=now+5000+rng()*5000;burst(s,"emoji",now,rng,1,"z")}
  }else{s.nextYawn=0;s.nextZ=0}
  var yawning=s.yawnAt!=null&&now-s.yawnAt<1800&&resting;
  var eyes=face.eyes;
  if(listening&&eyes==="half")eyes="open";
  var blink=null;
  if(s.hold.eyes)eyes=s.hold.eyes;
  else if(eyes!=="happy"&&(!c.noblink||s.blink.seq)){blink=blinkStep(s.blink,now,rng,sleepy,c.noblink?0:c.blinkRate);if(blink)eyes=blink}
  var mouth=face.mouth;
  if(level!=null){
    if(now-s.visAt>=70){s.vis=viseme(level,rng());s.visAt=now}
    mouth=s.vis;
    if(emo==="laugh"&&(mouth==="a"||mouth==="o"))mouth="laugh";
    else if(mouth==="closed"&&(emo==="happy"||emo==="laugh"||emo==="smug"))mouth="smile";
    else if(mouth==="closed"&&emo==="sad")mouth="sad";
  }else if(talking){mouth=emo==="happy"||emo==="laugh"?"smile":"closed"}
  if(yawning){mouth=now-s.yawnAt<1500?"o":mouth;if(!s.hold.eyes)eyes="closed"}
  if(s.hold.mouth)mouth=s.hold.mouth;
  s.eyes.prev=s.eyes.cur;s.eyes.cur=eyes;s.eyes.mix=1;
  fade(s.mouth,mouth,dt,s.hold.mouth?0:level!=null?55:160);
  s.blush=ease(s.blush,Math.max(face.blush,mf.blush||0),dt,300);
  var lx=0,ly=0;
  if(listening){lx=s.listen*0.8;ly=0.1}
  else if(thinking){lx=0.45;ly=-0.6}
  else if(mouse){lx=clamp(mouse[0],-1,1)*0.6*c.follow;ly=clamp(mouse[1],-1,1)*0.4*c.follow}
  if(still){lx=0;ly=0}
  s.look[0]=ease(s.look[0],lx,dt,220);s.look[1]=ease(s.look[1],ly,dt,220);
  s.tilt=ease(s.tilt,still?0:(face.tilt+(listening?s.listen*0.05:0)+(thinking?(0.17+0.04*Math.sin(now/650))*c.thinkTilt:0)+s.look[0]*0.03+(mf.tilt||0)+(yawning?0.05:0)+(mf.jitter?Math.sin(now/97)*Math.sin(now/41)*0.03:0))*c.tilt,dt,260);
  var pep=(MOOD_PEP[s.mood]||1)*(FACE_PEP[emo]||1)*(talking?1.15:1);
  s.phase+=still?0:dt/1000*0.55*pep*c.tailSpeed*TAU;
  var breath=still?0:Math.sin(now/1000*TAU*(sleepy?0.17:0.25))*c.breath;
  var lv=level||0;
  var bob=breath*0.004+(still?0:lv*0.006)+(mf.bounce?-Math.abs(Math.sin(now/1000*TAU*1.6))*0.006*mf.bounce:0);
  s.perk=ease(s.perk,still?0:face.ears+(listening?0.6:0)+(thinking?0.2:0)+(mf.perk||0)+(now<s.relaxUntil?-0.75:0),dt,200);
  if(now>=s.nextFlick){if(c.earRate>0&&!still)s.flick[rng()<0.5?0:1]=now;s.nextFlick=now+(2500+rng()*6500)/(c.earRate>0?c.earRate:1)}
  function flick(i){var p=(now-s.flick[i])/260;return p>=0&&p<=1?Math.sin(Math.PI*p)*0.3:0}
  var pl=s.pull||[];
  for(var pi=0;pi<pl.length;pi++)springStep(pl[pi],dt,pi===2?0.8:0.6);
  var ears=[-(s.perk*0.07+flick(0))+(pl[0]?pl[0].a:0),s.perk*0.07+flick(1)+(pl[1]?pl[1].a:0)];
  var tail=(still?0:Math.sin(s.phase)*0.15*(sleepy?0.6:1)*c.tailAmp)+(pl[2]?pl[2].a:0);
  var wave=still?0:0.07*Math.min(pep,1.8)*c.tailAmp;
  var hair=still?0:(Math.sin(now/1000*TAU*0.25-0.9)*0.012+lv*0.012*Math.sin(now/85))*c.hairAmp;
  var parts=[];
  s.particles=s.particles.filter(function(p){return now-p.born<p.life});
  s.particles.forEach(function(p){
    var age=(now-p.born)/1000;if(age<0)return;
    var k=age*1000/p.life;
    parts.push({kind:p.kind,text:p.text,x:p.x+p.vx*age,y:p.y+p.vy*age,a:k<0.15?k/0.15:1-smooth(0.6,1,k),k:k});
  });
  return {mood:s.mood,yawning:yawning,emotion:emo,eyes:s.eyes,mouth:s.mouth,blush:s.blush,tilt:s.tilt,bob:bob,breath:breath,look:[s.look[0],s.look[1]],
    ears:ears,tail:tail,wave:wave,phase:s.phase,hair:hair,level:lv,talking:talking,thinking:thinking,listening:listening,particles:parts,blink:blink};
}

function inside(poly,x,y){
  var c=false;
  for(var i=0,j=poly.length-1;i<poly.length;j=i++){
    var a=poly[i],b=poly[j];
    if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])c=!c;
  }
  return c;
}

function segDist(x,y,a,b){
  var dx=b[0]-a[0],dy=b[1]-a[1],l=dx*dx+dy*dy;
  var t=l?clamp(((x-a[0])*dx+(y-a[1])*dy)/l,0,1):0;
  var px=a[0]+t*dx-x,py=a[1]+t*dy-y;
  return Math.sqrt(px*px+py*py);
}

function edgeDist(poly,x,y){
  var d=Infinity;
  for(var i=0,j=poly.length-1;i<poly.length;j=i++)d=Math.min(d,segDist(x,y,poly[i],poly[j]));
  return d;
}

function regions(atlas){
  var out=[null,null,null,null];
  function add(i,r,bend){
    if(!r||!Array.isArray(r.poly)||r.poly.length<3||!Array.isArray(r.pivot))return;
    var len=1;r.poly.forEach(function(p){len=Math.max(len,Math.hypot(p[0]-r.pivot[0],p[1]-r.pivot[1]))});
    var ex=Array.isArray(r.exclude)&&r.exclude.length&&Array.isArray(r.exclude[0][0])?r.exclude:(Array.isArray(r.exclude)&&r.exclude.length>=3?[r.exclude]:[]);
    out[i]={poly:r.poly,pivot:r.pivot,bend:bend,len:len,seg:+r.segments||1,exclude:ex,fall:r.fall==null?null:+r.fall};
  }
  var e=atlas.ears||{};
  add(0,e.left,0);add(1,e.right,0);add(2,atlas.tail,1);add(3,atlas.hair,1);
  return out;
}

function weigh(x,y,regs,fall){
  var w=[0,0,0,0],t=[0,0,0,0],sum=0;
  for(var i=0;i<4;i++){
    var r=regs[i];if(!r)continue;
    var f=r.fall==null?fall:r.fall;
    var v=inside(r.poly,x,y)?1:1-smooth(0,f,edgeDist(r.poly,x,y));
    for(var q=0;q<r.exclude.length&&v>0;q++){
      var ex=r.exclude[q];
      v*=inside(ex,x,y)?0:smooth(0,3,edgeDist(ex,x,y));
    }
    w[i]=v;sum+=v;
    t[i]=clamp(Math.hypot(x-r.pivot[0],y-r.pivot[1])/r.len,0,1);
  }
  if(sum>1)for(var k=0;k<4;k++)w[k]/=sum;
  return {w:w,t:t};
}

function angles(f){return [f.ears[0],f.ears[1],f.tail,f.hair]}

function warp(x,y,info,regs,ang,wave,phase){
  var dx=0,dy=0;
  for(var i=0;i<4;i++){
    var r=regs[i],w=info.w[i];if(!r||!w)continue;
    var t=info.t[i],a=ang[i]*(r.bend?t:1);
    if(i===2)a+=wave*Math.sin(phase*1.7-t*r.seg)*t;
    var c=Math.cos(a),s=Math.sin(a),px=x-r.pivot[0],py=y-r.pivot[1];
    dx+=w*(px*c-py*s+r.pivot[0]-x);dy+=w*(px*s+py*c+r.pivot[1]-y);
  }
  return [x+dx,y+dy];
}

function eyeDraws(atlas,state){
  var e=atlas.eyes||{},r=e.rects||{},v=(e.states||{})[state];
  if(!v||!r.left||!r.right)return [];
  if(typeof v==="object")return [[v.left,r.left,"left"],[v.right,r.right,"right"]];
  if(e.split)return [[v,r.left,"left"],[v,r.right,"right"]];
  var x=Math.min(r.left[0],r.right[0]),y=Math.min(r.left[1],r.right[1]);
  return [[v,[x,y,Math.max(r.left[0]+r.left[2],r.right[0]+r.right[2])-x,Math.max(r.left[1]+r.left[3],r.right[1]+r.right[3])-y],"both"]];
}

function maskFor(sec,side){
  var m=sec&&sec.mask;
  if(typeof m==="string")return m;
  if(m&&typeof m==="object"&&side&&typeof m[side]==="string")return m[side];
  return null;
}

function fit(cw,ch,aw,ah,scale,sized){
  var k=sized?Math.min(cw/aw,ch/ah)*scale:scale;
  return {k:k,x:(cw-aw*k)/2,y:(ch-ah*k)/2};
}

function params(search){
  var q={};String(search||"").replace(/^\?/,"").split("&").forEach(function(p){if(!p)return;var i=p.indexOf("=");var k=decodeURIComponent(i<0?p:p.slice(0,i));q[k]=i<0?"":decodeURIComponent(p.slice(i+1).replace(/\+/g," "))});
  function num(k,d,a,b){var v=parseFloat(q[k]);return isFinite(v)?clamp(v,a,b):d}
  var bg=/^#[0-9a-fA-F]{6}$/.test(q.bg||"")?q.bg:"#1b1d23";
  return {transparent:q.transparent==="1",debug:q.debug==="1"||q.debug==="2",scale:num("scale",1,0.1,4),w:q.w?Math.round(num("w",0,16,4096)):0,h:q.h?Math.round(num("h",0,16,4096)):0,
    fps:num("fps",60,5,120),mirror:q.mirror==="1",bg:bg,lag:num("lag",150,-2000,3000),token:q.token||"",gl:q.gl!=="0",
    verbose:q.debug==="2",mask:q.mask==="1",poly:q.poly==="1",fpsgraph:q.fpsgraph==="1",log:q.log==="1",seed:q.seed!=null&&q.seed!==""?Math.floor(num("seed",0,0,4294967295)):null,
    noblink:q.noblink==="1",nomotion:q.nomotion==="1",selftest:q.selftest==="1",menu:q.menu==="1",preset:q.preset||""};
}

var OUTFIT_FILE=/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.png$/;
function outfitFile(atlas,name){
  if(!atlas||typeof name!=="string"||!/^[a-z]{3,16}$/.test(name))return null;
  var o=atlas.outfits;if(!o||typeof o!=="object")return null;
  var f=Object.prototype.hasOwnProperty.call(o,name)?o[name]:null;
  return typeof f==="string"&&OUTFIT_FILE.test(f)&&f.indexOf("..")<0?f:null;
}
var api={outfitFile:outfitFile,FACES:FACES,MOODS:MOODS,MOOD_FX:MOOD_FX,PARTS:PARTS,TOUCHES:TOUCHES,hitPart:hitPart,classify:classify,hold:hold,springStep:springStep,touched:touched,EMOTES:EMOTES,VISEMES:VISEMES,EYES:EYES,DEF:DEF,BLINKS:BLINKS,GAP:GAP,seeded:seeded,startBlink:startBlink,blinkNow:blinkNow,sayEnv:sayEnv,sanity:sanity,maskFor:maskFor,clamp:clamp,smooth:smooth,hash:hash,levelAt:levelAt,viseme:viseme,blinkStep:blinkStep,fade:fade,create:create,apply:apply,frame:frame,
  emotionNow:emotionNow,inside:inside,edgeDist:edgeDist,regions:regions,weigh:weigh,warp:warp,angles:angles,eyeDraws:eyeDraws,fit:fit,params:params};
if(typeof module!=="undefined"&&module.exports)module.exports=api;else root.AvatarCore=api;
})(this);
