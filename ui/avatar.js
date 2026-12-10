(function(){
"use strict";
var C=window.AvatarCore,P=C.params(location.search),host=window.AvatarHost||null;
var path=location.pathname.replace(/\/+$/,"");
var tq=P.token?"?token="+encodeURIComponent(P.token):"";
var cv=document.getElementById("gl"),fx=document.getElementById("fx"),note=document.getElementById("note"),fxc=fx.getContext("2d");
var rng=P.seed!=null?C.seeded(P.seed):Math.random;
var atlas=null,layers={},masks={},regs=null,R=null,wire=null,state=C.create(performance.now(),P.lag,{noblink:P.noblink,nomotion:P.nomotion});
var W=1,H=1,cw=1,ch=1,F={k:1,x:0,y:0},mouse=null,mouseAt=-1e9,last=0,fps=0,frames=0,fpsAt=0,events=0,lastType="-",online=false;
var view={fps:P.fps,scale:P.scale,mirror:P.mirror,bgMode:P.transparent?"transparent":"color",bg:P.bg,hud:P.debug,verbose:P.verbose,regions:P.poly||P.debug,masks:P.mask,
  fpsgraph:P.fpsgraph,log:P.log,wire:false,freeze:false,render:P.gl?"webgl2":"canvas2d"};
var paused=false,looping=false;
var S=window.CinderScene&&window.CinderScene.mount?window.CinderScene:null,Q=new URLSearchParams(location.search);
var scened=!!S&&Q.get("scene")!=="off",scene=null,line=0,edge=[],bounds=null,stage=document.getElementById("stage"),bufQ=1,maskSoft=null,sizeTimer=null;
function media(q){return !!(window.matchMedia&&window.matchMedia(q).matches)}
var times=[],errors=[],evlog=[],step=false,prev={},lastFrame=null,listeners=[];

function url(p){return path+p+tq}
function say(t){note.hidden=!t;note.textContent=t||""}
function oops(e){errors.push(String(e&&e.message||e).slice(0,200));if(errors.length>20)errors.shift()}
window.addEventListener("error",function(e){oops(e.message)});

function paintBg(){
  var s=document.body.style,d=document.documentElement.style;
  if(view.bgMode==="checker"){s.background=d.background="repeating-conic-gradient(#3a3d44 0% 25%,#2a2d33 0% 50%) 0 0/24px 24px"}
  else s.background=d.background=view.bgMode==="transparent"?"transparent":scened?"#0b0a0e":view.bg;
}
function clearColor(){return view.bgMode==="color"&&!scened?view.bg:null}

function loadJson(name){if(host)return host.json(name);return fetch(url("/assets/"+encodeURIComponent(name)),{cache:"no-cache",credentials:"same-origin"}).then(function(r){if(!r.ok)throw new Error(name+": http "+r.status);return r.json()})}
function load(name){if(host)return host.image(name);return new Promise(function(ok,bad){var i=new Image();i.decoding="async";i.onload=function(){ok(i)};i.onerror=function(){bad(new Error("couldn't load "+name))};i.src=url("/assets/"+encodeURIComponent(name))})}

function names(a){
  var out={};function add(v){if(typeof v==="string")out[v]=1;else if(v&&typeof v==="object")Object.keys(v).forEach(function(k){add(v[k])})}
  add(a.base);add((a.mouth||{}).visemes);add((a.eyes||{}).states);add((a.eyes||{}).mask);add((a.mouth||{}).mask);if(a.blush)add(a.blush.file);
  return Object.keys(out);
}

function canvasOf(img,w,h){var c=document.createElement("canvas");c.width=w||img.width;c.height=h||img.height;c.getContext("2d").drawImage(img,0,0,c.width,c.height);return c}

function layer(img,f,mask){
  var c=canvasOf(img),g=c.getContext("2d"),w=c.width,h=c.height;
  if(!mask&&!(f>0))return c;
  var d=g.getImageData(0,0,w,h),px=d.data,mp=mask?canvasOf(mask,w,h).getContext("2d").getImageData(0,0,w,h).data:null;
  for(var y=0;y<h;y++){var my=mp?1:C.smooth(0,f,Math.min(y+0.5,h-y-0.5));for(var x=0;x<w;x++){var i=(y*w+x)*4;
    var m=mp?(mp[i]*0.299+mp[i+1]*0.587+mp[i+2]*0.114)/255*(mp[i+3]/255):my*C.smooth(0,f,Math.min(x+0.5,w-x-0.5));if(m<1)px[i+3]*=m}}
  g.putImageData(d,0,0);return c;
}

function tint(mask,w,h){
  var c=canvasOf(mask,w,h),g=c.getContext("2d"),d=g.getImageData(0,0,w,h),px=d.data;
  for(var i=0;i<px.length;i+=4){var l=(px[i]*0.299+px[i+1]*0.587+px[i+2]*0.114)/255*(px[i+3]/255);px[i]=255;px[i+1]=40;px[i+2]=40;px[i+3]=l*120}
  g.putImageData(d,0,0);return c;
}

function overlays(f){
  if(f.bare)return [];
  var list=[],m=atlas.mouth||{},vis=m.visemes||{};
  C.eyeDraws(atlas,f.eyes.cur).forEach(function(d){var L=layers["e:"+d[0]+"|"+d[2]];if(L)list.push([L,d[1],1])});
  function mouth(s,a){var L=layers["m:"+vis[s]];if(L&&a>=0.004&&m.rect)list.push([L,m.rect,a])}
  if(f.mouth.mix<1)mouth(f.mouth.prev,1);mouth(f.mouth.cur,f.mouth.mix<1?f.mouth.mix:1);
  if(atlas.blush&&f.blush>0.01&&layers["b:"+atlas.blush.file])list.push([layers["b:"+atlas.blush.file],atlas.blush.rect,Math.min(1,f.blush)]);
  return list;
}

function head(f){var a=atlas.anchor||[W/2,H/3];return {ax:a[0],ay:a[1],tilt:scened?S.tilt(f.tilt):f.tilt,ox:f.look[0]*0.006*W,oy:f.bob*H+f.look[1]*0.004*H}}
function place(g,f){
  var h=head(f);
  if(view.mirror)g.setTransform(-F.k,0,0,F.k,cw-F.x,F.y);else g.setTransform(F.k,0,0,F.k,F.x,F.y);
  g.translate(h.ax+h.ox,h.ay+h.oy);g.rotate(h.tilt);g.translate(-h.ax,-h.ay);
}

var HEAD="uniform vec2 uSize;uniform vec2 uAnchor;uniform float uTilt;uniform vec2 uOff;uniform vec3 uFit;uniform vec2 uCanvas;uniform float uMirror;"+
  "vec2 rot(vec2 p,float a){float c=cos(a);float s=sin(a);return vec2(p.x*c-p.y*s,p.x*s+p.y*c);}"+
  "vec4 place(vec2 p){vec2 q=rot(p-uAnchor,uTilt)+uAnchor+uOff;vec2 s=q*uFit.z+uFit.xy;if(uMirror>0.5){s.x=uCanvas.x-s.x;}vec2 c=s/uCanvas*2.0-1.0;return vec4(c.x,-c.y,0.0,1.0);}";
var VS_MESH="#version 300 es\nprecision highp float;\nin vec2 aPos;in vec4 aW;in vec4 aT;uniform vec2 uPiv[4];uniform vec4 uAng;uniform vec4 uBend;uniform float uWave;uniform float uPhase;uniform float uSeg;"+HEAD+
  "out vec2 vUv;void main(){vec2 p=aPos;vec2 d=vec2(0.0);for(int i=0;i<4;i++){float t=aT[i];float a=uAng[i]*mix(1.0,t,uBend[i]);if(i==2){a+=uWave*sin(uPhase*1.7-t*uSeg)*t;}d+=aW[i]*(rot(p-uPiv[i],a)+uPiv[i]-p);}gl_Position=place(p+d);vUv=aPos/uSize;}";
var VS_QUAD="#version 300 es\nprecision highp float;\nin vec2 aPos;uniform vec4 uRect;"+HEAD+"out vec2 vUv;void main(){gl_Position=place(uRect.xy+aPos*uRect.zw);vUv=aPos;}";
var FS="#version 300 es\nprecision highp float;\nin vec2 vUv;uniform sampler2D uTex;uniform float uAlpha;out vec4 o;void main(){o=texture(uTex,vUv)*uAlpha;}";

function grid(n){
  var vs=[],ix=[],fall=Math.max(4,Math.min(W,H)*0.04);
  for(var j=0;j<=n;j++)for(var i=0;i<=n;i++){var x=W*i/n,y=H*j/n,info=C.weigh(x,y,regs,fall);vs.push({x:x,y:y,info:info})}
  for(j=0;j<n;j++)for(i=0;i<n;i++){var a=j*(n+1)+i,b=a+1,c=a+n+1,d=c+1;ix.push([a,b,c,b,d,c])}
  return {n:n,vs:vs,ix:ix};
}
function rgb(hex){return [1,3,5].map(function(i){return parseInt(hex.substr(i,2),16)/255})}

function makeGL(c,hidden){
  var g=c.getContext("webgl2",{alpha:true,premultipliedAlpha:true,antialias:true,preserveDrawingBuffer:false});
  if(!g)return null;
  function shader(type,src){var s=g.createShader(type);g.shaderSource(s,src);g.compileShader(s);if(!g.getShaderParameter(s,g.COMPILE_STATUS))throw new Error(g.getShaderInfoLog(s)||"shader compile failed");return s}
  function program(vs){var p=g.createProgram();g.attachShader(p,shader(g.VERTEX_SHADER,vs));g.attachShader(p,shader(g.FRAGMENT_SHADER,FS));g.linkProgram(p);if(!g.getProgramParameter(p,g.LINK_STATUS))throw new Error(g.getProgramInfoLog(p)||"link failed");p.u={};return p}
  function u(p,n){if(!(n in p.u))p.u[n]=g.getUniformLocation(p,n);return p.u[n]}
  function tex(src){var t=g.createTexture();g.bindTexture(g.TEXTURE_2D,t);g.pixelStorei(g.UNPACK_FLIP_Y_WEBGL,false);g.pixelStorei(g.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true);
    g.texImage2D(g.TEXTURE_2D,0,g.RGBA,g.RGBA,g.UNSIGNED_BYTE,src);
    g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MIN_FILTER,g.LINEAR);g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MAG_FILTER,g.LINEAR);g.texParameteri(g.TEXTURE_2D,g.TEXTURE_WRAP_S,g.CLAMP_TO_EDGE);g.texParameteri(g.TEXTURE_2D,g.TEXTURE_WRAP_T,g.CLAMP_TO_EDGE);return t}
  var mesh,quad;
  try{mesh=program(VS_MESH);quad=program(VS_QUAD)}catch(e){oops("webgl2: "+e.message);return null}
  var m=grid(128),data=new Float32Array(m.vs.length*10);
  m.vs.forEach(function(v,i){data.set([v.x,v.y].concat(v.info.w,v.info.t),i*10)});
  var idx=new Uint16Array([].concat.apply([],m.ix));
  var vao=g.createVertexArray();g.bindVertexArray(vao);
  g.bindBuffer(g.ARRAY_BUFFER,g.createBuffer());g.bufferData(g.ARRAY_BUFFER,data,g.STATIC_DRAW);
  [["aPos",2,0],["aW",4,2],["aT",4,6]].forEach(function(a){var l=g.getAttribLocation(mesh,a[0]);if(l<0)return;g.enableVertexAttribArray(l);g.vertexAttribPointer(l,a[1],g.FLOAT,false,40,a[2]*4)});
  g.bindBuffer(g.ELEMENT_ARRAY_BUFFER,g.createBuffer());g.bufferData(g.ELEMENT_ARRAY_BUFFER,idx,g.STATIC_DRAW);
  var qvao=g.createVertexArray();g.bindVertexArray(qvao);
  g.bindBuffer(g.ARRAY_BUFFER,g.createBuffer());g.bufferData(g.ARRAY_BUFFER,new Float32Array([0,0,1,0,0,1,1,1]),g.STATIC_DRAW);
  var ql=g.getAttribLocation(quad,"aPos");g.enableVertexAttribArray(ql);g.vertexAttribPointer(ql,2,g.FLOAT,false,0,0);
  g.bindVertexArray(null);
  var base=tex(layers.base),texs=new Map();
  Object.keys(layers).forEach(function(k){if(k!=="base")texs.set(layers[k],tex(layers[k]))});
  var piv=new Float32Array(8),bend=[0,0,0,0];regs.forEach(function(r,i){if(r){piv[i*2]=r.pivot[0];piv[i*2+1]=r.pivot[1];bend[i]=r.bend}});
  var seg=regs[2]?regs[2].seg:1;
  function common(p,h){g.uniform2f(u(p,"uSize"),W,H);g.uniform2f(u(p,"uAnchor"),h.ax,h.ay);g.uniform1f(u(p,"uTilt"),h.tilt);g.uniform2f(u(p,"uOff"),h.ox,h.oy);
    g.uniform3f(u(p,"uFit"),F.x,F.y,F.k);g.uniform2f(u(p,"uCanvas"),c.width,c.height);g.uniform1f(u(p,"uMirror"),view.mirror?1:0);g.activeTexture(g.TEXTURE0);g.uniform1i(u(p,"uTex"),0)}
  if(!hidden)c.addEventListener("webglcontextlost",function(e){e.preventDefault();oops("webgl context lost");setTimeout(function(){location.reload()},1000)});
  return {name:"webgl2",gl:g,draw:function(f,bg){
    var h=head(f),ang=C.angles(f),col=bg?rgb(bg):null;
    g.viewport(0,0,c.width,c.height);
    if(col)g.clearColor(col[0],col[1],col[2],1);else g.clearColor(0,0,0,0);
    g.clear(g.COLOR_BUFFER_BIT);
    g.enable(g.BLEND);g.blendFunc(g.ONE,g.ONE_MINUS_SRC_ALPHA);
    g.useProgram(mesh);common(mesh,h);
    g.uniform2fv(u(mesh,"uPiv"),piv);g.uniform4f(u(mesh,"uAng"),ang[0],ang[1],ang[2],ang[3]);g.uniform4f(u(mesh,"uBend"),bend[0],bend[1],bend[2],bend[3]);
    g.uniform1f(u(mesh,"uWave"),f.wave);g.uniform1f(u(mesh,"uPhase"),f.phase);g.uniform1f(u(mesh,"uSeg"),seg);g.uniform1f(u(mesh,"uAlpha"),1);
    g.bindTexture(g.TEXTURE_2D,base);g.bindVertexArray(vao);g.drawElements(g.TRIANGLES,idx.length,g.UNSIGNED_SHORT,0);
    g.useProgram(quad);common(quad,h);g.bindVertexArray(qvao);
    overlays(f).forEach(function(o){g.bindTexture(g.TEXTURE_2D,texs.get(o[0]));g.uniform4f(u(quad,"uRect"),o[1][0],o[1][1],o[1][2],o[1][3]);g.uniform1f(u(quad,"uAlpha"),o[2]);g.drawArrays(g.TRIANGLE_STRIP,0,4)});
    g.bindVertexArray(null);
  },read:function(){var px=new Uint8Array(c.width*c.height*4);g.readPixels(0,0,c.width,c.height,g.RGBA,g.UNSIGNED_BYTE,px);return px},error:function(){return g.getError()},dispose:function(){var x=g.getExtension("WEBGL_lose_context");if(x)x.loseContext()}};
}

