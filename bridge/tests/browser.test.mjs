import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {staticURL} from './static-path.mjs';

test('turn states never claim unknown or approval is completed',async()=>{
  const exists=await readFile(new URL('protocol.mjs',staticURL),'utf8').then(()=>true,()=>false);
  assert.equal(exists,true,'browser protocol module missing');
  const {turnView}=await import(new URL('protocol.mjs',staticURL));
  assert.deepEqual(turnView({status:'completed'}),{busy:false,playable:true,blocked:false});
  assert.deepEqual(turnView({status:'unknown'}),{busy:false,playable:false,blocked:true});
  assert.equal(turnView({status:'approval_required'}).blocked,true);
  assert.equal(turnView({status:'transcribing'}).busy,true);
});
test('locked workspace explains the operator-provided admin token without exposing it',async()=>{
  const html=await readFile(new URL('index.html',staticURL),'utf8');
  const access=html.match(/<section id="access"[\s\S]*?<\/section>/)?.[0];
  assert.ok(access,'workspace access section missing');
  assert.match(access,/aria-describedby="token-guidance token-storage"/);
  assert.match(access,/<details id="token-help"/);
  assert.match(access,/<summary>Where do I find my admin token\?<\/summary>/);
  assert.match(access,/AIPI_ADMIN_TOKEN<\/code>/);
  assert.match(access,/AIPI_ADMIN_TOKEN_FILE<\/code>/);
  assert.match(access,/value inside that file, not its filename/);
  assert.match(access,/no default token or universal token-file location/);
  assert.match(access,/ask the person who installed/);
  assert.match(access,/Where do I find my admin token for the AIPI Voice Terminal/);
  assert.match(access,/without displaying it in chat/);
  assert.match(access,/access to the server/);
  assert.match(access,/not your Hermes or speech-provider API key/);
  assert.match(access,/id="token-storage"[^>]*>[\s\S]*?reload/);
  assert.match(access,/README\.md#credentials-and-serving/);
  const input=access.match(/<input id="admin-token"[^>]*>/)?.[0];
  assert.ok(input);assert.doesNotMatch(input,/\svalue\s*=/);
  assert.doesNotMatch(access,/\/home\/|\/Users\/|BEGIN [A-Z ]*PRIVATE KEY/);
});

test('API client sends credential only in header and errors remain text',async()=>{
  const {makeAPI}=await import(new URL('protocol.mjs',staticURL));
  let seen;
  const api=makeAPI(()=> 'fixture-admin',async(url,options)=>{
    seen={url,options}; return new Response(JSON.stringify({detail:'<script>fixture</script>'}),{status:401});
  });
  await assert.rejects(api('/api/devices'),{message:'<script>fixture</script>'});
  assert.equal(seen.url,'/api/devices');
  assert.equal(seen.options.headers.Authorization,'Bearer fixture-admin');
});
