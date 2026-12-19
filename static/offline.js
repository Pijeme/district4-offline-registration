(() => {
  'use strict';
  const shell=document.querySelector('.control-shell')||document.getElementById('websiteTransferDialog');
  if(!shell)return;
  const $=id=>document.getElementById(id),status=$('controlStatus');
  let busy=false,downloadBatch='',uploadBatch='';
  const dialog=$('websiteTransferDialog');
  function message(text,error=false){status.hidden=false;status.textContent=text;status.classList.toggle('error',error);}
  async function post(url,data=new FormData()){
    const response=await fetch(url,{method:'POST',body:data,credentials:'same-origin',headers:{'X-CSRF-Token':shell.dataset.csrf}});
    let result;try{result=await response.json();}catch(_){throw Error('The request was not confirmed. Reload the laptop Admin page.');}
    if(!response.ok||!result.ok)throw Error(result.error||'Operation failed. Your records remain local.');
    return result;
  }
  const data=values=>{const result=new FormData();Object.entries(values).forEach(([key,value])=>result.set(key,String(value)));return result;};
  async function transfer(url,form,kind){
    const token=crypto.randomUUID().replaceAll('-','');form.set('progress_token',token);
    const panel=$(kind+'ProgressPanel'),bar=$(kind+'Progress'),stage=$(kind+'ProgressStage');
    panel.hidden=false;bar.removeAttribute('value');stage.textContent='Starting your requested transfer…';
    $(kind+'ProgressCount').textContent='Waiting for the website snapshot or local preview.';
    $(kind+'ProgressName').textContent='';$(kind+'ProgressNames').replaceChildren();
    let polling=false,active=true,pending=Promise.resolve();
    async function poll(){
      if(polling)return;polling=true;
      try{
        const response=await fetch('/offline/sync/progress/'+token,{credentials:'same-origin',cache:'no-store',headers:{'X-CSRF-Token':shell.dataset.csrf},signal:AbortSignal.timeout(10000)});
        if(!response.ok)return;
        const progress=await response.json();
        stage.textContent=progress.stage+(progress.done?(progress.failed?' — stopped':' — finished'):'');
        if(progress.total===null){
          if(progress.failed){bar.value=0;$(kind+'ProgressCount').textContent='Transfer stopped before a registration total was available.';}
          else{bar.removeAttribute('value');$(kind+'ProgressCount').textContent='Waiting for the requested action. Record count is not available yet.';}
        }
        else {
          const percent=progress.total?Math.floor(progress.completed/progress.total*100):progress.done&&!progress.failed?100:0;
          bar.value=percent;$(kind+'ProgressCount').textContent=progress.completed+' / '+progress.total+' registrations processed · '+percent+'%';
        }
        $(kind+'ProgressName').textContent=progress.current_name?'Current registration: '+progress.current_name:'';
        $(kind+'ProgressNames').replaceChildren(...progress.recent.map(item=>{const entry=document.createElement('li');entry.textContent=item.name+' — '+item.outcome;return entry;}));
      }catch(_){if(active)$(kind+'ProgressCount').textContent='Waiting for local progress status. The requested transfer may still be running.';}
      finally{polling=false;}
    }
    const timer=setInterval(()=>{if(!polling)pending=poll();},400);
    try{return await post(url,form);}
    finally{active=false;clearInterval(timer);await pending;await poll();}
  }
  async function perform(label,operation){
    if(busy)return;busy=true;message(label);shell.setAttribute('aria-busy','true');shell.querySelectorAll('button').forEach(button=>{button.dataset.wasDisabled=String(button.disabled);button.disabled=true;});
    try{await operation();}catch(error){message(error.message,true);}finally{busy=false;shell.removeAttribute('aria-busy');shell.querySelectorAll('button').forEach(button=>button.disabled=button.dataset.wasDisabled==='true');}
  }
  $('connectionForm')?.addEventListener('submit',event=>{event.preventDefault();perform('Authorizing this laptop…',async()=>{const result=await post('/offline/sync/connect',new FormData(event.target));event.target.elements.website_password.value='';message(result.message);setTimeout(()=>location.reload(),1000);});});
  $('downloadForm').addEventListener('submit',event=>{event.preventDefault();perform('Downloading and verifying event artwork and source photos. Keep this page open…',async()=>{downloadBatch='';$('downloadPreview').hidden=true;const result=await transfer('/offline/sync/download/prepare',new FormData(event.target),'download');downloadBatch=result.batch;$('downloadDescription').textContent=result.event+': '+result.count+' registrations, '+result.tombstones+' deletion notices. '+result.message;$('downloadPreview').hidden=false;message('Download prepared. Confirm the merge below. Existing local edits will be compared and conflicts shown.');});});
  $('confirmDownload').addEventListener('click',()=>perform('Merging the prepared snapshot into the laptop database…',async()=>{const r=await transfer('/offline/sync/download/apply',data({batch:downloadBatch,confirm:'yes'}),'download');downloadBatch='';$('downloadPreview').hidden=true;message(`${r.downloaded} added · ${r.updated} updated · ${r.unchanged} unchanged · ${r.conflicting} need review. Reload this page to see pending changes and conflicts.`);$('eventRefresh')?.click();}));
  $('uploadForm').addEventListener('submit',event=>{event.preventDefault();perform('Preparing a local preview. Nothing is being uploaded yet…',async()=>{uploadBatch='';$('uploadPreview').hidden=true;const r=await transfer('/offline/sync/upload/prepare',new FormData(event.target),'upload');uploadBatch=r.batch;$('uploadDescription').textContent=r.count+' registrations ready. '+r.blocked+' blocked by conflicts. Review before confirming.';$('uploadRows').replaceChildren();r.records.forEach(record=>{const row=document.createElement('tr');[record.name,record.created_at,record.action,record.paid?'Yes':'No'].forEach(value=>{const cell=document.createElement('td');cell.textContent=value;row.append(cell);});$('uploadRows').append(row);});$('uploadPreview').hidden=false;$('confirmUpload').dataset.wasDisabled=String(!r.count);message('Upload preview ready. The website is unchanged until you confirm.');});});
  $('confirmUpload').addEventListener('click',()=>perform('Uploading the approved records and verifying website acknowledgements…',async()=>{const r=await transfer('/offline/sync/upload/run',data({batch:uploadBatch,confirm:'yes'}),'upload');$('uploadPreview').hidden=true;message(`${r.acknowledged} acknowledged · ${r.failed} failed · ${r.conflicting} need review.\n${r.errors.join('\n')}\nFailed records remain pending. Refresh this page to review.`,!!(r.failed||r.conflicting));}));
  document.querySelectorAll('[data-resolve]').forEach(button=>button.addEventListener('click',()=>{
    if(!confirm(button.dataset.choice==='website'?'Replace the local version with the website version, including any shown deletion?':'Keep the complete laptop version for a later manual upload? This may replace the shown website fields when uploaded.'))return;
    perform('Saving your conflict decision locally…',async()=>{await post('/offline/conflicts/'+button.dataset.resolve,data({choice:button.dataset.choice,confirm:'yes'}));location.reload();});
  }));

  if(dialog){
    document.querySelectorAll('[data-transfer]').forEach(button=>button.addEventListener('click',()=>{
      if(busy)return;
      const kind=button.dataset.transfer;
      $('downloadTransfer').hidden=kind!=='download';$('uploadTransfer').hidden=kind!=='upload';
      $('websiteTransferTitle').textContent=button.textContent.trim();status.hidden=true;
      dialog.showModal();
      const form=$(kind+'Form');
      // This click prepares a preview only. Applying/uploading requires its confirmation button.
      if(!form.querySelector('button').disabled)form.requestSubmit();
    }));
    $('websiteTransferClose').addEventListener('click',()=>{if(!busy)dialog.close();});
    dialog.addEventListener('cancel',event=>{if(busy)event.preventDefault();});
    dialog.addEventListener('click',event=>{if(busy&&event.target.closest('a'))event.preventDefault();});
  }

  window.addEventListener('beforeunload',event=>{if(busy){event.preventDefault();event.returnValue='';}});
})();