function tri(g,img,s,d){
  var u0=s[0],v0=s[1],u1=s[2],v1=s[3],u2=s[4],v2=s[5],x0=d[0],y0=d[1],x1=d[2],y1=d[3],x2=d[4],y2=d[5];
  var den=u0*(v1-v2)+u1*(v2-v0)+u2*(v0-v1);if(!den)return;
  var a=(x0*(v1-v2)+x1*(v2-v0)+x2*(v0-v1))/den,c=(x0*(u2-u1)+x1*(u0-u2)+x2*(u1-u0))/den,e=(x0*(u1*v2-u2*v1)+x1*(u2*v0-u0*v2)+x2*(u0*v1-u1*v0))/den;
  var b=(y0*(v1-v2)+y1*(v2-v0)+y2*(v0-v1))/den,dd=(y0*(u2-u1)+y1*(u0-u2)+y2*(u1-u0))/den,f=(y0*(u1*v2-u2*v1)+y1*(u2*v0-u0*v2)+y2*(u0*v1-u1*v0))/den;
  var cx=(x0+x1+x2)/3,cy=(y0+y1+y2)/3;
  function out(x,y){var dx=x-cx,dy=y-cy,l=Math.hypot(dx,dy)||1;return [x+dx/l*0.7,y+dy/l*0.7]}
  var p0=out(x0,y0),p1=out(x1,y1),p2=out(x2,y2);
  g.save();g.beginPath();g.moveTo(p0[0],p0[1]);g.lineTo(p1[0],p1[1]);g.lineTo(p2[0],p2[1]);g.closePath();g.clip();
  g.transform(a,b,c,dd,e,f);
  var sx=Math.max(0,Math.floor(Math.min(u0,u1,u2))-1),sy=Math.max(0,Math.floor(Math.min(v0,v1,v2))-1),sw=Math.min(W,Math.ceil(Math.max(u0,u1,u2))+1)-sx,sh=Math.min(H,Math.ceil(Math.max(v0,v1,v2))+1)-sy;
  if(sw>0&&sh>0)g.drawImage(img,sx,sy,sw,sh,sx,sy,sw,sh);
  g.restore();
}

