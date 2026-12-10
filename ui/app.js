var TrainGraphs=(function(){
"use strict";
var DAYS=["Mon","Tue","Wed","Thu","Fri","Sat","Sun"];
var MONTHS=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
var STOPS=[[28,32,41],[96,56,140],[255,138,61]];
var OUTCOME={promoted:"#3ecf8e",rejected:"#ff6b6b",aborted:"#f5b84b",failed:"#c46bff",skipped:"#8a91a2"};
function clamp(x,a,b){return x<a?a:x>b?b:x}
function pad2(n){return n<10?"0"+n:String(n)}
function hourText(h){return pad2(h)+":00"}
function mix(a,b,t){return [Math.round(a[0]+(b[0]-a[0])*t),Math.round(a[1]+(b[1]-a[1])*t),Math.round(a[2]+(b[2]-a[2])*t)]}
function heatColor(v,max){
  var t=max>0?clamp(Math.sqrt(Math.max(0,v)/max),0,1):0;
  var c=t<0.5?mix(STOPS[0],STOPS[1],t*2):mix(STOPS[1],STOPS[2],(t-0.5)*2);
  return "rgb("+c[0]+","+c[1]+","+c[2]+")";
}
function peak(heat){var m=0;heat.forEach(function(row){row.forEach(function(v){if(v>m)m=v})});return m}
function inWindow(w,d,h){
  if(!w)return false;
  var at=d*24+h;
  for(var s=0;s<7;s++){
    if(!w.days[s])continue;
    var gap=((at-(s*24+w.start))%168+168)%168;
    if(gap<w.hours)return true;
  }
  return false;
}
function hourIn(w,h){return !!w&&((h-w.start)%24+24)%24<w.hours}
function heatCells(heat,quiet,busy,now){
  var max=peak(heat),out=[];
  for(var d=0;d<7;d++)for(var h=0;h<24;h++){
    var v=heat[d][h];
    out.push({d:d,h:h,v:v,fill:heatColor(v,max),quiet:inWindow(quiet,d,h),busy:inWindow(busy,d,h),now:!!now&&now.dow===d&&now.hour===h});
  }
  return out;
}
function edges(cells,key,size){
  var on={};
  cells.forEach(function(c){if(c[key])on[c.d+","+c.h]=true});
  var out=[];
  cells.forEach(function(c){
    if(!c[key])return;
    var x=c.h*size,y=c.d*size;
    if(!on[(c.d-1)+","+c.h])out.push([x,y,x+size,y]);
    if(!on[(c.d+1)+","+c.h])out.push([x,y+size,x+size,y+size]);
    if(!on[c.d+","+(c.h-1)])out.push([x,y,x,y+size]);
    if(!on[c.d+","+(c.h+1)])out.push([x+size,y,x+size,y+size]);
  });
  return out;
}
function hourBars(profile,w,width,height){
  var max=0;profile.forEach(function(v){if(v>max)max=v});
  var slot=width/24,out=[];
  profile.forEach(function(v,h){
    var bh=max>0?v/max*height:0;
    out.push({hour:h,x:h*slot+slot*0.12,w:slot*0.76,y:height-bh,h:bh,shaded:hourIn(w,h),value:v});
  });
  return out;
}
function dayLabel(from,i){
  var p=String(from).split("-");
  var t=new Date(Date.UTC(+p[0],+p[1]-1,+p[2]+i));
  return MONTHS[t.getUTCMonth()]+" "+t.getUTCDate();
}
function dayBars(daily,runs,width,height){
  var max=0;daily.forEach(function(v){if(v>max)max=v});
  var n=daily.length||1,slot=width/n,out={bars:[],marks:[],max:max};
  daily.forEach(function(v,i){
    var bh=max>0?v/max*height:0;
    out.bars.push({i:i,x:i*slot+slot*0.12,w:slot*0.76,y:height-bh,h:bh,value:v});
  });
  (runs||[]).forEach(function(r){
    if(r.day==null||r.day<0||r.day>=n)return;
    out.marks.push({x:(r.day+0.5)*slot,outcome:r.outcome,color:OUTCOME[r.outcome]||OUTCOME.failed,ts:r.ts});
  });
  return out;
}
function confidence(weeks,learning){
  var w=weeks||0;
  return {text:learning?"still learning":"learned",kind:learning?"warn":"ok",pct:Math.round(clamp(w/4,0,1)*100)};
}
function dayName(d){return DAYS[d]}
return {heatColor:heatColor,peak:peak,inWindow:inWindow,hourIn:hourIn,heatCells:heatCells,edges:edges,hourBars:hourBars,dayLabel:dayLabel,dayBars:dayBars,confidence:confidence,hourText:hourText,dayName:dayName,OUTCOME:OUTCOME,DAYS:DAYS};
})();
if(typeof module!=="undefined")module.exports=TrainGraphs;
(function(){
"use strict";
var base=document.body.dataset.base||"";
var csrf=document.body.dataset.csrf||"";
var TABS=[["overview","Overview"],["chat","Chat"],["voice","Voice"],["profile","Profile"],["images","Images"],["favorites","Favorites"],["memory","Memory"],["persona","Persona"],["tools","Tools"],["logs","Logs"],["server","Server"],["training","Training"],["avatar","Avatar"]];
var EVERY={overview:5000,chat:4000,voice:2000,profile:20000,images:15000,favorites:0,memory:0,persona:0,tools:5000,logs:3000,server:10000,training:3000,avatar:10000};
var COLORS={answered:"#3ecf8e",quiet:"#6aa8ff",skipped:"#8a91a2",ignored:"#3a4150",failed:"#ff6b6b"};
var LAT=[["cut","#8a91a2"],["whisper","#6aa8ff"],["brain","#ff8a3d"],["tts","#3ecf8e"]];
var SVG="http://www.w3.org/2000/svg";
var current=null,timer=null,busy=false,loaded={};

function $(id){return document.getElementById(id)}
function el(tag,text,cls){var e=document.createElement(tag);if(text!=null)e.textContent=String(text);if(cls)e.className=cls;return e}
function svg(tag,attrs,text){var e=document.createElementNS(SVG,tag);for(var k in attrs)e.setAttribute(k,attrs[k]);if(text!=null)e.textContent=text;return e}
function ago(ts){if(!ts)return "never";var s=Math.round(Date.now()/1000-ts);var f=s<0;s=Math.abs(s);var t=s<60?s+"s":s<3600?Math.round(s/60)+"m":s<86400?(s/3600).toFixed(1)+"h":(s/86400).toFixed(1)+"d";return f?"in "+t:t+" ago"}
function dur(s){if(s==null)return "?";s=Math.round(s);var d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);return (d?d+"d ":"")+(h||d?h+"h ":"")+m+"m"}
function clock(ts){return ts?new Date(ts*1000).toLocaleTimeString([],{hour:"2-digit",minute:"2-digit",second:"2-digit"}):"-"}
function day(ts){return ts?new Date(ts*1000).toLocaleString([],{month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"}):"-"}
function gb(mb){return mb==null?"?":(mb/1024).toFixed(1)+" GB"}
function bytes(x){if(x==null)return "?";if(x<1024)return x+" B";if(x<1048576)return (x/1024).toFixed(0)+" KB";return (x/1048576).toFixed(1)+" MB"}
function pill(text,kind){return el("span",text,"pill "+(kind||""))}
function yes(v,a,b){return v?pill(a||"yes","ok"):pill(b||"no","bad")}
function fill(id,rows){var d=$(id);d.replaceChildren();rows.forEach(function(r){d.appendChild(el("dt",r[0]));var dd=el("dd");if(r[1]instanceof Node)dd.appendChild(r[1]);else dd.textContent=r[1]==null||r[1]===""?"-":String(r[1]);d.appendChild(dd)})}
function table(id,head,rows,nums){var t=$(id);t.replaceChildren();var tr=el("tr");head.forEach(function(h,i){tr.appendChild(el("th",h,nums&&nums.indexOf(i)>=0?"num":""))});t.appendChild(tr);if(!rows.length){var r=el("tr");var c=el("td","nothing yet","dim");c.colSpan=head.length;r.appendChild(c);t.appendChild(r);return}rows.forEach(function(row){var r=el("tr");row.forEach(function(v,i){var c=el("td",null,nums&&nums.indexOf(i)>=0?"num":"");if(v instanceof Node)c.appendChild(v);else c.textContent=v==null?"-":String(v);r.appendChild(c)});t.appendChild(r)})}
function stats(id,items){var d=$(id);d.replaceChildren();items.forEach(function(it){var s=el("div",null,"stat");s.appendChild(el("span",it[0]));var b=el("div",it[1]==null?"-":it[1],"big");if(it[2])b.classList.add(it[2]);s.appendChild(b);d.appendChild(s)})}
function button(text,cls,fn){var b=el("button",text,cls);b.type="button";b.addEventListener("click",fn);return b}
function toast(text,bad){var t=$("toast");t.textContent=text;t.classList.toggle("bad",!!bad);t.classList.add("show");clearTimeout(toast.t);toast.t=setTimeout(function(){t.classList.remove("show")},3200)}
function typing(){var a=document.activeElement;return a&&(a.tagName==="INPUT"||a.tagName==="TEXTAREA"||a.tagName==="SELECT")}

function get(path){return fetch(base+path,{credentials:"same-origin",cache:"no-store"}).then(function(r){return r.json().catch(function(){return {}}).then(function(j){if(!r.ok)throw new Error(j.error||("http "+r.status));return j})})}
function refresh(){return get("/api/session").then(function(j){csrf=j.csrf})}
function send(path,body,raw,again){
  return fetch(base+path,{method:"POST",credentials:"same-origin",cache:"no-store",headers:{"Content-Type":"application/json","X-Cinder-Ask":"1","X-Cinder-Csrf":csrf},body:JSON.stringify(body||{})}).then(function(r){
    if(r.ok&&raw)return r.blob();
    return r.json().catch(function(){return {}}).then(function(j){
      if(r.status===403&&/csrf/.test(j.error||"")&&!again)return refresh().then(function(){return send(path,body,raw,true)});
      if(!r.ok)throw new Error(j.error||("http "+r.status));return j})})}
function act(path,body,msg,after){return send(path,body).then(function(j){toast(msg||"done");if(after)after(j);load(current);return j}).catch(function(e){toast(e.message,true);throw e})}
function quiet(p){p.catch(function(){})}

function sparkline(box,points,max,color){
  box.replaceChildren();var w=600,h=80;var s=svg("svg",{viewBox:"0 0 "+w+" "+h,preserveAspectRatio:"none",role:"img"});
  if(points.length<2){box.appendChild(el("p","collecting samples...","empty"));return}
  var top=max||Math.max.apply(null,points.map(function(p){return p[1]||0}))||1;var t0=points[0][0],t1=points[points.length-1][0]||t0+1;
  var xy=points.map(function(p){return [((p[0]-t0)/Math.max(1,t1-t0))*w,h-2-((p[1]||0)/top)*(h-6)]});
  s.appendChild(svg("polygon",{points:"0,"+h+" "+xy.map(function(p){return p[0].toFixed(1)+","+p[1].toFixed(1)}).join(" ")+" "+w+","+h,fill:color,"fill-opacity":"0.15"}));
  s.appendChild(svg("polyline",{points:xy.map(function(p){return p[0].toFixed(1)+","+p[1].toFixed(1)}).join(" "),fill:"none",stroke:color,"stroke-width":"2","vector-effect":"non-scaling-stroke"}));
  box.appendChild(s)}
function stacked(box,rows,keys,colors,label){
  box.replaceChildren();var w=720,h=170,pad=22;var s=svg("svg",{viewBox:"0 0 "+w+" "+h,role:"img"});
  var top=1;rows.forEach(function(r){var t=0;keys.forEach(function(k){t+=r[k]||0});top=Math.max(top,t)});
  var bw=(w-pad)/rows.length;
  s.appendChild(svg("text",{x:0,y:10},String(top)));s.appendChild(svg("line",{x1:pad,x2:w,y1:h-18,y2:h-18,stroke:"#262b36"}));
  rows.forEach(function(r,i){var y=h-18;keys.forEach(function(k){var v=r[k]||0;if(!v)return;var bh=v/top*(h-34);y-=bh;var rect=svg("rect",{x:(pad+i*bw+1).toFixed(1),y:y.toFixed(1),width:Math.max(1,bw-2).toFixed(1),height:bh.toFixed(1),fill:colors[k],rx:"2"});rect.appendChild(svg("title",{},label(r)+" "+k+": "+v));s.appendChild(rect)});
    if(i%4===0)s.appendChild(svg("text",{x:(pad+i*bw).toFixed(1),y:h-4},label(r)))});
  box.appendChild(s)}
function legend(id,pairs){var d=$(id);d.replaceChildren();pairs.forEach(function(p){var s=el("span");var sw=svg("svg",{width:"10",height:"10",viewBox:"0 0 10 10","aria-hidden":"true"});sw.appendChild(svg("rect",{width:"10",height:"10",rx:"2",fill:p[1]}));s.appendChild(sw);s.appendChild(document.createTextNode(" "+p[0]));d.appendChild(s)})}

var strip=[["bot","bot"],["ollama","ollama"],["whisper","whisper"],["tts","tts"],["image","image"],["voice","voice"],["gpu","gpu"]];
function drawStrip(s){var d=$("strip");d.replaceChildren();strip.forEach(function(p){var v=s[p[0]];var b=el("span",p[1],"light "+(v===true?"ok":v===false?(p[0]==="voice"?"off":"bad"):"off"));b.prepend(el("i"));b.title=p[1]+": "+(v===true?"up":v===false?(p[0]==="voice"?"not in a call":"down"):"unknown");d.appendChild(b)});
  if(s.restart_requested)d.appendChild(pill("restart asked "+ago(s.restart_requested),"warn"))}
function pollStrip(){if(document.hidden)return;get("/api/strip").then(function(s){drawStrip(s);$("seen").textContent="up "+dur(s.uptime)+", "+new Date().toLocaleTimeString()}).catch(function(e){$("seen").textContent="offline: "+e.message;drawStrip({})})}

var views={};

views.overview=function(s){
  var t=s.totals,b=s.bot;
  stats("ov-stats",[["uptime",dur(b.uptime)],["latency",b.latency_ms==null?"-":Math.round(b.latency_ms)+" ms"],["answered 24h",t.answered,"okc"],["quiet 24h",t.quiet],["skipped 24h",t.skipped],["failed 24h",t.failed,t.failed?"badc":""],["notes",s.memory.facts],["messages",s.memory.messages]]);
  var g=$("ov-vram");g.replaceChildren();(s.gpu.cards||[]).forEach(function(c){g.appendChild(el("div",c.name+"  "+gb(c.used_mb)+" / "+gb(c.total_mb)+(c.util!=null?"  "+c.util+"% busy":"")));var m=el("div",null,"meter");var f=el("div");f.style.width=(c.total_mb?Math.min(100,100*c.used_mb/c.total_mb):0)+"%";m.appendChild(f);g.appendChild(m)});
  if(s.gpu.error)g.appendChild(el("div","nvidia-smi: "+s.gpu.error,"dim"));
  var man=s.gpu.manager;if(man)g.appendChild(el("div","loaded by her: "+((man.resident||[]).join(", ")||"nothing")+" ("+man.used_mb+" / "+man.budget_mb+" MB budget)","dim"));
  var total=0;(s.vram||[]).forEach(function(p){if(p.total_mb)total=p.total_mb});
  sparkline($("ov-spark"),(s.vram||[]).filter(function(p){return p.used_mb!=null}).map(function(p){return [p.ts,p.used_mb]}),total,"#ff8a3d");
  table("ov-services",["service","state","answer","checked"],s.services.map(function(x){return [x.name,yes(x.ok,"up","down"),x.ms+" ms",ago(x.at)]}),[2]);
  fill("ov-switches",Object.keys(s.switches).map(function(k){return [k,yes(s.switches[k],"on","off")]}));
  stacked($("ov-hours"),s.hours,["answered","quiet","skipped","failed","ignored"],COLORS,function(r){return new Date(r.hour*1000).toLocaleTimeString([],{hour:"2-digit"})});
  legend("ov-legend",Object.keys(COLORS).map(function(k){return [k,COLORS[k]]}));
  table("ov-busy",["channel","turns 24h"],s.busiest.map(function(c){return ["#"+c.name,c.count]}),[1]);
  var l=s.llm;fill("ov-llm",l?[["model",l.model],["tokens out",l.tokens],["prompt tokens",l.prompt_tokens],["took",l.seconds+" s"],["speed",l.per_second==null?"-":l.per_second+" tok/s"]]:[["state","no call yet"]]);
  fill("ov-bot",[["state",yes(b.ready,"ready","not ready")],["user",b.user],["guild",b.guild],["members",b.members],["owner",b.owner],["model",b.model],["db",bytes(s.memory.db_bytes)]]);
};

function channelOptions(sel,list,keepFirst){var keep=sel.value,ids=list.map(function(c){return c.id}).join();if(sel.dataset.ids===ids)return;sel.replaceChildren();list.forEach(function(c){var o=el("option",(c.kind==="voice"?"🔊 ":"#")+c.name);o.value=c.id;sel.appendChild(o)});sel.dataset.ids=ids;var saved=keep||localStorage.getItem("cinder.channel");if(saved&&ids.split(",").indexOf(saved)>=0)sel.value=saved}
function decisionRows(list){return list.slice().reverse().map(function(d){var k=d.result==="answered"?"ok":d.result==="failed"?"bad":"";return [ago(d.ts),d.author,d.channel_name?"#"+d.channel_name:d.channel,d.direct?"yes":"",pill(d.result,k),d.tools.join(", "),d.ms==null?"-":d.ms+" ms"]})}
views.chat=function(s){
  channelOptions($("ch-channel"),s.channels);
  var f=$("ch-sent");f.replaceChildren();if(!s.sent.length)f.appendChild(el("p","she hasn't said anything yet","empty"));
  s.sent.forEach(function(m){var d=el("div",null,"msg");var meta=el("div",null,"meta");meta.appendChild(el("span","#"+m.channel));meta.appendChild(el("span",ago(m.ts)));if(m.id){var c=button("reply","small",function(){$("ch-reply").value=m.id;$("ch-text").focus()});meta.appendChild(c);var r=button("react","small",function(){$("re-id").value=m.id;$("re-emoji").focus()});meta.appendChild(r)}d.appendChild(meta);d.appendChild(el("div",m.text,"body"));f.appendChild(d)});
  table("ch-decisions",["when","who","channel","direct","result","tools","took"],decisionRows(s.decisions));
  var p=$("st-pending");p.replaceChildren();s.steers.forEach(function(x){var r=el("div",null,"row");r.appendChild(el("span","#"+(x.name||x.channel)+": "+x.hint,"grow dim"));r.appendChild(button("cancel","small",function(){act("/api/steer",{channel:x.channel,hint:"",now:false},"steer cancelled")}));p.appendChild(r)});
};
views.voice=function(s){
  var v=s.voice;
  fill("vo-info",[["connected",yes(v.connected)],["channel",v.channel],["talking",v.talking?"yes":"no"],["DAVE",v.dave?yes(v.dave.ready,"ready","not ready"):"-"],["decrypt ok / failed",v.dave?v.dave.ok+" / "+v.dave.failed:"-"],["bad opus",v.dave?v.dave.bad_opus:"-"]]);
  var sel=$("vo-channel");channelOptions(sel,s.channels.map(function(c){return {id:c.id,name:c.name+(c.people.length?" ("+c.people.length+")":""),kind:"voice"}}));
  if(v.channel_id&&!sel.dataset.touched)sel.value=v.channel_id;
  var pk={};v.packets.forEach(function(p){pk[p.name]=p});
  var names=s.people.map(function(p){return p.name});v.packets.forEach(function(p){if(names.indexOf(p.name)<0)names.push(p.name)});
  table("vo-people",["who","now","last 5s","total","mic"],names.map(function(n){var p=pk[n]||{},who=s.people.filter(function(x){return x.name===n})[0];return [n,p.now||0,p.last||0,p.total||0,who?(who.deaf?"deafened":who.muted?"muted":"open"):"left"]}),[1,2,3]);
  var turns=s.turns.slice(-12);var box=$("vo-turns");box.replaceChildren();
  if(!turns.length)box.appendChild(el("p","no spoken turns yet","empty"));else{var w=600,rh=22,h=turns.length*rh+4,top=1;turns.forEach(function(t){top=Math.max(top,t.total||0)});var sv=svg("svg",{viewBox:"0 0 "+w+" "+h,role:"img"});
    turns.forEach(function(t,i){var x=90;sv.appendChild(svg("text",{x:0,y:i*rh+15},(t.name||"?").slice(0,12)));LAT.forEach(function(p){var v=t[p[0]]||0;var bw=v/top*(w-150);if(bw<=0)return;var r=svg("rect",{x:x.toFixed(1),y:i*rh+3,width:bw.toFixed(1),height:rh-6,fill:p[1],rx:"2"});r.appendChild(svg("title",{},p[0]+" "+Math.round(v)+" ms"));sv.appendChild(r);x+=bw});sv.appendChild(svg("text",{x:(x+4).toFixed(1),y:i*rh+15},((t.total||0)/1000).toFixed(2)+"s"))});box.appendChild(sv)}
  legend("vo-legend",LAT);
  $("vo-tags").textContent=s.tags.map(function(t){return "["+t+"]"}).join(" ");
  if(!loaded.tune){loaded.tune=true;var tb=$("vo-tune");tb.replaceChildren();Object.keys(s.ranges).forEach(function(k){var r=s.ranges[k];var f=el("div",null,"field");var lab=el("span",k+": "+s.tune[k]);var i=el("input");i.type="range";i.min=r[0];i.max=r[1];i.step="0.01";i.value=s.tune[k];i.id="tune-"+k;i.addEventListener("input",function(){lab.textContent=k+": "+(+i.value).toFixed(2)});f.appendChild(lab);f.appendChild(i);tb.appendChild(f)});$("vo-self").checked=s.self_voice}
  table("vo-heard",["when","who","heard","audio","whisper"],s.heard.slice().reverse().map(function(h){return [clock(h.ts),h.name,h.text||"(nothing)",h.ms==null?"-":(h.ms/1000).toFixed(1)+"s",h.whisper_ms==null?"-":h.whisper_ms+" ms"]}),[3,4]);
};
function tuneNow(){var t={};["pitch","tempo","length"].forEach(function(k){var i=$("tune-"+k);if(i)t[k]=+i.value});return t}
function play(blob){var a=$("vo-audio");if(a.dataset.url)URL.revokeObjectURL(a.dataset.url);var u=URL.createObjectURL(blob);a.dataset.url=u;a.src=u;a.hidden=false;quiet(a.play())}
function preview(text,tune){if(!text){toast("type something",true);return}toast("making audio...");send("/api/voice/preview",{text:text,tune:tune||tuneNow()},true).then(play).catch(function(e){toast(e.message,true)})}

views.profile=function(s){
  var l=s.live||{};
  if(l.avatar){$("pf-avatar").src=l.avatar}
  var bn=$("pf-banner");if(l.banner){bn.src=l.banner;bn.hidden=false}else bn.hidden=true;
  $("pf-name").textContent=(l.global_name||l.username||"?")+(l.username&&l.global_name?" @"+l.username:"");
  $("pf-status").textContent=s.status.text?(s.status.kind==="custom"?"":s.status.kind+" ")+s.status.text:"no status";
  $("pf-pronouns").textContent=s.pronouns?"pronouns: "+s.pronouns:"";
  $("pf-bio").textContent=l.bio||s.bio||"(no bio)";
  $("pf-self").checked=!!s.self_edit;
  var k=$("pf-kind");if(!k.options.length)s.kinds.forEach(function(x){var o=el("option",x);o.value=x;k.appendChild(o)});
  if(!loaded.profile){loaded.profile=true;if(s.status.kind)k.value=s.status.kind;$("pf-stext").value=s.status.text||"";$("pf-btext").value=s.bio||"";$("pf-ptext").value=s.pronouns||"";$("pf-utext").value=l.username||""}
  $("pf-left").textContent="("+s.names_left+" of "+s.names_per_hour+" renames left this hour)";
  fill("pf-waits",Object.keys(s.waits).map(function(x){var w=s.waits[x];return [x,w?pill(Math.ceil(w/60)+" min","warn"):pill("ready","ok")]}));
  table("pf-history",["when","what","value","asked by"],s.history.map(function(h){return [day(h.ts),h.kind,h.value,h.user_name]}));
};
function profileSet(path,body,msg){body.force=$("pf-force").checked;return act(path,body,msg).then(function(){loaded.profile=false})}

var picked=null;
views.images=function(s){
  channelOptions($("im-channel"),s.channels);
  if(!loaded.look){loaded.look=true;$("im-look").value=s.look}
  $("im-neg").textContent=s.negative||"(couldn't read it)";
  var g=$("im-gallery");g.replaceChildren();if(!s.gallery.length)g.appendChild(el("p","no pictures yet","empty"));
  s.gallery.forEach(function(it){var t=el("div",null,"tile");var img=el("img");img.loading="lazy";img.alt=it.prompt;img.src=base+"/api/gallery/thumb/"+it.name;img.addEventListener("click",function(){pick(it)});t.appendChild(img);t.appendChild(heart(it.name));t.appendChild(el("div",(it.mine?"self: ":"")+it.prompt,"cap"));g.appendChild(t)});
};
var refKey=null;
function drawRefs(r){
  $("rf-on").checked=!!r.enabled;
  var sc=$("rf-scale");if(document.activeElement!==sc&&r.scale!=null){sc.value=r.scale;$("rf-scalelabel").textContent="strength "+(+r.scale).toFixed(2)}
  $("rf-state").textContent=r.refs.length+" of "+r.max_files+", the newest "+r.used+" get used";
  var key=r.refs.map(function(x){return x.name}).join("|");if(key===refKey)return;refKey=key;
  var g=$("rf-grid");g.replaceChildren();if(!r.refs.length)g.appendChild(el("p","no reference pictures yet","empty"));
  r.refs.forEach(function(x){var t=el("div",null,"tile");var img=el("img");img.loading="lazy";img.alt=x.name;img.src=base+"/api/refs/file/"+encodeURIComponent(x.name);t.appendChild(img);t.appendChild(el("div",x.name+" "+bytes(x.size),"cap"));
    t.appendChild(button("delete","small del",function(){if(confirm("delete "+x.name+"?"))send("/api/refs/delete",{name:x.name}).then(function(j){toast("deleted");drawRefs(j)}).catch(function(e){toast(e.message,true)})}));g.appendChild(t)})}
function loadRefs(){return get("/api/refs").then(drawRefs).catch(function(e){$("rf-state").textContent=e.message})}
function readFile(f){return new Promise(function(ok,bad){var r=new FileReader();r.addEventListener("load",function(){ok(String(r.result))});r.addEventListener("error",function(){bad(new Error("couldn't read "+f.name))});r.readAsDataURL(f)})}
function uploadRefs(list){var files=Array.prototype.slice.call(list||[]);if(!files.length)return;var n=0;
  files.reduce(function(p,f){return p.then(function(){
    if(!/^image\/(png|jpeg|webp)$/.test(f.type)){toast(f.name+": png, jpeg or webp only",true);return}
    if(f.size>4*1048576){toast(f.name+": max 4 MB",true);return}
    return readFile(f).then(function(data){return send("/api/refs/upload",{data:data})}).then(function(j){n++;drawRefs(j)}).catch(function(e){toast(f.name+": "+e.message,true)})})},Promise.resolve()).then(function(){if(n)toast(n+" added");$("rf-file").value=""})}
var hearted={};
function heart(name){var b=button(hearted[name]?"♥":"♡","heart"+(hearted[name]?" on":""),function(e){e.stopPropagation();if(hearted[name]){toast("already in favorites");return}b.disabled=true;send("/api/favs/add",{name:name}).then(function(j){hearted[name]=j.item.id;b.textContent="♥";b.classList.add("on");toast(j["new"]?"added to favorites":"already in favorites");favDirty=true}).catch(function(e){toast(e.message,true)}).then(function(){b.disabled=false})});b.setAttribute("aria-label","favorite");return b}
function pick(it){picked=it;var p=$("im-pick");p.replaceChildren();var img=el("img");img.alt=it.prompt;img.src=base+"/api/gallery/"+it.name;p.appendChild(img);p.appendChild(heart(it.name));p.appendChild(el("div",day(it.ts)+" "+bytes(it.bytes),"dim"));p.appendChild(el("div",it.prompt))}

var factQ="";
function options(id,list,keep){var d=$(id),was=d.value;while(d.options.length>keep)d.remove(keep);list.forEach(function(v){var o=el("option",v);o.value=v;d.appendChild(o)});d.value=was}
views.memory=function(s){
  var st=s.stats,c=s.consent,tr=s.training;
  stats("me-stats",[["notes",st.facts],["note text",bytes(st.chars)],["messages",st.messages],["database",bytes(st.db_bytes)],["opted in",c.opted_in,"okc"],["opted out",c.opted_out]]);
  options("me-fabout",s.people.map(function(p){return p.name}),1);options("me-fkind",s.kinds,1);options("me-kind",s.kinds,0);if(!$("me-kind").value)$("me-kind").value="fact";
  table("me-facts",["note","about","kind","weight","used","saved",""],s.facts.map(function(f){var acts=el("div",null,"row");
    acts.appendChild(button("edit","small",function(){var t=prompt("edit note",f.text);if(t==null||t.trim()===f.text)return;act("/api/facts/edit",{id:f.id,text:t.trim()},"note saved")}));
    acts.appendChild(button("weight","small",function(){var w=prompt("weight 1-5",f.weight);if(w==null)return;act("/api/facts/edit",{id:f.id,text:f.text,weight:parseInt(w,10)},"weight saved")}));
    acts.appendChild(button("delete","small danger",function(){if(confirm("delete this note?"))act("/api/facts/delete",{id:f.id},"note deleted")}));
    return [f.text,f.about,f.kind,f.weight,ago(f.last_used),day(f.ts),acts]}),[3]);
  table("me-people",["about","notes"],s.people.map(function(p){return [p.name,p.count]}),[1]);
  var r=s.reflect;fill("me-reflect",r?[["status",r.running?"running":r.queued?"queued":r.waiting],["new messages",r.new_messages+" / "+r.need],["last run",r.last||"not yet"]]:[["status","off"]]);
  table("me-summaries",["channel","summary","updated",""],s.summaries.map(function(m){var acts=el("div",null,"row");
    acts.appendChild(button("edit","small",function(){var t=prompt("edit summary",m.text);if(t==null||t.trim()===m.text)return;act("/api/memory/summary/edit",{channel:m.channel,text:t.trim()},"summary saved")}));
    acts.appendChild(button("clear","small danger",function(){if(confirm("clear this summary?"))act("/api/memory/summary/clear",{channel:m.channel},"summary cleared")}));
    return ["#"+m.name,m.text,day(m.ts),acts]}));
  table("me-log",["when","op","text","from"],s.log.map(function(l){return [day(l.ts),l.op,l.text,l.source]}));
  fill("me-consent",[["opted in",c.opted_in],["opted out",c.opted_out]]);
  $("me-names").textContent=c.names.length?c.names.join(", "):"nobody yet";
  fill("me-train",[["active model",tr.active_model],["trained versions",tr.trained_models],["last run",tr.last_run?day(tr.last_run):"never"],["new opted-in messages",tr.new_messages+" / "+tr.threshold]]);
  $("me-trainbar").style.width=Math.min(100,100*tr.new_messages/Math.max(1,tr.threshold))+"%";
};
function loadMemory(){return get("/api/memory?q="+encodeURIComponent(factQ)+"&about="+encodeURIComponent($("me-fabout").value)+"&kind="+encodeURIComponent($("me-fkind").value)+"&weight="+encodeURIComponent($("me-fweight").value)).then(views.memory)}

var files={},editing="persona";
views.persona=function(s){
  files=s.files;var sel=$("pe-file");editing=sel.value;
  if(!loaded.persona){loaded.persona=true;showFile()}
  table("pe-backups",["backup","file","size",""],s.backups.map(function(b){return [b.name,b.file,bytes(b.bytes),button("revert","small",function(){if(confirm("put "+b.name+" back? the current file gets backed up first"))act("/api/persona/revert",{backup:b.name},"reverted",function(){loaded.persona=false})})]}),[2]);
};
function showFile(){var f=files[editing]||{};$("pe-text").value=f.text||"";$("pe-text").dataset.orig=f.text||"";$("pe-meta").textContent=bytes(f.bytes)+(f.mtime?", saved "+day(f.mtime):"");$("pe-out").hidden=true}
function showDiff(text){var o=$("pe-out");o.replaceChildren();o.hidden=false;if(!text){o.textContent="no changes";return}text.split("\n").forEach(function(line){var c=line.indexOf("@@")===0?"hunk":line[0]==="+"?"add":line[0]==="-"?"del":"";o.appendChild(el("div",line||" ",c))})}

var actAt=0,actOff=false;
function chartBox(id,w,h){var b=$(id);b.replaceChildren();var s=svg("svg",{viewBox:"0 0 "+w+" "+h,role:"img"});b.appendChild(s);return s}
function drawHeat(a){
  var C=15,L=32,T=16,s=chartBox("tr-heat",L+24*C,T+7*C+2);
  var cells=TrainGraphs.heatCells(a.heat,a.quiet,a.busy,a.now);
  var g=svg("g",{transform:"translate("+L+","+T+")"});
  cells.forEach(function(c){
    var r=svg("rect",{x:c.h*C,y:c.d*C,width:C-1,height:C-1,rx:2,fill:c.fill});
    r.appendChild(svg("title",{},TrainGraphs.dayName(c.d)+" "+TrainGraphs.hourText(c.h)+": "+c.v));
    g.appendChild(r);
  });
  TrainGraphs.edges(cells,"busy",C).forEach(function(e){g.appendChild(svg("line",{x1:e[0],y1:e[1],x2:e[2],y2:e[3],stroke:"#f5b84b","stroke-width":2,"stroke-linecap":"round"}))});
  TrainGraphs.edges(cells,"quiet",C).forEach(function(e){g.appendChild(svg("line",{x1:e[0],y1:e[1],x2:e[2],y2:e[3],stroke:"#3ecf8e","stroke-width":2,"stroke-linecap":"round"}))});
  cells.forEach(function(c){if(c.now)g.appendChild(svg("rect",{x:c.h*C-1,y:c.d*C-1,width:C+1,height:C+1,rx:3,fill:"none",stroke:"#fff","stroke-width":1.5}))});
  s.appendChild(g);
  for(var d=0;d<7;d++)s.appendChild(svg("text",{x:L-5,y:T+d*C+C*0.72,"text-anchor":"end"},TrainGraphs.dayName(d)));
  for(var h=0;h<24;h+=3)s.appendChild(svg("text",{x:L+h*C,y:T-5},TrainGraphs.hourText(h).slice(0,2)));
}
function drawHours(a){
  var W=360,H=100,T=6,s=chartBox("tr-hours",W,H+T+16);
  TrainGraphs.hourBars(a.profile,a.quiet,W,H).forEach(function(b){
    var r=svg("rect",{x:b.x,y:b.y+T,width:b.w,height:Math.max(b.h,1),rx:1.5,fill:b.shaded?"#3ecf8e":"#6a5acd","fill-opacity":b.shaded?0.95:0.75});
    r.appendChild(svg("title",{},TrainGraphs.hourText(b.hour)+": "+b.value));
    s.appendChild(r);
  });
  for(var h=0;h<24;h+=3)s.appendChild(svg("text",{x:h*W/24+2,y:H+T+12},TrainGraphs.hourText(h).slice(0,2)));
}
function drawDays(a){
  var W=360,H=100,T=6,s=chartBox("tr-days",W,H+T+16);
  var d=TrainGraphs.dayBars(a.daily,a.runs,W,H);
  d.bars.forEach(function(b){
    var r=svg("rect",{x:b.x,y:b.y+T,width:b.w,height:Math.max(b.h,1),rx:1.5,fill:"#ff8a3d","fill-opacity":0.8});
    r.appendChild(svg("title",{},TrainGraphs.dayLabel(a.from,b.i)+": "+b.value+" messages"));
    s.appendChild(r);
  });
  d.marks.forEach(function(m){
    var l=svg("line",{x1:m.x,y1:0,x2:m.x,y2:H+T,stroke:m.color,"stroke-width":2});
    l.appendChild(svg("title",{},m.outcome+" "+day(m.ts)));
    s.appendChild(l);
  });
  [0,7,14,21,27].forEach(function(i){s.appendChild(svg("text",{x:Math.min(i*W/28,W-40),y:H+T+12},TrainGraphs.dayLabel(a.from,i)))});
}
function legendRow(items){var d=el("div",null,"legend");items.forEach(function(it){var s=el("span");var sw=svg("svg",{viewBox:"0 0 10 10"});sw.appendChild(svg("rect",{width:10,height:10,rx:2,fill:it[1]}));s.appendChild(sw);s.appendChild(document.createTextNode(it[0]));d.appendChild(s)});return d}
views.activity=function(a){
  $("tr-act").hidden=false;
  var c=TrainGraphs.confidence(a.weeks,a.learning);
  $("tr-summary").textContent=a.summary;
  fill("tr-conf",[["confidence",pill(c.text+" ("+a.weeks+" weeks)",c.kind)],["her local time",a.now.text+" ("+a.tz+")"],["next auto run",a.auto?(a.next_text||"none soon"):"auto is off"],["last run",a.last_run?day(a.last_run):"never"],["why not yet",a.next_reason||"-"],["next eligible",a.next_eligible?a.next_eligible_text:"not until enough new messages"],["since last attempt",a.hours_since==null?"never":a.hours_since+" h of "+a.hours_needed+" h"],["new messages",(a.new_messages||0).toLocaleString()+" of "+(a.messages_needed||0).toLocaleString()],["start at",a.next_start_text||"not set"],["right now",a.why||"-"],["her name",a.dressed?pill("Cinder [Training]","warn"):"normal"]]);
  drawHeat(a);drawHours(a);drawDays(a);
  var lg=$("tr-legend");lg.replaceChildren();
  lg.appendChild(legendRow([["quiet, trains here","#3ecf8e"],["busiest","#f5b84b"],["now","#ffffff"]]));
  lg.appendChild(legendRow([["promoted",TrainGraphs.OUTCOME.promoted],["rejected",TrainGraphs.OUTCOME.rejected],["aborted",TrainGraphs.OUTCOME.aborted],["failed",TrainGraphs.OUTCOME.failed],["skipped",TrainGraphs.OUTCOME.skipped]]));
  if(document.activeElement!==$("tr-auto"))$("tr-auto").checked=!!a.auto;
  if(document.activeElement!==$("tr-win"))$("tr-win").value=String(a.window_hours);
  if(document.activeElement!==$("tr-minh"))$("tr-minh").value=String(a.hours_needed);
  $("tr-at-text").textContent=a.next_start_text||"";if(document.activeElement!==$("tr-at-daily"))$("tr-at-daily").checked=!!a.train_at_daily;
  if(document.activeElement!==$("tr-minm"))$("tr-minm").value=String(a.messages_needed);
};
function loadActivity(force){
  if(actOff||(!force&&Date.now()-actAt<60000))return Promise.resolve();
  actAt=Date.now();
  return get("/api/train/activity").then(views.activity).catch(function(e){if(e.message==="http 404"){actOff=true;$("tr-act").hidden=true}else toast("activity: "+e.message,true)});
}
function pct(x){return x==null?"-":(x*100).toFixed(1)+"%"}
function score(x){return x?"refusal "+(x.refusal*100).toFixed(0)+"%, repeat "+(x.repeat*100).toFixed(0)+"%, empty "+x.empty:"-"}
views.training=function(s){
  var r=s.run,t=s.training,st=r.state,live=st==="running"||st==="checking"||st==="starting";
  var kind=st==="running"||st==="checking"?"warn":st==="finished"?"ok":st==="idle"?"":"bad";
  fill("tr-status",[["state",pill(st,kind)],["started",r.started?day(r.started)+(st==="running"?" ("+dur(Date.now()/1000-r.started)+")":""):"-"],["ended",r.ended?day(r.ended):"-"],["active model",s.active_model],["LOCAL_MODEL",s.configured_model],["last run",t.last_run?day(t.last_run):"never"],["new opted-in messages",t.new_messages+" / "+t.threshold],["her models",s.gpu_held?pill("held for training","warn"):"normal"]]);
  $("tr-bar").style.width=Math.min(100,100*t.new_messages/Math.max(1,t.threshold))+"%";
  $("tr-note").textContent=s.trained&&s.active_model!==s.configured_model?"she still runs "+s.configured_model+", put "+s.active_model+" in LOCAL_MODEL and restart her to use the trained one":"";
  var e=s.eval;fill("tr-eval",e?[["model",e.model],["result",e.passed?pill("passed","ok"):pill("rejected","bad")],["when",day(e.ts)],["forced",e.forced?"yes":"no"],["examples",e.examples],["old model",score(e.base)],["new model",score(e.new)]].concat(e.tool?[["tool calls (old / new)",pct(e.tool.tool_score.base)+" / "+pct(e.tool.tool_score.new)],["tool gate",e.tool.passed?pill("passed","ok"):pill("rejected","bad")],["tool gate note",e.tool.why||"-"]]:[]):[["result","no run yet"]]);
  var w=s.health||{},wl=w.watch,wr=w.last,tc=s.toolcheck;
  fill("tr-watch",[["watching",wl&&wl.state==="watching"?pill("24 h watch on "+wl.model,"warn"):"no"],["live stats",w.stats?w.stats.turns+" turns, "+(w.stats.error_rate*100).toFixed(0)+"% tool errors, "+w.stats.loop_turns+" loops":"-"],["last verdict",wr?pill(wr.outcome,wr.outcome==="cleared"?"ok":"bad")+" "+(wr.why||""):"-"],["quick check",tc?(tc.state==="done"?pct(tc.score)+" on "+tc.model+", "+tc.invalid+" invalid, "+tc.leaks+" leaks":tc.state):"never run"]]);
  $("tr-toolcheck").disabled=live||(tc&&tc.state==="running");
  $("tr-start").disabled=live;$("tr-check").disabled=live;$("tr-cancel").hidden=st!=="running";$("tr-rollback").disabled=live||!s.can_rollback;
  var c=s.checks;if(c){var i=c.info||{},im=i.imports||{};var bad=Object.keys(im).filter(function(k){return im[k]!=="ok"});
    fill("tr-checks",[["checked",day(c.ts)],["result",c.ok?pill("ready","ok"):pill(c.problems.length+" problem"+(c.problems.length>1?"s":""),"bad")],["python",i.python],["base model",i.base_path||"not set"],["examples",i.examples],["free disk",i.disk_free_gb==null?"?":i.disk_free_gb+" GB"],["free VRAM",i.vram_free_mb==null?"?":gb(i.vram_free_mb)+" of "+gb(i.vram_needed_mb)+" needed (before unloading her)"],["libraries",bad.length?pill("missing "+bad.join(", "),"bad"):pill("ok","ok")]]);
    var p=$("tr-problems");p.replaceChildren();c.problems.forEach(function(x){p.appendChild(el("li",x))});p.hidden=!c.problems.length}
  else fill("tr-checks",[["checked","not yet"]]);
  var o=$("tr-tail"),stick=o.scrollTop+o.clientHeight>=o.scrollHeight-30;o.textContent=s.tail.length?s.tail.join("\n"):"nothing running";if(stick)o.scrollTop=o.scrollHeight;
  var f=s.feedback||{};fill("tr-feedback",[["liked",f.liked],["disliked",f.disliked],["this week",f.week],["new since last run",f["new"]]]);
  table("tr-rated",["when","rating","by","them","her reply",""],(s.rated||[]).map(function(x){return [day(x.ts),x.rating>0?pill("liked","ok"):pill("disliked","bad"),x.rater+(x.weight<1?" (x"+x.weight+")":""),x.ask||"-",x.reply,button("remove rating","danger",function(){quiet(act("/api/training/unrate",{id:x.id},"rating removed"))})]}));
  table("tr-adapters",["model","made","size","examples",""],s.adapters.map(function(a){return [a.name,day(a.ts),bytes(a.bytes),a.examples==null?"-":a.examples,a.active?pill("active","ok"):""]}),[2,3]);
};
views.tools=function(s){
  table("to-tools",["tool","calls","errors","blocked","avg","last used","last error"],s.tools.map(function(t){return [t.name,t.calls,t.errors?el("span",t.errors,"badc"):0,t.blocked||0,t.avg_ms==null?"-":t.avg_ms+" ms",t.last_at?ago(t.last_at):"never",t.last_error||""]}),[1,2,3,4]);
  var sw=$("to-switches");sw.replaceChildren();["screen","web","profile","desktop","pings"].forEach(function(k){var on=!!s.switches[k];var b=button(k+" "+(on?"on":"off"),on?"on":"",function(){act("/api/switch",{name:k,on:!on},k+" "+(on?"off":"on"))});sw.appendChild(b)});
  fill("to-rates",s.rates.map(function(r){return [r.name,r.busy?pill(r.value,"warn"):pill(r.value,"ok")]}));
  table("to-blocked",["when","tool","reason"],s.blocked.slice().reverse().map(function(b){return [ago(b.ts),b.tool,b.reason]}));
  table("to-web",["when","tool","ok","took"],s.web_calls.slice().reverse().map(function(w){return [ago(w.ts),w.tool,yes(w.ok,"ok","no"),w.ms==null?"-":w.ms+" ms"]}),[3]);
  table("to-screen",["when","kind","asked by","channel"],s.screen_log.map(function(r){return [day(r.ts),r.kind,r.who,r.channel?"#"+r.channel:"-"]}));
  table("to-desktop",["when","tool","outcome","asked by"],(s.desktop||[]).map(function(r){return [ago(r.ts),r.tool,r.outcome,r.who]}));
  table("to-commands",["/cinder","what","who"],s.commands.map(function(c){return [c.name,c.what,c.owner?"owner":"everyone"]}));
};

var paused=false,lastLines=[];
function drawLog(){var q=$("lg-q").value.toLowerCase(),lv=$("lg-level").value;var lines=lastLines.filter(function(l){var low=l.toLowerCase();if(q&&low.indexOf(q)<0)return false;if(lv==="voice")return low.indexOf("voice")===0||low.indexOf("voice-debug")===0||low.indexOf("[heard]")>=0;if(lv==="error")return /error|fail|traceback|exception|refus/.test(low);if(lv==="web")return low.indexOf("web:")===0;return true});
  var o=$("lg-out"),stick=o.scrollTop+o.clientHeight>=o.scrollHeight-30;o.textContent=lines.join("\n")||"(nothing matches)";if(stick)o.scrollTop=o.scrollHeight}
views.logs=function(s){if(!paused){lastLines=s.lines;drawLog()}table("lg-audit",["when","action","ok"],s.audit.map(function(a){return [day(a.ts),a.action,yes(a.ok,"ok","refused")]}))};
views.gpu=function(s){
  table("lg-apps",["pid","process","VRAM"],s.apps.map(function(a){return [a.pid,a.name,gb(a.used_mb)]}),[2]);
  var c=$("lg-cards");c.replaceChildren();(s.cards||[]).forEach(function(x){c.appendChild(el("div",x.name+": "+gb(x.used_mb)+" / "+gb(x.total_mb)+(x.util!=null?", "+x.util+"% busy":""),"dim"))});if(s.apps_error)c.appendChild(el("div","nvidia-smi: "+s.apps_error,"dim"));
  var l=s.llm;fill("lg-llm",[["configured model",s.model],["last call model",l&&l.model],["speed",l&&l.per_second!=null?l.per_second+" tok/s":"-"],["tokens",l?l.tokens+" out, "+l.prompt_tokens+" in":"-"],["took",l?l.seconds+" s":"-"],["her budget",s.manager?s.manager.used_mb+" / "+s.manager.budget_mb+" MB ("+(s.manager.resident.join(", ")||"nothing")+")":"-"]]);
  table("lg-ps",["loaded in ollama","VRAM","size","unloads"],s.ollama.map(function(m){return [m.name,gb(m.vram_mb),gb(m.size_mb),m.until?new Date(m.until).toLocaleTimeString():"-"]}),[1,2]);
  if(s.ollama_error)$("lg-ps").appendChild(el("caption",s.ollama_error,"dim"));
};

views.server=function(s){
  var g=s.gate,gi=s.guild||{};
  stats("sv-stats",[["members",gi.members],["people",gi.humans],["crew",g.crew,"okc"],["not verified",g.unverified,g.unverified?"warnc":""],["opted in",g.opted_in,"okc"],["opted out",g.opted_out]]);
  var f=$("sv-funnel");f.replaceChildren();var top=Math.max(1,s.funnel[0].value||0);s.funnel.forEach(function(x){f.appendChild(el("div",x.name+": "+(x.value==null?"?":x.value)));var m=el("div",null,"meter");var b=el("div");b.style.width=Math.min(100,100*(x.value||0)/top)+"%";m.appendChild(b);f.appendChild(m)});
  fill("sv-ping",[["pings",yes(g.pings,"on","off")],["gate set up",yes(g.enabled)],["every",s.ping_hours+" h"],["last",ago(g.last_ping)],["next",g.pings&&g.enabled?ago(g.next_ping):"-"]]);
  $("sv-selfstatus").checked=!!s.self_status;
  var t=$("sv-pingtoggle");t.textContent="Pings "+(g.pings?"on":"off");t.classList.toggle("on",!!g.pings);t.dataset.on=g.pings?"1":"";
  fill("sv-start",[["set up",yes(s.start_here.set)],["channel",s.start_here.channel?"#"+s.start_here.channel:"-"],["made by setup",s.start_here.made_by_setup?"yes":"no"],["verify post",yes(s.start_here.post)]]);
  fill("sv-guild",[["name",gi.name],["id",gi.id],["created",gi.created?day(gi.created):"-"],["owner",gi.owner],["bots",gi.bots],["text channels",gi.text_channels],["voice channels",gi.voice_channels],["roles",gi.roles],["boost tier",gi.boost_tier]]);
  var rows=[];s.changes.forEach(function(c){c.changes.forEach(function(x){rows.push(["#"+c.channel,x.target,x.perm,x.before])})});
  table("sv-changes",["channel","for","permission","was before"],rows);
};

views.watch=function(w){
  fill("sv-watch",[["watching shared screens",yes(w.on,"on","off")],["vision model",yes(w.vision,"set up","none")],["last vision error",w.error||"none"],["anyone in the server may share",yes(w.open,"open","closed (list only)")],["allowed to share (list)",w.allow.join(", ")||"nobody yet (owner only)"],["blocked",(w.block||[]).join(", ")||"nobody"],["sharing now",w.sessions.length]]);
  var b=$("sv-watchtoggle");b.textContent="Watching "+(w.on?"on":"off");b.classList.toggle("on",!!w.on);b.dataset.on=w.on?"1":"";
  var o=$("sv-watchopen");o.textContent="Open to everyone "+(w.open?"on":"off");o.classList.toggle("on",!!w.open);o.dataset.on=w.open?"1":"";
  table("sv-watchlist",["who","what","since","pictures","last picture"],w.sessions.map(function(r){return [r.user,r.kind,day(r.since),r.frames,r.last_frame_age+" s ago"]}));
};
function flip(id,label,on){var b=$(id);b.textContent=label+" "+(on?"on":"off");b.classList.toggle("on",!!on);b.dataset.on=on?"1":""}
views.activity=function(a){
  if(!a){fill("sv-activity",[["activity","needs the new bot build"]]);return}
  fill("sv-activity",[["activity",yes(a.enabled,"on","off")],["discord login",yes(a.ready,"set up","no client secret")],["ned's screen switch",yes(a.screen_switch,"on","off")],["her screen",a.screen],["watching now",a.viewers],["blanked windows",(a.block||[]).join(", ")||"none"]]);
  flip("sv-actenabled","Activity",a.enabled);flip("sv-actscreen","Screen switch",a.screen_switch);flip("sv-actlive","Her screen",a.live);
};
views.talk=function(s){var k=s.knobs,t=s.today||{};
  fill("sv-talk",[["talking on her own",yes(s.on,"on","off")],["preset",s.preset],["quiet mode",s.quiet?"until "+day(s.quiet_until):"off"],["today",Object.keys(t).map(function(x){return x+" "+t[x]}).join(", ")||"nothing yet"],["starts this hour",s.hour_used+" / "+k.per_hour],["next possible start",s.next_start==null?"not while the cap is 0":ago(s.next_start)],["tick",s.tick+" s"],["base chance per tick",k.base],["max chance per tick",k.max_p],["voice chance per tick",k.voice_p],["voice line",k.voice_per_hour+" an hour, "+k.voice_gap+" s apart"],["join",k.join_p+" per tick, crowd "+k.crowd_secs+" s, cooldown "+k.join_hours+" h"],["hello / greet",k.hello_p+" / "+k.greet_p],["skip backoff",k.backoff+" s"],["chime-in",k.chime_x+"x, max "+k.chime_max_p+", "+k.chime_gap+" s gap, "+k.chime_per_hour+" an hour"],["quiet mode lasts",Math.round(k.quiet_secs/60)+" min"],["unprompted replies",k.replies+" per 10 min per channel"]]);
  var b=$("sv-talktoggle");b.textContent="Talking "+(s.on?"on":"off");b.classList.toggle("on",!!s.on);b.dataset.on=s.on?"1":"";
  $("sv-preset").value=s.preset;$("sv-unquiet").disabled=!s.quiet;
  [["sv-perhour","per_hour"],["sv-gap","gap"],["sv-replies","replies"],["sv-react","react"]].forEach(function(p){if(document.activeElement!==$(p[0]))$(p[0]).value=k[p[1]]});
  table("sv-talklog",["when","what","channel","ok","why"],s.log.map(function(r){return [day(r.ts),r.kind,r.channel?"#"+r.channel:"-",yes(r.ok,"ok","skipped"),r.reason]}));
};

views.filter=function(s){var a=s.ai;
  fill("sv-filter",[["preset hits kept",s.events.length+" of the last 50"],["AI stage",a.active?pill("on, "+(a.model||a.env_model),"ok"):pill(a.wired&&(a.model||a.env_model)?"switched off":"no model set","bad")],["cached AI verdicts",a.cached]]);
  var box=$("sv-flpresets");if(!box.contains(document.activeElement)){box.replaceChildren();s.presets.forEach(function(p){var l=el("label","","check"),c=document.createElement("input");c.type="checkbox";c.checked=!!p.on;c.disabled=p.locked||p.env_off;c.dataset.id=p.id;l.appendChild(c);l.appendChild(document.createTextNode(" "+p.label+(p.locked?" (always on)":"")+(p.env_off?" (off by env)":"")+(p.soft?" (soft)":"")));box.appendChild(l)})}
  if(document.activeElement!==$("sv-flcustom"))$("sv-flcustom").value=s.custom.join("\n");
  $("sv-flwhole").checked=!!s.whole_word;flip("sv-flai","AI stage",a.on);
  if(document.activeElement!==$("sv-flmodel"))$("sv-flmodel").value=a.model;
  table("sv-flevents",["when","category","channel","what","action","hash"],s.events.map(function(e){return [day(e.ts),e.category,e.channel,e.preview,e.action+(e.voice?" (voice)":""),e.hash]}));
};

var fav={items:[],page:0,pages:1,busy:false},favDirty=true,lbAt=-1,lbShown=false;
function favUrl(it,kind){return base+"/api/favs/"+kind+"/"+it.id}
function favTile(it,i){var t=el("div",null,"tile");var img=el("img");img.loading="lazy";img.decoding="async";img.alt=it.note||it.prompt||"favorite";img.src=favUrl(it,"thumb");
  img.addEventListener("click",function(){lbOpen(i)});t.appendChild(img);
  t.appendChild(el("div",it.note||it.prompt||day(it.ts),"cap"));return t}
function favQuery(page){return "/api/favs?page="+page+"&sort="+encodeURIComponent($("fv-sort").value)+"&q="+encodeURIComponent($("fv-q").value.trim())}
function favMore(){if(fav.busy||fav.page>=fav.pages)return Promise.resolve();fav.busy=true;var want=fav.page+1;
  return get(favQuery(want)).then(function(j){var g=$("fv-grid");if(want===1){g.replaceChildren();fav.items=[]}
    j.items.forEach(function(it){var i=fav.items.length;fav.items.push(it);g.appendChild(favTile(it,i))});fav.page=j.page;fav.pages=j.pages;
    if(!fav.items.length)g.appendChild(el("p","no favorites yet, tap the heart on a picture","empty"));
    $("fv-count").textContent=j.count+" of "+j.max_count+", "+bytes(j.used)+" of "+bytes(j.max_bytes);$("fv-more").hidden=fav.page>=fav.pages}).then(function(){fav.busy=false},function(e){fav.busy=false;throw e})}
function favReset(){fav.page=0;fav.pages=1;favDirty=false;return favMore()}
function lbItem(){return fav.items[lbAt]}
function lbDraw(){var it=lbItem();if(!it){lbClose();return}var img=$("lb-img");img.src=favUrl(it,"file");img.alt=it.note||it.prompt||"favorite";
  $("lb-info").textContent=(lbAt+1)+" / "+fav.items.length+(fav.page<fav.pages?"+":"")+"  "+day(it.ts)+"  "+it.source;$("lb-note").textContent=it.note||it.prompt;
  $("lb-dl").href=favUrl(it,"file")+"?download=1";$("lb-copy").hidden=!it.prompt}
function lbOpen(i){lbAt=i;lbShown=true;$("lb").hidden=false;lbDraw()}
function lbClose(){lbShown=false;$("lb").hidden=true;$("lb-img").removeAttribute("src")}
function lbStep(d){var n=lbAt+d;if(n<0)return;if(n>=fav.items.length){if(fav.page<fav.pages)favMore().then(function(){if(n<fav.items.length){lbAt=n;lbDraw()}}).catch(function(e){toast(e.message,true)});return}lbAt=n;lbDraw()}
function favSave(it){var g=$("fv-grid"),i=fav.items.indexOf(it);if(i>=0&&g.children[i])g.replaceChild(favTile(it,i),g.children[i])}

var am={done:false,hold:function(){return +$("am-hold").value||0}};
function amTitle(j){var why={auto:"automatic",her:"she picked",owner:"you pinned"};return j.title+" ("+(why[j.source]||j.source)+(j.hold_s>0&&j.hold_s<31536000?", "+Math.ceil(j.hold_s/60)+" min left":"")+")"}
function amPaint(box,key,value){Array.prototype.forEach.call(box.children,function(b){b.classList.toggle("on",b.dataset[key]===value)})}
function amDraw(m,a){
  var o=m.outfit,s=m.scene;
  $("am-now").textContent="Wearing "+amTitle(o)+". Room: "+amTitle(s)+". Mood: "+(m.mood||"none")+". Face: "+(m.pin.emotion?m.pin.emotion+" held "+m.pin.left_s+" s more":"automatic")+". Watching now: "+m.viewers+".";
  var f=$("am-frame");if(!f.getAttribute("src"))f.src=base+"/avatar?fps=15&bg=%23161a20";
  if(!am.done){
    am.done=true;
    var ob=$("am-outfits"),rb=$("am-rooms");
    o.outfits.forEach(function(x){var b=button("","",function(){quiet(act("/api/avatar/outfit",{outfit:x.name,minutes:am.hold()},x.title))});var im=el("img");im.src=base+"/avatar/assets/outfit-"+x.name+".webp";im.alt="";im.loading="lazy";b.appendChild(im);b.appendChild(el("span",x.name));b.title=x.title;b.dataset.outfit=x.name;ob.appendChild(b)});
    s.scenes.forEach(function(x){var b=button("","",function(){quiet(act("/api/avatar/scene",{scene:x.name,minutes:am.hold()},x.title))});var im=el("img");im.src=base+"/avatar/assets/scene-"+x.name+"-wide.webp";im.alt="";im.loading="lazy";b.appendChild(im);b.appendChild(el("span",x.name));b.title=x.title;b.dataset.scene=x.name;rb.appendChild(b)});
    m.moods.forEach(function(x){var b=button(x,"",function(){quiet(act("/api/avatar/mood",{mood:x,minutes:am.hold()},"mood "+x))});b.dataset.mood=x;$("am-moods").appendChild(b)});
    m.emotions.forEach(function(x){var b=button(x,"",function(){quiet(act("/api/avatar/express",{emotion:x,seconds:+$("am-face-for").value},"face "+x))});b.dataset.face=x;$("am-faces").appendChild(b)});
    $("am-outfit-auto").addEventListener("click",function(){quiet(act("/api/avatar/outfit",{auto:true},"she picks her outfit"))});
    $("am-room-auto").addEventListener("click",function(){quiet(act("/api/avatar/scene",{auto:true},"she picks the room"))});
    $("am-face-clear").addEventListener("click",function(){quiet(act("/api/avatar/express",{auto:true},"face released"))});
    $("am-reset").addEventListener("click",function(){quiet(act("/api/avatar/reset",{},"back to automatic"))});
    $("am-touch").addEventListener("change",function(){quiet(act("/api/avatar/touch",{on:$("am-touch").checked},$("am-touch").checked?"touching on":"touching off"))});
    $("am-screen").addEventListener("click",function(){quiet(act("/api/activity/screen",{on:!this.dataset.on},"saved"))});
  }
  amPaint($("am-outfits"),"outfit",o.outfit);amPaint($("am-rooms"),"scene",s.scene);amPaint($("am-moods"),"mood",m.mood||"");amPaint($("am-faces"),"face",m.pin.emotion||"");
  $("am-touch").checked=!!m.touch;
  if(a)flip("am-screen","Screen stage",a.screen_switch);
}
function avatarTab(j){$("av-url").value=j.url;$("av-new").disabled=!!j.fixed;$("av-new").title=j.fixed?"fixed by WEB_AVATAR_TOKEN":"";
  fill("av-info",[["art folder",j.dir],["art check",j.problems.length?j.problems.length+" problems: "+j.problems.slice(0,4).join("; "):"ok"],["open viewers",j.viewers],["mood",j.mood||"-"]]);
  var f=$("av-frame");if(!f.getAttribute("src")){f.style.width="100%";f.style.height="460px";f.style.border="0";f.style.background="#161a20";f.src=base+"/avatar?debug=1&fps=30&bg=%23161a20"}
  if(avatarTab.done)return;avatarTab.done=true;
  function test(body,msg){return function(){quiet(act("/api/avatar/test",body,msg))}}
  j.emotions.forEach(function(e){$("av-emotions").appendChild(button(e,"",test({kind:"emotion",emotion:e},e)))});
  j.moods.forEach(function(m){$("av-moods").appendChild(button(m,"",test({kind:"mood",mood:m},"mood "+m)))});
  $("av-speak").addEventListener("click",function(){quiet(act("/api/avatar/test",{kind:"speak",text:$("av-text").value},"talking"))});
  $("av-think").addEventListener("click",test({kind:"thinking"},"thinking"));
  $("av-listen").addEventListener("click",test({kind:"listening"},"listening"));
  $("av-idle").addEventListener("click",test({kind:"idle"},"idle"));
  $("av-react").addEventListener("click",function(){quiet(act("/api/avatar/test",{kind:"react",emoji:$("av-emoji").value||"✨"},"reacted"))});
  $("av-copy").addEventListener("click",function(){navigator.clipboard.writeText($("av-url").value).then(function(){toast("copied")},function(){$("av-url").select();toast("copy it by hand",true)})});
  $("av-new").addEventListener("click",function(){var b=$("av-new");if(!b.dataset.sure){b.dataset.sure="1";b.textContent="Click again, OBS needs the new link";setTimeout(function(){delete b.dataset.sure;b.textContent="New token"},4000);return}delete b.dataset.sure;b.textContent="New token";quiet(act("/api/avatar/token",{},"new token, paste the new link in OBS"))})}

function sceneBox(j){
  var why={auto:"she picks by mood and time",her:"she picked it",owner:"you pinned it"}[j.source]||j.source;
  $("av-scene-now").textContent="Showing "+j.title+" ("+why+(j.hold_s>0&&j.hold_s<31536000?", "+Math.ceil(j.hold_s/60)+" min left":"")+"). Her own pick right now would be "+j.auto_pick+".";
  var box=$("av-scenes");
  if(!box.childElementCount)j.scenes.forEach(function(sc){var b=button(sc.name,"",function(){quiet(act("/api/avatar/scene",{scene:sc.name,minutes:+$("av-scene-hold").value},"background "+sc.name))});b.title=sc.title;b.dataset.scene=sc.name;box.appendChild(b)});
  Array.prototype.forEach.call(box.children,function(b){b.classList.toggle("on",b.dataset.scene===j.scene)});
  get("/api/avatar/touch").then(function(t){$("av-touch").checked=!!t.on},function(){});
  if(!sceneBox.done){sceneBox.done=true;$("av-touch").addEventListener("change",function(){quiet(act("/api/avatar/touch",{on:$("av-touch").checked},$("av-touch").checked?"touching on":"touching off"))});$("av-scene-auto").addEventListener("click",function(){quiet(act("/api/avatar/scene",{auto:true},"she picks again"))})}
}


var gm={at:0,steam:null,launch:null,shot:0};
function gmPost(path,body,msg){return send(path,body).then(function(j){toast(msg||j.text||"done");gm.at=0;gmDraw(true);return j}).catch(function(e){toast(e.message,true)})}
function gmDo(action,extra){var b=Object.assign({action:action},extra||{});return gmPost("/api/steam/do",b)}
function gmLaunch(action,extra){var b=Object.assign({launcher:$("gm-which").value,action:action},extra||{});return gmPost("/api/launchers/do",b)}
function gmShot(){var i=$("gm-shot");i.hidden=false;i.src=base+"/api/steam/screen?t="+Date.now()}
function gmDraw(force){
  if(!force&&Date.now()-gm.at<10000)return Promise.resolve();gm.at=Date.now();
  return Promise.all([get("/api/steam").catch(function(){return null}),get("/api/launchers").catch(function(){return null}),get("/api/rpc").catch(function(){return null})]).then(function(r){
    var s=r[0],l=r[1],p=r[2];gm.steam=s;gm.launch=l;
    if(!s&&!l){$("gm-info").replaceChildren(el("dd","needs the new bot build"));return}
    var rows=[];
    if(s){rows.push(["Steam",s.on?(s.up?(s.logged_in?"logged in"+(s.account?" as "+s.account:""):"running, not logged in"):"on, client closed"):"off"]);
      rows.push(["Playing",s.playing||"nothing"]);
      if(s.on)rows.push(["Library",(s.used_gb||0)+" GB used, "+(s.free_gb||0)+" GB free, "+((s.games||[]).length)+" games"]);
      if(s.session)rows.push(["Session",(s.session.done?"ended: "+s.session.reason:"running, "+s.session.steps+" steps")+" ("+s.session.goal+")"]);
      if(s.fast){var f=s.fast;rows.push(["Eyes",(f.capture_on?f.capture_fps+" fps, frame "+f.frame_age_ms+" ms old, "+f.dropped+" dropped":"capture idle")+(f.blocked?" (paused: "+f.blocked+")":"")]);
        rows.push(["Vision",(f.vision_done?"p50 "+f.vision_p50_ms+" ms, p95 "+f.vision_p95_ms+" ms":"no looks yet")+", "+f.vision_waiting+" waiting, "+f.vision_stale+" stale, "+f.vision_superseded+" replaced, "+f.vision_failed+" failed"]);
        if(f.reflex_mode!==undefined)rows.push(["Reflex",f.reflex_hz+" Hz, mode "+f.reflex_mode+", "+f.reflex_actions+" actions, "+f.reflex_throttled+" throttled"+(f.reflex_pause?", paused: "+f.reflex_pause:"")+(f.reflex_stopped?", stopped: "+f.reflex_stopped:"")])}
      flip("gm-steam","Steam",s.on);
      var p=s.policy||{};$("gm-adult").checked=!!p.adult;$("gm-multi").checked=!!p.multiplayer;$("gm-others").checked=!!p.others_launch;
      $("gm-rules").textContent=s.summary||"";
      var g=$("gm-games");g.replaceChildren();var tr=el("tr");["appid","game","state"].forEach(function(h){tr.appendChild(el("th",h))});g.appendChild(tr);
      (s.games||[]).forEach(function(x){var t=el("tr");t.appendChild(el("td",x.appid));t.appendChild(el("td",x.name));t.appendChild(el("td",x.state+(x.state==="installed"?"":" "+x.percent+"%")));t.addEventListener("click",function(){$("gm-appid").value=x.appid});g.appendChild(t)})}
    if(l){["roblox","minecraft"].forEach(function(n){var v=l[n]||{};rows.push([n[0].toUpperCase()+n.slice(1),v.on?(v.up?"app open":"on, app closed")+(v.playing?", playing "+v.playing:""):"off"]);flip("gm-"+n,n[0].toUpperCase()+n.slice(1),v.on)});
      $("gm-rchat").checked=!!(l.policy||{}).roblox_chat;
      rows.push(["Launcher rules",l.summary||""]);
      var ab=$("gm-asks");ab.replaceChildren();
      (l.requests||[]).forEach(function(q){var d=el("div",null,"row");d.appendChild(el("span",(q.asker||"someone")+" wants Cinder on Roblox: "+q.name+" ("+Math.floor(q.left/60)+" min left)"));
        [["Approve","approve"],["Always","always"],["Deny","deny"]].forEach(function(b){var x=el("button",b[0]);x.type="button";x.addEventListener("click",function(){gmPost("/api/launchers/request",{id:q.id,decision:b[1]})});d.appendChild(x)});ab.appendChild(d)})}
    if(p){$("gm-rpc").checked=!!p.on;var acts=(p.activities||[]).map(function(x){return x.app+(x.details||x.state?" ("+[x.details,x.state].filter(Boolean).join(" · ")+")":"")});
      fill("gm-rpc-info",[["Bridge",p.server_up?"running":"not running"],["Apps sending",acts.join(", ")||"none"],["Her activity",p.showing?"Playing "+p.showing.name+(p.showing.state?", "+p.showing.state:""):"none"]])}
    rows.push(["Login window",(s&&s.login_open)?"open, her screen is hidden from her":"closed"]);
    fill("gm-info",rows)}).catch(function(e){toast(e.message,true)})}
function gmWire(){
  $("gm-reload").addEventListener("click",function(){gmDraw(true)});
  $("gm-steam").addEventListener("click",function(){gmDo(gm.steam&&gm.steam.on?"off":"on")});
  ["roblox","minecraft"].forEach(function(n){$("gm-"+n).addEventListener("click",function(){var on=gm.launch&&gm.launch[n]&&gm.launch[n].on;gmPost("/api/launchers/do",{launcher:n,action:on?"off":"on"})})});
  $("gm-kill").addEventListener("click",function(){gmDo("kill")});
  function id(){return +$("gm-appid").value||0}
  $("gm-install").addEventListener("click",function(){gmDo("install",{appid:id()})});
  $("gm-launch").addEventListener("click",function(){gmDo("launch",{appid:id()})});
  $("gm-uninstall").addEventListener("click",function(){if(confirm("Delete that game from her disk?"))gmDo("uninstall",{appid:id()})});
  $("gm-stop").addEventListener("click",function(){gmDo("stop")});
  $("gm-session").addEventListener("click",function(){gmDo("session",{value:$("gm-minutes").value})});
  $("gm-glaunch").addEventListener("click",function(){gmLaunch("launch",{target:$("gm-target").value})});
  $("gm-gstop").addEventListener("click",function(){gmLaunch("stop")});
  $("gm-approve").addEventListener("click",function(){gmLaunch("approve",{target:$("gm-target").value,value:$("gm-name").value})});
  $("gm-revoke").addEventListener("click",function(){gmLaunch("revoke",{target:$("gm-target").value})});
  $("gm-rpc").addEventListener("change",function(){gmPost("/api/rpc",{mode:$("gm-rpc").checked?"on":"off"})});
  $("gm-rchat").addEventListener("change",function(){gmPost("/api/launchers/do",{launcher:"roblox",action:"chat",value:$("gm-rchat").checked?"on":"off"})});
  function rules(){var p=Object.assign({},(gm.steam&&gm.steam.policy)||{});p.adult=$("gm-adult").checked;p.multiplayer=$("gm-multi").checked;p.others_launch=$("gm-others").checked;return p}
  ["gm-adult","gm-multi","gm-others"].forEach(function(i){$(i).addEventListener("change",function(){gmPost("/api/steam/policy",rules(),"saved")})});
  ["allow","deny","unlist"].forEach(function(a){$("gm-"+(a==="allow"?"allow-go":a+"-go")).addEventListener("click",function(){gmDo(a,{appid:+$("gm-allow").value||0})})});
  $("gm-open").addEventListener("click",function(){var w=$("gm-login-for").value;(w==="steam"?gmDo("login"):gmPost("/api/launchers/do",{launcher:w,action:"login"})).then(function(){setTimeout(gmShot,4000)})});
  $("gm-view").addEventListener("click",gmShot);
  $("gm-end").addEventListener("click",function(){gmPost("/api/steam/endlogin",{},"her screen is back for her");$("gm-shot").hidden=true;$("gm-shot").removeAttribute("src")});
  $("gm-login").addEventListener("click",function(){var u=$("gm-user").value,p=$("gm-pass").value,g=$("gm-guard").value;$("gm-pass").value="";$("gm-guard").value="";send("/api/steam/login",{user:u,password:p,guard:g}).then(function(j){toast(j.text||"sent");setTimeout(gmShot,1500);gm.at=0}).catch(function(e){toast(e.message,true)});u=p=g=null});
  function typed(body){send("/api/steam/type",body).then(function(){setTimeout(gmShot,1200)}).catch(function(e){toast(e.message,true)})}
  $("gm-send").addEventListener("click",function(){var t=$("gm-type").value;$("gm-type").value="";typed({text:t});t=null});
  $("gm-k-tab").addEventListener("click",function(){typed({key:"Tab"})});
  $("gm-k-enter").addEventListener("click",function(){typed({key:"Return"})});
  $("gm-k-esc").addEventListener("click",function(){typed({key:"Escape"})})}
gmWire();

var ct={on:false,left:0,at:0,q:[],busy:false,timer:0,frame:0,url:"",last:0,hold:0,screen:null};
function ctSeconds(n){n=Math.max(0,Math.round(n));var m=Math.floor(n/60),s=n%60;return m+":"+(s<10?"0":"")+s}
function ctState(j){
  ct.on=!!j.active;ct.left=j.remaining||0;ct.at=Date.now();ct.screen=j.screen||null;$("ct-sel").hidden=!(ct.screen&&ct.screen.up);
  $("ct-state").textContent=j.active?"on, "+ctSeconds(ct.left)+" left":(j.enabled===false?"switched off (/cinderplay control on)":"off");
  $("ct-banner").hidden=!j.active;
  $("ct-banner-text").textContent="Remote control of her screen is ON, "+ctSeconds(ct.left)+" left";
  if(!j.active&&!$("ct").hidden)ctHide()}
function ctPoll(){return get("/api/control").then(ctState).catch(function(){})}
function ctTick(){if(!ct.on)return;var left=ct.left-(Date.now()-ct.at)/1000;$("ct-left").textContent=ctSeconds(left)+" left";$("ct-banner-text").textContent="Remote control of her screen is ON, "+ctSeconds(left)+" left"}
function ctShow(){$("ct").hidden=false;$("ct-img").focus();ctLoop()}
function ctOpen(){if(ct.screen&&ct.screen.up)location.href=base+"/screen";else ctShow()}
function ctHide(){$("ct").hidden=true;clearTimeout(ct.timer);ct.timer=0;if(ct.url){URL.revokeObjectURL(ct.url);ct.url="";$("ct-img").removeAttribute("src")}}
function ctLoop(){
  clearTimeout(ct.timer);ct.timer=0;
  if($("ct").hidden||!ct.on)return;
  if(document.hidden){ct.timer=setTimeout(ctLoop,1000);return}
  fetch(base+"/api/control/frame",{credentials:"same-origin",cache:"no-store"}).then(function(r){
    if(!r.ok){if(r.status===409)ctPoll();throw new Error("frame "+r.status)}
    return r.blob()}).then(function(b){
    var u=URL.createObjectURL(b);var old=ct.url;ct.url=u;$("ct-img").src=u;if(old)URL.revokeObjectURL(old)}).catch(function(){}).then(function(){
    if(!$("ct").hidden&&ct.on)ct.timer=setTimeout(ctLoop,330)})}
function ctRect(){var i=$("ct-img"),r=i.getBoundingClientRect(),nw=i.naturalWidth||1,nh=i.naturalHeight||1,s=Math.min(r.width/nw,r.height/nh),w=nw*s,h=nh*s;return{l:r.left+(r.width-w)/2,t:r.top+(r.height-h)/2,w:w,h:h}}
function ctPos(e){var q=ctRect();return{x:Math.min(1,Math.max(0,(e.clientX-q.l)/q.w)),y:Math.min(1,Math.max(0,(e.clientY-q.t)/q.h))}}
function ctPush(ev){ct.q.push(ev);if(ct.q.length>400)ct.q.splice(0,ct.q.length-400);ctFlush()}
function ctFlush(){
  if(ct.busy||!ct.q.length||!ct.on)return;
  var batch=ct.q.splice(0,60);ct.busy=true;
  send("/api/control/input",{events:batch}).catch(function(e){toast(e.message,true)}).then(function(){ct.busy=false;if(ct.q.length)setTimeout(ctFlush,20)})}
function ctMods(e){var m=[];if(e.ctrlKey)m.push("ctrl");if(e.altKey)m.push("alt");if(e.shiftKey)m.push("shift");return m}
function ctWire(){
  var img=$("ct-img");
  img.addEventListener("mousemove",function(e){var now=Date.now();if(now-ct.last<50)return;ct.last=now;var p=ctPos(e);ctPush({t:"move",x:p.x,y:p.y})});
  img.addEventListener("pointerdown",function(e){e.preventDefault();img.focus();try{img.setPointerCapture(e.pointerId)}catch(x){}var p=ctPos(e);ctPush({t:"down",x:p.x,y:p.y,b:[1,2,3][e.button]||1})});
  function pup(e){e.preventDefault();var p=ctPos(e);ctPush({t:"up",x:p.x,y:p.y,b:[1,2,3][e.button]||1})}
  img.addEventListener("pointerup",pup);img.addEventListener("pointercancel",pup);
  img.addEventListener("contextmenu",function(e){e.preventDefault()});
  img.addEventListener("wheel",function(e){e.preventDefault();var p=ctPos(e),n=Math.min(5,Math.max(1,Math.round(Math.abs(e.deltaY||e.deltaX)/100)));ctPush({t:"scroll",x:p.x,y:p.y,dy:Math.abs(e.deltaY)>=Math.abs(e.deltaX)?(e.deltaY<0?-n:n):0,dx:Math.abs(e.deltaX)>Math.abs(e.deltaY)?(e.deltaX<0?-n:n):0})},{passive:false});
  img.addEventListener("keydown",function(e){
    if(e.key==="Control"||e.key==="Shift"||e.key==="Alt"||e.key==="AltGraph"||e.key==="CapsLock")return;
    e.preventDefault();
    if(e.metaKey||e.key==="Meta"||e.key==="OS"){toast("the super key is not sent",true);return}
    if(e.key.length===1){var m=ctMods(e);if(m.indexOf("ctrl")>=0||m.indexOf("alt")>=0)ctPush({t:"char",c:e.key.toLowerCase(),mods:m});else ctPush({t:"char",c:e.key});return}
    ctPush({t:"key",k:e.key,mods:ctMods(e)})});
  $("ct-open").addEventListener("click",function(){
    if(ct.on){ctOpen();return}
    send("/api/control/start",{minutes:+$("ct-minutes").value||30}).then(function(){return ctPoll()}).then(ctOpen).catch(function(e){toast(e.message,true)})});
  $("ct-banner-open").addEventListener("click",ctOpen);
  $("ct-sel").addEventListener("click",function(){location.href=base+"/screen"});
  function end(){return send("/api/control/end",{}).then(function(j){toast(j.text||"ended")}).catch(function(e){toast(e.message,true)}).then(ctPoll)}
  function kill(){return send("/api/control/kill",{}).then(function(j){toast(j.text||"killed")}).catch(function(e){toast(e.message,true)}).then(ctPoll)}
  $("ct-kill").addEventListener("click",kill);$("ct-banner-kill").addEventListener("click",kill);
  $("ct-stop").addEventListener("click",end);$("ct-end").addEventListener("click",end);$("ct-banner-end").addEventListener("click",end);
  $("ct-hide").addEventListener("click",ctHide);
  $("ct-extend").addEventListener("click",function(){send("/api/control/extend",{minutes:15}).then(function(j){toast(j.text)}).catch(function(e){toast(e.message,true)}).then(ctPoll)});
  function key(k){return function(){ctPush({t:"key",k:k});$("ct-img").focus()}}
  $("ct-tab").addEventListener("click",key("Tab"));$("ct-enter").addEventListener("click",key("Enter"));$("ct-esc").addEventListener("click",key("Escape"));
  $("ct-text-go").addEventListener("click",function(){var t=$("ct-text").value;if(!t)return;$("ct-text").value="";send("/api/control/text",{text:t}).catch(function(e){toast(e.message,true)});t=null;$("ct-img").focus()});
  $("ct-pass-go").addEventListener("click",function(){var t=$("ct-pass").value;if(!t)return;$("ct-pass").value="";send("/api/control/text",{text:t,enter:$("ct-pass-enter").checked}).catch(function(e){toast(e.message,true)});t=null;$("ct-img").focus()});
  document.addEventListener("visibilitychange",function(){if(!document.hidden&&!$("ct").hidden)ctLoop()});
  setInterval(ctTick,1000);setInterval(function(){if(!document.hidden)ctPoll()},8000);ctPoll().then(function(){if(/[?&]basic=1/.test(location.search)&&ct.on)ctShow()})}
ctWire();

var mc={data:null,pick:null};
function mcSend(path,body,msg){return send(path,body).then(function(j){toast(msg||j.text||"done");return mcDraw()}).catch(function(e){toast(e.message,true)})}
function mcDraw(){
  return get("/api/mc").then(function(d){
    mc.data=d;
    var servers=d.servers||[],packs=d.packs||[];
    table("mc-servers",["name","address","pack","max min","public","on"],servers.map(function(s){var r=[s.name,s.address,s.pack||"none",s.max_minutes,s.allow_public?"yes":"no",s.enabled?"on":"off"];return r}));
    var rows=$("mc-servers").querySelectorAll("tr");servers.forEach(function(s,i){var r=rows[i+1];r.classList.add("pick");r.addEventListener("click",function(){mc.pick=s.name;$("mc-sname").value=s.name;$("mc-saddr").value=s.address;$("mc-spack").value=s.pack||"";$("mc-smax").value=s.max_minutes;$("mc-snotes").value=s.notes||"";$("mc-spublic").checked=!!s.allow_public;$("mc-son").checked=!!s.enabled})});
    table("mc-packs",["name","source","loader","mc","java","state"],packs.map(function(p){return [p.name,p.source+(p.source==="instance"?" "+p.instance:p.source==="modrinth"?" "+p.slug:p.has_file?" file":""),p.loader||"?",p.mc_version||"?",p.java||"?",p.state+(p.error?" ("+p.error+")":"")]}));
    var prow=$("mc-packs").querySelectorAll("tr");packs.forEach(function(p,i){var r=prow[i+1];r.classList.add("pick");r.addEventListener("click",function(){$("mc-pname").value=p.name;$("mc-psource").value=p.source;$("mc-pinst").value=p.instance||"";$("mc-pslug").value=p.slug||"";$("mc-pver").value=p.version_id||"";$("mc-ploader").value=p.loader||"";$("mc-pmc").value=p.mc_version||"";$("mc-pjava").value=p.java||""})});
    var sel=$("mc-spack"),keep=sel.value;sel.replaceChildren();var none=el("option","no pack");none.value="";sel.appendChild(none);packs.forEach(function(p){var o=el("option",p.name);o.value=p.name;sel.appendChild(o)});sel.value=keep;
    $("mc-ports").value=(d.ports||[]).join(",");
    table("mc-log",["when","what","who","detail","result"],(d.log||[]).map(function(r){return [day(r.ts),r.tool,r.who||"owner",r.args,r.outcome]}))
  }).catch(function(){$("mc-servers").replaceChildren(el("tr",null))})}
function mcWire(){
  function srv(){var m=parseInt($("mc-smax").value,10);return {name:$("mc-sname").value,address:$("mc-saddr").value,pack:$("mc-spack").value,max_minutes:isNaN(m)?60:m,notes:$("mc-snotes").value,allow_public:$("mc-spublic").checked,enabled:$("mc-son").checked}}
  $("mc-ssave").addEventListener("click",function(){mcSend("/api/mc/server",srv())});
  $("mc-sdel").addEventListener("click",function(){mcSend("/api/mc/server/del",{name:$("mc-sname").value})});
  $("mc-sjoin").addEventListener("click",function(){mcSend("/api/mc/join",{server:$("mc-sname").value})});
  $("mc-ports-go").addEventListener("click",function(){mcSend("/api/launchers/do",{launcher:"minecraft",action:"ports",value:$("mc-ports").value})});
  function pack(){return {name:$("mc-pname").value,source:$("mc-psource").value,instance:$("mc-pinst").value,slug:$("mc-pslug").value,version_id:$("mc-pver").value,loader:$("mc-ploader").value,mc_version:$("mc-pmc").value,java:$("mc-pjava").value}}
  $("mc-psave").addEventListener("click",function(){mcSend("/api/mc/pack",pack())});
  $("mc-pdel").addEventListener("click",function(){mcSend("/api/mc/pack/del",{name:$("mc-pname").value})});
  $("mc-pinstall").addEventListener("click",function(){mcSend("/api/mc/install",{name:$("mc-pname").value})});
  $("mc-upload").addEventListener("click",function(){
    var f=$("mc-file").files[0],name=$("mc-pname").value;
    if(!f){toast("pick a .mrpack or .zip first",true);return}
    if(!name){toast("name the pack first",true);return}
    var ext=/\.mrpack$/i.test(f.name)?"mrpack":/\.zip$/i.test(f.name)?"zip":"";
    if(!ext){toast("only .mrpack or .zip",true);return}
    var cap=(mc.data&&mc.data.cap_mb||1024)*1048576;if(f.size>cap){toast("that file is over the size limit",true);return}
    var step=3*1048576,pos=0,id="";
    function prog(){$("mc-prog").textContent=Math.min(100,Math.round(pos*100/f.size))+"%"}
    function b64(buf){var s="",u=new Uint8Array(buf);for(var i=0;i<u.length;i+=8192)s+=String.fromCharCode.apply(null,u.subarray(i,i+8192));return btoa(s)}
    function next(){
      if(pos>=f.size)return send("/api/mc/upload/finish",{id:id,ext:ext,name:name,instance:$("mc-pinst").value,loader:$("mc-ploader").value,mc_version:$("mc-pmc").value,java:$("mc-pjava").value}).then(function(j){toast(j.text);$("mc-prog").textContent="";return mcDraw()});
      return f.slice(pos,pos+step).arrayBuffer().then(function(buf){return send("/api/mc/upload/chunk",{id:id,data:b64(buf)})}).then(function(){pos+=step;prog();return next()})}
    $("mc-upload").disabled=true;$("mc-prog").textContent="0%";
    send("/api/mc/upload/begin",{}).then(function(j){id=j.id;return next()}).catch(function(e){toast(e.message,true);$("mc-prog").textContent=""}).then(function(){$("mc-upload").disabled=false})})}
mcWire();

var loaders={
  overview:function(){return get("/api/overview").then(views.overview)},
  chat:function(){return get("/api/chat").then(views.chat)},
  voice:function(){return Promise.all([gmDraw(),mcDraw(),get("/api/voice").then(views.voice),get("/api/avatar/menu").then(function(m){return get("/api/activity").then(function(a){return a},function(){return null}).then(function(a){amDraw(m,a)})},function(){$("am-now").textContent="the menu needs the new bot build"})])},
  profile:function(){return get("/api/profile").then(views.profile)},
  images:function(){return Promise.all([get("/api/images").then(views.images),loadRefs()])},
  favorites:function(){return favDirty||!fav.page?favReset():Promise.resolve()},
  training:function(){return Promise.all([get("/api/training").then(views.training),loadActivity(false)])},
  memory:loadMemory,
  persona:function(){return get("/api/persona").then(views.persona)},
  tools:function(){return get("/api/tools").then(views.tools)},
  logs:function(){return Promise.all([get("/api/logs").then(views.logs),get("/api/gpu").then(views.gpu)])},
  server:function(){return Promise.all([get("/api/server").then(views.server),get("/api/talk").then(views.talk),get("/api/filter").then(views.filter),get("/api/watch").then(views.watch),get("/api/activity").then(views.activity,function(){views.activity(null)})])},
  avatar:function(){return get("/api/avatar").then(avatarTab).then(function(){return get("/api/avatar/scene").then(sceneBox,function(){$("av-scene-now").textContent="backgrounds need the new bot build"})})}
};

function load(name){if(!name||busy===name)return;busy=name;var p=loaders[name]();p.catch(function(e){toast(name+": "+e.message,true)}).then(function(){if(busy===name)busy=false})}
function schedule(){clearTimeout(timer);if(document.hidden||!current||!EVERY[current])return;timer=setTimeout(function(){load(current);schedule()},EVERY[current])}
function show(name){if(!loaders[name])name="overview";current=name;TABS.forEach(function(t){$("t-"+t[0]).hidden=t[0]!==name;var b=$("tab-"+t[0]);b.setAttribute("aria-selected",t[0]===name?"true":"false")});
  try{localStorage.setItem("cinder.tab",name)}catch(e){}
  if(location.hash!=="#"+name)history.replaceState(null,"","#"+name);
  busy=false;load(name);schedule();var b=$("tab-"+name);if(b.scrollIntoView)b.scrollIntoView({block:"nearest",inline:"nearest"})}

var KEYS="1234567890-=";
var nav=$("tabs");TABS.forEach(function(t,i){var b=el("button",t[1]);b.type="button";b.id="tab-"+t[0];b.setAttribute("role","tab");var k=el("kbd",t[0]==="favorites"?"f":i<9?String(i+1):KEYS.charAt(i));b.appendChild(k);b.addEventListener("click",function(){show(t[0])});nav.appendChild(b)});
window.addEventListener("hashchange",function(){var h=location.hash.slice(1);if(h&&h!==current)show(h)});
document.addEventListener("keydown",function(e){if(lbShown){if(e.key==="Escape")lbClose();else if(e.key==="ArrowRight")lbStep(1);else if(e.key==="ArrowLeft")lbStep(-1);else return;e.preventDefault();return}
  if(e.ctrlKey||e.metaKey||e.altKey||typing())return;if(e.key==="f"){e.preventDefault();show("favorites");return}var n=KEYS.indexOf(e.key);if(n>=0&&TABS[n]){e.preventDefault();show(TABS[n][0])}});
document.addEventListener("visibilitychange",function(){if(document.hidden){clearTimeout(timer)}else{pollStrip();load(current);schedule()}});

function chosen(){return $("ch-channel").value}
$("ch-channel").addEventListener("change",function(){try{localStorage.setItem("cinder.channel",chosen())}catch(e){}});
var box=$("ch-text"),sug=$("ch-suggest"),picks=[],pickAt=0,mentionTimer=null;
function mentionWord(){var v=box.value.slice(0,box.selectionStart);var m=/(^|\s)@([^\s@<>]{1,32})$/.exec(v);return m?m[2]:null}
function drawSuggest(){sug.replaceChildren();if(!picks.length){sug.hidden=true;return}picks.forEach(function(p,i){var b=button(p.name,i===pickAt?"pick":"",function(){usePick(p)});sug.appendChild(b)});sug.hidden=false}
function usePick(p){var end=box.selectionStart;var before=box.value.slice(0,end).replace(/@([^\s@<>]{1,32})$/,"<@"+p.id+"> ");box.value=before+box.value.slice(end);box.selectionStart=box.selectionEnd=before.length;picks=[];drawSuggest();box.focus();count()}
function count(){$("ch-count").textContent=box.value.length+" / 1900"}
box.addEventListener("input",function(){count();var w=mentionWord();clearTimeout(mentionTimer);if(!w){picks=[];drawSuggest();return}mentionTimer=setTimeout(function(){get("/api/members?q="+encodeURIComponent(w)).then(function(j){picks=j.members.slice(0,8);pickAt=0;drawSuggest()}).catch(function(){})},150)});
box.addEventListener("keydown",function(e){if(!sug.hidden&&picks.length){if(e.key==="ArrowDown"){pickAt=(pickAt+1)%picks.length;drawSuggest();e.preventDefault();return}if(e.key==="ArrowUp"){pickAt=(pickAt+picks.length-1)%picks.length;drawSuggest();e.preventDefault();return}if(e.key==="Enter"||e.key==="Tab"){usePick(picks[pickAt]);e.preventDefault();return}if(e.key==="Escape"){picks=[];drawSuggest();return}}
  if(e.key==="Enter"&&(e.ctrlKey||e.metaKey)){e.preventDefault();$("ch-send").click()}});
box.addEventListener("blur",function(){setTimeout(function(){picks=[];drawSuggest()},200)});
$("ch-send").addEventListener("click",function(){var t=box.value.trim(),c=chosen();if(!t||!c){toast("pick a channel and type something",true);return}var body={channel:c,text:t};var r=$("ch-reply").value.trim();if(r)body.reply_to=r;
  quiet(act("/api/send",body,"sent",function(){box.value="";$("ch-reply").value="";count()}))});
$("ch-typing").addEventListener("click",function(){quiet(act("/api/typing",{channel:chosen()},"typing for 8s"))});
$("st-go").addEventListener("click",function(){var h=$("st-hint").value.trim();if(!h){toast("say what she should do",true);return}var now=$("st-now").checked;quiet(act("/api/steer",{channel:chosen(),hint:h,now:now},now?"she's on it":"she'll use it on her next turn there",function(){$("st-hint").value=""}))});
$("re-go").addEventListener("click",function(){var id=$("re-id").value.trim(),e=$("re-emoji").value.trim();if(!id||!e){toast("message id and emoji",true);return}quiet(act("/api/react",{channel:chosen(),message:id,emoji:e},"reacted"))});

$("vo-channel").addEventListener("change",function(){this.dataset.touched="1"});
$("vo-join").addEventListener("click",function(){quiet(act("/api/voice/join",{channel:$("vo-channel").value},"joining"))});
$("vo-leave").addEventListener("click",function(){quiet(act("/api/voice/leave",{},"left"))});
$("vo-speak").addEventListener("click",function(){var t=$("vo-say").value.trim();if(!t){toast("type something",true);return}quiet(act("/api/voice/speak",{text:t},"speaking"))});
$("vo-preview").addEventListener("click",function(){preview($("vo-say").value.trim())});
$("vo-save").addEventListener("click",function(){var t=tuneNow();t.self_voice=$("vo-self").checked;quiet(act("/api/voice/tune",t,"voice saved"))});
$("vo-reset").addEventListener("click",function(){send("/api/voice/reset",{}).then(function(j){["pitch","tempo","length"].forEach(function(k){var i=$("tune-"+k);if(i){i.value=j.tune[k];i.dispatchEvent(new Event("input"))}});toast("voice reset")}).catch(function(e){toast(e.message,true)})});
$("vo-try").addEventListener("click",function(){preview($("vo-say").value.trim()||"hey it's cinder, how do i sound now? [giggle]")});
$("vo-tagcheck").addEventListener("click",function(){var t=$("vo-tagtext").value.trim();if(!t)return;send("/api/voice/tags",{text:t}).then(function(j){var o=$("vo-tagout");o.hidden=false;o.textContent="TTS gets: "+(j.spoken||"(nothing)")+"\nchat shows: "+j.typed+"\ntags: "+(j.tags.join(", ")||"none")}).catch(function(e){toast(e.message,true)})});
$("vo-taghear").addEventListener("click",function(){preview($("vo-tagtext").value.trim())});

$("pf-self").addEventListener("change",function(){quiet(act("/api/switch",{name:"profile",on:this.checked},"self editing "+(this.checked?"on":"off")))});
$("pf-sgo").addEventListener("click",function(){quiet(profileSet("/api/profile/status",{kind:$("pf-kind").value,text:$("pf-stext").value},"status set"))});
$("pf-bgo").addEventListener("click",function(){quiet(profileSet("/api/profile/bio",{text:$("pf-btext").value},"bio set"))});
$("pf-pgo").addEventListener("click",function(){quiet(profileSet("/api/profile/pronouns",{text:$("pf-ptext").value},"pronouns set"))});
$("pf-ugo").addEventListener("click",function(){var n=$("pf-utext").value.trim();if(!confirm("rename her to "+n+"? discord only allows 2 an hour"))return;quiet(profileSet("/api/profile/username",{text:n},"renamed"))});
$("pf-pgo2").addEventListener("click",function(){var kind=$("pf-pkind").value,url=$("pf-url").value.trim(),file=$("pf-file").files[0];
  if(url){quiet(profileSet("/api/profile/picture",{kind:kind,url:url},kind+" set"));return}
  if(!file){toast("pick a file or paste a link",true);return}
  if(file.size>8*1048576){toast("max 8 MB",true);return}
  var r=new FileReader();r.addEventListener("load",function(){quiet(profileSet("/api/profile/picture",{kind:kind,data:String(r.result)},kind+" set").then(function(){$("pf-file").value=""}))});r.readAsDataURL(file)});

$("im-go").addEventListener("click",function(){var p=$("im-prompt").value.trim();if(!p){toast("what should she draw",true);return}var b=this;b.disabled=true;toast("drawing, this takes a bit...");
  send("/api/images/make",{prompt:p,mine:$("im-mine").checked}).then(function(j){var r=$("im-result");r.replaceChildren();var img=el("img");img.alt=p;img.src=base+"/api/gallery/"+j.name;r.appendChild(img);r.appendChild(heart(j.name));pick({name:j.name,prompt:p,ts:Date.now()/1000,bytes:null});toast("done");load("images")}).catch(function(e){toast(e.message,true)}).then(function(){b.disabled=false})});
$("im-post").addEventListener("click",function(){if(!picked){toast("pick a picture",true);return}quiet(act("/api/images/post",{name:picked.name,channel:$("im-channel").value},"posted"))});
function useAs(kind){if(!picked){toast("pick a picture",true);return}quiet(act("/api/images/use",{name:picked.name,kind:kind,force:$("im-force").checked},kind+" set"))}
$("im-avatar").addEventListener("click",function(){useAs("avatar")});
$("im-banner").addEventListener("click",function(){useAs("banner")});
$("im-lsave").addEventListener("click",function(){quiet(act("/api/persona/save",{name:"look",text:$("im-look").value},"look saved",function(){loaded.persona=false}))});

$("rf-on").addEventListener("change",function(){var on=this.checked;send("/api/refs/settings",{enabled:on}).then(function(j){toast("references "+(on?"on":"off"));drawRefs(j)}).catch(function(e){toast(e.message,true)})});
$("rf-scale").addEventListener("input",function(){$("rf-scalelabel").textContent="strength "+(+this.value).toFixed(2)});
$("rf-scale").addEventListener("change",function(){send("/api/refs/settings",{scale:+this.value}).then(function(j){toast("strength saved");drawRefs(j)}).catch(function(e){toast(e.message,true)})});
$("rf-file").addEventListener("change",function(){uploadRefs(this.files)});
var drop=$("rf-drop");["dragenter","dragover"].forEach(function(n){drop.addEventListener(n,function(e){e.preventDefault();drop.classList.add("over")})});
["dragleave","drop"].forEach(function(n){drop.addEventListener(n,function(e){e.preventDefault();drop.classList.remove("over")})});
drop.addEventListener("drop",function(e){uploadRefs(e.dataTransfer&&e.dataTransfer.files)});
$("rf-test").addEventListener("click",function(){var b=this;b.disabled=true;toast("drawing her with the references...");
  send("/api/refs/test",{prompt:$("rf-prompt").value.trim()}).then(function(j){var r=$("rf-result");r.replaceChildren();var img=el("img");img.src=base+"/api/gallery/"+j.name;img.alt="test render";r.appendChild(img);r.appendChild(heart(j.name));r.appendChild(el("div","used "+j.used+" references at strength "+j.scale+(j.enabled?"":" (the switch is off, her normal selfies won't use them yet)"),"dim"));toast("done")}).catch(function(e){toast(e.message,true)}).then(function(){b.disabled=false})});

$("tr-check").addEventListener("click",function(){var b=this;b.disabled=true;toast("checking, importing torch can take a minute...");get("/api/training/check").then(function(j){toast(j.ok?"ready to train":"not ready, see the list",!j.ok);load("training")}).catch(function(e){toast(e.message,true)}).then(function(){b.disabled=false})});
$("tr-start").addEventListener("click",function(){var c=$("tr-confirm").value.trim();if(c!=="RETRAIN"){toast("type RETRAIN first",true);return}var b=this;b.disabled=true;toast("checking and unloading her models...");
  send("/api/training/start",{confirm:c}).then(function(){toast("training started");$("tr-confirm").value=""}).catch(function(e){toast(e.message,true)}).then(function(){load("training")})});
$("tr-auto").addEventListener("change",function(){var on=this.checked;send("/api/train/settings",{auto:on}).then(function(){toast(on?"auto retrain on":"auto retrain off");return loadActivity(true)}).catch(function(e){toast(e.message,true);loadActivity(true)})});
function saveMin(key,name){return function(){var o={};o[key]=+this.value;send("/api/train/settings",o).then(function(){toast(name+" saved");return loadActivity(true)}).catch(function(e){toast(e.message,true);loadActivity(true)})}}
$("tr-minh").addEventListener("change",saveMin("min_hours","hours"));
$("tr-minm").addEventListener("change",saveMin("min_messages","messages"));
function atDone(msg){return function(){toast(msg);return loadActivity(true)}}
$("tr-at-set").addEventListener("click",function(){var v=$("tr-at").value;if(!v){toast("pick a time first",true);return}send("/api/train/settings",{at:v,daily:$("tr-at-daily").checked}).then(atDone("start time set")).catch(function(e){toast(e.message,true)})});
$("tr-at-clear").addEventListener("click",function(){send("/api/train/settings",{at:null}).then(atDone("start time cleared")).catch(function(e){toast(e.message,true)})});
$("tr-win").addEventListener("change",function(){send("/api/train/settings",{hours:+this.value}).then(function(){toast("window is "+$("tr-win").value+" hours");return loadActivity(true)}).catch(function(e){toast(e.message,true);loadActivity(true)})});
$("tr-cancel").addEventListener("click",function(){if(!confirm("stop training? the half-made adapter gets thrown away"))return;toast("stopping...");quiet(act("/api/training/cancel",{},"training cancelled"))});
$("tr-toolcheck").addEventListener("click",function(){quiet(act("/api/training/toolcheck",{},"tool check started, takes a few minutes"))});
$("tr-rollback").addEventListener("click",function(){var c=$("tr-rbconfirm").value.trim();if(c!=="rollback"){toast("type rollback first",true);return}quiet(act("/api/training/rollback",{confirm:c},"rolled back",function(j){toast("now on "+j.now);$("tr-rbconfirm").value=""}))});

var searchTimer=null;
$("me-q").addEventListener("input",function(){clearTimeout(searchTimer);searchTimer=setTimeout(function(){factQ=$("me-q").value.trim();quiet(loadMemory())},250)});
$("me-add").addEventListener("click",function(){var t=$("me-new").value.trim();if(!t)return;quiet(act("/api/facts/add",{text:t,about:$("me-about").value.trim(),kind:$("me-kind").value||"fact",weight:parseInt($("me-weight").value,10)},"note added",function(){$("me-new").value=""}))});
["me-fabout","me-fkind","me-fweight"].forEach(function(id){$(id).addEventListener("change",function(){quiet(loadMemory())})});
$("me-reflectgo").addEventListener("click",function(){quiet(act("/api/memory/reflect",{},"reflection queued"))});
$("me-wipego").addEventListener("click",function(){var c=$("me-wipe").value.trim();if(c!=="wipe"){toast("type wipe first",true);return}quiet(act("/api/facts/wipe",{confirm:c},"notes wiped",function(){$("me-wipe").value=""}))});
$("me-export").addEventListener("click",function(){get("/api/training/count").then(function(j){$("me-exported").textContent=j.examples+" examples from "+j.people+" people"}).catch(function(e){toast(e.message,true)})});

$("pe-file").addEventListener("change",function(){var t=$("pe-text");if(t.value!==t.dataset.orig&&!confirm("drop your unsaved edits?")){this.value=editing;return}editing=this.value;showFile()});
$("pe-diff").addEventListener("click",function(){send("/api/persona/diff",{name:editing,text:$("pe-text").value}).then(function(j){showDiff(j.diff)}).catch(function(e){toast(e.message,true)})});
$("pe-save").addEventListener("click",function(){var text=$("pe-text").value;send("/api/persona/diff",{name:editing,text:text}).then(function(j){if(j.same){toast("nothing changed");return}showDiff(j.diff);if(!confirm("save these changes? a backup is made first"))return;return act("/api/persona/save",{name:editing,text:text},"saved, backup made",function(){loaded.persona=false;loaded.look=false})}).catch(function(e){toast(e.message,true)})});
$("pe-reload").addEventListener("click",function(){quiet(act("/api/persona/reload",{},"she re-read her persona"))});
$("pe-reset").addEventListener("click",function(){showFile()});

$("to-slurgo").addEventListener("click",function(){var t=$("to-slur").value;if(!t.trim())return;send("/api/check/slur",{text:t}).then(function(j){var o=$("to-slurout");o.replaceChildren(j.blocked?pill("blocked: "+j.reason,"bad"):pill("allowed","ok"))}).catch(function(e){toast(e.message,true)})});
$("to-echogo").addEventListener("click",function(){var a=$("to-echo1").value,b=$("to-echo2").value;if(!a.trim())return;var body={text:a,against:b};if(chosen())body.channel=chosen();send("/api/check/echo",body).then(function(j){var o=$("to-echoout");o.replaceChildren(pill(j.echo?"echoes them":"not an echo",j.echo?"bad":"ok"),document.createTextNode(" "),pill(j.repeats_herself?"repeats herself":"new for her",j.repeats_herself?"bad":"ok"))}).catch(function(e){toast(e.message,true)})});

$("lg-q").addEventListener("input",drawLog);$("lg-level").addEventListener("change",drawLog);
$("lg-pause").addEventListener("click",function(){paused=!paused;this.textContent=paused?"Resume":"Pause";this.classList.toggle("on",paused);$("lg-out").classList.toggle("paused",paused);if(!paused)load("logs")});
$("lg-dl").addEventListener("click",function(){fetch(base+"/api/logs.txt",{credentials:"same-origin",cache:"no-store"}).then(function(r){if(!r.ok)throw new Error("http "+r.status);return r.blob()}).then(function(b){var a=el("a");a.href=URL.createObjectURL(b);a.download="cinder-log-"+new Date().toISOString().slice(0,19).replace(/:/g,"")+".txt";document.body.appendChild(a);a.click();setTimeout(function(){URL.revokeObjectURL(a.href);a.remove()},1000)}).catch(function(e){toast(e.message,true)})});

$("sv-selfstatus").addEventListener("change",function(){quiet(act("/api/switch",{name:"self_status",on:this.checked},"auto status "+(this.checked?"on":"off")))});
$("sv-pingtoggle").addEventListener("click",function(){var on=!this.dataset.on;quiet(act("/api/switch",{name:"pings",on:on},"pings "+(on?"on":"off")))});
$("sv-pingnow").addEventListener("click",function(){if(confirm("ping everyone who isn't verified now?"))quiet(act("/api/server/ping",{},"pinged",function(j){toast("pinged "+j.pinged+" people")}))});
function setupRun(path,word){var c=$("sv-confirm").value.trim();if(c!==word){toast("type "+word+" first",true);return}toast("running "+word+"...");quiet(act(path,{confirm:c},word+" done",function(j){var o=$("sv-report");o.hidden=false;o.textContent=j.report;$("sv-confirm").value=""}))}
$("sv-setup").addEventListener("click",function(){setupRun("/api/server/setup","setup")});
$("sv-undo").addEventListener("click",function(){setupRun("/api/server/undo","undo")});
$("sv-watchtoggle").addEventListener("click",function(){quiet(act("/api/watch/toggle",{on:!this.dataset.on},"saved"))});
$("sv-watchopen").addEventListener("click",function(){quiet(act("/api/watch/open",{open:!this.dataset.on},"saved"))});
$("sv-watchblock").addEventListener("click",function(){quiet(act("/api/watch/block",{action:"add",name:$("sv-watchname").value},"blocked"))});
$("sv-watchunblock").addEventListener("click",function(){quiet(act("/api/watch/block",{action:"remove",name:$("sv-watchname").value},"unblocked"))});
$("sv-watchstop").addEventListener("click",function(){quiet(act("/api/watch/stop_all",{},"stopped everyone"))});
$("sv-watchadd").addEventListener("click",function(){quiet(act("/api/watch/allow",{action:"add",name:$("sv-watchname").value},"allowed"))});
$("sv-watchrm").addEventListener("click",function(){quiet(act("/api/watch/allow",{action:"remove",name:$("sv-watchname").value},"removed"))});
$("sv-actenabled").addEventListener("click",function(){quiet(act("/api/activity/enabled",{on:!this.dataset.on},"saved"))});
$("sv-actscreen").addEventListener("click",function(){quiet(act("/api/activity/screen",{on:!this.dataset.on},"saved"))});
$("sv-actlive").addEventListener("click",function(){quiet(act("/api/activity/live",{on:!this.dataset.on},"saved",function(j){if(j.said)toast(j.said)}))});
$("sv-actkill").addEventListener("click",function(){if(confirm("lock her screen and end every activity session?"))quiet(act("/api/activity/kill",{},"activity locked"))});
$("sv-talktoggle").addEventListener("click",function(){quiet(act("/api/talk/set",{on:!this.dataset.on},"saved"))});
$("sv-preset").addEventListener("change",function(){quiet(act("/api/talk/set",{preset:this.value},"preset "+this.value))});
$("sv-flsave").addEventListener("click",function(){var p={};document.querySelectorAll("#sv-flpresets input").forEach(function(c){if(!c.disabled)p[c.dataset.id]=c.checked});quiet(act("/api/filter/set",{presets:p,custom:$("sv-flcustom").value.split("\n").map(function(x){return x.trim()}).filter(Boolean),whole_word:$("sv-flwhole").checked},"filter saved"))});
$("sv-flai").addEventListener("click",function(){quiet(act("/api/filter/set",{ai_on:!this.dataset.on},"saved"))});
$("sv-flmodelsave").addEventListener("click",function(){quiet(act("/api/filter/set",{model:$("sv-flmodel").value.trim()},"model saved"))});
$("sv-unquiet").addEventListener("click",function(){quiet(act("/api/talk/unquiet",{},"quiet mode ended"))});
$("sv-caps").addEventListener("click",function(){quiet(act("/api/talk/set",{caps:{per_hour:+$("sv-perhour").value,gap:+$("sv-gap").value,replies:+$("sv-replies").value,react:+$("sv-react").value}},"caps saved"))});
$("sv-unload").addEventListener("click",function(){quiet(act("/api/unload",{},"models unloaded"))});
$("sv-restart").addEventListener("click",function(){if(confirm("set the restart flag? nothing restarts by itself"))quiet(act("/api/restart",{},"restart asked for"))});

$("fv-sort").addEventListener("change",function(){quiet(favReset())});
var favTimer=null;$("fv-q").addEventListener("input",function(){clearTimeout(favTimer);favTimer=setTimeout(function(){quiet(favReset())},250)});
$("fv-more").addEventListener("click",function(){quiet(favMore())});
if(window.IntersectionObserver)new IntersectionObserver(function(es){if(es[0].isIntersecting&&current==="favorites"&&fav.page)quiet(favMore())},{rootMargin:"600px"}).observe($("fv-end"));
$("lb-close").addEventListener("click",lbClose);$("lb-prev").addEventListener("click",function(){lbStep(-1)});$("lb-next").addEventListener("click",function(){lbStep(1)});
var touchX=null;$("lb").addEventListener("touchstart",function(e){touchX=e.touches[0].clientX},{passive:true});
$("lb").addEventListener("touchend",function(e){if(touchX==null)return;var dx=e.changedTouches[0].clientX-touchX;touchX=null;if(Math.abs(dx)>50)lbStep(dx<0?1:-1)});
$("lb-fav").addEventListener("click",function(){var it=lbItem();if(!it||!confirm("remove from favorites?"))return;send("/api/favs/remove",{id:it.id}).then(function(){toast("removed");Object.keys(hearted).forEach(function(k){if(hearted[k]===it.id)delete hearted[k]});var i=fav.items.indexOf(it);fav.items.splice(i,1);var g=$("fv-grid");g.replaceChildren();fav.items.forEach(function(x,n){g.appendChild(favTile(x,n))});if(lbAt>=fav.items.length)lbAt=fav.items.length-1;lbDraw()}).catch(function(e){toast(e.message,true)})});
$("lb-edit").addEventListener("click",function(){var it=lbItem();if(!it)return;var t=prompt("note (max 300)",it.note||"");if(t==null)return;send("/api/favs/note",{id:it.id,note:t}).then(function(j){it.note=j.item.note;favSave(it);lbDraw();toast("note saved")}).catch(function(e){toast(e.message,true)})});
$("lb-copy").addEventListener("click",function(){var it=lbItem();if(!it||!it.prompt)return;quiet(navigator.clipboard.writeText(it.prompt).then(function(){toast("prompt copied")}))});

var start=location.hash.slice(1);if(!loaders[start]){try{start=localStorage.getItem("cinder.tab")}catch(e){start=null}}
show(start||"overview");pollStrip();setInterval(pollStrip,5000);count();
})();
