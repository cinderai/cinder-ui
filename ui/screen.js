(function(){
var base=document.body.dataset.base||"",csrf=document.body.dataset.csrf||"";
var $=function(id){return document.getElementById(id)};
var view=$("view"),st={on:false,left:0,at:0,menu:false,flip:0,loaded:false};
function seconds(n){n=Math.max(0,Math.round(n));var m=Math.floor(n/60),s=n%60;return m+":"+(s<10?"0":"")+s}
function get(path){return fetch(base+path,{credentials:"same-origin",cache:"no-store"}).then(function(r){return r.json().catch(function(){return {}}).then(function(j){if(!r.ok)throw new Error(j.error||("http "+r.status));return j})})}
function send(path,body,again){
  return fetch(base+path,{method:"POST",credentials:"same-origin",cache:"no-store",headers:{"Content-Type":"application/json","X-Cinder-Ask":"1","X-Cinder-Csrf":csrf},body:JSON.stringify(body||{})}).then(function(r){
    return r.json().catch(function(){return {}}).then(function(j){
      if(r.status===403&&/csrf/.test(j.error||"")&&!again)return get("/api/session").then(function(s){csrf=s.csrf;return send(path,body,true)});
      if(!r.ok)throw new Error(j.error||("http "+r.status));return j})})}
function say(text,basic){$("msg-text").textContent=text;$("msg-basic").hidden=!basic;$("msg").hidden=false}
function home(){location.href=base+"/"}
function basicView(){location.href=base+"/?basic=1"}
function doc(){try{return view.contentDocument}catch(e){return null}}
function focusView(){try{view.contentWindow.focus()}catch(e){}}
function tap(el){
  var o={bubbles:true,cancelable:true,pointerId:1,pointerType:"mouse",isPrimary:true,button:0};
  try{el.dispatchEvent(new PointerEvent("pointerdown",o))}catch(e){}
  try{el.dispatchEvent(new PointerEvent("pointerup",o))}catch(e){}}
function isOpen(d){return !!(d&&d.querySelector(".sidebar.is-open"))}
function setMenu(on){
  var d=doc();if(!d)return;
  var hide=d.getElementById("cs-hide"),handle=d.querySelector(".toggle-handle");
  if(!hide)return;
  st.flip=Date.now();
  if(on){hide.disabled=true;if(handle&&!isOpen(d))tap(handle)}
  else{if(handle&&isOpen(d))tap(handle);hide.disabled=false}
  st.menu=on;paint()}
function paint(){$("s-menu").setAttribute("aria-pressed",st.menu?"true":"false")}
function sync(){
  var d=doc();if(!d||Date.now()-st.flip<800)return;
  var hide=d.getElementById("cs-hide");if(!hide)return;
  var open=isOpen(d);
  if(st.menu&&!open){hide.disabled=false;st.menu=false;paint()}
  else if(!st.menu&&open){hide.disabled=true;st.menu=true;paint()}}
function load(){
  if(st.loaded)return;st.loaded=true;
  view.addEventListener("load",function(){focusView()});
  view.src=base+"/screen/s/"}
function poll(){
  return get("/api/control").then(function(j){
    st.on=!!j.active;st.left=j.remaining||0;st.at=Date.now();
    if(!j.active){view.removeAttribute("src");say("Control isn't running, her screen is hers again.",false);return}
    var s=j.screen||{};
    if(!s.up){
      if(!st.loaded){say((s.problem||"The smooth view isn't running")+". Opening the basic view.",true);setTimeout(basicView,1200)}
      else say("The stream stopped. You can use the basic view.",true);
      return}
    $("msg").hidden=true;load()}).catch(function(e){if(!st.loaded)say(e.message,true)})}
function tick(){
  if(!st.on){$("s-left").textContent="";return}
  $("s-left").textContent=seconds(st.left-(Date.now()-st.at)/1000)+" left"}
$("s-back").addEventListener("click",home);
$("msg-back").addEventListener("click",home);
$("s-basic").addEventListener("click",basicView);
$("msg-basic").addEventListener("click",basicView);
$("s-menu").addEventListener("click",function(){setMenu(!st.menu);focusView()});
$("s-full").hidden=!document.fullscreenEnabled;
$("s-full").addEventListener("click",function(){
  if(document.fullscreenElement)document.exitFullscreen();else document.documentElement.requestFullscreen().catch(function(){});
  setTimeout(focusView,100)});
$("s-extend").addEventListener("click",function(){send("/api/control/extend",{minutes:15}).then(poll).catch(function(e){say(e.message,true)});focusView()});
$("s-end").addEventListener("click",function(){send("/api/control/end",{}).catch(function(){}).then(home)});
setInterval(tick,1000);setInterval(sync,500);setInterval(poll,5000);
poll()})();