function make2D(c){
  var g=c.getContext("2d");if(!g)return null;
  var m=grid(64),n=m.n,moving=[],still=document.createElement("canvas");
  still.width=W;still.height=H;var sg=still.getContext("2d");sg.drawImage(layers.base,0,0);
  for(var j=0;j<n;j++)for(var i=0;i<n;i++){
    var a=j*(n+1)+i,q=[a,a+1,a+n+1,a+n+2];
    if(q.some(function(k){var w=m.vs[k].info.w;return w[0]+w[1]+w[2]+w[3]>0.002})){moving.push(q);sg.clearRect(m.vs[a].x,m.vs[a].y,W/n,H/n)}
  }
  return {name:"canvas2d",draw:function(f,bg){
    var ang=C.angles(f),pts={};
    g.setTransform(1,0,0,1,0,0);g.clearRect(0,0,c.width,c.height);
    if(bg){g.fillStyle=bg;g.fillRect(0,0,c.width,c.height)}
    place(g,f);
    g.drawImage(still,0,0);
    function at(k){if(!pts[k]){var v=m.vs[k];pts[k]=C.warp(v.x,v.y,v.info,regs,ang,f.wave,f.phase)}return pts[k]}
    moving.forEach(function(q){
      var s=q.map(function(k){return [m.vs[k].x,m.vs[k].y]}),d=q.map(at);
      tri(g,layers.base,[s[0][0],s[0][1],s[1][0],s[1][1],s[2][0],s[2][1]],[d[0][0],d[0][1],d[1][0],d[1][1],d[2][0],d[2][1]]);
      tri(g,layers.base,[s[1][0],s[1][1],s[3][0],s[3][1],s[2][0],s[2][1]],[d[1][0],d[1][1],d[3][0],d[3][1],d[2][0],d[2][1]]);
    });
    overlays(f).forEach(function(o){g.globalAlpha=o[2];g.drawImage(o[0],o[1][0],o[1][1],o[1][2],o[1][3])});
    g.globalAlpha=1;
  },read:function(){return g.getImageData(0,0,c.width,c.height).data},error:function(){return 0}};
}

