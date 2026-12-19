import { Room, RoomEvent, ConnectionQuality, VideoPresets, createLocalVideoTrack } from "livekit-client";

let active = null;
const $ = (selector, root=document) => root.querySelector(selector);
const style = `
.hk-media-grid{display:flex;gap:10px;flex-wrap:wrap;align-items:center;justify-content:center;width:100%;min-height:110px;padding:12px;box-sizing:border-box}
.hk-media-tile{position:relative;width:min(46%,320px);min-width:145px;aspect-ratio:16/9;background:#101827;border-radius:12px;overflow:hidden;color:#fff;display:flex;align-items:center;justify-content:center}
.hk-media-tile video{width:100%;height:100%;object-fit:cover}.hk-media-tile small{position:absolute;bottom:7px;right:9px;background:#0009;padding:3px 7px;border-radius:6px}
.hk-media-controls{display:flex;gap:7px;flex-wrap:wrap;justify-content:center;margin:10px auto}
.hk-media-controls button{border:1px solid #64748b;border-radius:9px;padding:8px 12px;background:#18263b;color:#fff;cursor:pointer}
.hk-media-controls button[aria-pressed=true]{background:#176b57}.hk-media-status{font-size:12px;text-align:center;color:inherit;margin:5px}
@media(max-width:600px){.hk-media-tile{width:100%;max-width:100%}}
`;
function ensureUI() {
  if (!document.getElementById("hkMediaStyle")) { const s=document.createElement("style");s.id="hkMediaStyle";s.textContent=style;document.head.append(s); }
  const stage=$("#liveStageScreen"), toolbar=$("#liveToolbar");
  if(!stage||!toolbar)return null;
  let grid=$("#hkMediaGrid");
  if(!grid){grid=document.createElement("div");grid.id="hkMediaGrid";grid.className="hk-media-grid";stage.insertBefore(grid,stage.querySelector("#liveStageAvatar"));}
  let controls=$("#hkMediaControls");
  if(!controls){controls=document.createElement("div");controls.id="hkMediaControls";controls.className="hk-media-controls";controls.innerHTML='<button type="button" data-hk-mic aria-pressed="false">🎙️ روشن‌کردن میکروفون</button><button type="button" data-hk-camera aria-pressed="false">📷 روشن‌کردن دوربین</button><button type="button" data-hk-share>🖥️ اشتراک صفحه</button><span class="hk-media-status" id="hkMediaStatus">صدا اولویت دارد؛ دوربین در شروع خاموش است.</span>';stage.append(controls);}
  return {stage,grid,controls};
}
function tile(identity,name,video=false){
  const ui=ensureUI();if(!ui)return null;
  let el=$("#hk-tile-"+CSS.escape(identity),ui.grid);
  if(!el){el=document.createElement("div");el.className="hk-media-tile";el.id="hk-tile-"+identity;el.innerHTML='<span></span><small></small>';ui.grid.append(el);}
  el.querySelector("span").textContent=video?"":"🎧";
  el.querySelector("small").textContent=name||identity;
  return el;
}
function status(text){const node=$("#hkMediaStatus");if(node)node.textContent=text;}
function removeParticipant(identity){$("#hk-tile-"+CSS.escape(identity))?.remove();}
function attachTrack(track,publication,participant){
  const el=tile(participant.identity,participant.name||participant.identity,track.kind==="video");
  if(!el)return;
  let media=el.querySelector(track.kind);
  if(!media){media=document.createElement(track.kind);media.autoplay=true;media.playsInline=true;if(track.kind==="audio")media.hidden=true;el.append(media);}
  track.attach(media);
  if(track.kind==="video"){media.autoplay=true;media.playsInline=true;}
}
async function mount(config){
  const ui=ensureUI();if(!ui)return;
  if(active?.roomCode===config.roomCode)return;
  await disconnect();
  const response=await fetch(config.apiBase+"/api/rooms/"+encodeURIComponent(config.roomCode)+"/media-token",{method:"POST",headers:{Authorization:"Bearer "+config.token}});
  const payload=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(payload.detail||"گرفتن مجوز تماس ناموفق بود.");
  const room=new Room({adaptiveStream:true,dynacast:true,stopLocalTrackOnUnpublish:true,videoCaptureDefaults:{resolution:VideoPresets.h360.resolution,frameRate:15},publishDefaults:{videoSimulcastLayers:[VideoPresets.h180,VideoPresets.h360]} ,rtcConfig:payload.ice_servers?.length?{iceServers:payload.ice_servers}:undefined});
  active={room,roomCode:config.roomCode,mic:false,camera:false,share:false,config};
  room.on(RoomEvent.TrackSubscribed,(track,publication,participant)=>attachTrack(track,publication,participant));
  room.on(RoomEvent.TrackUnsubscribed,(track)=>track.detach().forEach(node=>node.remove()));
  room.on(RoomEvent.ParticipantConnected,p=>tile(p.identity,p.name||p.identity,false));
  room.on(RoomEvent.ParticipantDisconnected,p=>removeParticipant(p.identity));
  room.on(RoomEvent.ConnectionQualityChanged,(quality,participant)=>{
    if(participant.identity!==room.localParticipant.identity)return;
    status(quality===ConnectionQuality.Poor||quality===ConnectionQuality.Lost?"اتصال ضعیف است؛ دوربین را خاموش نگه دار تا صدا پایدارتر بماند.":quality===ConnectionQuality.Excellent?"اتصال عالی است.":quality===ConnectionQuality.Good?"کیفیت اتصال خوب است.":"کیفیت اتصال متوسط است.");
    if((quality===ConnectionQuality.Poor||quality===ConnectionQuality.Lost)&&active?.camera){
      room.localParticipant.setCameraEnabled(false).then(()=>{active.camera=false;syncButtons();status("به‌دلیل افت شبکه، دوربین خودکار خاموش شد؛ میکروفون فعال می‌ماند.");}).catch(()=>{});
    }
  });
  room.on(RoomEvent.Reconnecting,()=>status("ارتباط در حال بازیابی است؛ لطفاً صفحه را نبند."));
  room.on(RoomEvent.Reconnected,()=>status("ارتباط دوباره برقرار شد."));
  room.on(RoomEvent.Disconnected,()=>{status("ارتباط صوتی و تصویری قطع شد؛ برای اتصال دوباره روی ورود بزن.");});
  try{
    await room.connect(payload.url,payload.token,{autoSubscribe:true});
    room.remoteParticipants.forEach(p=>{tile(p.identity,p.name||p.identity,false);p.trackPublications.forEach(pub=>{if(pub.track)attachTrack(pub.track,pub,p);});});
    status("به کلاس متصل شدی؛ میکروفون و دوربین در شروع خاموش‌اند.");
  }catch(error){active=null;throw error;}
  ui.controls.querySelector("[data-hk-mic]").onclick=toggleMic;
  ui.controls.querySelector("[data-hk-camera]").onclick=toggleCamera;
  ui.controls.querySelector("[data-hk-share]").onclick=toggleShare;
  syncButtons();
}
async function toggleMic(){if(!active)return;try{active.mic=!active.mic;await active.room.localParticipant.setMicrophoneEnabled(active.mic);syncButtons();}catch(e){active.mic=false;syncButtons();status("دسترسی میکروفون برقرار نشد: "+e.message);}}
async function toggleCamera(){if(!active)return;try{active.camera=!active.camera;await active.room.localParticipant.setCameraEnabled(active.camera,{resolution:VideoPresets.h360.resolution,frameRate:15});syncButtons();}catch(e){active.camera=false;syncButtons();status("دسترسی دوربین برقرار نشد: "+e.message);}}
async function toggleShare(){if(!active)return;try{active.share=!active.share;await active.room.localParticipant.setScreenShareEnabled(active.share,{audio:false});syncButtons();}catch(e){active.share=false;syncButtons();status("اشتراک صفحه انجام نشد: "+e.message);}}
function syncButtons(){if(!active)return;const ui=ensureUI();if(!ui)return;const m=ui.controls.querySelector("[data-hk-mic]"),c=ui.controls.querySelector("[data-hk-camera]"),s=ui.controls.querySelector("[data-hk-share]");m.setAttribute("aria-pressed",String(active.mic));c.setAttribute("aria-pressed",String(active.camera));m.textContent=active.mic?"🎙️ خاموش‌کردن میکروفون":"🎙️ روشن‌کردن میکروفون";c.textContent=active.camera?"📷 خاموش‌کردن دوربین":"📷 روشن‌کردن دوربین";s.textContent=active.share?"⏹️ توقف اشتراک صفحه":"🖥️ اشتراک صفحه";}
async function disconnect(){if(!active)return;const old=active;active=null;try{await old.room.disconnect();}catch{}}
function unmount(){disconnect();}
window.addEventListener("pagehide",unmount);
export {mount,disconnect};
