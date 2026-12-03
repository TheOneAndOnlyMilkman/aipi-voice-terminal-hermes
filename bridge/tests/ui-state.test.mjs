import test from 'node:test';
import assert from 'node:assert/strict';
import {staticURL} from './static-path.mjs';

// Minimal DOM/HTTP boundary fixture. Runs the actual app module; no browser claim.
let sequence=0;
async function harness(settings={},setupOverrides={},retained={}){
  class Element {
    constructor(){this.value='';this.textContent='';this.disabled=false;this.hidden=false;this.children=[];this.files=[];}
    replaceChildren(){this.children=[];}
    append(child){this.children.push(child);}
    setAttribute(name,value){this[name]=value;}
    removeAttribute(name){delete this[name];}
  }
  const elements=new Map();const el=id=>{if(!elements.has(id)){const node=new Element();node.value=({'setup-profile':'default','setup-runs-origin':'http://127.0.0.1:8642','setup-speech-origin':'http://127.0.0.1:9119'})[id]||'';elements.set(id,node);}return elements.get(id);};
  globalThis.document={getElementById:el,createElement:()=>new Element()};
  const storage=retained.storage||new Map(),setupState=retained.setupState||{target:null};
  globalThis.window={addEventListener(){},isSecureContext:false,sessionStorage:{getItem:key=>storage.get(key)??null,setItem:(key,value)=>storage.set(key,value),removeItem:key=>storage.delete(key)}};
  const turn={id:'fixture-turn',status:'completed',transcript:'restored question',reply:'restored answer',timings:{total:1.2},error:''};
  const device={id:'fixture-device',name:'Saved test',revoked:false,desired_revision:1,agent_profile:'default',settings:{provider:'edge',tts_model:'edge',stt_provider:'faster-whisper',stt_model:'base',voice:'en-US-GuyNeural',speed:1,volume:80,...settings}};
  const catalog={available:true,profile:'default',active_provider:'gemini',tested:false,message:'Configured, not tested',providers:[{id:'edge',status:'ready',active:false},{id:'gemini',status:'ready',active:true},{id:'my-plugin',status:'unknown',active:false}]};
  const calls=[],controls={};
  globalThis.fetch=async(path,options)=>{
    calls.push({path,method:options.method||'GET',body:options.body});
    if(path.startsWith('/api/speech?')&&controls.deferSpeech){const pending=controls.deferSpeech;controls.deferSpeech=null;pending.enter();return await pending.response;}
    if(path.endsWith('/agent')&&controls.deferAgent){const pending=controls.deferAgent;controls.deferAgent=null;return await pending;}
    if(path==='/api/setup/check'&&controls.deferSetup){const pending=controls.deferSetup;controls.deferSetup=null;pending.enter();return await pending.response;}
    if(path==='/api/setup'&&controls.deferSetupStatus){const pending=controls.deferSetupStatus;controls.deferSetupStatus=null;pending.enter();return await pending.response;}
    if(path==='/api/setup'&&controls.setupStatusFailure)return new Response(JSON.stringify({detail:'fixture readback failed'}),{status:503});
    if(path==='/api/setup')return new Response(JSON.stringify({revision:setupState.target?1:0,pending_publications:[],default_profile:'default',hermes_origin:'http://127.0.0.1:8642',hermes_speech_origin:'http://127.0.0.1:9119',discovery_available:true,agents:[{profile:'default',label:'Main',available:true},{profile:'other',label:'Other agent',available:false}],connections:[{profile:'default',source:'startup configuration'},...(setupState.target?[{...setupState.target,...(controls.setupStatusMismatch?{publication_id:'fixture-previous-publication-0001'}:{})}]:[])],...setupOverrides}),{status:200});
    if(path==='/api/setup/check'){const body=JSON.parse(options.body);setupState.draft={profile:body.profile,hermes_origin:body.hermes_origin,hermes_speech_origin:body.hermes_speech_origin};return new Response(JSON.stringify({...setupState.draft,check_id:'fixture-check-identifier-0001',runs_available:true,speech:{available:true,active_provider:'xai'},replacing:false,message:'Checked, not generated'}),{status:200});}
    if(path==='/api/setup/save'){const body=JSON.parse(options.body);setupState.target={...setupState.draft,source:'guided setup',publication_id:body.check_id};return new Response(JSON.stringify({profile:setupState.target.profile,saved:true,publication_id:body.check_id,revision:1}),{status:201});}
    if(path==='/api/agents')return new Response(JSON.stringify({default_profile:'default',agents:[{profile:'default',label:'Main',available:true},{profile:'other',label:'Other agent',available:true},{profile:'specialist',label:'Specialist',available:false}]}),{status:200});
    if(path.endsWith('/agent')){device.agent_profile=JSON.parse(options.body).profile;device.desired_revision++;catalog.profile=device.agent_profile;catalog.active_provider=device.agent_profile==='other'?'xai':'gemini';return new Response(JSON.stringify(device),{status:200});}
    if(path.startsWith('/api/speech'))return new Response(JSON.stringify({hermes:catalog,custom_providers:['edge','elevenlabs']}),{status:200});
    if(path.endsWith('/settings'))return new Response(JSON.stringify({...device,settings:JSON.parse(options.body)}),{status:200});
    if(path.endsWith('/audio'))return new Response(new Blob(['fixture audio']),{status:200});
    const body=path==='/api/devices'?[device]:path.endsWith('/turns/fixture-turn')?turn:path==='/api/devices/fixture-device'?{...device,last_turn:device.agent_profile==='default'?turn:null}:{status:'ready'};
    return new Response(JSON.stringify(body),{status:200});
  };
  await import(new URL(`app.mjs?ui-state-${++sequence}`,staticURL));
  el('admin-token').value='fixture-admin';
  await el('unlock-form').onsubmit({preventDefault(){}});
  await el('devices').children[0].onclick();
  return {el,calls,catalog,controls,storage,setupState};
}
for(const failure of ['setupStatusFailure','setupStatusMismatch'])test(`save never reports success with ${failure}`,async()=>{
  const {el,controls,storage}=await harness();
  el('setup-profile').value='other';el('setup-profile').oninput();el('setup-api-key').value='fixture-private-runs';await el('setup-form').onsubmit({preventDefault(){}});
  el('setup-approval').checked=true;el('setup-approval').onchange();controls[failure]=true;
  await el('setup-save').onclick();
  assert.equal(el('notice').textContent.includes('saved privately'),false);
  assert.match(el('setup-result').textContent,/unverified|not the current/);
  assert.equal(storage.size,1,'keep a non-secret verification receipt across reload');
  assert.equal([...storage.values()].some(value=>value.includes('fixture-private-runs')),false);
  el('lock').onclick();
});