function renderer(){
  var fresh=cv.cloneNode(false);cv.parentNode.replaceChild(fresh,cv);cv=fresh;cv.width=cw;cv.height=ch;
  R=(view.render==="webgl2"&&makeGL(cv))||null;
  if(!R){if(view.render==="webgl2"){fresh=cv.cloneNode(false);cv.parentNode.replaceChild(fresh,cv);cv=fresh;cv.width=cw;cv.height=ch}R=make2D(cv)}
}

function applyMask(){
  if(!scened||!scene)return;
  maskSoft=scene.soft();
  cv.style.webkitMaskImage="none";cv.style.maskImage="none";
}
function layoutScene(){
  var bw=stage.clientWidth,bh=stage.clientHeight;
  if(!(bw>1&&bh>1))return;
  var b=S.bufferFor(bw,bh,window.devicePixelRatio,media("(pointer: coarse)")?800000:1400000);
  bufQ=b.q;cw=b.w;ch=b.h;
  F=S.frame(cw,ch,W,H,line,{bounds:bounds,anchor:atlas.anchor||[W/2,H/3],fadePx:Math.max(2,Math.round(10*cw/Math.max(1,stage.clientWidth)))});
  cv.width=fx.width=cw;cv.height=fx.height=ch;
  if(scene)scene.resize(cw,ch,F,W,H,line,bufQ);
  applyMask();
}
function layout(){
  if(scened){layoutScene();return}
  var sized=!!(P.w||P.h);
  cw=P.w||(P.h?Math.round(W*P.h/H):Math.round(W*view.scale));ch=P.h||(P.w?Math.round(H*P.w/W):Math.round(H*view.scale));
  F=C.fit(cw,ch,W,H,view.scale,sized);
  cv.width=fx.width=cw;cv.height=fx.height=ch;
  if(R)renderer();
}

function screen(x,y){var sx=x*F.k+F.x,sy=y*F.k+F.y;return [view.mirror?cw-sx:sx,sy]}

