(function(root){
"use strict";
var KEY="cinder.avatar.";
var TAGS={laugh:"laugh",giggle:"happy",sigh:"sad",gasp:"surprised",hmm:"smug",aww:"happy"};
var SLIDERS=[["thinkTilt","thinking head tilt",0,3,0.1],["earRate","ear flick rate",0,3,0.1],["tailSpeed","tail sway speed",0,3,0.1],["tailAmp","tail sway amount",0,3,0.1],["hairAmp","hair bounce",0,3,0.1],
  ["breath","breathing",0,3,0.1],["tilt","head tilt",0,3,0.1],["blinkRate","blink rate",0,3,0.1],["lipGain","lipsync gain",0,3,0.05],["lipSmooth","lipsync smoothing",0,3,0.05],["follow","eye follow",0,2,0.05]];
var TOGGLES=[["regions","regions and polygons"],["masks","masks (red)"],["hud","HUD"],["verbose","verbose HUD"],["fpsgraph","fps graph"],["log","console log"],["wire","warp mesh"],["mirror","mirror"]];
var HELP="Tab menu, B blink, 1-8 emotions, Space say test, D HUD, R reset";

function store(k,v){try{if(v===undefined)return JSON.parse(localStorage.getItem(KEY+k)||"null");if(v===null)localStorage.removeItem(KEY+k);else localStorage.setItem(KEY+k,JSON.stringify(v))}catch(e){return null}}

function tagged(text){var m=/\[(laugh|giggle|sigh|gasp|hmm|aww)\w*\]/i.exec(text||"");return m?{emotion:TAGS[m[1].toLowerCase()],tag:m[1].toLowerCase()}:null}

function preset(p){
  if(!p)return null;
  if(p.charAt(0)==="{"){try{return JSON.parse(p)}catch(e){return null}}
  return (store("presets")||{})[p]||null;
}

function menu(app){
  var C=app.C,P=app.P,allowed=!P.transparent||P.menu;
  if(!allowed)return null;
  var start=JSON.parse(JSON.stringify(app.settings()));
  app.load(store("settings"));
  app.load(preset(P.preset));
  var box=document.createElement("aside");box.id="menu";box.hidden=!store("open");document.body.appendChild(box);
  var logBox=null,out=null,held={eyes:null,mouth:null};
  function el(tag,text,cls){var e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e}
  function btn(label,fn,cls){var b=el("button",label,cls);b.type="button";b.addEventListener("click",fn);return b}
  function row(){var r=el("div",null,"row");for(var i=0;i<arguments.length;i++)r.appendChild(arguments[i]);return r}
  function sec(title){var s=el("section");s.appendChild(el("h3",title));box.appendChild(s);return s}
  function save(){store("settings",app.settings())}
  function slider(label,min,max,stepv,get,set){
    var w=el("label",null,"slider"),i=el("input"),v=el("span",null,"val");i.type="range";i.min=min;i.max=max;i.step=stepv;i.value=get();v.textContent=(+get()).toFixed(2);
    i.addEventListener("input",function(){set(+i.value);v.textContent=(+i.value).toFixed(2);save()});
    w.appendChild(el("span",label));w.appendChild(i);w.appendChild(v);return w;
  }
  function toggle(label,get,set){var w=el("label",null,"check"),i=el("input");i.type="checkbox";i.checked=!!get();i.addEventListener("change",function(){set(i.checked);save()});w.appendChild(i);w.appendChild(el("span",label));return w}
  function pick(list,get,set){var s=el("select");list.forEach(function(v){var o=el("option",v);o.value=v;s.appendChild(o)});s.value=get();s.addEventListener("change",function(){set(s.value);save()});return s}
  function feed(ev){app.feed(ev)}
  function holdBtns(part,list){
    var r=el("div",null,"row");
    list.forEach(function(v){var b=btn(v,function(){held[part]=held[part]===v?null:v;app.hold(part,held[part]);paint()});b.dataset.part=part;b.dataset.v=v;r.appendChild(b)});
    r.appendChild(btn("release",function(){held[part]=null;app.hold(part,null);paint()}));return r;
  }
  function paint(){Array.prototype.forEach.call(box.querySelectorAll("button[data-part]"),function(b){b.classList.toggle("on",held[b.dataset.part]===b.dataset.v)})}
  var len={v:2.5},loud={v:0.8},speed={v:1},sayEmo={v:"neutral"};
  function sayTest(){app.say(len.v,loud.v,speed.v,sayEmo.v)}
  function copy(text){var done=function(){out.textContent="copied"};if(navigator.clipboard)navigator.clipboard.writeText(text).then(done,function(){out.textContent=text});else out.textContent=text}

  function build(){
    box.replaceChildren();
    var top=el("div",null,"top");top.appendChild(el("strong","Cinder avatar"));top.appendChild(btn("close",function(){show(false)}));box.appendChild(top);
    box.appendChild(el("p",HELP,"dim"));
    var s=sec("Emotions");var r=el("div",null,"row");
    Object.keys(C.FACES).forEach(function(e,i){r.appendChild(btn((i+1)+" "+e,function(){feed({type:"emotion",emotion:e,ms:4000})}))});s.appendChild(r);
    s=sec("Mood");r=el("div",null,"row");Object.keys(C.MOODS).forEach(function(m){r.appendChild(btn(m,function(){feed({type:"mood",mood:m})}))});s.appendChild(r);
    if(app.scened&&window.CinderScene){s=sec("Background (this page only)");r=el("div",null,"row");window.CinderScene.NAMES.forEach(function(n){r.appendChild(btn(n,function(){app.scene(n,"fade")}))});r.appendChild(btn("dip",function(){var N=window.CinderScene.NAMES,i=(N.indexOf(app.info().scene.scene)+1)%N.length;app.scene(N[i],"dip")}));s.appendChild(r)}
    s=sec("Mouth (hold)");s.appendChild(holdBtns("mouth",C.VISEMES));
    s=sec("Eyes (hold)");s.appendChild(holdBtns("eyes",C.EYES));
    s.appendChild(row(btn("blink",function(){app.blink("normal")}),btn("double blink",function(){app.blink("double")}),btn("slow blink",function(){app.blink("slow")})));
    s=sec("Talk");
    s.appendChild(slider("length s",0.5,10,0.1,function(){return len.v},function(v){len.v=v}));
    s.appendChild(slider("loudness",0,1,0.05,function(){return loud.v},function(v){loud.v=v}));
    s.appendChild(slider("speed",0.3,3,0.05,function(){return speed.v},function(v){speed.v=v}));
    s.appendChild(row(pick(Object.keys(C.FACES),function(){return sayEmo.v},function(v){sayEmo.v=v}),btn("say test (Space)",sayTest,"go")));
    var txt=el("input");txt.type="text";txt.placeholder="hey chat [laugh] this is fake";txt.maxLength=300;
    s.appendChild(row(txt,btn("fake speak",function(){var t=txt.value||"hey chat [laugh] this is fake",f=tagged(t),n=Date.now(),ev={type:"speak",t:n,start_ms:n,text_len:t.length,emotion:f?f.emotion:"neutral",env:C.sayEnv(Math.max(0.6,t.replace(/\[\w+\]/g,"").length*0.065),0.8,1)};if(f)ev.tag=f.tag;feed(ev)})));
    s=sec("States");var who=el("input");who.type="text";who.value="ned";who.maxLength=32;
    s.appendChild(row(who,btn("listening",function(){feed({type:"listening",who:who.value})}),btn("thinking",function(){feed({type:"thinking"})}),btn("idle",function(){feed({type:"idle"})})));
    s=sec("Emotes");r=el("div",null,"row");[["heart","heart"],["sweat","sweat"],["sparkle","spark"],["anger","anger"]].forEach(function(p){r.appendChild(btn(p[0],function(){feed({type:"emote",kind:p[1]})}))});
    var emo=el("input");emo.type="text";emo.value="🔥";emo.maxLength=8;r.appendChild(emo);r.appendChild(btn("react",function(){feed({type:"react",emoji:emo.value})}));s.appendChild(r);
    s=sec("Motion");
    SLIDERS.forEach(function(d){s.appendChild(slider(d[1],d[2],d[3],d[4],function(){return app.state.cfg[d[0]]},function(v){app.set(d[0],v)}))});
    s.appendChild(row(toggle("pause idle motion",function(){return app.state.cfg.nomotion},function(v){app.set("nomotion",v)}),toggle("no blinking",function(){return app.state.cfg.noblink},function(v){app.set("noblink",v)})));
    s=sec("View");
    s.appendChild(slider("fps cap",5,120,1,function(){return app.view.fps},function(v){app.set("fps",v)}));
    s.appendChild(slider("scale",0.2,3,0.05,function(){return app.view.scale},function(v){app.set("scale",v)}));
    var col=el("input");col.type="color";col.value=app.view.bg;col.addEventListener("input",function(){app.set("bg",col.value);save()});
    s.appendChild(row(el("span","background"),pick(["color","checker","transparent"],function(){return app.view.bgMode},function(v){app.set("bgMode",v)}),col));
    s.appendChild(row(el("span","render"),pick(["webgl2","canvas2d"],function(){return app.view.render},function(v){app.set("render",v)})));
    s=sec("Debug");r=el("div",null,"grid");
    TOGGLES.forEach(function(t){r.appendChild(toggle(t[1],function(){return app.view[t[0]]},function(v){app.set(t[0],v)}))});
    r.appendChild(toggle("freeze frame",function(){return app.view.freeze},function(v){app.set("freeze",v)}));s.appendChild(r);
    s.appendChild(row(btn("step frame",function(){app.step()}),btn("self test",function(){out.textContent=app.selftest().join("\n")}),btn("copy debug info",function(){copy(JSON.stringify(app.info(),null,1))})));
    out=el("pre",null,"out");s.appendChild(out);
    s=sec("Events");logBox=el("pre",null,"log");s.appendChild(logBox);drawLog();
    var sim=el("textarea");sim.rows=3;sim.value='{"type":"speak","emotion":"happy","env":[0.2,0.8,0.5,0.9,0.3,0.7,0.1],"tag":"aww"}';
    s.appendChild(sim);s.appendChild(row(btn("simulate event",function(){try{var ev=JSON.parse(sim.value);if(ev.type==="speak"&&ev.t==null){ev.t=ev.start_ms=Date.now()}feed(ev)}catch(e){out.textContent="bad json: "+e.message}})));
    s=sec("Settings");
    var name=el("input");name.type="text";name.placeholder="preset name";name.maxLength=40;
    var list=el("select");Object.keys(store("presets")||{}).forEach(function(k){var o=el("option",k);o.value=k;list.appendChild(o)});
    s.appendChild(row(name,btn("save preset",function(){var all=store("presets")||{};all[name.value||"default"]=app.settings();store("presets",all);build()})));
    s.appendChild(row(list,btn("load",function(){app.load(preset(list.value));save();build()}),btn("delete",function(){var all=store("presets")||{};delete all[list.value];store("presets",all);build()})));
    var io=el("textarea");io.rows=3;io.placeholder="settings JSON";
    s.appendChild(io);s.appendChild(row(btn("export",function(){io.value=JSON.stringify(app.settings())}),btn("import",function(){try{app.load(JSON.parse(io.value));save();build()}catch(e){out.textContent="bad json: "+e.message}}),btn("reset all (R)",reset,"danger")));
    s.appendChild(el("p","Links: ?preset=name or ?preset={json}, ?debug=1|2 ?mask=1 ?poly=1 ?fpsgraph=1 ?log=1 ?seed=N ?noblink=1 ?nomotion=1 ?selftest=1 ?menu=1","dim"));
    paint();
  }
  function drawLog(){if(!logBox||box.hidden)return;logBox.textContent=app.events.slice(-30).reverse().map(function(e){var ev=JSON.stringify(e.ev);return new Date(e.at).toLocaleTimeString()+" "+e.src+" "+(ev.length>160?ev.slice(0,160)+"...":ev)}).join("\n")}
  function reset(){app.reset();held={eyes:null,mouth:null};app.load(start);store("settings",null);build()}
  function show(on){box.hidden=!on;store("open",on);if(on){build()}}
  app.on(function(){drawLog()});
  document.addEventListener("keydown",function(e){
    if(e.key==="Tab"){e.preventDefault();show(box.hidden);return}
    var t=e.target&&e.target.tagName;if(t==="INPUT"||t==="TEXTAREA"||t==="SELECT"||e.ctrlKey||e.metaKey||e.altKey)return;
    var n="12345678".indexOf(e.key);
    if(n>=0){feed({type:"emotion",emotion:Object.keys(C.FACES)[n],ms:4000})}
    else if(e.key==="b"||e.key==="B")app.blink("normal");
    else if(e.key===" "){e.preventDefault();sayTest()}
    else if(e.key==="d"||e.key==="D"){app.set("hud",!app.view.hud);save();if(!box.hidden)build()}
    else if(e.key==="r"||e.key==="R")reset();
  });
  if(!box.hidden)build();
  return {show:show,build:build};
}

root.AvatarMenu=menu;
root.AvatarMenuParts={tagged:tagged,preset:preset};
})(this);