test('reload reconciles an interrupted save using only a non-secret receipt',async()=>{
  const first=await harness();first.el('setup-profile').value='other';first.el('setup-profile').oninput();first.el('setup-api-key').value='fixture-private-runs';
  await first.el('setup-form').onsubmit({preventDefault(){}});first.el('setup-approval').checked=true;first.el('setup-approval').onchange();first.controls.setupStatusFailure=true;
  await first.el('setup-save').onclick();assert.equal(first.storage.size,1);
  const receipt=JSON.parse([...first.storage.values()][0]);
  assert.deepEqual(Object.keys(receipt).sort(),['hermes_origin','hermes_speech_origin','profile','publication_id'].sort());
  first.el('lock').onclick();
  const second=await harness({}, {}, {storage:first.storage,setupState:first.setupState});
  assert.match(second.el('setup-result').textContent,/Saved connection verified/);assert.equal(second.storage.size,0);
  assert.equal(second.calls.some(c=>c.method==='POST'||c.method==='PUT'),false,'reload must never replay a save');
  second.el('lock').onclick();
});

test('unmatched receipt is cleared only through cancellation and fresh readback',async()=>{
  const {el,calls,controls,storage}=await harness();
  el('setup-profile').value='other';el('setup-profile').oninput();el('setup-api-key').value='fixture-runs';await el('setup-form').onsubmit({preventDefault(){}});
  el('setup-approval').checked=true;el('setup-approval').onchange();controls.setupStatusMismatch=true;await el('setup-save').onclick();
  assert.equal(el('setup-check').disabled,true);assert.equal(el('setup-dismiss-receipt').hidden,false);
  await el('setup-dismiss-receipt').onclick();
  assert.equal(storage.size,0);assert.equal(calls.filter(c=>c.path==='/api/setup/save').length,1);
  const cancel=calls.findIndex(c=>c.method==='DELETE'&&c.path.includes('fixture-check-identifier-0001'));
  assert.ok(cancel>=0&&calls.slice(cancel+1).some(c=>c.path==='/api/setup'&&c.method==='GET'));
  el('lock').onclick();
});