function drawFx(f){
  fxc.setTransform(1,0,0,1,0,0);fxc.clearRect(0,0,cw,ch);
  var a=atlas.anchor||[W/2,H/3],unit=H*0.35,size=Math.max(10,unit*0.16*F.k);
  f.particles.forEach(function(p){
    var s=screen(a[0]+p.x*unit,a[1]-H*0.12+p.y*unit);
    fxc.globalAlpha=Math.max(0,Math.min(1,p.a));
    if(p.kind==="sweat"){fxc.fillStyle="#9fd8ff";fxc.beginPath();fxc.moveTo(s[0],s[1]-size*0.6);fxc.quadraticCurveTo(s[0]+size*0.45,s[1]+size*0.1,s[0],s[1]+size*0.35);fxc.quadraticCurveTo(s[0]-size*0.45,s[1]+size*0.1,s[0],s[1]-size*0.6);fxc.fill();return}
    fxc.font=size+"px system-ui,sans-serif";fxc.textAlign="center";fxc.textBaseline="middle";
    fxc.fillStyle=p.kind==="heart"?"#ff6fa5":p.kind==="spark"?"#ffe27a":p.kind==="anger"?"#ff4a4a":"#fff";
    fxc.fillText(p.kind==="heart"?"♥":p.kind==="spark"?"✦":p.kind==="anger"?"💢":p.text,s[0],s[1]);
  });
  fxc.globalAlpha=1;
  if(view.masks){
    place(fxc,f);
    Object.keys(masks).forEach(function(k){var mk=masks[k];fxc.drawImage(mk.c,mk.r[0],mk.r[1],mk.r[2],mk.r[3])});
    fxc.setTransform(1,0,0,1,0,0);
  }
  if(view.wire){
    if(!wire)wire=grid(24);
    place(fxc,f);fxc.strokeStyle="rgba(120,200,255,.5)";fxc.lineWidth=1/F.k;
    var ang=C.angles(f),pts=wire.vs.map(function(v){return C.warp(v.x,v.y,v.info,regs,ang,f.wave,f.phase)}),n=wire.n;
    fxc.beginPath();
    for(var j=0;j<=n;j++)for(var i=0;i<=n;i++){var p=pts[j*(n+1)+i];if(i<n){var q=pts[j*(n+1)+i+1];fxc.moveTo(p[0],p[1]);fxc.lineTo(q[0],q[1])}if(j<n){q=pts[(j+1)*(n+1)+i];fxc.moveTo(p[0],p[1]);fxc.lineTo(q[0],q[1])}}
    fxc.stroke();fxc.setTransform(1,0,0,1,0,0);
  }
  if(view.regions){
    fxc.lineWidth=1;
    var rect=function(r,c){if(!r)return;var p=screen(r[0],r[1]),q=screen(r[0]+r[2],r[1]+r[3]);fxc.strokeStyle=c;fxc.strokeRect(Math.min(p[0],q[0]),p[1],Math.abs(q[0]-p[0]),q[1]-p[1])};
    rect((atlas.mouth||{}).rect,"#ff6b6b");var er=(atlas.eyes||{}).rects||{};rect(er.left,"#6aa8ff");rect(er.right,"#6aa8ff");if(atlas.blush)rect(atlas.blush.rect,"#ff9ad5");
    regs.forEach(function(r){if(!r)return;fxc.strokeStyle="#3ecf8e";fxc.beginPath();r.poly.forEach(function(pt,i){var s=screen(pt[0],pt[1]);if(i)fxc.lineTo(s[0],s[1]);else fxc.moveTo(s[0],s[1])});fxc.closePath();fxc.stroke();var v=screen(r.pivot[0],r.pivot[1]);fxc.fillStyle="#3ecf8e";fxc.fillRect(v[0]-3,v[1]-3,6,6)});
    var an=screen(a[0],a[1]);fxc.fillStyle="#ffb020";fxc.fillRect(an[0]-3,an[1]-3,6,6);
  }
  if(view.fpsgraph&&times.length>1){
    fxc.fillStyle="rgba(0,0,0,.55)";fxc.fillRect(cw-128,4,124,44);fxc.strokeStyle="#3ecf8e";fxc.beginPath();
    times.forEach(function(t,i){var y=46-Math.min(40,t/50*40);if(i)fxc.lineTo(cw-126+i,y);else fxc.moveTo(cw-126,y)});fxc.stroke();
    fxc.fillStyle="#e8e8ee";fxc.font="10px ui-monospace,monospace";fxc.textAlign="right";fxc.textBaseline="top";fxc.fillText(fps+" fps",cw-8,6);
  }
  if(!view.hud&&!view.verbose)return;
  var lines=[R.name+" "+fps+" fps "+cw+"x"+ch+(view.freeze?" frozen":""),"emotion "+f.emotion+" mood "+(state.mood||"-"),"eyes "+f.eyes.cur+" mouth "+f.mouth.cur+" level "+f.level.toFixed(2),
    (f.talking?"talking ":"")+(f.thinking?"thinking ":"")+(f.listening?"listening ":"")+(f.yawning?"yawning ":"")+"events "+events+" last "+lastType+(online?"":" (offline)"),
    ago("mood")+", "+ago("emotion"),ago("scene")+", "+ago("state")];
  if(view.verbose){
    var b=state.blink,sp=state.speak;
    lines.push("blink "+(b.seq?b.kind+" "+Math.round(performance.now()-b.start)+"ms":"next in "+Math.max(0,Math.round(b.next-performance.now()))+"ms")+(f.blink?" frame "+f.blink:""));
    lines.push("viseme "+state.vis+" lip "+state.lip.toFixed(2)+" env "+(sp?sp.env.length+" @"+Math.round((performance.now()-sp.start)/20):"-"));
    lines.push("mask eyes "+(C.maskFor(atlas.eyes,"left")||"-")+" mouth "+(C.maskFor(atlas.mouth)||"-"));
    lines.push("hold eyes "+(state.hold.eyes||"-")+" mouth "+(state.hold.mouth||"-")+" particles "+state.particles.length+" log "+evlog.length);
    lines.push("think "+Math.max(0,Math.round((state.thinkUntil-performance.now())/1000))+"s listen "+Math.max(0,Math.round((state.listenUntil-performance.now())/1000))+"s errors "+errors.length);
  }
  fxc.font="12px ui-monospace,monospace";fxc.textAlign="left";fxc.textBaseline="top";
  fxc.fillStyle="rgba(0,0,0,.6)";fxc.fillRect(4,4,330,lines.length*15+6);fxc.fillStyle="#e8e8ee";
  lines.forEach(function(l,i){fxc.fillText(l,8,8+i*15)});
}

function transitions(f){
  var now={emotion:f.emotion,eyes:f.eyes.cur,mouth:f.mouth.cur,talking:f.talking,thinking:f.thinking,listening:f.listening};
  Object.keys(now).forEach(function(k){if(prev[k]!==now[k]&&prev[k]!==undefined)console.log("avatar",k,prev[k],"->",now[k])});
  prev=now;
}

function tick(ts){
  if(paused){looping=false;return}
  requestAnimationFrame(tick);
  if(ts-last<1000/view.fps-1)return;
  if(view.freeze&&!step)return;
  times.push(ts-last);if(times.length>120)times.shift();
  last=ts;frames++;if(ts-fpsAt>=1000){fps=frames;frames=0;fpsAt=ts}
  try{
    var f=C.frame(state,step?state.now+1000/view.fps:ts,rng,ts-mouseAt<4000?mouse:null);
    step=false;lastFrame=f;
    R.draw(f,clearColor());drawFx(f);
    if(scene){scene.draw(ts,f);if(scene.soft()!==maskSoft)applyMask()}
    if(!firstFrame&&cw>1&&ch>1&&(!scene||scene.ready())){firstFrame=true;if(host&&host.firstFrame)host.firstFrame();else if(loading)setTimeout(function(){loading.done()},120)}
    if(view.log)transitions(f);
  }catch(e){oops(e)}
}

