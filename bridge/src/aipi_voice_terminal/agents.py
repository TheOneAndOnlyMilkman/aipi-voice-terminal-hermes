# SPDX-License-Identifier: Apache-2.0
"""Operator-approved profile connections. Discovery never imports profile secrets."""
import asyncio
import json
import re
from dataclasses import replace
from pathlib import Path
import httpx
from .config import secret
from .hermes_speech import HermesSpeech
from .speech import Speech, SpeechFailure

_NAME=re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')


def file_secret(filename):
    if not filename:return ''
    path=Path(filename)
    if path.is_symlink() or not path.is_file() or path.stat().st_mode&0o077:
        raise ValueError('Agent credential file must be private and regular')
    return secret('KEY',{'KEY_FILE':str(path)})


class ProfileSpeech:
    def __init__(self, root, runtime, token, session_file):
        self.root=root
        self.hermes=HermesSpeech(runtime,token,root.hermes.transport,session_file)
        self.settings=root.settings
    async def metadata(self):return await Speech.metadata(self)
    async def prepare(self,settings):return await Speech.prepare(self,settings)
    async def transcribe(self,path,settings):return await self.root.transcribe(path,settings)
    async def synthesize(self,text,path,settings):
        values=self.settings(settings)
        if values['provider']=='hermes':
            await self.hermes.synthesize(text,path)
            return path
        return await self.root.synthesize(text,path,settings)


class AgentDirectory:
    def __init__(self,runtime,agent,speech,transport=None,registry_root=None):
        from .connections import Connections
        self.runtime=runtime;self.agent=agent;self.speech=speech;self.transport=transport
        self.registry=Connections(registry_root or runtime.data_dir)
        self.connections={runtime.hermes_profile:(agent,speech)}
        self.managed_cache={}
        if set(self.registry.read()['agents']) & self.external_profiles():
            raise ValueError('Guided and externally configured connections overlap; reconcile explicit configuration')
    def external_profiles(self):
        hermes=getattr(self.speech,'hermes',None)
        configured=self.agent.key or getattr(hermes,'token','') or getattr(hermes,'session',None)
        return set(self.runtime.agents)|({self.runtime.hermes_profile} if configured else set())
    def enabled(self,profile):
        return profile==self.runtime.hermes_profile or profile in self.runtime.agents or profile in self.registry.read()['agents']
    def candidate(self,profile,values):
        runtime=replace(self.runtime,agents={},hermes_profile=profile,hermes_origin=values['hermes_origin'],hermes_speech_origin=values['hermes_speech_origin'])
        agent=type(self.agent)(runtime.hermes_origin,values['api_key'],self.transport)
        agent.prefix='' if profile==self.runtime.hermes_profile else '/p/'+profile
        return agent,ProfileSpeech(self.speech,runtime,values.get('speech_token',''),values.get('speech_session_file') or None)
    def resolve(self,profile):
        managed=self.registry.read()['agents'].get(profile)
        if managed is not None:
            signature=json.dumps(managed,sort_keys=True)
            if self.managed_cache.get(profile,())[0:1]!=(signature,):
                try:
                    values={**managed,'api_key':file_secret(managed['api_key_file']),'speech_token':file_secret(managed.get('speech_token_file'))}
                    self.managed_cache[profile]=(signature,self.candidate(profile,values))
                except (OSError,ValueError,TypeError):
                    raise SpeechFailure('Guided agent credentials unavailable; reconnect through setup. No fallback was sent') from None
            return self.managed_cache[profile][1]
        if profile in self.connections:return self.connections[profile]
        target=self.runtime.agents.get(profile)
        if target is None:raise SpeechFailure('Agent is not enabled by the bridge operator; no fallback was sent')
        try:
            origin=target.get('hermes_origin',self.runtime.hermes_origin)
            agent=type(self.agent)(origin,file_secret(target.get('api_key_file')),self.transport)
            agent.prefix='/p/'+profile
            runtime=replace(self.runtime,agents={},hermes_profile=profile,hermes_speech_origin=target.get('hermes_speech_origin',self.runtime.hermes_speech_origin))
            speech=ProfileSpeech(self.speech,runtime,file_secret(target.get('speech_token_file')),target.get('speech_session_file'))
            self.connections[profile]=(agent,speech)
            return agent,speech
        except (OSError,ValueError,TypeError):
            raise SpeechFailure('Agent connection needs private server-side credentials or configuration; no fallback was sent') from None
    async def require(self,profile):
        agent,speech=self.resolve(profile)
        await self.verify(agent)
        return agent,speech
    async def verify(self,agent):
        if not agent.key:raise SpeechFailure('Agent API credential is not configured')
        try:
            async with asyncio.timeout(6):
                async with httpx.AsyncClient(base_url=agent.url,headers={'Authorization':'Bearer '+agent.key},trust_env=False,follow_redirects=False,timeout=5,transport=self.transport) as client:
                    async with client.stream('GET',getattr(agent,'prefix','')+'/v1/capabilities') as response:
                        if response.status_code!=200:raise ValueError()
                        raw=bytearray()
                        async for part in response.aiter_bytes():
                            raw.extend(part)
                            if len(raw)>65536:raise ValueError()
                        body=json.loads(raw)
                        if not isinstance(body,dict) or not isinstance(body.get('features'),dict) or body['features'].get('run_submission') is not True:raise ValueError()
            return
        except Exception:
            raise SpeechFailure('Agent is unavailable through this bridge connection; check profile routing and API credentials. No fallback was sent') from None
    async def catalog(self):
        managed=self.registry.read()['agents']
        names={self.runtime.hermes_profile:self.runtime.hermes_profile}
        discovered=False
        try:
            discovery=self.resolve(self.runtime.hermes_profile)[1]
            if not (discovery.hermes.token or discovery.hermes.session) and managed:
                discovery=self.resolve(next(iter(managed)))[1]
            body=await discovery.hermes.request('GET','/api/profiles',limit=1048576)
            rows=body.get('profiles')
            if not isinstance(rows,list) or len(rows)>200:raise ValueError()
            for row in rows:
                if not isinstance(row,dict):raise ValueError()
                name=row.get('name');label=row.get('display_name') or name
                if not isinstance(name,str) or not _NAME.fullmatch(name) or not isinstance(label,str) or len(label)>120 or any(ord(c)<32 for c in label):raise ValueError()
                names[name]=f'{label} ({name})' if label!=name else name
            discovered=True
        except (AttributeError,SpeechFailure,ValueError,TypeError):pass
        for name in (*self.runtime.agents,*managed):names.setdefault(name,name)
        async def item(name,label):
            available=False;message='Installed; not enabled by the bridge operator'
            if self.enabled(name):
                try:
                    await self.require(name);available=True;message='Runs access verified; generation and speech not tested'
                except SpeechFailure:message='Installed; unavailable through this bridge connection'
            return {'profile':name,'label':label,'available':available,'message':message}
        semaphore=asyncio.Semaphore(4)
        async def bounded(name,label):
            async with semaphore:return await item(name,label)
        return {'default_profile':self.runtime.hermes_profile,'discovery_available':discovered,'agents':await asyncio.gather(*(bounded(n,l) for n,l in names.items()))}
