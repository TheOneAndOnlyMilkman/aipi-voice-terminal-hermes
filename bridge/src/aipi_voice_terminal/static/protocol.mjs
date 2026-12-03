const active = new Set(['queued','normalizing','transcribing','dispatch_started','agent_running','synthesizing']);
export function turnView(turn) {
  return {busy:active.has(turn.status),playable:turn.status==='completed',blocked:['unknown','approval_required'].includes(turn.status)};
}
export function makeAPI(token,fetcher=fetch) {
  return async (path,options={})=>{
    const response=await fetcher(path,{...options,headers:{...options.headers,Authorization:`Bearer ${token()}`}});
    if(!response.ok){
      let message=`Request failed (${response.status})`;
      try {const body=await response.json(); if(typeof body.detail==='string') message=body.detail;} catch {}
      throw new Error(message);
    }
    if(options.audio) return response.blob();
    return response.status===204?null:response.json();
  };
}