test('unavailable tab storage refuses save before any publication request',async()=>{
  const {el,calls}=await harness();
  el('setup-profile').value='other';el('setup-profile').oninput();el('setup-api-key').value='fixture-runs';await el('setup-form').onsubmit({preventDefault(){}});
  el('setup-approval').checked=true;el('setup-approval').onchange();window.sessionStorage.setItem=()=>{throw new Error('fixture storage refused');};
  await el('setup-save').onclick();assert.equal(calls.some(c=>c.path==='/api/setup/save'),false);assert.match(el('setup-result').textContent,/Save was not started/);
  el('lock').onclick();
});

test('startup-managed default explains why guided checking is read-only',async()=>{
  const {el}=await harness();assert.equal(el('setup-check').disabled,true);assert.match(el('setup-status').textContent,/startup configuration/);el('lock').onclick();
});

test('guided setup starts with configured profile and addresses instead of HTML defaults',async()=>{
  const {el}=await harness({},{default_profile:'primary',hermes_origin:'http://127.0.0.1:8648',hermes_speech_origin:'http://127.0.0.1:9128'});
  assert.equal(el('setup-profile').value,'primary');assert.equal(el('setup-runs-origin').value,'http://127.0.0.1:8648');assert.equal(el('setup-speech-origin').value,'http://127.0.0.1:9128');
  el('lock').onclick();
});

test('obsolete setup check cannot clear a newly unlocked credential or restore its review',async()=>{
  const {el,calls,controls}=await harness();
  let entered,release;const ready=new Promise(resolve=>entered=resolve),response=new Promise(resolve=>release=resolve);
  controls.deferSetup={enter:entered,response};
  el('setup-profile').value='other';el('setup-profile').oninput();el('setup-api-key').value='fixture-old-runs';
  const pending=el('setup-form').onsubmit({preventDefault(){}});await ready;
  el('lock').onclick();assert.equal(el('connection-setup').hidden,true);
  el('admin-token').value='fixture-admin';await el('unlock-form').onsubmit({preventDefault(){}});
  el('setup-api-key').value='fixture-fresh-runs';
  release(new Response(JSON.stringify({check_id:'fixture-obsolete-check-0001',profile:'other',runs_available:true,speech:{available:true}}),{status:200}));await pending;
  assert.equal(el('setup-api-key').value,'fixture-fresh-runs');assert.equal(el('setup-review').hidden,true);
  assert.equal(calls.some(c=>c.path==='/api/setup/save'),false);
  el('lock').onclick();
});

