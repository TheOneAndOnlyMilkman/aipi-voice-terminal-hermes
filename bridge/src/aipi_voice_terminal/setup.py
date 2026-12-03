# SPDX-License-Identifier: Apache-2.0
"""Admin-only check/review/approve setup. No Hermes configuration or model writes."""
import asyncio
import secrets
import time
from pathlib import Path
from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from .config import loopback_origin
from .speech import SpeechFailure


class ConnectionInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    profile:str=Field(pattern=r'^[a-z0-9][a-z0-9_-]{0,63}$')
    hermes_origin:str
    hermes_speech_origin:str
    api_key:SecretStr=Field(min_length=1,max_length=16384)
    speech_token:SecretStr=Field(default_factory=lambda:SecretStr(''),max_length=16384)
    speech_session_file:str=Field(default='',max_length=4096)

    @field_validator('hermes_origin','hermes_speech_origin')
    @classmethod
    def origin(cls,value):return loopback_origin(value)

    @field_validator('api_key','speech_token')
    @classmethod
    def single_line(cls,value):
        if any(c in value.get_secret_value() for c in '\r\n\0'):raise ValueError('Use a single-line credential')
        return value

    @model_validator(mode='after')
    def one_speech_source(self):
        if self.speech_token.get_secret_value() and self.speech_session_file:raise ValueError('Choose one speech authentication method')
        if any(c in self.speech_session_file for c in '\r\n\0'):raise ValueError('Invalid session filename')
        return self

    def private_values(self):
        return {'hermes_origin':self.hermes_origin,'hermes_speech_origin':self.hermes_speech_origin,
                'api_key':self.api_key.get_secret_value(),'speech_token':self.speech_token.get_secret_value(),
                'speech_session_file':str(Path(self.speech_session_file).expanduser().absolute()) if self.speech_session_file else ''}


class Approval(BaseModel):
    model_config=ConfigDict(extra='forbid')
    check_id:str=Field(pattern=r'^[A-Za-z0-9_-]{20,80}$')
    approve:bool=Field(strict=True)
    replace:bool=Field(default=False,strict=True)


class GuidedSetup:
    ttl=300
    def __init__(self,directory,store,active):
        self.directory=directory;self.store=store;self.active=active
        self.drafts={};self.lock=asyncio.Lock();self.pending_publications=set()

    def guard(self):
        if self.store.one('SELECT id FROM turns WHERE status IN ('+','.join('?' for _ in self.active)+')',tuple(self.active)):
            raise HTTPException(409,'Finish or resolve active device turns before saving a connection')

    def external(self,profile):
        if profile in self.directory.external_profiles():
            raise HTTPException(409,'This connection is managed by startup configuration; change it there rather than overwrite it here')

    async def check(self,body):
        self.external(body.profile)
        if len(self.drafts)>=5:raise HTTPException(409,'Five checks are pending; cancel one or wait five minutes')
        revision=self.directory.registry.read()['revision'];values=body.private_values()
        try:
            connection=self.directory.candidate(body.profile,values)
            await self.directory.verify(connection[0])
        except (SpeechFailure,ValueError,OSError):
            return {'check_id':None,'profile':body.profile,'runs_available':False,'speech':{'available':False},'message':'Runs access failed. Check the API address, profile route, key and enabled Runs capabilities. Nothing was saved.'}
        discovery=connection[1]
        if discovery.hermes.session:
            try:
                session,_=discovery.hermes.session.load()
                if session['refresh_pending'] or session['expires_at']<=time.time()+60:raise ValueError()
            except (OSError,ValueError):raise HTTPException(422,'Speech session must be private, profile-bound, and currently valid. Renew it securely before checking; setup never rotates it') from None
            # A metadata-only check never refreshes an operator-owned session file.
            discovery=self.directory.candidate(body.profile,{**values,'speech_token':session['access_token'],'speech_session_file':''})[1]
        speech=(await discovery.metadata())['hermes']
        if self.directory.registry.read()['revision']!=revision:raise HTTPException(409,'Connection list changed; check again')
        if len(self.drafts)>=5:raise HTTPException(409,'Five checks are pending; cancel one or wait five minutes')
        identifier=secrets.token_urlsafe(24)
        self.drafts[identifier]={'deadline':time.monotonic()+self.ttl,'profile':body.profile,'values':values,'revision':revision,'connection':connection}
        asyncio.get_running_loop().call_later(self.ttl,self.drafts.pop,identifier,None)
        return {'check_id':identifier,'profile':body.profile,'runs_available':True,'speech':speech,'expires_in':self.ttl,
                'hermes_origin':body.hermes_origin,'hermes_speech_origin':body.hermes_speech_origin,
                'replacing':body.profile in self.directory.registry.read()['agents'],
                'message':'Access checked, not generation-tested. Review and approve to save. Inherited voice needs speech access; otherwise choose a custom device voice.'}

    async def save(self,body):
        if body.approve is not True:raise HTTPException(422,'Explicit owner approval is required')
        if body.check_id not in self.drafts:raise HTTPException(409,'Check expired or consumed; refresh status before checking again')
        self.pending_publications.add(body.check_id)
        try:return await self.publish(body)
        finally:self.pending_publications.discard(body.check_id)

    async def publish(self,body):
        if body.approve is not True:raise HTTPException(422,'Explicit owner approval is required')
        async with self.lock:
            draft=self.drafts.get(body.check_id)
            if draft is None or draft['deadline']<=time.monotonic():raise HTTPException(409,'Check expired or consumed. Reload connection status before checking again; no automatic retry was sent')
            profile=draft['profile'];self.external(profile);self.guard()
            if self.directory.registry.read()['revision']!=draft['revision']:raise HTTPException(409,'Connection list changed; check again')
            if profile in self.directory.registry.read()['agents'] and not body.replace:raise HTTPException(422,'Explicit replacement approval is required')
            try:await self.directory.verify(draft['connection'][0])
            except SpeechFailure:raise HTTPException(503,'Runs access changed; nothing was saved') from None
            if self.drafts.get(body.check_id) is not draft or draft['deadline']<=time.monotonic():
                raise HTTPException(409,'Check was cancelled or expired during validation; nothing was saved')
            self.guard()
            self.external(profile)
            if self.directory.registry.read()['revision']!=draft['revision']:raise HTTPException(409,'Connection list changed; check again')
            self.drafts.pop(body.check_id,None)
            try:revision=self.directory.registry.save(profile,draft['values'],draft['revision'],body.replace,publication_id=body.check_id)
            except (OSError,ValueError):raise HTTPException(503,'Connection save unverified. Reload connection status before trying again; no automatic retry was sent') from None
            self.directory.managed_cache.pop(profile,None)
            return {'profile':profile,'saved':True,'publication_id':body.check_id,'revision':revision,'message':'Connection saved on this server. Device selections and conversations were not changed.'}


