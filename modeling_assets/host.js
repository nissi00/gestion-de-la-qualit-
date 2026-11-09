/* Tech Process integration. Draw.io remains an unmodified third-party editor except the documented configuration files. */
'use strict';
const frame=document.getElementById('editor');
let bridge=null, waiting=[];
function relay(message){if(bridge)bridge.message(JSON.stringify(message));else waiting.push(message);}
window.tpSend=function(message){frame.contentWindow.postMessage(JSON.stringify(message),'*');};
window.addEventListener('message',function(event){
  if(event.source!==frame.contentWindow)return;
  let data;try{data=typeof event.data==='string'?JSON.parse(event.data):event.data;}catch(e){return;}
  if(!data || typeof data!=='object')return;
  if(data.event==='configure'){
    window.tpSend({action:'configure',config:{enableAi:false,enableChatGpt:false,plugins:[],customFonts:[],
      defaultFonts:['Arial','Verdana','Times New Roman','Courier New'],suppressNewWindows:true}});
  }else{relay(data);}
});
new QWebChannel(qt.webChannelTransport,function(channel){
  bridge=channel.objects.bridge;waiting.forEach(relay);waiting=[];relay({event:'hostReady'});
});
