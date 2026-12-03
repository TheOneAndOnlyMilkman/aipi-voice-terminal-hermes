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
