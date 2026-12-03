"""Single-process loopback voice bridge for Hermes Runs API."""
import asyncio
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .config import RuntimeConfig, loopback_origin, secret
from .speech import SpeechFailure

MAX_BYTES = 4 * 1024 * 1024
ACTIVE = ('queued','normalizing','transcribing','dispatch_started','agent_running','synthesizing','approval_required','unknown')


class DeviceInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1,max_length=60)

class Settings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    provider: Literal['hermes','edge','elevenlabs'] = 'hermes'
    voice: str = Field(default='en-US-GuyNeural',max_length=80)
    tts_model: str = Field(default='edge',max_length=80)
    stt_provider: Literal['faster-whisper','elevenlabs'] = 'faster-whisper'
    stt_model: str = 'base'
    speed: float = Field(default=1.0,ge=0.75,le=1.5)
    volume: int = Field(default=80,ge=0,le=100,strict=True)

    @model_validator(mode='after')
    def providers(self):
        import re
        if self.stt_model not in (('tiny','base','small','medium','large-v3') if self.stt_provider=='faster-whisper' else ('scribe_v1','scribe_v2')):
            raise ValueError('Unsupported model for selected STT provider')
        if self.provider=='edge':
            if self.voice not in ('en-US-GuyNeural','en-US-JennyNeural') or self.tts_model!='edge':
                raise ValueError('Edge requires an installed supported voice and edge model selector')
        elif self.provider=='elevenlabs' and (self.tts_model not in ('eleven_multilingual_v2','eleven_flash_v2_5','eleven_turbo_v2_5') or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',self.voice)):
            raise ValueError('Select a supported ElevenLabs model and configured voice ID')
        if self.provider=='elevenlabs' and self.speed>1.2:
            raise ValueError('ElevenLabs speech speed must be between 0.75 and 1.2')
        return self

DEFAULTS = Settings().model_dump()

class AgentChoice(BaseModel):
    model_config = ConfigDict(extra='forbid')
    profile: str = Field(pattern=r'^[a-z0-9][a-z0-9_-]{0,63}$')
    expected_revision: int = Field(ge=1,strict=True)

def identifier(value):
    try:
        if str(uuid.UUID(value)) != value: raise ValueError()
    except (ValueError,TypeError,AttributeError):
        raise HTTPException(422,'Use a canonical lowercase UUID')
    return value

class Store:
    def __init__(self,root):
        self.root=Path(root); self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.db=sqlite3.connect(self.root/'bridge.sqlite3',check_same_thread=False)
        self.db.row_factory=sqlite3.Row
        self.db.executescript('''
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY,name TEXT,token_hash TEXT,revoked INTEGER DEFAULT 0,session TEXT,settings TEXT,revision INTEGER);
        CREATE TABLE IF NOT EXISTS turns(device TEXT,id TEXT,digest TEXT,status TEXT,settings TEXT,transcript TEXT DEFAULT '',reply TEXT DEFAULT '',timings TEXT DEFAULT '{}',error TEXT DEFAULT '',run TEXT DEFAULT '',created REAL,PRIMARY KEY(device,id));
        CREATE TABLE IF NOT EXISTS agent_sessions(device TEXT,profile TEXT,session TEXT,selected INTEGER DEFAULT 0,PRIMARY KEY(device,profile));
        CREATE UNIQUE INDEX IF NOT EXISTS one_selected_agent ON agent_sessions(device) WHERE selected=1;
        CREATE TABLE IF NOT EXISTS turn_agents(device TEXT,id TEXT,profile TEXT,PRIMARY KEY(device,id));
        ''')
        self.db.execute("UPDATE turns SET status=CASE WHEN status IN ('dispatch_started','agent_running') THEN 'unknown' ELSE 'failed' END,error='Bridge interrupted; no automatic replay' WHERE status IN ('queued','normalizing','transcribing','dispatch_started','agent_running','synthesizing')")
        self.db.commit()
    def one(self,sql,args=()):
        row=self.db.execute(sql,args).fetchone(); return dict(row) if row else None
    def execute(self,sql,args=()):
        self.db.execute(sql,args); self.db.commit()
    def agent_route(self,row,default_profile):
        route=self.one('SELECT profile,session FROM agent_sessions WHERE device=? AND selected=1',(row['id'],))
        return (route['profile'],route['session']) if route else (default_profile,row['session'])
    def bind_legacy(self,default_profile):
        with self.db:
            for row in self.db.execute('SELECT id,session FROM devices').fetchall():
                if not self.one('SELECT profile FROM agent_sessions WHERE device=?',(row['id'],)):
                    self.db.execute('INSERT INTO agent_sessions VALUES(?,?,?,1)',(row['id'],default_profile,row['session']))
                original=self.one('SELECT profile FROM agent_sessions WHERE device=? AND session=?',(row['id'],row['session']))
                if not original:raise ValueError('Original device/profile binding is unavailable; operator reconciliation required')
                self.db.execute('INSERT OR IGNORE INTO turn_agents SELECT device,id,? FROM turns WHERE device=?',(original['profile'],row['id']))
    def switch_agent(self,row,profile,default_profile):
        self.bind_legacy(default_profile)
        with self.db:
            self.db.execute('UPDATE agent_sessions SET selected=0 WHERE device=?',(row['id'],))
            self.db.execute('INSERT INTO agent_sessions(device,profile,session,selected) VALUES(?,?,?,1) ON CONFLICT(device,profile) DO UPDATE SET selected=1',(row['id'],profile,'evo-'+str(uuid.uuid4())))
            self.db.execute('UPDATE devices SET revision=revision+1 WHERE id=?',(row['id'],))
        return self.agent_route(row,default_profile)[1]
    def update(self,device,rid,**fields):
        allowed={'status','transcript','reply','timings','error','run'}
        assert set(fields)<=allowed
        self.execute('UPDATE turns SET '+','.join(k+'=?' for k in fields)+' WHERE device=? AND id=?',(*fields.values(),device,rid))
    def public_turn(self,d,r):
        row=self.one('SELECT * FROM turns WHERE device=? AND id=?',(d,r))
        if not row: raise HTTPException(404,'Turn not found')
        return {k:(json.loads(row[k]) if k=='timings' else row[k]) for k in ('id','status','transcript','reply','timings','error')}

async def normalize(source,target):
    env={name:os.environ[name] for name in ('PATH','LANG','LC_ALL','TMPDIR','SYSTEMROOT') if name in os.environ}
    proc=await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-v','error','-protocol_whitelist','file,pipe','-i',str(source),'-vn','-t','30.1','-ac','1','-ar','16000','-c:a','pcm_s16le','-y',str(target),stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL,env=env)
    try: await asyncio.wait_for(proc.wait(),15)
    except BaseException:
        proc.kill(); await proc.wait(); raise
    if proc.returncode or not target.exists(): raise ValueError('Invalid audio or normalization failed')
    import wave
    with wave.open(str(target),'rb') as audio:
        duration=audio.getnframes()/audio.getframerate()
    if not 0.05<=duration<=30: raise ValueError('Audio must be between 0.05 and 30 seconds')

class AgentFailure(Exception):
    def __init__(self,state,message): self.state=state; super().__init__(message)

class Agent:
    def __init__(self,url,key,transport=None):
        self.url=loopback_origin(url); self.key=key; self.transport=transport; self.prefix=''
    async def reply(self,text,session,rid,on_run):
        if not self.key: raise AgentFailure('failed','HERMES_API_KEY unavailable; agent not dispatched')
        async with httpx.AsyncClient(base_url=self.url,headers={'Authorization':'Bearer '+self.key},timeout=15,follow_redirects=False,trust_env=False,transport=self.transport) as client:
            try:
                response = await client.post(self.prefix+'/v1/runs',headers={'Idempotency-Key':'evo-'+session+'-'+rid},json={'input':text,'session_id':session})
                if response.status_code not in (200,202): raise AgentFailure('unknown','Agent dispatch refused or unverified; use desktop to inspect')
                run=response.json()['run_id']
                if not isinstance(run,str) or not run.startswith('run_') or len(run)>160 or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in run): raise ValueError()
                on_run(run)
                deadline=time.monotonic()+180
                while time.monotonic()<deadline:
                    result=await client.get(self.prefix+'/v1/runs/'+run)
                    result.raise_for_status(); body=result.json()
                    if not isinstance(body,dict): raise ValueError('Agent response must be a JSON object')
                    if body.get('run_id')!=run: raise ValueError('Run identity mismatch')
                    status=body.get('status')
                    if body.get('pending_controls') or status in ('waiting_for_approval','waiting_for_clarification'):
                        raise AgentFailure('approval_required','Approval or clarification required; use desktop. No approval sent; run may remain waiting.')
                    if status=='completed':
                        if body.get('session_id')!=session: raise ValueError('Session continuity not verified')
                        output=body.get('output')
                        if not isinstance(output,str) or not output.strip() or len(output)>12000: raise ValueError('Reply is empty or exceeds speech limit')
                        return output
                    if status in ('failed','cancelled','interrupted'):
                        raise AgentFailure(status,'Hermes reported '+status)
                    if status=='unknown': raise AgentFailure('unknown','Hermes execution unknown; inspect desktop before another turn')
                    if status not in ('queued','started','running','stopping'): raise ValueError('Unknown agent status')
                    await asyncio.sleep(.5)
                raise AgentFailure('unknown','Agent wait expired; execution may continue. No retry or cancellation sent.')
            except AgentFailure: raise
            except Exception:
                # Callback/storage and unexpected client failures after dispatch are also ambiguous.
                raise AgentFailure('unknown','Agent transport/response unverified; execution may have occurred. No retry sent.') from None