function record(ev,src){evlog.push({at:Date.now(),src:src,ev:ev});if(evlog.length>100)evlog.shift();listeners.forEach(function(fn){try{fn(ev,src)}catch(e){}})}
var seen={};
function ago(k){var x=seen[k];if(!x)return k+" -";var e=x.ev,v=k==="mood"?e.mood:k==="emotion"?e.emotion:k==="scene"?e.scene:k==="touch"?e.part+" "+e.kind:e.type;return k+" "+v+" "+Math.round((Date.now()-x.at)/1000)+"s ago"}
var wearing=null,wearTo=null,wearBusy=false,wanted=null;
function wear(name){
  var file=C.outfitFile(atlas,name);if(!file||name===wearing){wearTo=null;return}
  if(wearBusy){wearTo=name;return}
  wearBusy=true;
  var keep=layers.base;
  load(file).then(function(img){
    if(img.width!==W||img.height!==H)throw new Error("outfit "+name+" is the wrong size");
    layers.base=img;wearing=name;
    if(R){renderer();applyMask()}
  }).catch(function(e){layers.base=keep;oops(e)}).then(function(){wearBusy=false;if(wearTo&&wearTo!==wearing){var n=wearTo;wearTo=null;wear(n)}});
}
function feed(ev,src){events++;lastType=String(ev.type);if(ev&&typeof ev.type==="string")seen[ev.type==="speak"||ev.type==="idle"||ev.type==="thinking"||ev.type==="listening"?"state":ev.type]={ev:ev,at:Date.now()};record(ev,src);if(scene&&ev&&ev.type==="scene")scene.set(ev,performance.now());if(ev&&ev.type==="outfit"&&typeof ev.outfit==="string"){wanted=ev.outfit;if(R)wear(wanted)}C.apply(state,ev,performance.now(),rng);if(view.log)console.log("avatar event",src,ev)}

function listen(){
  if(host){host.listen(function(ev){feed(ev,"bot")},function(on){online=on});return}
  var es=new EventSource(url("/events"));
  es.onopen=function(){online=true};
  es.onerror=function(){online=false;if(es.readyState===2){es.close();setTimeout(listen,5000)}};
  es.onmessage=function(m){var ev;try{ev=JSON.parse(m.data)}catch(e){return}feed(ev,"bot")};
}

var grab=null,sentAt=[],touchOff=false;
function toArt(e){
  var r=cv.getBoundingClientRect();if(!r.width||!atlas)return null;
  var bx=(e.clientX-r.left)*cw/r.width,by=(e.clientY-r.top)*ch/r.height;
  if(view.mirror)bx=cw-bx;
  var x=(bx-F.x)/F.k,y=(by-F.y)/F.k;
  if(lastFrame){var h=head(lastFrame),c=Math.cos(-h.tilt),sn=Math.sin(-h.tilt),dx=x-h.ax-h.ox,dy=y-h.ay-h.oy;x=h.ax+dx*c-dy*sn;y=h.ay+dx*sn+dy*c}
  return [x,y];
}
function partAt(e){
  var p=toArt(e);if(!p)return null;
  if(scened&&p[1]>line)return null;
  return {part:C.hitPart(atlas,regs,p[0],p[1]),at:p};
}
function pivotOf(part){var r=regs&&regs[{ear_left:0,ear_right:1,tail:2}[part]];return r?r.pivot:null}
function sendTouch(part,kind,a){
  if(touchOff)return;
  var now=Date.now();sentAt=sentAt.filter(function(t){return now-t<60000});
  if(sentAt.length>=30||kind!=="tickle"&&sentAt.length&&now-sentAt[sentAt.length-1]<400)return;
  sentAt.push(now);
  var ev={type:"touch",part:part,kind:kind,a:Math.round(a*100)/100};
  if(host&&host.touch){host.touch(part,kind,ev.a).catch(function(e){if(e&&e.status===403){touchOff=true;stage.style.cursor=""}})}
  else feed(ev,"sim");
}
function onDown(e){
  if(touchOff||!atlas||e.button>0)return;
  var hit=partAt(e);if(!hit||!hit.part)return;
  e.preventDefault();
  try{stage.setPointerCapture(e.pointerId)}catch(err){}
  var now=performance.now(),taps=grab&&grab.part===hit.part&&now-grab.lastTap<500?grab.taps+1:1;
  grab={id:e.pointerId,part:hit.part,start:hit.at,last:hit.at,moved:0,taps:taps,lastTap:now,firstTap:taps>1&&grab?grab.firstTap:now,angle:0,speed:0,t:now};
}
function onMove(e){
  if(!grab||e.pointerId!==grab.id){if(e.pointerType==="mouse"&&atlas&&!touchOff){var h=partAt(e);stage.style.cursor=h&&h.part?(h.part==="tail"||h.part.indexOf("ear")===0?"grab":"pointer"):""}return}
  var p=toArt(e);if(!p)return;
  grab.moved+=Math.hypot(p[0]-grab.last[0],p[1]-grab.last[1]);grab.last=p;
  var pv=pivotOf(grab.part);
  if(pv&&grab.moved>12){
    var a0=Math.atan2(grab.start[1]-pv[1],grab.start[0]-pv[0]),a1=Math.atan2(p[1]-pv[1],p[0]-pv[0]),d=a1-a0;
    d=Math.atan2(Math.sin(d),Math.cos(d));
    var now=performance.now();grab.speed=(d-grab.angle)/Math.max(16,now-grab.t)*1000;grab.angle=d;grab.t=now;
    C.hold(state,grab.part,d);stage.style.cursor="grabbing";
  }
}
function onUp(e){
  if(!grab||e.pointerId!==grab.id)return;
  var g=grab,kind=C.classify(g);
  C.hold(state,g.part,null);
  if(pivotOf(g.part)&&state.pull)state.pull[{ear_left:0,ear_right:1,tail:2}[g.part]].v+=C.clamp(g.speed,-8,8);
  if(kind)sendTouch(g.part,kind,C.clamp(g.angle||g.speed/8,-1,1));
  grab.id=null;
  if(kind==="tickle")grab.taps=0;
}
stage.addEventListener("pointerdown",onDown);
stage.addEventListener("pointermove",onMove);
stage.addEventListener("pointerup",onUp);
stage.addEventListener("pointercancel",function(e){if(grab&&e.pointerId===grab.id){C.hold(state,grab.part,null);grab.id=null}});