test('obsolete save readback does not announce success into a newly unlocked workspace',async()=>{
  const {el,controls}=await harness();
  el('setup-profile').value='other';el('setup-profile').oninput();el('setup-api-key').value='fixture-runs';await el('setup-form').onsubmit({preventDefault(){}});
  el('setup-approval').checked=true;el('setup-approval').onchange();
  let entered,release;const ready=new Promise(resolve=>entered=resolve),response=new Promise(resolve=>release=resolve);
  controls.deferSetupStatus={enter:entered,response};
  const pending=el('setup-save').onclick();await ready;
  el('lock').onclick();el('admin-token').value='fixture-admin';await el('unlock-form').onsubmit({preventDefault(){}});
  release(new Response(JSON.stringify({default_profile:'default',agents:[],connections:[],discovery_available:false}),{status:200}));await pending;
  assert.equal(el('notice').textContent,'Workspace unlocked.');assert.equal(el('setup-review').hidden,true);
  el('lock').onclick();
});

test('guided setup clears write-only credentials and needs explicit approval before saving',async()=>{
  const {el,calls}=await harness();
  assert.equal(el('connection-setup').hidden,false);
  el('setup-profile').value='other';el('setup-profile').oninput();
  el('setup-api-key').value='fixture-owner-runs';el('setup-speech-token').value='fixture-owner-speech';
  await el('setup-form').onsubmit({preventDefault(){}});
  assert.equal(el('setup-api-key').value,'');assert.equal(el('setup-speech-token').value,'');
  assert.equal(el('setup-approval').checked,false);assert.equal(el('setup-save').disabled,true);
  assert.equal(calls.filter(c=>c.path==='/api/setup/save').length,0);
  el('setup-approval').checked=true;el('setup-approval').onchange();
  assert.equal(el('setup-save').disabled,false);
  await el('setup-save').onclick();
  const saved=JSON.parse(calls.find(c=>c.path==='/api/setup/save').body);
  assert.equal(saved.approve,true);assert.equal(saved.check_id,'fixture-check-identifier-0001');
  assert.equal('api_key' in saved,false);assert.equal('speech_token' in saved,false);
  assert.equal(el('setup-review').hidden,true);
});

test('reselecting a device restores its latest result without dispatching work',async()=>{
  const {el,calls}=await harness();
  assert.equal(el('transcript').textContent,'restored question');
  assert.equal(el('reply').textContent,'restored answer');
  assert.equal(el('player').hidden,false);
  assert.equal(calls.some(c=>c.method==='PUT'||c.method==='POST'),false,'restoring must be read-only');
});
test('fresh microphone capture never leaves an older recording sendable',async()=>{
  const {el,calls}=await harness();
  let release;
  const permission=new Promise(resolve=>release=resolve);
  Object.defineProperty(globalThis,'navigator',{configurable:true,value:{mediaDevices:{getUserMedia:()=>permission}}});
  class Recorder {static isTypeSupported(){return true;}constructor(){this.state='inactive';}start(){this.state='recording';}stop(){this.state='inactive';this.onstop?.();}}
  globalThis.MediaRecorder=Recorder;window.MediaRecorder=Recorder;window.isSecureContext=true;
  el('audio-file').files=[{name:'older.wav',size:100}];el('audio-file').onchange();
  assert.equal(el('send').disabled,false);
  const pending=el('record').onclick();
  const pendingDisabled=el('send').disabled;
  release({getTracks:()=>[{stop(){}}]});await pending;
  try{
    assert.equal(pendingDisabled,true,'older clip must not be sendable during permission request');
    assert.equal(el('send').disabled,true,'older clip must not be sendable during recording');
    assert.equal(calls.some(c=>c.method==='PUT'),false);
  }finally{await el('record').onclick();}
  assert.equal(el('send').disabled,false,'new stopped recording becomes sendable');
});

