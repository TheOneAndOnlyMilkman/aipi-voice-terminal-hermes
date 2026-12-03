# SPDX-License-Identifier: Apache-2.0
"""Bridge-owned connection references and private, write-only credential storage."""
import json
import os
import re
import stat
import tempfile
import uuid
from pathlib import Path
from .config import loopback_origin


class Connections:
    def __init__(self, root):
        self.root=Path(root)
        self.path=self.root/'connections.json'
        self.credentials=self.root/'connection-secrets'
        self.read()

    def read(self):
        try:
            info=self.path.lstat()
        except FileNotFoundError:
            return {'version':1,'revision':0,'agents':{}}
        try:
            if not stat.S_ISREG(info.st_mode) or info.st_mode&0o077 or info.st_size>131072:raise ValueError()
            value=json.loads(self.path.read_bytes())
            if (not isinstance(value,dict) or set(value)!={'version','revision','agents'} or type(value['version']) is not int or value['version']!=1
                    or type(value['revision']) is not int or value['revision']<1 or not isinstance(value['agents'],dict) or len(value['agents'])>20):raise ValueError()
            allowed={'api_key_file','speech_token_file','speech_session_file','hermes_origin','hermes_speech_origin','publication_id'}
            for profile,target in value['agents'].items():
                if (not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}',profile) or not isinstance(target,dict)
                        or set(target)-allowed or not {'api_key_file','hermes_origin','hermes_speech_origin','publication_id'}<=set(target)
                        or not isinstance(target['publication_id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{20,80}',target['publication_id'])
                        or (target.get('speech_token_file') and target.get('speech_session_file'))):raise ValueError()
                for key,item in target.items():
                    if not isinstance(item,str) or not item or len(item)>4096 or any(c in item for c in '\r\n\0'):raise ValueError()
                    if key.endswith('origin'):loopback_origin(item)
            return value
        except (OSError,ValueError,TypeError):
            raise ValueError('Private connection registry is invalid; restore or reconcile it before starting the bridge') from None

    def confirmed(self):
        state=self.read()
        if state['revision']:
            # Seal a previously published rename after an uncertain final fsync.
            # This flushes existing approved references; it never republishes data.
            self.sync_directory(self.root)
            if self.read()!=state:raise ValueError('Connection references changed during readback')
        return state

    @staticmethod
    def sync_directory(path):
        directory=os.open(path,os.O_RDONLY)
        try:os.fsync(directory)
        finally:os.close(directory)

    @staticmethod
    def publish(path, raw):
        fd,name=tempfile.mkstemp(prefix='.connection-',dir=path.parent)
        try:
            with os.fdopen(fd,'wb') as out:
                out.write(raw);out.flush();os.fsync(out.fileno())
            os.replace(name,path)
            Connections.sync_directory(path.parent)
        finally:Path(name).unlink(missing_ok=True)

    def save(self, profile, values, revision, replace=False, *, publication_id):
        state=self.read()
        if state['revision']!=revision:raise ValueError('Connection list changed; check the connection again')
        if profile in state['agents'] and not replace:raise ValueError('Explicit replacement approval is required')
        if profile not in state['agents'] and len(state['agents'])>=20:raise ValueError('Guided connection limit reached (20)')
        self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.credentials.mkdir(exist_ok=True,mode=0o700)
        info=self.credentials.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_mode&0o077:raise ValueError('Connection credential directory must be private')
        self.sync_directory(self.root.parent)
        self.sync_directory(self.root)  # Link connection-secrets before referencing its children.
        folder=self.credentials/uuid.uuid4().hex;folder.mkdir(mode=0o700)
        self.sync_directory(self.credentials)  # Link the generation before registry publication.
        target={k:values[k] for k in ('hermes_origin','hermes_speech_origin')}
        target['publication_id']=publication_id
        # New immutable credential files precede the single registry publication.
        # Never delete them after an uncertain publication; read status to reconcile.
        for source,destination in (('api_key','api_key_file'),('speech_token','speech_token_file')):
            if values.get(source):
                filename=folder/source;self.publish(filename,values[source].encode());target[destination]=str(filename.absolute())
        if values.get('speech_session_file'):target['speech_session_file']=values['speech_session_file']
        state['agents'][profile]=target;state['revision']+=1
        self.publish(self.path,(json.dumps(state,sort_keys=True)+'\n').encode())
        if self.read()!=state:raise ValueError('Connection publication unverified; reload status before trying again')
        return state['revision']