window.addEventListener("mousemove",function(e){var r=cv.getBoundingClientRect();if(!r.width)return;var x=(e.clientX-r.left)/r.width*2-1;mouse=[view.mirror?-x:x,(e.clientY-r.top)/r.height*2-1];mouseAt=performance.now()});

function still(eyes,mouth,bare){return {bare:!!bare,eyes:{cur:eyes,prev:eyes,mix:1},mouth:{cur:mouth,prev:mouth,mix:1},blush:0,tilt:0,bob:0,look:[0,0],ears:[0,0],tail:0,wave:0,phase:0,hair:0,particles:[],level:0}}

function diff(a,b){var n=0;for(var i=0;i<a.length;i+=4)if(Math.abs(a[i]-b[i])+Math.abs(a[i+1]-b[i+1])+Math.abs(a[i+2]-b[i+2])+Math.abs(a[i+3]-b[i+3])>12)n++;return n}

function cutLine(){
  var a=atlas.anchor||[W/2,H/3];
  try{
    var px=canvasOf(layers.base,W,H).getContext("2d").getImageData(0,0,W,H).data,al=new Uint8Array(W*H);
    for(var i=0;i<al.length;i++)al[i]=px[i*4+3];
    edge=S.edgePoints(al,W,H,4,2);
    line=S.lineFor(edge,a,H);
    bounds=S.boundsFor(al,W,H,line,2);
  }catch(e){oops(e);line=Math.round(H*S.DEFAULT_LINE)}
  if(typeof atlas.bust==="number"&&atlas.bust>0.3&&atlas.bust<=1)line=Math.min(line,Math.round(atlas.bust*H));
}
var loading=null,firstFrame=false;
function progress(label,frac){if(host&&host.progress)host.progress(label,frac);else if(loading)loading.step(label,frac)}
function startScene(){
  if(!scened)return;
  cutLine();
  scene=S.mount(stage,{pin:Q.get("scene"),transparent:view.bgMode==="transparent",reduce:media("(prefers-reduced-motion: reduce)"),coarse:media("(pointer: coarse)"),seed:P.seed,plates:Q.get("plates")==="off"?null:{json:loadJson,image:load}});
  document.body.classList.add("scened");stage.style.width="";stage.style.height="";
  if(media("(pointer: coarse)")&&view.fps>30)view.fps=30;
  if(window.ResizeObserver)new ResizeObserver(function(){clearTimeout(sizeTimer);sizeTimer=setTimeout(layout,120)}).observe(stage);
  else window.addEventListener("resize",function(){clearTimeout(sizeTimer);sizeTimer=setTimeout(layout,120)});
}
function selftest(){
  var out=[],nan=0;
  (wire||(wire=grid(24))).vs.forEach(function(v){var p=C.warp(v.x,v.y,v.info,regs,[0.4,-0.4,0.3,0.05],0.1,1.3);if(!isFinite(p[0])||!isFinite(p[1]))nan++});
  out.push("warp mesh: "+(nan?nan+" NaN points, BROKEN":"no NaN"));
  if(scene){
    var low=Infinity,an=atlas.anchor||[W/2,H/3];
    edge.forEach(function(p){[-S.MAX_TILT,0,S.MAX_TILT].forEach(function(t){var y=an[1]+(p[0]-an[0])*Math.sin(t)+(p[1]-an[1])*Math.cos(t)-H*0.01;low=Math.min(low,F.y+y*F.k)})});
    out.push("bust: cut at art y "+line+" ("+Math.round(line/H*100)+"%), "+edge.length+" cut-off edge px, cover top at "+Math.round(F.cover)+" (art y "+F.cut+")"+" of "+ch+" px");
    out.push((low>=F.cover-0.5?"ok":"BAD")+" bust: her cut-off edges stay under the cover at full tilt (highest "+Math.round(low)+")");
    scene.check().forEach(function(l){out.push(l)});
  }
  ["webgl2","canvas2d"].forEach(function(mode){
    var c=document.createElement("canvas");c.width=cw;c.height=ch;
    var r;try{r=mode==="webgl2"?makeGL(c,true):make2D(c)}catch(e){out.push(mode+": failed to start, "+e.message);return}
    if(!r){out.push(mode+": not available"+(mode==="webgl2"&&errors.length?" ("+errors[errors.length-1]+")":""));return}
    if(mode==="webgl2"){var g=r.gl;out.push("webgl2: "+g.getParameter(g.VERSION)+", "+g.getParameter(g.SHADING_LANGUAGE_VERSION))}
    var bare;
    function shot(f,label,rect){
      try{r.draw(f,null);var px=r.read(),s=C.sanity(px),e=r.error();
        var line=mode+" "+label+": "+(s.ok?"ok":"BAD")+" filled "+Math.round(s.filled*100)+"%"+(s.nan?" NaN":"")+(e?" glError "+e:"");
        if(bare&&rect)line+=", changed "+diff(px,bare)+" px";
        out.push(line);return px}catch(err){out.push(mode+" "+label+": threw "+err.message)}
    }
    bare=shot(still("open","closed",true),"base");
    C.VISEMES.forEach(function(v){shot(still("open",v),"mouth "+v,true)});
    C.EYES.forEach(function(e){shot(still(e,"closed"),"eyes "+e,true)});
    if(r.dispose)r.dispose();
  });
  return out;
}

