import test from 'node:test';
import assert from 'node:assert/strict';
import {staticURL} from './static-path.mjs';

// Minimal DOM/HTTP boundary fixture. Runs the actual app module; no browser claim.
let sequence=0;
async function harness(settings={}){
  class Element {
    constructor(){this.value='';this.textContent='';this.disabled=false;this.hidden=false;this.children=[];this.files=[];}
    replaceChildren(){this.children=[];}
    append(child){this.children.push(child);}
    setAttribute(name,value){this[name]=value;}
    removeAttribute(name){delete this[name];}
  }
  const elements=new Map();const el=id=>{if(!elements.has(id))elements.set(id,new Element());return elements.get(id);};
  globalThis.document={getElementById:el,createElement:()=>new Element()};
  globalThis.window={addEventListener(){},isSecureContext:false};
  const turn={id:'fixture-turn',status:'completed',transcript:'restored question',reply:'restored answer',timings:{total:1.2},error:''};
  const device={id:'fixture-device',name:'Saved test',revoked:false,desired_revision:1,settings:{provider:'edge',tts_model:'edge',stt_provider:'faster-whisper',stt_model:'base',voice:'en-US-GuyNeural',speed:1,volume:80,...settings}};
  const catalog={available:true,profile:'default',active_provider:'gemini',tested:false,message:'Configured, not tested',providers:[{id:'edge',status:'ready',active:false},{id:'gemini',status:'ready',active:true},{id:'my-plugin',status:'unknown',active:false}]};
  const calls=[];
  globalThis.fetch=async(path,options)=>{
    calls.push({path,method:options.method||'GET',body:options.body});
    if(path==='/api/speech')return new Response(JSON.stringify({hermes:catalog,custom_providers:['edge','elevenlabs']}),{status:200});
    if(path.endsWith('/settings'))return new Response(JSON.stringify({...device,settings:JSON.parse(options.body)}),{status:200});
    if(path.endsWith('/audio'))return new Response(new Blob(['fixture audio']),{status:200});
    const body=path==='/api/devices'?[device]:path.endsWith('/turns/fixture-turn')?turn:path==='/api/devices/fixture-device'?{...device,last_turn:turn}:{status:'ready'};
    return new Response(JSON.stringify(body),{status:200});
  };
  await import(new URL(`app.mjs?ui-state-${++sequence}`,staticURL));
  el('admin-token').value='fixture-admin';
  await el('unlock-form').onsubmit({preventDefault(){}});
  await el('devices').children[0].onclick();
  return {el,calls,catalog};
}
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
