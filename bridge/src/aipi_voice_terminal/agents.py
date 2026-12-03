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
    def __init__(self,runtime,agent,speech,transport=None):
        self.runtime=runtime;self.agent=agent;self.speech=speech;self.transport=transport
        self.connections={runtime.hermes_profile:(agent,speech)}
    def resolve(self,profile):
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
            return agent,speech
        except Exception:
            raise SpeechFailure('Agent is unavailable through this bridge connection; check profile routing and API credentials. No fallback was sent') from None
    async def catalog(self):
        names={self.runtime.hermes_profile:self.runtime.hermes_profile}
        try:
            body=await self.speech.hermes.request('GET','/api/profiles',limit=1048576)
            rows=body.get('profiles')
            if not isinstance(rows,list) or len(rows)>200:raise ValueError()
            for row in rows:
                if not isinstance(row,dict):raise ValueError()
                name=row.get('name');label=row.get('display_name') or name
                if not isinstance(name,str) or not _NAME.fullmatch(name) or not isinstance(label,str) or len(label)>120 or any(ord(c)<32 for c in label):raise ValueError()
                names[name]=f'{label} ({name})' if label!=name else name
        except (AttributeError,SpeechFailure,ValueError,TypeError):pass
        for name in self.runtime.agents:names.setdefault(name,name)
        async def item(name,label):
            available=False;message='Installed; not enabled by the bridge operator'
            if name==self.runtime.hermes_profile or name in self.runtime.agents:
                try:
                    await self.require(name);available=True;message='Runs access verified; generation and speech not tested'
                except SpeechFailure:message='Installed; unavailable through this bridge connection'
            return {'profile':name,'label':label,'available':available,'message':message}
        semaphore=asyncio.Semaphore(4)
        async def bounded(name,label):
            async with semaphore:return await item(name,label)
        return {'default_profile':self.runtime.hermes_profile,'agents':await asyncio.gather(*(bounded(n,l) for n,l in names.items()))}