def create_app(admin_token=None,data_dir=None,speech=None,hermes_key=None,agent_transport=None,runtime=None,elevenlabs_key=None,hermes_speech_token=None,hermes_speech_session_file=None):
    runtime=runtime or RuntimeConfig()
    token=secret('AIPI_ADMIN_TOKEN',os.environ) if admin_token is None else admin_token
    if not token: raise ValueError('AIPI_ADMIN_TOKEN is required')
    if speech is None:
        from .speech import Speech
        speech=Speech(runtime,secret('ELEVENLABS_API_KEY',os.environ) if elevenlabs_key is None else elevenlabs_key,
                      hermes_speech_token=secret('HERMES_SPEECH_TOKEN',os.environ) if hermes_speech_token is None else hermes_speech_token,
                      hermes_speech_session_file=os.environ.get('HERMES_SPEECH_SESSION_FILE') if hermes_speech_session_file is None else hermes_speech_session_file)
    agent=Agent(runtime.hermes_origin,secret('HERMES_API_KEY',os.environ) if hermes_key is None else hermes_key,agent_transport)
    from .agents import AgentDirectory
    directory=AgentDirectory(runtime,agent,speech,agent_transport,data_dir or runtime.data_dir)
    store=Store(data_dir or runtime.data_dir)
    store.bind_legacy(runtime.hermes_profile)
    tasks=set(); worker_lock=asyncio.Lock()
    @asynccontextmanager
    async def lifespan(app):
        yield
        for task in tasks: task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        store.db.close()
    app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    app.state.store=store
    def admin(request):
        supplied=request.headers.get('authorization','')
        return hmac.compare_digest(supplied,'Bearer '+token)
    def require_admin(request):
        if not admin(request): raise HTTPException(401,'Admin authentication required')
    def device(request,did):
        identifier(did)
        row=store.one('SELECT * FROM devices WHERE id=?',(did,))
        supplied=request.headers.get('authorization','')
        digest=hashlib.sha256(supplied.removeprefix('Bearer ').encode()).hexdigest()
        if not row or row['revoked'] or not (admin(request) or (supplied.startswith('Bearer ') and hmac.compare_digest(digest,row['token_hash']))):
            raise HTTPException(401,'Device authentication required')
        return row
    def public_device(row):
        return {'id':row['id'],'name':row['name'],'kind':'software-test','hardware':'absent','revoked':bool(row['revoked']),'desired_revision':row['revision'],'applied_revision':None,'settings_state':'pending','settings':json.loads(row['settings']),'agent_profile':store.agent_route(row,runtime.hermes_profile)[0],'session_state':'dedicated device/profile API session; continuity checked on completed turns'}
    @app.middleware('http')
    async def security(request,call_next):
        host=request.headers.get('host','').split(':')[0]
        if host not in ('127.0.0.1','localhost','[','testserver'): return __import__('fastapi').responses.JSONResponse({'detail':'Loopback host required'},status_code=400)
        origin=request.headers.get('origin')
        if origin and origin!=str(request.base_url).rstrip('/'): return __import__('fastapi').responses.JSONResponse({'detail':'Same origin required'},status_code=403)
        response=await call_next(request)
        response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self' blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'"})
        return response
    from .setup import install_setup
    install_setup(app,directory,store,require_admin,ACTIVE)
    @app.get('/api/health')
    async def health(request:Request):
        require_admin(request)
        try:configured=bool(directory.resolve(runtime.hermes_profile)[0].key)
        except SpeechFailure:configured=False
        return {'status':'ready','hardware':'absent','agent_credentials':'provided' if configured else 'unavailable','speech':'not probed; dependencies checked when used','cancellation':'not implemented'}
    @app.get('/api/devices')
    async def devices(request:Request):
        require_admin(request)
        return [public_device(dict(r)) for r in store.db.execute('SELECT * FROM devices ORDER BY rowid')]
    @app.get('/api/speech')
    async def speech_metadata(request:Request,device_id:str|None=None):
        require_admin(request)
        profile=store.agent_route(device(request,device_id),runtime.hermes_profile)[0] if device_id else runtime.hermes_profile
        try:return await directory.resolve(profile)[1].metadata()
        except SpeechFailure:raise HTTPException(503,'Selected agent speech connection unavailable') from None
    @app.get('/api/agents')
    async def agent_metadata(request:Request):
        require_admin(request)
        return await directory.catalog()
    @app.put('/api/devices/{did}/agent')
    async def select_agent(did:str,request:Request,body:AgentChoice):
        require_admin(request)
        row=device(request,did)
        def guard(current):
            if current['revision']!=body.expected_revision:raise HTTPException(409,'Device revision changed; reload before choosing an agent')
            if store.one('SELECT id FROM turns WHERE device=? AND status IN ('+','.join('?' for _ in ACTIVE)+')',(did,*ACTIVE)):raise HTTPException(409,'Device has an active or unresolved turn')
        guard(row)
        if not directory.enabled(body.profile):raise HTTPException(422,'Agent is not enabled by the bridge operator')
        try:
            _,target_speech=await directory.require(body.profile)
            prepare=getattr(target_speech,'prepare',None)
            if prepare is not None:await prepare(json.loads(row['settings']))
        except SpeechFailure:raise HTTPException(503,'Agent or inherited speech is unavailable through this bridge connection; no selection changed') from None
        row=device(request,did);guard(row)
        if store.agent_route(row,runtime.hermes_profile)[0]!=body.profile:store.switch_agent(row,body.profile,runtime.hermes_profile)
        return public_device(store.one('SELECT * FROM devices WHERE id=?',(did,)))
    @app.post('/api/devices',status_code=201)
    async def create(request:Request,body:DeviceInput):
        require_admin(request)
        if store.db.execute('SELECT count(*) FROM devices').fetchone()[0]>=20: raise HTTPException(409,'Device limit reached (20)')
        did=str(uuid.uuid4()); secret=secrets.token_urlsafe(32)
        store.execute('INSERT INTO devices(id,name,token_hash,session,settings,revision) VALUES(?,?,?,?,?,1)',(did,body.name,hashlib.sha256(secret.encode()).hexdigest(),'evo-'+str(uuid.uuid4()),json.dumps(DEFAULTS)))
        store.bind_legacy(runtime.hermes_profile)
        return {**public_device(store.one('SELECT * FROM devices WHERE id=?',(did,))),'token':secret}
    @app.delete('/api/devices/{did}',status_code=204)
    async def revoke(did:str,request:Request):
        require_admin(request); identifier(did)
        store.execute('UPDATE devices SET revoked=1 WHERE id=?',(did,))
    @app.get('/api/devices/{did}')
    async def get_device(did:str,request:Request):
        row=device(request,did)
        profile=store.agent_route(row,runtime.hermes_profile)[0]
        latest=store.one('SELECT t.id FROM turns t LEFT JOIN turn_agents a ON a.device=t.device AND a.id=t.id WHERE t.device=? AND COALESCE(a.profile,?)=? ORDER BY t.created DESC,t.rowid DESC LIMIT 1',(did,runtime.hermes_profile,profile))
        return {**public_device(row),'last_turn':store.public_turn(did,latest['id']) if latest else None}
    @app.put('/api/devices/{did}/settings')
    async def settings(did:str,request:Request,body:Settings):
        require_admin(request); device(request,did)
        if body.provider=='elevenlabs' and body.voice not in runtime.elevenlabs_voices: raise HTTPException(422,'ElevenLabs voice must be configured by the server operator')
        if store.one('SELECT id FROM turns WHERE device=? AND status IN ('+','.join('?' for _ in ACTIVE)+')',(did,*ACTIVE)): raise HTTPException(409,'Device has an active or unresolved turn')
        store.execute('UPDATE devices SET settings=?,revision=revision+1 WHERE id=?',(body.model_dump_json(),did))
        return public_device(store.one('SELECT * FROM devices WHERE id=?',(did,)))
    async def pipeline(did,rid,source,folder,row):
        timings={}; started=time.monotonic(); dispatched=False
        try:
            async with worker_lock:
                profile=row['agent_profile']
                target_agent,target_speech=directory.resolve(profile) if profile==runtime.hermes_profile else await directory.require(profile)
                prepare = getattr(target_speech, 'prepare', None)
                if prepare is not None:
                    await prepare(json.loads(row['settings']))
                for stage in ('normalize','stt','agent','tts'):
                    current=store.one('SELECT revoked FROM devices WHERE id=?',(did,))
                    if current['revoked']: raise ValueError('Device revoked; no further stages started')
                    tick=time.monotonic()
                    if stage=='normalize':
                        store.update(did,rid,status='normalizing'); await normalize(source,folder/'input.wav')
                    elif stage=='stt':
                        store.update(did,rid,status='transcribing'); text=await target_speech.transcribe(folder/'input.wav',json.loads(row['settings']))
                        if not isinstance(text,str) or not text.strip() or len(text)>8000: raise ValueError('No usable transcript (limit 8000 characters)')
                        store.update(did,rid,transcript=text)
                    elif stage=='agent':
                        if not target_agent.key: raise ValueError('HERMES_API_KEY unavailable; not dispatched')
                        store.update(did,rid,status='dispatch_started'); dispatched=True
                        reply=await target_agent.reply(text,row['route_session'],rid,lambda run:store.update(did,rid,status='agent_running',run=run))
                        store.update(did,rid,reply=reply)
                    else:
                        store.update(did,rid,status='synthesizing'); await target_speech.synthesize(reply,folder/'reply.mp3',json.loads(row['settings']))
                    timings[stage]=round(time.monotonic()-tick,4); store.update(did,rid,timings=json.dumps(timings))
                store.update(did,rid,status='completed')
        except AgentFailure as exc: store.update(did,rid,status=exc.state,error=str(exc))
        except SpeechFailure as exc: store.update(did,rid,status='failed',error=str(exc))
        except asyncio.CancelledError:
            store.update(did,rid,status='unknown' if dispatched else 'failed',error='Bridge stopped; no cancellation confirmed'); raise
        except Exception:
            # Never surface provider exception strings, paths or credentials.
            store.update(did,rid,status='failed',error='Audio/speech processing failed; run doctor and check selected dependencies. No automatic retry.')
        finally:
            timings['total']=round(time.monotonic()-started,4)
            store.update(did,rid,timings=json.dumps(timings))
            source.unlink(missing_ok=True); (folder/'input.wav').unlink(missing_ok=True)
    @app.put('/api/devices/{did}/turns/{rid}',status_code=202)
    async def submit(did:str,rid:str,request:Request):
        row=device(request,did); identifier(rid)
        media=request.headers.get('content-type','').split(';')[0]
        if media not in ('audio/wav','audio/webm'): raise HTTPException(415,'Use mono 16k WAV or browser WebM')
        revision=request.headers.get('x-settings-revision','')
        if not revision.isdigit(): raise HTTPException(422,'X-Settings-Revision required')
        data=bytearray()
        async with asyncio.timeout(15):
            async for chunk in request.stream():
                data.extend(chunk)
                if len(data)>MAX_BYTES: raise HTTPException(413,'Audio exceeds 4 MiB')
        digest=hashlib.sha256(bytes(data)+b'\0'+revision.encode()+b'\0'+media.encode()).hexdigest()
        prior=store.one('SELECT * FROM turns WHERE device=? AND id=?',(did,rid))
        if prior:
            if prior['digest']!=digest: raise HTTPException(409,'Request ID conflicts with original audio/settings/media')
            return store.public_turn(did,rid)
        # Streaming yields to other requests: recheck revocation and desired revision.
        row=device(request,did)
        if int(revision)!=row['revision']: raise HTTPException(409,'Settings revision changed; fetch device settings')
        if store.one('SELECT id FROM turns WHERE device=? AND status IN ('+','.join('?' for _ in ACTIVE)+')',(did,*ACTIVE)): raise HTTPException(409,'Device turn active or unresolved; inspect desktop for unknown/approval')
        if store.db.execute('SELECT count(*) FROM turns').fetchone()[0]>=200: raise HTTPException(409,'Retention limit reached (200 turns); stop bridge and archive/delete private runtime')
        folder=store.root/did/rid; folder.mkdir(parents=True,mode=0o700)
        source=folder/('upload.wav' if media=='audio/wav' else 'upload.webm'); source.write_bytes(data)
        profile,session=store.agent_route(row,runtime.hermes_profile)
        row={**row,'agent_profile':profile,'route_session':session}
        with store.db:
            store.db.execute('INSERT INTO turns(device,id,digest,status,settings,created) VALUES(?,?,?,?,?,?)',(did,rid,digest,'queued',row['settings'],time.time()))
            store.db.execute('INSERT INTO turn_agents(device,id,profile) VALUES(?,?,?)',(did,rid,profile))
        task=asyncio.create_task(pipeline(did,rid,source,folder,row)); tasks.add(task); task.add_done_callback(tasks.discard)
        return store.public_turn(did,rid)
    @app.get('/api/devices/{did}/turns/{rid}')
    async def turn(did:str,rid:str,request:Request):
        device(request,did); identifier(rid); return store.public_turn(did,rid)
    @app.get('/api/devices/{did}/turns/{rid}/audio')
    async def audio(did:str,rid:str,request:Request):
        device(request,did); identifier(rid)
        if store.public_turn(did,rid)['status']!='completed': raise HTTPException(409,'Audio not completed')
        return FileResponse(store.root/did/rid/'reply.mp3',media_type='audio/mpeg')
    app.mount('/',StaticFiles(directory=Path(__file__).resolve().parent/'static',html=True),name='web')
    return app
