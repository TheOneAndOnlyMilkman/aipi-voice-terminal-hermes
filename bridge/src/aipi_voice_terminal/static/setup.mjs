// Write-only credentials. Tab storage holds only a non-secret save-verification receipt.
export function installSetup({api,isUnlocked,notice,onSaved}){
 const $=id=>document.getElementById(id);
 const fields=['setup-profile','setup-runs-origin','setup-speech-origin','setup-api-key','setup-speech-token','setup-session-file','setup-known-profile'];
 const secrets=['setup-api-key','setup-speech-token','setup-session-file'];
 const receiptKey='aipi.connection-verification';
 const receiptFields=['profile','publication_id','hermes_origin','hermes_speech_origin'];
 function validReceipt(value){return value&&typeof value==='object'&&receiptFields.every(k=>typeof value[k]==='string')&&JSON.stringify(Object.keys(value).sort())===JSON.stringify([...receiptFields].sort())&&/^[a-z0-9][a-z0-9_-]{0,63}$/.test(value.profile)&&/^[A-Za-z0-9_-]{20,80}$/.test(value.publication_id)&&['hermes_origin','hermes_speech_origin'].every(k=>typeof value[k]==='string'&&/^http:\/\/(127\.0\.0\.1|\[::1\])(:[0-9]{1,5})?$/.test(value[k]));}
 function readReceipt(){try{const raw=window.sessionStorage.getItem(receiptKey);if(!raw)return null;const value=JSON.parse(raw);if(validReceipt(value))return value;window.sessionStorage.removeItem(receiptKey);}catch{}return null;}
 let epoch=0,pending=false,blocked=false,draft=null,metadata=null,receipt=readReceipt(),canDiscard=false;
 const clearSecrets=()=>{for(const id of secrets)$(id).value='';};
 const external=()=>metadata?.connections?.some(c=>c.profile===$('setup-profile').value&&c.source==='startup configuration');
 function keepReceipt(value){if(!validReceipt(value))throw new Error('Invalid verification receipt');const raw=JSON.stringify(value);window.sessionStorage.setItem(receiptKey,raw);if(window.sessionStorage.getItem(receiptKey)!==raw)throw new Error('Tab storage unavailable');receipt=value;canDiscard=false;}
 function clearReceipt(){window.sessionStorage.removeItem(receiptKey);receipt=null;canDiscard=false;}
 function validStatus(value){return value&&Number.isInteger(value.revision)&&Array.isArray(value.connections)&&Array.isArray(value.agents)&&Array.isArray(value.pending_publications);}
 function matches(value){return !!receipt&&value.connections.some(c=>c.source==='guided setup'&&receiptFields.every(k=>c[k]===receipt[k]));}
 function result(text){$('setup-result').textContent=text;$('setup-result').hidden=false;}
 function reconcile(value){
  if(!receipt)return false;
  if(matches(value)){const saved=receipt;clearReceipt();result(`Saved connection verified: ${saved.profile} · publication ${saved.publication_id}.`);return true;}
  const inFlight=value.pending_publications.includes(receipt.publication_id);canDiscard=!inFlight;
  result(inFlight?'Save unverified: this publication is still being validated. Refresh to read its outcome; no retry was sent.':`Save unverified: publication ${receipt.publication_id} is not the current saved connection for ${receipt.profile}. Refresh again, or explicitly cancel and clear this unmatched receipt before checking a new connection.`);
  return false;
 }
 function render(){
  const frozen=pending||!!draft||!!receipt||blocked||!isUnlocked();
  for(const id of fields)$(id).disabled=frozen;
  $('setup-check').disabled=frozen||external();
  $('setup-refresh').disabled=pending||blocked||!isUnlocked();
  $('setup-edit').disabled=pending;
  $('setup-approval').disabled=pending||blocked||!!receipt;
  $('setup-replace').disabled=pending||blocked||!!receipt;
  $('setup-save').disabled=pending||blocked||!!receipt||!draft||!$('setup-approval').checked||(draft.replacing&&!$('setup-replace').checked);
  $('setup-dismiss-receipt').hidden=!receipt||!canDiscard;
  $('setup-dismiss-receipt').disabled=pending||blocked||!isUnlocked();
 }
 function reset(cancel=true){
  epoch++;pending=false;
  if(cancel&&draft&&isUnlocked())api('/api/setup/check/'+encodeURIComponent(draft.check_id),{method:'DELETE'}).catch(()=>{});
  draft=null;clearSecrets();$('setup-review').hidden=true;$('setup-approval').checked=false;$('setup-replace').checked=false;render();
 }
 async function load(){
  const generation=++epoch;pending=true;render();
  try{
   const value=await api('/api/setup');if(generation!==epoch||!isUnlocked())return null;
   if(!validStatus(value))throw new Error('Invalid status');
   const initial=metadata===null;metadata=value;
   $('setup-known-profile').replaceChildren();
   const manual=document.createElement('option');manual.value='';manual.textContent='Enter a profile ID below';$('setup-known-profile').append(manual);
   for(const profile of value.agents){const option=document.createElement('option');option.value=profile.profile;option.textContent=profile.label+(value.connections.some(c=>c.profile===profile.profile)?' · connected':' · not connected');$('setup-known-profile').append(option);}
   if(initial||!$('setup-profile').value)$('setup-profile').value=value.default_profile||'default';
   if(initial||!$('setup-runs-origin').value)$('setup-runs-origin').value=value.hermes_origin;
   if(initial||!$('setup-speech-origin').value)$('setup-speech-origin').value=value.hermes_speech_origin;
   $('setup-status').textContent=external()?'This profile has authorization in startup configuration and is read-only here, even if only speech is configured. Complete or change that connection through its original server configuration, or choose another profile.':value.discovery_available?'Profiles discovered. Discovery does not grant access; choose only the agent you want to connect.':'Profile discovery is unavailable, not proof that no profiles exist. Connect your primary profile using its ID first (usually default), then refresh discovery.';
   return {confirmed:reconcile(value)};
  }catch{if(generation===epoch){canDiscard=false;$('setup-status').textContent='Connection status unavailable. Check workspace access and reload before making changes.';if(receipt)result('Save unverified: exact readback failed. The non-secret receipt is retained in this tab; refresh connections after access is restored.');}return null;}
  finally{if(generation===epoch){pending=false;render();}}
 }
 function changed(){reset();$('setup-status').textContent=external()?'This agent uses startup configuration and cannot be overwritten here. Choose another profile, or change the original server configuration.':'Enter credentials authorized for this profile, then check access. Nothing is enabled until you approve saving.';}
 $('setup-profile').oninput=changed;
 $('setup-known-profile').onchange=()=>{const value=$('setup-known-profile').value;if(value){$('setup-profile').value=value;changed();}};
 $('setup-approval').onchange=render;$('setup-replace').onchange=render;
 async function refresh(){reset();const generation=epoch+1,checked=await load();if(generation!==epoch||!isUnlocked())return;if(checked?.confirmed){await onSaved();if(generation===epoch&&isUnlocked())notice('Agent connection saved privately on the server.');}}
 $('setup-refresh').onclick=refresh;
 $('setup-edit').onclick=()=>{reset();$('setup-status').textContent='Check discarded. Re-enter credentials before checking a changed connection.';};
 $('setup-dismiss-receipt').onclick=async()=>{
  if(!receipt||!canDiscard||pending||blocked||!isUnlocked())return;
  const current=receipt,generation=++epoch;pending=true;render();
  try{
   await api('/api/setup/check/'+encodeURIComponent(current.publication_id),{method:'DELETE'});
   if(generation!==epoch||!isUnlocked())return;
   const value=await api('/api/setup');if(generation!==epoch||!isUnlocked())return;
   if(!validStatus(value)||value.pending_publications.includes(current.publication_id))throw new Error('Cancellation unverified');
   if(matches(value))reconcile(value);
   else{clearReceipt();result('Unmatched receipt cleared after cancelling its draft and reading current status. No save was retried.');}
  }catch{if(generation===epoch){canDiscard=false;result('Save unverified: receipt retained because cancellation or readback could not be confirmed. Refresh before making another attempt.');}}
  finally{if(generation===epoch){pending=false;render();}}
 };
 $('setup-form').onsubmit=async event=>{
  event.preventDefault();if(pending||blocked||draft||receipt||!isUnlocked()||external())return;
  const generation=++epoch;pending=true;render();
  const body={profile:$('setup-profile').value,hermes_origin:$('setup-runs-origin').value,hermes_speech_origin:$('setup-speech-origin').value,api_key:$('setup-api-key').value,speech_token:$('setup-speech-token').value,speech_session_file:$('setup-session-file').value};
  try{
   const checked=await api('/api/setup/check',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
   if(generation!==epoch||!isUnlocked())return;
   if(!checked.runs_available||!checked.check_id){$('setup-status').textContent=checked.message||'Runs access could not be verified. Nothing was saved.';return;}
   if(checked.profile!==body.profile||!validReceipt({profile:checked.profile,publication_id:checked.check_id,hermes_origin:checked.hermes_origin,hermes_speech_origin:checked.hermes_speech_origin}))throw new Error('Invalid check result');
   draft={...checked,deadline:Date.now()+(checked.expires_in||300)*1000};
   $('setup-result').hidden=true;$('setup-review').hidden=false;$('setup-approval').checked=false;$('setup-replace').checked=false;
   $('setup-replace-row').hidden=!draft.replacing;
   $('setup-summary').textContent=`${checked.profile} · Runs ${checked.hermes_origin} · speech ${checked.hermes_speech_origin}. Runs access verified; ${checked.speech?.available?'speech metadata available'+(checked.speech.active_provider?' ('+checked.speech.active_provider+')':''):'inherited voice unavailable — use a custom device voice or finish speech authorization'}. No conversation or audio was generated. Check expires in five minutes. Non-secret verification receipt: ${checked.check_id}.`;
   $('setup-status').textContent='Review the profile and addresses, then explicitly approve saving. Credential fields have been cleared.';
  }catch{if(generation===epoch)$('setup-status').textContent='Connection check failed or was interrupted. Nothing was approved or enabled; credentials have been cleared. Check the addresses, access and installation guide.';}
  finally{if(generation===epoch){clearSecrets();pending=false;render();}}
 };
 $('setup-save').onclick=async()=>{
  if(!draft||receipt||pending||blocked||!isUnlocked()||!$('setup-approval').checked||(draft.replacing&&!$('setup-replace').checked))return;
  if(Date.now()>=draft.deadline){reset();$('setup-status').textContent='Check expired. Re-enter credentials and check access again.';return;}
  const generation=epoch,current=draft;
  try{keepReceipt({profile:current.profile,publication_id:current.check_id,hermes_origin:current.hermes_origin,hermes_speech_origin:current.hermes_speech_origin});}
  catch{result('Save was not started: enable tab session storage for a non-secret verification receipt, or use manual server configuration.');return;}
  pending=true;render();
  // Every outcome is reconciled through exact GET readback; never repeat the write.
  try{await api('/api/setup/save',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({check_id:current.check_id,approve:true,replace:!!$('setup-replace').checked})});}catch{}
  if(generation!==epoch||!isUnlocked())return;
  reset(false);const readbackEpoch=epoch+1,checked=await load();if(epoch!==readbackEpoch||!isUnlocked())return;
  if(checked?.confirmed){await onSaved();if(epoch!==readbackEpoch||!isUnlocked())return;$('setup-status').textContent='Connection saved. Select it for a device using Use this agent. Existing device selections and conversations were not changed.';notice('Agent connection saved privately on the server.');}
 };
 render();
 return {
  async unlock(){$('connection-setup').hidden=false;await load();},
  lock(){reset();metadata=null;canDiscard=false;for(const id of fields)$(id).value='';$('setup-known-profile').replaceChildren();$('setup-summary').textContent='';$('setup-result').textContent='';$('setup-result').hidden=true;$('setup-status').textContent='Sign in to configure agent connections.';$('connection-setup').hidden=true;render();},
  setBlocked(value){blocked=value;render();}
 };
}