function start(){
  (host?host.json("atlas.json"):fetch(url("/assets/atlas.json"),{cache:"no-store",credentials:"same-origin"}).then(function(r){if(!r.ok)throw new Error(r.status===404?"no avatar art yet (atlas.json not found)":"atlas.json: http "+r.status);return r.json()})).then(function(a){
    if(!a||!Array.isArray(a.size)||!a.base)throw new Error("atlas.json looks wrong, run python avatar.py check");
    atlas=a;W=a.size[0];H=a.size[1];regs=C.regions(a);
    var all=names(a),got=0;progress("dusting off the ears",0.3);
    return Promise.all(all.map(function(n){return load(n).then(function(i){got++;progress("dusting off the ears ("+got+"/"+all.length+")",0.3+0.5*got/all.length);return [n,i]})}));
  }).then(function(list){
    var got={};list.forEach(function(p){got[p[0]]=p[1]});
    layers.base=got[atlas.base];wearing=null;
    var mo=atlas.mouth||{},ey=atlas.eyes||{},mm=got[C.maskFor(mo)];
    Object.keys(mo.visemes||{}).forEach(function(k){var n=mo.visemes[k];if(got[n])layers["m:"+n]=layer(got[n],mo.feather||0,mm)});
    if(mm&&mo.rect)masks.mouth={c:tint(mm,mo.rect[2],mo.rect[3]),r:mo.rect};
    C.EYES.concat(Object.keys(ey.states||{})).forEach(function(k){C.eyeDraws(atlas,k).forEach(function(d){
      var key="e:"+d[0]+"|"+d[2],mk=got[C.maskFor(ey,d[2])];
      if(got[d[0]]&&!layers[key])layers[key]=layer(got[d[0]],ey.feather||0,mk);
      if(mk&&!masks["e"+d[2]])masks["e"+d[2]]={c:tint(mk,d[1][2],d[1][3]),r:d[1]};
    })});
    if(atlas.blush&&got[atlas.blush.file])layers["b:"+atlas.blush.file]=layer(got[atlas.blush.file],0,null);
    progress("nearly, lost a sock",0.85);
    startScene();layout();renderer();applyMask();paintBg();
    if(wanted)wear(wanted);
    progress("painting her room",0.92);
    say("");listen();looping=true;requestAnimationFrame(tick);
    if(P.selftest)setTimeout(function(){var r=selftest();say("self test\n"+r.join("\n"));note.style.whiteSpace="pre";app.selftestResult=r},300);
    if(window.AvatarMenu)window.AvatarMenu(app);
  }).catch(function(e){oops(e);say(e.message+", trying again in 10s");if(host&&host.problem)host.problem(e.message);else if(loading)loading.fail(e.message+", trying again in 10 s");setTimeout(start,10000)});
}

var app={C:C,P:P,view:view,get state(){return state},get atlas(){return atlas},get frame(){return lastFrame},events:evlog,errors:errors,
  feed:function(ev){feed(ev,"sim")},
  blink:function(kind){C.blinkNow(state,kind,performance.now(),rng)},
  hold:function(part,v){state.hold[part]=v||null},
  say:function(seconds,loud,speed,emotion){var n=Date.now();feed({type:"speak",t:n,start_ms:n,env:C.sayEnv(seconds,loud,speed,rng),emotion:emotion||"neutral"},"sim")},
  set:function(k,v){if(k in state.cfg)state.cfg[k]=v;else if(k in view){view[k]=v;if(k==="scale")layout();if(k==="render"){renderer();applyMask()}if(k==="bgMode"||k==="bg")paintBg()}},
  outfit:function(name){feed({type:"outfit",outfit:name,ms:0},"sim")},
  get wearing(){return wearing},
  scene:function(name,transition){feed({type:"scene",scene:name,transition:transition||"fade",ms:transition==="cut"?0:1400},"sim")},
  get scened(){return scened&&!!scene},
  sceneCheck:function(){return scene?scene.check():[]},
  touch:function(part,kind,a){sendTouch(part,kind,a||0)},
  hit:function(x,y){return atlas?C.hitPart(atlas,regs,x,y):null},
  layout:function(){layout()},
  step:function(){step=true},
  pause:function(on){paused=!!on;if(!paused&&!looping&&R){looping=true;last=0;requestAnimationFrame(tick)}},
  reset:function(){state=C.create(performance.now(),P.lag,{noblink:P.noblink,nomotion:P.nomotion})},
  settings:function(){var v={};["fps","scale","mirror","bgMode","bg","hud","verbose","regions","masks","fpsgraph","log","wire","render"].forEach(function(k){v[k]=view[k]});return {cfg:JSON.parse(JSON.stringify(state.cfg)),view:v}},
  load:function(o){if(!o||typeof o!=="object")return;Object.keys(o.cfg||{}).forEach(function(k){if(k in state.cfg)state.cfg[k]=o.cfg[k]});Object.keys(o.view||{}).forEach(function(k){if(k in view)app.set(k,o.view[k])})},
  info:function(){return {url:location.pathname,renderer:R&&R.name,fps:fps,size:[cw,ch],atlas:atlas&&{size:atlas.size,base:atlas.base,mask:{eyes:C.maskFor(atlas.eyes,"left"),mouth:C.maskFor(atlas.mouth)},regions:regs.map(function(r){return !!r})},
    view:view,cfg:state.cfg,scene:scene?scene.info():null,bust:scened?{line:line,cut:F.cut,cover:F.cover,k:F.k}:null,state:{mood:state.mood,emotion:state.emotion,hold:state.hold,blink:{seq:!!state.blink.seq,next:state.blink.next},speaking:!!state.speak,particles:state.particles.length},
    frame:lastFrame&&{emotion:lastFrame.emotion,eyes:lastFrame.eyes.cur,mouth:lastFrame.mouth.cur,level:lastFrame.level},online:online,events:events,errors:errors.slice(),agent:navigator.userAgent}},
  selftest:function(){return selftest()},
  on:function(fn){listeners.push(fn)}};
window.AvatarApp=app;
document.addEventListener("keydown",function(e){if(window.AvatarMenu&&document.getElementById("menu"))return;if(e.target&&/INPUT|TEXTAREA|SELECT/.test(e.target.tagName))return;if(e.key==="Tab"||e.key==="d"||e.key==="D"){e.preventDefault();view.hud=!view.hud}});
paintBg();
if(!host&&S&&S.loader&&!Q.has("noload"))loading=S.loader(document.body,{});
if(host&&host.ready)host.ready.then(start);else start();
})();
