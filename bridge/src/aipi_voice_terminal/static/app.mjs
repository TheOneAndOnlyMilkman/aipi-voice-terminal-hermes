import {makeAPI,turnView} from './protocol.mjs';
import {installSetup} from './setup.mjs';
const $=id=>document.getElementById(id);
let admin='',selected=null,recording=null,recorder=null,stream=null,timer=null,playURL=null,pollEpoch=0,captureEpoch=0,capturePending=false,busy=false;
let speechInfo=null,speechEpoch=0,speechPending=false;
let agentInfo=null,agentEpoch=0,agentPending=false;
let viewEpoch=0;
const viewScope=()=>({epoch:viewEpoch,id:selected?.id,profile:selected?.agent_profile,revision:selected?.desired_revision});
const sameView=scope=>!!admin&&scope.epoch===viewEpoch&&scope.id===selected?.id&&scope.profile===selected?.agent_profile&&scope.revision===selected?.desired_revision;
const api=makeAPI(()=>admin);
const notice=text=>{$('notice').textContent=text;};
const setup=installSetup({api,isUnlocked:()=>!!admin,notice,onSaved:async()=>{await loadAgents();await loadSpeech();}});
const path=()=>`/api/devices/${selected.id}`;
function ready(){ const blocked=busy||agentPending; setup.setBlocked(blocked||capturePending||recorder?.state==='recording'); $('send').disabled=!recording||blocked||capturePending||recorder?.state==='recording'||!selected; $('save').disabled=blocked; $('revoke').disabled=blocked; $('record').disabled=blocked||capturePending; $('audio-file').disabled=blocked; $('refresh-speech').disabled=blocked||speechPending||!admin; $('agent-profile').disabled=blocked||capturePending||recorder?.state==='recording'||!selected; $('apply-agent').disabled=$('agent-profile').disabled||$('agent-profile').value===selected?.agent_profile; $('refresh-agents').disabled=blocked||!admin; }
function agentView(){
 $('agent-profile').replaceChildren();
 for(const agent of agentInfo?.agents||[]){const option=document.createElement('option');option.value=agent.profile;option.textContent=agent.label+(agent.available?'':' · unavailable');option.disabled=!agent.available;$('agent-profile').append(option);}
 const profile=selected?.agent_profile||agentInfo?.default_profile||'default';
 if(!(agentInfo?.agents||[]).some(v=>v.profile===profile)){const option=document.createElement('option');option.value=profile;option.textContent=profile+' · connection unverified';option.disabled=true;$('agent-profile').append(option);}
 $('agent-profile').value=profile;
 $('agent-status').textContent=(agentInfo?.agents||[]).find(v=>v.profile===profile)?.message||'Agent connection not checked. Existing selection is retained.';
 ready();
}
async function loadAgents(){const epoch=agentEpoch;agentPending=true;ready();try{const result=await api('/api/agents');if(epoch===agentEpoch&&admin)agentInfo=result;}catch{if(epoch===agentEpoch)agentInfo=null;}finally{if(epoch===agentEpoch){agentPending=false;agentView();}}}
$('refresh-agents').onclick=loadAgents;
$('agent-profile').onchange=()=>{$('agent-status').textContent='Agent change not saved. Choose Use this agent to connect.';ready();};
$('agent-form').onsubmit=async event=>{
 event.preventDefault();if(!selected||busy||agentPending||capturePending||recorder?.state==='recording')return;
 const did=selected.id,epoch=++agentEpoch,requestView=++viewEpoch,profile=$('agent-profile').value,revision=selected.desired_revision;
 agentPending=true;stopCapture(true);recording=null;ready();
 try{await api(`/api/devices/${did}/agent`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({profile,expected_revision:revision})});if(epoch!==agentEpoch||viewEpoch!==requestView||!admin||selected?.id!==did)return;const current=await api(`/api/devices/${did}`);if(epoch!==agentEpoch||viewEpoch!==requestView||!admin||selected?.id!==did)return;const scope=await showDevice(current);if(!sameView(scope))return;if(current.last_turn)await followTurn(path(),current.last_turn.id,++pollEpoch,did,scope);if(!sameView(scope))return;await loadDevices();notice('Agent selection saved. Conversation history is separate for each agent.');}
 catch(error){if(epoch===agentEpoch&&admin)notice(error.message+' Reload the device to verify its saved agent; no automatic retry was sent.');}
 finally{if(epoch===agentEpoch){agentPending=false;ready();}}
};
function speechView(){
 $('inherited-voice-option').textContent=`Use Hermes Voice Settings (${speechInfo?.available&&speechInfo.active_provider?speechInfo.active_provider:'provider unavailable'})`;
 const inherited=$('provider').value==='hermes';
 for(const id of ['tts-model','voice','speed']){$(id).disabled=inherited;$(id+'-field').hidden=inherited;}
 $('speech-status').textContent=speechInfo?.available?`Hermes profile ${speechInfo.profile} · ${speechInfo.active_provider||'current configured provider'} · setup reported by Hermes, not a speech test. ${inherited?'Voice, model and speed follow Hermes.':'Custom settings override Hermes for this device.'}`:(speechInfo?.message||'Speech connection not checked.');
 $('provider-catalog').replaceChildren();
 const labels={ready:'setup ready · not speech-tested',needs_keys:'needs API key',needs_auth:'needs sign-in',needs_setup:'needs installation/setup',unknown:'readiness unknown'};
 for(const provider of speechInfo?.providers||[]){const item=document.createElement('li');item.textContent=`${provider.id}${provider.active?' · current':''} · ${labels[provider.status]||labels.unknown}`;$('provider-catalog').append(item);}
}
async function loadSpeech(){
 const epoch=++speechEpoch;speechPending=true;speechInfo=null;speechView();ready();
 try{const result=await api('/api/speech'+(selected?'?device_id='+encodeURIComponent(selected.id):''));if(epoch!==speechEpoch||!admin)return;speechInfo=result.hermes||null;if(selected&&speechInfo?.profile!==selected.agent_profile)speechInfo=null;}
 catch{if(epoch===speechEpoch&&admin)speechInfo={available:false,message:'Hermes speech connection unavailable. Ask the installer to check the server-side speech connection.'};}
 finally{if(epoch===speechEpoch){speechPending=false;speechView();ready();}}
}
$('refresh-speech').onclick=loadSpeech;
function clearAudio(){if(playURL)URL.revokeObjectURL(playURL);playURL=null;$('player').removeAttribute('src');$('player').hidden=true;}
function resetTurn(){pollEpoch++;busy=false;recording=null;clearAudio();$('audio-file').value='';$('recording-status').textContent='No recording selected.';$('transcript').textContent='No transcript yet.';$('reply').textContent='No reply yet.';$('turn-state').textContent='Ready for a recording.';$('timings').textContent='Timings appear after each actual stage.';$('request-id').textContent='';ready();}
async function showDevice(d){viewEpoch++;stopCapture(true);selected={...d,agent_profile:d.agent_profile||agentInfo?.default_profile||'default'};$('workspace').hidden=false;$('selection').textContent=`${d.name} · software test device`;$('provider').value=d.settings.provider;$('tts-model').value=d.settings.tts_model||'edge';$('stt-provider').value=d.settings.stt_provider||'faster-whisper';$('stt-model').value=d.settings.stt_model||'base';$('voice').value=d.settings.voice;$('speed').value=String(d.settings.speed);$('volume').value=d.settings.volume;$('volume-value').textContent=d.settings.volume+'%';$('player').volume=d.settings.volume/100;$('revision').textContent=`Revision ${d.desired_revision} · pending`;$('settings-status').textContent='Saved server-side. Hardware acknowledgement pending.';speechView();agentView();resetTurn();const scope=viewScope();await loadSpeech();return scope;}
async function loadDevices(){
 const requestView=viewEpoch,devices=await api('/api/devices');if(!admin||requestView!==viewEpoch)return;$('devices').replaceChildren();
 const active=devices.filter(d=>!d.revoked);
 if(!active.length){const p=document.createElement('p');p.className='muted small';p.textContent='No software devices yet.';$('devices').append(p);}
 for(const d of active){const button=document.createElement('button');button.className='device-button';button.textContent=d.name;button.setAttribute('aria-pressed',String(d.id===selected?.id));button.disabled=busy||agentPending;button.onclick=async()=>{const requestView=++viewEpoch;try{stopCapture();const current=await api(`/api/devices/${d.id}`);if(!admin||requestView!==viewEpoch)return;const scope=await showDevice(current);if(!sameView(scope))return;if(current.last_turn)await followTurn(path(),current.last_turn.id,++pollEpoch,current.id,scope);if(sameView(scope))await loadDevices();}catch(e){if(requestView===viewEpoch)notice(e.message);}};$('devices').append(button);}
}
$('unlock-form').onsubmit=async e=>{e.preventDefault();admin=$('admin-token').value;$('admin-token').value='';try{await api('/api/health');await setup.unlock();await loadAgents();await loadDevices();$('security').textContent='Admin · memory only';$('create').disabled=false;$('lock').disabled=false;await loadSpeech();notice('Workspace unlocked.');}catch(e){admin='';notice(e.message);}};
function stopCapture(cancel=false){if(cancel){captureEpoch++;capturePending=false;}if(timer)clearTimeout(timer);timer=null;if(recorder&&recorder.state!=='inactive')recorder.stop();if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;if(cancel)$('record').textContent='Record microphone';}
$('lock').onclick=()=>{setup.lock();viewEpoch++;stopCapture(true);pollEpoch++;speechEpoch++;agentEpoch++;agentPending=false;agentInfo=null;speechPending=false;speechInfo=null;admin='';selected=null;busy=false;recording=null;clearAudio();$('workspace').hidden=true;$('devices').replaceChildren();$('refresh-speech').disabled=true;$('provider-catalog').replaceChildren();$('speech-status').textContent='Speech connection not checked.';$('create').disabled=true;$('lock').disabled=true;$('security').textContent='Locked';$('selection').textContent='Choose a software device to test Hermes voice.';speechView();agentView();notice('Workspace locked. Submitted backend work may still finish.');};
$('create').onclick=async()=>{const requestView=++viewEpoch;try{const d=await api('/api/devices',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:'Software test '+new Date().toLocaleTimeString()})});if(!admin||requestView!==viewEpoch)return;const scope=await showDevice(d);if(!sameView(scope))return;await loadDevices();notice('Software device created. Its dedicated token is available only in the creation response; this admin workspace does not store it. For CLI use create a device through the documented API.');}catch(e){if(requestView===viewEpoch)notice(e.message);}};
$('settings-form').onsubmit=async e=>{e.preventDefault();if(agentPending)return;const before=viewScope();try{const d=await api(path()+'/settings',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({stt_provider:$('stt-provider').value,stt_model:$('stt-model').value,provider:$('provider').value,tts_model:$('tts-model').value,voice:$('voice').value,speed:Number($('speed').value),volume:Number($('volume').value)})});if(!sameView(before))return;const scope=await showDevice(d);if(!sameView(scope))return;await loadDevices();notice('Voice settings saved. Device application pending.');}catch(e){if(sameView(before))notice(e.message);}};
$('stt-provider').onchange=()=>{$('stt-model').value=$('stt-provider').value==='elevenlabs'?'scribe_v1':'base';};
$('provider').onchange=()=>{if($('provider').value!=='hermes'){const online=$('provider').value==='elevenlabs';$('tts-model').value=online?'eleven_multilingual_v2':'edge';$('voice').value=online?'':'en-US-GuyNeural';$('speed').value='1';}speechView();};
$('volume').oninput=()=>{$('volume-value').textContent=$('volume').value+'%';$('player').volume=Number($('volume').value)/100;};
$('audio-file').onchange=()=>{recording=null;ready();const file=$('audio-file').files[0];if(!file)return;if(file.size>4*1024*1024){notice('Recording exceeds 4 MiB.');return;}const media=file.name.toLowerCase().endsWith('.wav')?'audio/wav':file.name.toLowerCase().endsWith('.webm')?'audio/webm':null;if(!media){notice('Choose a WAV or WebM recording.');return;}recording={blob:file,media};$('recording-status').textContent=file.name;ready();};
$('record').onclick=async()=>{
 if(recorder&&recorder.state==='recording'){stopCapture();return;}
 if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){notice('Microphone capture requires a supported browser in a secure/localhost context. Choose a recorded WAV or WebM file instead.');return;}
 if(!MediaRecorder.isTypeSupported('audio/webm')){notice('This browser cannot record WebM. Choose a WAV or WebM file instead.');return;}
 const generation=++captureEpoch,did=selected?.id;recording=null;$('audio-file').value='';capturePending=true;ready();
 try{
   const acquired=await navigator.mediaDevices.getUserMedia({audio:true});
   if(generation!==captureEpoch||!admin||selected?.id!==did){acquired.getTracks().forEach(t=>t.stop());return;}
   stream=acquired;recorder=new MediaRecorder(stream,{mimeType:'audio/webm'});const chunks=[];
   recorder.ondataavailable=e=>chunks.push(e.data);
   recorder.onerror=()=>{stopCapture(true);notice('Microphone recording failed. Use the file picker.');};
   recorder.onstop=()=>{
     if(generation!==captureEpoch)return;
     const blob=new Blob(chunks,{type:'audio/webm'});
     if(admin&&selected?.id===did){recording={blob,media:'audio/webm'};$('recording-status').textContent='Microphone recording ready.';}
     acquired.getTracks().forEach(t=>t.stop());stream=null;$('record').textContent='Record microphone';ready();
   };
   recorder.start();$('record').textContent='Stop recording';$('recording-status').textContent='Recording · stops after 30 seconds';timer=setTimeout(stopCapture,30000);
 }catch(e){if(generation===captureEpoch){stopCapture(true);ready();notice(`Microphone permission or capture failed (${e.name}). Choose a recording instead.`);}}
 finally{if(generation===captureEpoch){capturePending=false;ready();}}
};
$('send').onclick=async()=>{
 if(!selected||!recording||busy||capturePending||recorder?.state==='recording')return;
 const epoch=++pollEpoch,did=selected.id,base=path(),rid=crypto.randomUUID(),scope=viewScope();busy=true;ready();clearAudio();$('request-id').textContent='Request '+rid;$('turn-state').textContent='Uploading recording…';notice('');
 try{
   await api(`${base}/turns/${rid}`,{method:'PUT',headers:{'Content-Type':recording.media,'X-Settings-Revision':String(selected.desired_revision)},body:recording.blob});
   await followTurn(base,rid,epoch,did,scope);
 }catch(e){notice(e.message+' No automatic retry; inspect the request before sending new work.');}
 finally{if(epoch===pollEpoch){busy=false;ready();await loadDevices().catch(e=>notice(e.message));}}
};
async function followTurn(base,rid,epoch,did,scope){
 if(!sameView(scope))return;
 busy=true;ready();$('request-id').textContent='Request '+rid;
 await loadDevices();
 const deadline=Date.now()+300000;
 try{
   while(epoch===pollEpoch&&sameView(scope)&&Date.now()<deadline){
     const turn=await api(`${base}/turns/${rid}`);if(epoch!==pollEpoch||selected?.id!==did||!sameView(scope))return;
     const view=turnView(turn);$('turn-state').textContent=turn.status.replaceAll('_',' ')+(turn.error?' · '+turn.error:'');
     $('transcript').textContent=turn.transcript||'No transcript yet.';$('reply').textContent=turn.reply||'No reply yet.';
     $('timings').textContent=Object.entries(turn.timings).map(([stage,s])=>`${stage}: ${s.toFixed(3)} s`).join(' · ')||'No stage completed yet.';
     if(view.playable){const blob=await api(`${base}/turns/${rid}/audio`,{audio:true});if(epoch!==pollEpoch||!sameView(scope))return;playURL=URL.createObjectURL(blob);$('player').src=playURL;$('player').hidden=false;break;}
     if(!view.busy){if(view.blocked)notice('No automatic retry or approval. Inspect the dedicated run in Desktop; revoke this device if abandoning it.');break;}
     await new Promise(resolve=>setTimeout(resolve,750));
   }
   if(Date.now()>=deadline)notice('Polling expired. Backend cancellation is not confirmed; preserve the request ID.');
 }finally{if(epoch===pollEpoch){busy=false;ready();}}
}
$('revoke').onclick=async()=>{if(!selected)return;try{await api(path(),{method:'DELETE'});selected=null;pollEpoch++;clearAudio();$('workspace').hidden=true;$('selection').textContent='Choose a software device to test Hermes voice.';await loadDevices();notice('Device credential revoked. This does not cancel already-dispatched agent work.');}catch(e){notice(e.message);}};
window.addEventListener('pagehide',()=>{setup.lock();stopCapture(true);clearAudio();admin='';});