test('locking while microphone permission is pending releases late streams',async()=>{
  const {el}=await harness();
  let resolve,stopped=0,started=0;
  const permission=new Promise(r=>resolve=r);
  Object.defineProperty(globalThis,'navigator',{configurable:true,value:{mediaDevices:{getUserMedia:()=>permission}}});
  class Recorder {static isTypeSupported(){return true;}constructor(){this.state='inactive';}start(){started++;this.state='recording';}stop(){this.state='inactive';this.onstop?.();}}
  globalThis.MediaRecorder=Recorder;window.MediaRecorder=Recorder;window.isSecureContext=true;
  const pending=el('record').onclick();
  el('lock').onclick();
  resolve({getTracks:()=>[{stop(){stopped++;}}]});
  await pending;
  assert.equal(stopped,1,'late microphone stream must be stopped after lock');
  assert.equal(started,0,'locked workspace must not begin recording');
});

test('failed new microphone permission discards the stale clip',async()=>{
  const {el,calls}=await harness();
  Object.defineProperty(globalThis,'navigator',{configurable:true,value:{mediaDevices:{getUserMedia:async()=>{throw new Error('denied');}}}});
  class Recorder {static isTypeSupported(){return true;}}
  globalThis.MediaRecorder=Recorder;window.MediaRecorder=Recorder;window.isSecureContext=true;
  el('audio-file').files=[{name:'older.wav',size:100}];el('audio-file').onchange();
  assert.equal(el('send').disabled,false);
  await el('record').onclick();
  assert.equal(el('send').disabled,true,'failed fresh capture must not restore an obsolete recording');
  assert.equal(el('record').disabled,false,'permission denial must leave microphone retry enabled');
  await el('send').onclick();
  assert.equal(calls.some(c=>c.method==='PUT'),false);
});

test('settings restore and submit independent saved STT and TTS choices',async()=>{
  const {el,calls}=await harness({stt_provider:'elevenlabs',stt_model:'scribe_v1',provider:'elevenlabs',voice:'fixtureVoice',tts_model:'eleven_multilingual_v2'});
  assert.equal(el('stt-provider').value,'elevenlabs');
  assert.equal(el('stt-model').value,'scribe_v1');
  assert.equal(el('provider').value,'elevenlabs');
  assert.equal(el('tts-model').value,'eleven_multilingual_v2');
  await el('settings-form').onsubmit({preventDefault(){}});
  const saved=JSON.parse(calls.find(c=>c.path.endsWith('/settings')).body);
  assert.equal(saved.stt_provider,'elevenlabs');
  assert.equal(saved.stt_model,'scribe_v1');
  assert.equal(saved.tts_model,'eleven_multilingual_v2');
  assert.equal(saved.voice,'fixtureVoice');
});

test('invalid replacement upload cannot send the previous clip',async()=>{
  const {el}=await harness();
  el('audio-file').files=[{name:'older.wav',size:100}];el('audio-file').onchange();
  assert.equal(el('send').disabled,false);
  el('audio-file').files=[{name:'replacement.txt',size:100}];el('audio-file').onchange();
  assert.equal(el('send').disabled,true);
});

test('Follow Hermes shows discovered providers and disables ignored custom fields',async()=>{
  const {el,calls}=await harness({provider:'hermes'});
  assert.equal(el('provider').value,'hermes');
  for(const id of ['voice','tts-model','speed'])assert.equal(el(id).disabled,true);
  assert.equal(el('volume').disabled,false);
  assert.match(el('speech-status').textContent,/gemini/);
  assert.equal(el('provider-catalog').children.length,3);
  assert.match(el('provider-catalog').children[2].textContent,/unknown/);
  await el('settings-form').onsubmit({preventDefault(){}});
  assert.equal(JSON.parse(calls.find(c=>c.path.endsWith('/settings')).body).provider,'hermes');
});

