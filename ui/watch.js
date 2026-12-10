(function(){
"use strict";
var base=document.body.dataset.base||"";
var csrf=document.body.dataset.csrf||"";
var me=null,run=null,stream=null,timer=null,poll=null,sending=false;
function $(id){return document.getElementById(id)}
function toast(msg,bad){var t=$("toast");t.textContent=msg;t.className=bad?"bad":"";t.hidden=false;clearTimeout(toast.t);toast.t=setTimeout(function(){t.hidden=true},4000)}
function parse(r){return r.json().catch(function(){return {}}).then(function(j){if(!r.ok){var e=new Error(j.error||("http "+r.status));e.status=r.status;throw e}return j})}
function get(path){return fetch(base+path,{credentials:"same-origin",cache:"no-store"}).then(parse)}
function send(path,body,extra,again){
  var h={"Content-Type":"application/json","X-Cinder-Ask":"1","X-Cinder-Csrf":csrf};
  Object.keys(extra||{}).forEach(function(k){h[k]=extra[k]});
  return fetch(base+path,{method:"POST",credentials:"same-origin",cache:"no-store",headers:h,body:JSON.stringify(body||{})}).then(function(r){
    if(r.status===403&&!again){return r.clone().json().catch(function(){return {}}).then(function(j){
      if(/csrf/.test(j.error||""))return fetch(base+"/api/session",{credentials:"same-origin"}).then(function(s){return s.json()}).then(function(s){csrf=s.csrf;return send(path,body,extra,true)});
      return parse(r)})}
    return parse(r)})}
function show(which){["blocked","setup","running"].forEach(function(id){$(id).hidden=id!==which});$("live").hidden=which!=="running"}
function block(text){$("blocked-text").textContent=text;show("blocked")}

function start(){
  get("/api/me").then(function(j){
    me=j;$("who").textContent=j.user;
    if(!j.on)return block("Watching is switched off right now.");
    if(!j.allowed)return block(j.open?"Sharing isn't available for you right now. Ask the owner.":"Sharing is closed right now, only people the owner added can share. Ask the owner to add you.");
    $("vision-warn").hidden=!!j.vision;
    var md=navigator.mediaDevices,canScreen=!!(md&&md.getDisplayMedia),canCam=!!(md&&md.getUserMedia);
    $("go-screen").hidden=!canScreen;$("go-camera").hidden=!canCam;
    var note=$("phone-note");
    if(!canCam){note.textContent="This browser can't share anything. Open this page over https in Safari, Chrome or Firefox.";note.hidden=false}
    else if(!canScreen){note.textContent="Your browser (iPhone and iPad Safari, and most phone browsers) doesn't allow screen sharing, so you can only share your camera here. Screen sharing works from a computer.";note.hidden=false}
    else note.hidden=true;
    show("setup");
  }).catch(function(e){block(e.message)})
}
$("consent").addEventListener("change",function(){$("go-screen").disabled=$("go-camera").disabled=!this.checked});
$("go-screen").addEventListener("click",function(){begin("screen")});
$("go-camera").addEventListener("click",function(){begin("camera")});

function begin(kind){
  var ask=kind==="camera"?navigator.mediaDevices.getUserMedia({video:{width:{ideal:1280},height:{ideal:720}},audio:false}):navigator.mediaDevices.getDisplayMedia({video:{frameRate:5},audio:false});
  ask.then(function(s){
    stream=s;
    return send("/api/start",{kind:kind,consent:$("consent").checked===true}).then(function(j){
      run={sid:j.sid,token:j.token,kind:kind,misses:0};
      var v=$("preview");v.srcObject=s;v.play().catch(function(){});
      s.getVideoTracks()[0].addEventListener("ended",function(){finish("Sharing ended")});
      $("live-text").textContent="Cinder is watching your "+(kind==="camera"?"camera":"screen");
      $("status").textContent="Sharing your "+kind+". A small picture goes to her every few seconds.";
      show("running");schedule(500);poll=setInterval(refresh,5000);refresh();
    })
  }).catch(function(e){if(stream){stop_tracks()}toast(e.name==="NotAllowedError"?"You didn't allow sharing":e.message,true)})
}
function stop_tracks(){if(stream){stream.getTracks().forEach(function(t){t.stop()});stream=null}}
function schedule(ms){clearTimeout(timer);timer=setTimeout(tick,ms)}
function tick(){
  if(!run)return;
  var v=$("preview");
  if(!v.videoWidth){return schedule(500)}
  var scale=Math.min(1,me.max_side/Math.max(v.videoWidth,v.videoHeight));
  var c=document.createElement("canvas");c.width=Math.max(16,Math.round(v.videoWidth*scale));c.height=Math.max(16,Math.round(v.videoHeight*scale));
  c.getContext("2d").drawImage(v,0,0,c.width,c.height);
  var q=me.quality,url=c.toDataURL("image/jpeg",q);
  while(url.length*0.75>me.max_bytes&&q>0.2){q-=0.1;url=c.toDataURL("image/jpeg",q)}
  var sid=run.sid;
  send("/api/frame",{sid:sid,frame:url.slice(url.indexOf(",")+1)},{"X-Watch-Token":run.token}).then(function(){
    if(run)run.misses=0;
  }).catch(function(e){
    if(!run)return;
    if(e.status===429)return;
    if(e.status===403||e.status===404||e.status===413){return finish(e.message)}
    run.misses++;if(run.misses>5)finish("Lost the connection")
  }).then(function(){if(run)schedule(Math.max(2000,me.frame_gap*1000+500))})
}
function refresh(){
  if(!run)return;
  get("/api/mine?sid="+encodeURIComponent(run.sid)).then(function(j){
    var ul=$("seeing");ul.textContent="";
    (j.seeing||[]).forEach(function(t){var li=document.createElement("li");li.textContent=t;ul.appendChild(li)});
    if(!j.seeing||!j.seeing.length){var li=document.createElement("li");li.textContent=j.vision?"nothing yet, give it a few seconds":"no vision model set up";ul.appendChild(li)}
    $("status").textContent="Sharing your "+j.kind+", "+j.frames+" pictures sent. Stops by itself in "+Math.round(j.idle_left/60*10)/10+" min if the page goes quiet.";
  }).catch(function(e){if(e.status===404)finish("Sharing stopped")})
}
function finish(why){
  var s=run;run=null;clearTimeout(timer);clearInterval(poll);stop_tracks();
  $("preview").srcObject=null;
  if(s)send("/api/stop",{sid:s.sid}).catch(function(){});
  if(why)toast(why);
  start();
}
$("stop").addEventListener("click",function(){finish("Stopped, she can't see anything now")});
$("stop-top").addEventListener("click",function(){finish("Stopped, she can't see anything now")});
window.addEventListener("pagehide",function(){if(run){fetch(base+"/api/stop",{method:"POST",credentials:"same-origin",keepalive:true,headers:{"Content-Type":"application/json","X-Cinder-Ask":"1","X-Cinder-Csrf":csrf},body:JSON.stringify({sid:run.sid})})}});
start();
})();