def install_setup(app,directory,store,require_admin,active):
    setup=GuidedSetup(directory,store,active);app.state.setup=setup

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request,error):
        # Default FastAPI validation envelopes may echo credential-bearing input.
        return JSONResponse({'detail':'Invalid request fields or limits; credential values are never returned'},status_code=422)

    @app.middleware('http')
    async def protect_setup(request,call_next):
        if request.url.path.startswith('/api/setup'):
            try:require_admin(request)
            except HTTPException:
                return JSONResponse({'detail':'Admin authentication required'},status_code=401,headers={'Cache-Control':'no-store'})
            if request.method=='POST':
                data=bytearray()
                try:
                    async with asyncio.timeout(15):
                        async for part in request.stream():
                            data.extend(part)
                            if len(data)>65536:return JSONResponse({'detail':'Setup request exceeds 64 KiB'},status_code=413,headers={'Cache-Control':'no-store'})
                except TimeoutError:return JSONResponse({'detail':'Setup upload expired'},status_code=408,headers={'Cache-Control':'no-store'})
                request._body=bytes(data)
        return await call_next(request)

    @app.get('/api/setup')
    async def status(request:Request):
        require_admin(request)
        catalog=await directory.catalog()
        try:registry=directory.registry.confirmed()
        except (OSError,ValueError):raise HTTPException(503,'Connection status unverified; storage durability could not be confirmed') from None
        managed=registry['agents'];external=directory.external_profiles()
        connections=[]
        for profile in sorted(set(managed)|external):
            target=managed.get(profile) or directory.runtime.agents.get(profile,{})
            connections.append({'profile':profile,'source':'startup configuration' if profile in external else 'guided setup',
                'hermes_origin':target.get('hermes_origin',directory.runtime.hermes_origin),
                'hermes_speech_origin':target.get('hermes_speech_origin',directory.runtime.hermes_speech_origin),
                'publication_id':target.get('publication_id')})
        return {**catalog,'hermes_origin':directory.runtime.hermes_origin,'hermes_speech_origin':directory.runtime.hermes_speech_origin,
                'revision':registry['revision'],'pending_publications':sorted(setup.pending_publications),'connections':connections}

    @app.post('/api/setup/check')
    async def check(request:Request,body:ConnectionInput):
        require_admin(request)
        return await setup.check(body)

    @app.post('/api/setup/save',status_code=201)
    async def save(request:Request,body:Approval):
        require_admin(request)
        return await setup.save(body)

    @app.delete('/api/setup/check/{identifier}',status_code=204)
    async def cancel(identifier:str,request:Request):
        require_admin(request)
        setup.drafts.pop(identifier,None)