test('agent selector saves a revision-bound target and refreshes inherited speech',async()=>{
  const {el,calls}=await harness({provider:'hermes'});
  assert.equal(typeof el('agent-form').onsubmit,'function','agent selector is missing');
  assert.equal(el('agent-profile').children.find(v=>v.value==='specialist').disabled,true);
  el('agent-profile').value='other';
  await el('agent-form').onsubmit({preventDefault(){}});
  assert.equal(el('agent-profile').value,'other');
  assert.equal(el('inherited-voice-option').textContent,'Use Hermes Voice Settings (xai)');
  const write=calls.find(v=>v.path.endsWith('/agent'));
  assert.deepEqual(JSON.parse(write.body),{profile:'other',expected_revision:1});
  assert.equal(el('reply').textContent,'No reply yet.');
});

test('obsolete device restoration cannot restore another agent history after delayed speech discovery',async()=>{
  const {el,calls,controls}=await harness({provider:'hermes'});
  const bounded=async(p,label)=>{let timer;try{return await Promise.race([p,new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error(label)),2000);})]);}finally{clearTimeout(timer);}};
  let release,entered;const delayed=new Promise(r=>release=r);const waiting=new Promise(r=>entered=r);
  controls.deferSpeech={enter:entered,response:delayed};
  const oldRestore=el('devices').children[0].onclick();await bounded(waiting,'old speech was not intercepted');
  el('agent-profile').value='other';await bounded(el('agent-form').onsubmit({preventDefault(){}}),'agent switch did not finish');
  assert.equal(el('reply').textContent,'No reply yet.');
  const polls=calls.filter(c=>c.path.endsWith('/turns/fixture-turn')).length;
  release(new Response(JSON.stringify({hermes:{available:true,profile:'default',active_provider:'gemini',providers:[]}}),{status:200}));
  await bounded(oldRestore,'old restoration did not settle');
  assert.equal(el('agent-profile').value,'other');
  assert.equal(el('reply').textContent,'No reply yet.','old agent reply must not cross into new profile');
  assert.equal(el('player').hidden,true,'old agent audio must remain cleared');
  assert.equal(calls.filter(c=>c.path.endsWith('/turns/fixture-turn')).length,polls,'obsolete continuation must not obtain a fresh poll epoch');
});

test('locking while an agent selection is pending cannot reopen the workspace',async()=>{
  const {el,controls}=await harness({provider:'hermes'});
  let release;controls.deferAgent=new Promise(resolve=>release=resolve);
  el('agent-profile').value='other';
  const pending=el('agent-form').onsubmit({preventDefault(){}});
  el('lock').onclick();
  release(new Response('{}',{status:200}));await pending;
  assert.equal(el('workspace').hidden,true);
  assert.equal(el('inherited-voice-option').textContent,'Use Hermes Voice Settings (provider unavailable)');
});

test('inherited voice option uses live discovery rather than a hard-coded provider label',async()=>{
  const {el,catalog}=await harness({provider:'hermes'});
  assert.equal(el('inherited-voice-option').textContent,'Use Hermes Voice Settings (gemini)');
  catalog.active_provider='xai';await el('refresh-speech').onclick();
  assert.equal(el('inherited-voice-option').textContent,'Use Hermes Voice Settings (xai)');
  catalog.available=false;await el('refresh-speech').onclick();
  assert.equal(el('inherited-voice-option').textContent,'Use Hermes Voice Settings (provider unavailable)');
});

test('speech refresh is read-only and custom choices never change Hermes settings',async()=>{
  const {el,calls,catalog}=await harness({provider:'hermes'});
  catalog.active_provider='piper';
  await el('refresh-speech').onclick();
  assert.match(el('speech-status').textContent,/piper/);
  el('provider').value='edge';el('provider').onchange();
  for(const id of ['voice','tts-model','speed'])assert.equal(el(id).disabled,false);
  assert.equal(el('voice').value,'en-US-GuyNeural');
  await el('settings-form').onsubmit({preventDefault(){}});
  const writes=calls.filter(c=>c.method!=='GET');
  assert.equal(writes.length,1);
  assert.equal(writes[0].path,'/api/devices/fixture-device/settings');
});
