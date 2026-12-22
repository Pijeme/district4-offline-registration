(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const shell = document.querySelector('.event-shell');
  if (!shell) return;
  document.body.classList.add('event-page');
  const openingCountdown=$('eventOpeningCountdown');
  if(openingCountdown) {
    const opensAt=Date.parse(openingCountdown.dataset.opensAt),status=$('eventOpeningStatus');
    let serverTime=Number(openingCountdown.dataset.serverMs),anchor=performance.now();
    let tickTimer,syncTimer,syncing=false,leaving=false,stopped=false,openingCheckRequested=false;
    function tick() {
      clearTimeout(tickTimer);
      if(stopped || leaving) return;
      const remaining=Math.max(0,Math.ceil((opensAt-serverTime-(performance.now()-anchor))/1000));
      const values={days:Math.floor(remaining/86400),hours:Math.floor(remaining/3600)%24,minutes:Math.floor(remaining/60)%60,seconds:remaining%60};
      for(const [unit,value] of Object.entries(values)) openingCountdown.querySelector('[data-countdown-unit="'+unit+'"]').textContent=String(value).padStart(2,'0');
      if(!remaining && !syncing && !openingCheckRequested) {openingCheckRequested=true;syncOpening();}
      if(!document.hidden) tickTimer=setTimeout(tick,1000);
    }
    async function syncOpening() {
      if(syncing || stopped || leaving || document.hidden) return;
      syncing=true;clearTimeout(syncTimer);
      try {
        const response=await fetch(openingCountdown.dataset.statusUrl,{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(10000)});
        if(!response.ok) throw new Error('Opening time is unavailable.');
        const data=await response.json();
        if(stopped) return;
        serverTime=data.server_now_ms;anchor=performance.now();
        if(data.is_open) {
          leaving=true;clearTimeout(tickTimer);status.textContent='Registration is open! Taking you to the form…';
          window.location.replace(data.registration_url);return;
        }
        status.textContent='This page will open registration automatically when it is time.';
      } catch(_) {
        status.textContent='Checking the opening time. We’ll retry automatically; you can also refresh this page.';
      } finally {
        syncing=false;
        if(!stopped && !leaving && !document.hidden) syncTimer=setTimeout(syncOpening,serverTime+(performance.now()-anchor)>=opensAt?5000:30000);
      }
    }
    document.addEventListener('visibilitychange',()=>{
      if(document.hidden) {clearTimeout(tickTimer);clearTimeout(syncTimer);}
      else {syncOpening();tick();}
    });
    window.addEventListener('pagehide',()=>{stopped=true;clearTimeout(tickTimer);clearTimeout(syncTimer);});
    window.addEventListener('pageshow',()=>{stopped=false;syncOpening();tick();});
    syncOpening();tick();
    return;
  }
  const csrf = shell.dataset.csrf;
  let pendingWrites = 0, writeGeneration = 0;
  let applyProgress = () => {};
  let refreshFinance = () => {};
  const normalize = value => String(value || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase();
  const collator = new Intl.Collator(undefined, {numeric:true, sensitivity:'base'});
  function error(id, message) {
    const target = $(id);
    target.textContent = message;
    target.hidden = !message;
  }
  async function post(url, data = new FormData()) {
    pendingWrites++; writeGeneration++;
    try {
      const response = await fetch(url, {method:'POST', body:data, credentials:'same-origin', headers:{'X-CSRF-Token':csrf}});
      if (!(response.headers.get('Content-Type') || '').includes('application/json')) {
        throw new Error(response.status === 403 ? 'Your access expired. Reload the page and unlock Admin if needed.' : 'The request was not confirmed. Reload this page and try again.');
      }
      const result = await response.json();
      if (!response.ok || !result.ok) { const failure=new Error(result.error || 'The request could not be completed. Please retry.'); failure.code=result.code; throw failure; }
      return result;
    } catch (failure) {
      if (failure instanceof TypeError) {
        throw new Error('The laptop connection was interrupted; this save was not confirmed. Keep this page open and reconnect to the same Wi-Fi, even if it says “No internet”, then press the save button again. Your entries and captured photo remain on this page.');
      }
      throw failure;
    } finally { pendingWrites--; writeGeneration++; }
  }
  function formData(values) {
    const data = new FormData();
    Object.entries(values).forEach(([key,value]) => data.set(key, String(value)));
    return data;
  }
  function confirmStatus(message, options = {}) {
    const dialog = $('eventConfirmDialog');
    dialog.querySelector('h2').textContent = options.title || 'Change status?';
    $('eventConfirmYes').textContent = options.button || 'Yes, change status';
    $('eventConfirmCancel').textContent = options.cancel || 'Cancel';
    $('eventConfirmYes').classList.toggle('danger',!!options.danger);
    $('eventConfirmMessage').textContent = message;
    const password = $('eventConfirmPassword');
    password.value = '';
    password.required = !!options.password;
    $('eventConfirmPasswordLabel').hidden = !options.password;
    dialog.returnValue = '';
    return new Promise(resolve => {
      dialog.addEventListener('close', () => {
        const accepted = dialog.returnValue === 'yes';
        const result = options.password ? {accepted,password:accepted?password.value:''} : accepted;
        password.value = '';
        password.required = false;
        $('eventConfirmPasswordLabel').hidden = true;
        resolve(result);
      }, {once:true});
      dialog.showModal();
      if (options.password) password.focus();
    });
  }
  $('eventConfirmYes').addEventListener('click', () => {
    if ($('eventConfirmPassword').required && !$('eventConfirmPassword').reportValidity()) return;
    $('eventConfirmDialog').close('yes');
  });
  $('eventConfirmCancel').addEventListener('click', () => $('eventConfirmDialog').close('cancel'));
  $('eventConfirmPassword').addEventListener('keydown',event => {
    if (event.key==='Enter') { event.preventDefault(); $('eventConfirmYes').click(); }
  });

  const registration = $('eventRegistrationForm');
  if (registration) {
    const churches = JSON.parse($('eventChurchData').textContent);
    const area = $('eventArea'), church = $('eventChurch'), newChurch = $('eventNewChurch');
    const manual = $('eventManualChurch'), address = $('eventAddress'), pastor = $('eventPastor');
    area.value = area.dataset.selected;
    function fillDetails() {
      if (newChurch.checked) return;
      const selected = churches.find(c => c.key === church.value);
      address.value = selected?.address || '';
      pastor.value = selected?.pastor || '';
      if (selected?.role === 'area_overseer') registration.elements.minister.checked = true;
    }
    function fillChurches(initial = false) {
      church.replaceChildren(new Option('Choose church', ''));
      churches.filter(c => c.area === area.value).forEach(c => {
        const option = new Option(c.role === 'area_overseer' ? 'Area Overseer' : c.church_id + ' · ' + c.pastor, c.key);
        option.selected = initial && c.church_id === church.dataset.name && c.address === church.dataset.address && c.pastor === church.dataset.pastor;
        church.add(option);
      });
      fillDetails();
    }
    function mode() {
      const isNew = newChurch.checked;
      $('eventChurchSelectLabel').hidden = isNew;
      church.disabled = isNew;
      church.required = !isNew;
      $('eventManualChurchLabel').hidden = !isNew;
      manual.disabled = !isNew;
      manual.required = isNew;
      address.readOnly = pastor.readOnly = !isNew;
      address.required = pastor.required = isNew;
      fillDetails();
    }
    fillChurches(true);
    mode();
    area.addEventListener('change', () => fillChurches());
    church.addEventListener('change', fillDetails);
    newChurch.addEventListener('change', mode);
    let busy = false;
    registration.addEventListener('submit', async event => {
      event.preventDefault();
      if (busy || !registration.reportValidity()) return;
      busy = true;
      const button = registration.querySelector('[type=submit]');
      button.disabled = true;
      error('eventRegistrationError','');
      try {
        const result = await post(registration.action, new FormData(registration));
        window.location.assign(result.redirect);
      } catch (failure) { error('eventRegistrationError',failure.message); if(failure.code==='POSSIBLE_DUPLICATE') $('eventDuplicateReview').hidden=false; }
      finally { busy = false; button.disabled = false; }
    });
  }

  const cameraForm = $('eventPhotoForm');
  if (cameraForm) {
    const video = $('eventCamera'), facing = $('eventCameraFacing'), preview = $('eventCapturedPhoto');
    let stream = null, generation = 0, captured = null, capturedURL = null, busy = false, opening = false;
    try { facing.value = localStorage.getItem('eventCameraFacing') === 'environment' ? 'environment' : 'default'; } catch {}
    function stop() {
      generation++;
      stream?.getTracks().forEach(track => track.stop());
      stream = null;
      video.srcObject = null;
      video.hidden = true;
      $('eventCameraCapture').hidden = true;
    }
    async function listCameras(current) {
      if (!navigator.mediaDevices?.enumerateDevices) return;
      try {
        const devices = await navigator.mediaDevices.enumerateDevices();
        if (current !== generation) return;
        facing.querySelector('optgroup')?.remove();
        const cameras = devices.filter(device => device.kind === 'videoinput' && device.deviceId);
        if (!cameras.length) return;
        const group = document.createElement('optgroup');
        group.label = 'Connected cameras';
        cameras.forEach((device,index) => group.append(new Option(device.label || 'Camera ' + (index + 1), 'device:' + device.deviceId)));
        facing.append(group);
        const active = stream?.getVideoTracks()[0]?.getSettings?.().deviceId;
        if (cameras.some(device => device.deviceId === active)) facing.value = 'device:' + active;
      } catch {} // Device labels are optional; default/front/back capture still works.
    }
    async function start() {
      stop();
      const current = generation;
      opening = true;
      $('eventCameraOpen').disabled = $('eventCameraRetake').disabled = true;
      facing.disabled = true;
      error('eventCameraError','');
      try {
        if (!navigator.mediaDevices?.getUserMedia) throw new Error('A live camera needs HTTPS or localhost. Open the secure website on a device with a camera.');
        const selection = facing.value;
        const constraints = {width:{ideal:1400},height:{ideal:1400}};
        if (selection.startsWith('device:')) constraints.deviceId = {exact:selection.slice(7)};
        else if (selection === 'user' || selection === 'environment') constraints.facingMode = {ideal:selection};
        let candidate;
        try {
          candidate = await navigator.mediaDevices.getUserMedia({audio:false,video:constraints});
        } catch (failure) {
          if (current !== generation) return;
          // Older webcams and unplugged remembered devices can reject constraints.
          if (failure.name !== 'OverconstrainedError' && !(selection.startsWith('device:') && failure.name === 'NotFoundError')) throw failure;
          candidate = await navigator.mediaDevices.getUserMedia({audio:false,video:true});
        }
        if (current !== generation) { candidate.getTracks().forEach(track => track.stop()); return; }
        stream = candidate;
        video.srcObject = stream;
        await video.play();
        if (current !== generation) return;
        const actualFacing = stream.getVideoTracks()[0]?.getSettings?.().facingMode;
        video.classList.toggle('front', actualFacing ? actualFacing === 'user' : selection !== 'environment');
        video.hidden = false;
        preview.hidden = true;
        $('eventCameraPlaceholder').hidden = true;
        $('eventCameraCapture').hidden = false;
        $('eventCameraOpen').hidden = true;
        $('eventCameraRetake').hidden = true;
        captured = null;
        $('eventPhotoSave').disabled = true;
        await listCameras(current);
      } catch (failure) {
        if (current !== generation) return;
        stop();
        const messages = {
          NotAllowedError:'Camera permission was blocked. Allow camera access for this site in your browser and in Windows Settings > Privacy & security > Camera, then try again.',
          NotFoundError:'No camera was found. Connect or enable your desktop webcam, then click Open camera again.',
          NotReadableError:'The camera is busy or unavailable. Close Teams, Zoom, or other apps using it, check your webcam privacy switch, then try again.'
        };
        error('eventCameraError',messages[failure.name] || failure.message || 'The camera could not start. Please retry.');
        $('eventCameraOpen').hidden = false;
        $('eventCameraPlaceholder').hidden = !!captured;
        preview.hidden = !captured;
      } finally {
        if (current === generation || !stream) {
          opening = false;
          facing.disabled = false;
          $('eventCameraOpen').disabled = $('eventCameraRetake').disabled = false;
        }
      }
    }
    $('eventCameraOpen').addEventListener('click', () => { if (!opening) start(); });
    $('eventCameraRetake').addEventListener('click', () => { if (!opening) start(); });
    facing.addEventListener('change', () => {
      try { localStorage.setItem('eventCameraFacing',facing.value === 'environment' ? 'environment' : 'default'); } catch {}
      if (stream || opening) start();
    });
    $('eventCameraCapture').addEventListener('click', () => {
      if (!video.videoWidth || !video.videoHeight || busy) return;
      const canvas = $('eventCameraCanvas'), size = Math.min(video.videoWidth,video.videoHeight);
      canvas.width = canvas.height = Math.min(1400,size);
      canvas.getContext('2d').drawImage(video,(video.videoWidth-size)/2,(video.videoHeight-size)/2,size,size,0,0,canvas.width,canvas.height);
      const current = generation;
      canvas.toBlob(blob => {
        if (current !== generation) return;
        if (!blob) { error('eventCameraError','The picture could not be captured. Please try again.'); return; }
        captured = blob;
        if (capturedURL) URL.revokeObjectURL(capturedURL);
        capturedURL = URL.createObjectURL(blob);
        preview.src = capturedURL;
        preview.hidden = false;
        stop();
        $('eventCameraRetake').hidden = false;
        $('eventPhotoSave').disabled = false;
      },'image/png');
    });
    cameraForm.addEventListener('submit', async event => {
      event.preventDefault();
      if (busy || !captured) return;
      busy = true;
      $('eventPhotoSave').disabled = true;
      $('eventPhotoCancel').disabled = true;
      error('eventCameraError','');
      const data = new FormData(cameraForm);
      data.set('camera_capture','1');
      data.set('photo',captured,'camera-photo.png');
      try { const result = await post(cameraForm.action,data); window.location.assign(result.redirect); }
      catch (failure) { error('eventCameraError',failure.message); }
      finally { busy = false; $('eventPhotoSave').disabled = !captured; $('eventPhotoCancel').disabled = false; }
    });
    $('eventPhotoCancel').addEventListener('click',async () => {
      if (busy) return;
      busy = true;
      $('eventPhotoSave').disabled = $('eventPhotoCancel').disabled = true;
      error('eventCameraError','');
      try {
        const accepted = await confirmStatus('Are you sure you want to cancel your registration? Your entered details and captured photo will be discarded.',
          {title:'Cancel submission?',button:'Yes, cancel',cancel:'Back',danger:true});
        if (!accepted) return;
        const result = await post($('eventPhotoCancel').dataset.url,formData({confirm:'yes'}));
        stop();
        if (capturedURL) { URL.revokeObjectURL(capturedURL); capturedURL = null; }
        captured = null;
        window.location.assign(result.redirect);
      } catch (failure) { error('eventCameraError',failure.message); }
      finally { busy = false; $('eventPhotoSave').disabled = !captured; $('eventPhotoCancel').disabled = false; }
    });
    window.addEventListener('pagehide', () => { stop(); if (capturedURL) URL.revokeObjectURL(capturedURL); });
    navigator.mediaDevices?.addEventListener?.('devicechange', () => { if (stream && !opening) listCameras(generation); });
  }

  const reviewForm = $('eventReviewForm');
  if (reviewForm) {
    let busy = false;
    $('eventReviewImage').addEventListener('error',() => error('eventReviewError','The ID preview could not load. Reload this page to review it.'));
    reviewForm.addEventListener('submit',async event => {
      event.preventDefault();
      if (busy) return;
      busy = true;
      $('eventConfirmRegistration').disabled = true;
      error('eventReviewError','');
      try {
        const result = await post(reviewForm.action,new FormData(reviewForm));
        window.location.assign(result.redirect);
      } catch (failure) { error('eventReviewError',failure.message); }
      finally { busy = false; $('eventConfirmRegistration').disabled = false; }
    });
  }

  const financePanel=$('eventFinancePanel');
  if(financePanel) {
    const status=$('eventFinanceStatus'),fee=$('eventFinanceFee'),churchRows=$('eventFinanceChurchRows');
    const unlockDialog=$('eventFinanceUnlockDialog'),drafts=new Map();
    const newChurchForm=$('eventFinanceNewChurchForm');
    const entryForms=[...financePanel.querySelectorAll('[data-finance-entry-form]')];
    const entryStates=new Map(entryForms.map(form=>[form,{key:null,revision:0}]));
    const today=()=>new Date(Date.now()+8*60*60*1000).toISOString().slice(0,10);
    const formDirty=()=>newChurchForm.dataset.dirty==='true'||entryForms.some(form=>form.dataset.dirty==='true');
    const unsaved=()=>feeDirty||drafts.size||formDirty();
    function resetEntry(form) {
      form.reset();form.elements.entry_date.value=today();form.dataset.dirty='false';
      entryStates.set(form,{key:null,revision:0});
      form.querySelector('[data-finance-cancel]').hidden=true;
      form.querySelector('[data-finance-entry-status]').textContent='';
    }
    entryForms.forEach(resetEntry);
    const financeTabs=[...financePanel.querySelectorAll('[data-finance-tab]')];
    function selectFinanceTab(tab) {
      financeTabs.forEach(button=>{const active=button===tab;button.setAttribute('aria-selected',String(active));button.tabIndex=active?0:-1;});
      financePanel.querySelectorAll('[data-finance-section]').forEach(section=>section.hidden=section.dataset.financeSection!==tab.dataset.financeTab);
    }
    financeTabs.forEach((tab,index)=>{
      tab.addEventListener('click',()=>selectFinanceTab(tab));
      tab.addEventListener('keydown',event=>{
        let next;
        if(event.key==='ArrowRight')next=(index+1)%financeTabs.length;
        if(event.key==='ArrowLeft')next=(index+financeTabs.length-1)%financeTabs.length;
        if(event.key==='Home')next=0;if(event.key==='End')next=financeTabs.length-1;
        if(next!==undefined){event.preventDefault();selectFinanceTab(financeTabs[next]);financeTabs[next].focus();}
      });
    });
    const currency=new Intl.NumberFormat('en-PH',{style:'currency',currency:'PHP'});
    let model=null,feeDirty=false,feeRevision=0,busy=false,loading=false,generation=0,reload=false,lockTimer;
    const money=cents=>cents===null?'Not set':currency.format(cents/100);
    function cents(value,blankZero=false) {
      value=String(value).trim();
      if(!value && blankZero)return 0;
      if(!/^(?:\d+(?:\.\d{1,2})?|\.\d{1,2})$/.test(value))return null;
      const [whole,fraction='']=value.split('.'),amount=Number(whole||0)*100+Number(fraction.padEnd(2,'0'));
      return Number.isSafeInteger(amount) && amount<=99999999999?amount:null;
    }
    function controls() {
      const unlocked=!!model?.unlocked;
      fee.readOnly=!unlocked||busy;
      churchRows.querySelectorAll('input').forEach(input=>input.readOnly=!model||busy);
      $('eventFinanceUnlock').hidden=unlocked;$('eventFinanceUnlock').disabled=busy||!model;
      $('eventFinanceLock').hidden=!unlocked;$('eventFinanceLock').disabled=busy;
      $('eventFinanceSaveFee').disabled=!unlocked||busy||!feeDirty||cents(fee.value)===null;
      $('eventFinanceSaveChurches').disabled=!model||busy||!drafts.size||[...drafts.values()].some(item=>item.invalid);
      $('eventFinanceSaveChurches').textContent='Save contributions'+(drafts.size?' ('+drafts.size+')':'');
      $('eventFinancePDF').setAttribute('aria-disabled',String(!model||busy||!!unsaved()));
      [newChurchForm,...entryForms].forEach(form=>{
        form.querySelectorAll('input,button').forEach(input=>input.disabled=busy||!model);
      });
      financePanel.querySelectorAll('[data-entry-action]').forEach(button=>button.disabled=busy||!model);
    }
    function totals() {
      if(!model)return;
      const invalid=[...drafts.values()].some(item=>item.invalid);
      const total=model.churches.reduce((sum,church)=>sum+(drafts.has(church.key)?cents(drafts.get(church.key).amount,true)||0:church.amount_cents),0);
      $('eventFinanceEnteredTotal').textContent=invalid?'Check entered amounts':money(total);
      $('eventFinanceUnsaved').textContent=drafts.size?drafts.size+' unsaved church amount'+(drafts.size===1?'':'s')+'. Save contributions to include them in received totals and the PDF.':'No unsaved church contributions.';
      const proposed=cents(fee.value);
      $('eventFinanceFeePreview').textContent=feeDirty?(proposed===null?'Enter a valid registration amount.':'Unsaved registration total: '+money(proposed*model.paid)+' for '+model.paid+' paid delegates.') : '';
      controls();
    }
    function filterChurches() {
      const query=normalize($('eventFinanceChurchSearch').value.trim());
      churchRows.querySelectorAll('tr').forEach(row=>row.hidden=!normalize(row.dataset.search).includes(query));
    }
    function render() {
      $('eventFinancePaid').textContent=model.paid+' / '+model.registered;
      $('eventFinanceRegistration').textContent=money(model.registration_received_cents);
      $('eventFinanceContributions').textContent=money(model.contributions_received_cents);
      $('eventFinanceTotal').textContent=money(model.total_received_cents);
      $('eventFinanceOther').textContent=money(model.other_received_cents);
      $('eventFinanceExpenses').textContent=money(model.expenses_cents);
      $('eventFinanceBalance').textContent=money(model.balance_cents);
      $('eventFinanceBalance').classList.toggle('event-finance-shortfall',model.balance_cents!==null&&model.balance_cents<0);
      $('eventFinanceRegisteredCount').textContent=model.registered;$('eventFinancePaidCount').textContent=model.paid;
      $('eventFinanceRegistrationTotal').textContent=money(model.registration_received_cents);
      if(!feeDirty){fee.value=model.fee_cents===null?'':(model.fee_cents/100).toFixed(2);feeRevision=model.fee_revision;}
      const areaRows=$('eventFinanceAreaRows');areaRows.replaceChildren();
      for(const area of model.areas) {
        const tr=document.createElement('tr');
        for(const value of [area.area||'Unassigned',area.registered,area.paid,money(area.received_cents)]){const td=document.createElement('td');td.textContent=value;tr.append(td);}
        areaRows.append(tr);
      }
      churchRows.replaceChildren();
      for(const church of model.churches) {
        const tr=document.createElement('tr');tr.dataset.search=church.area+' '+church.church;
        const area=document.createElement('td'),name=document.createElement('td'),cell=document.createElement('td'),input=document.createElement('input');
        area.textContent=church.area||'Unassigned';name.textContent=church.church;
        input.type='number';input.min='0';input.max='999999999.99';input.step='0.01';input.inputMode='decimal';input.dataset.churchKey=church.key;
        input.setAttribute('aria-label','Contribution from '+church.church+', Area '+church.area);
        input.value=drafts.has(church.key)?drafts.get(church.key).amount:(church.amount_cents/100).toFixed(2);
        input.addEventListener('input',()=>{
          const amount=cents(input.value,true);
          if(amount===church.amount_cents && !input.validity.badInput) drafts.delete(church.key);
          else drafts.set(church.key,{key:church.key,amount:input.value,revision:drafts.get(church.key)?.revision??church.revision,invalid:amount===null||input.validity.badInput});
          totals();
        });
        cell.append(input);tr.append(area,name,cell);churchRows.append(tr);
      }
      renderEntries();filterChurches();totals();
      clearTimeout(lockTimer);
      if(model.unlocked)lockTimer=setTimeout(()=>{model.unlocked=false;controls();status.textContent='Registration amount locked. Church contributions are still editable.';},Math.max(1,model.unlock_seconds||900)*1000);
    }
    refreshFinance=async()=>{
      if(busy||loading){reload=true;return;}
      loading=true;const expected=generation;
      try {
        const response=await fetch(financePanel.dataset.url,{credentials:'same-origin',cache:'no-store'});
        if(!response.ok)throw new Error('Finance could not load. Unlock Admin and try Refresh.');
        const result=await response.json();
        if(expected!==generation){reload=true;return;}
        if(model&&model.event_key!==result.event_key){
          feeDirty=false;drafts.clear();newChurchForm.reset();newChurchForm.dataset.dirty='false';entryForms.forEach(resetEntry);
          status.textContent='The active event changed. Finance now shows the new event; previous unsaved inputs were cleared.';
        }
        model=result;render();
        if(!status.textContent || status.textContent==='Open Finance to load saved amounts.')status.textContent=model.unlocked?'Church contributions and registration amount are ready to edit.':'Church contributions are ready to edit. Unlock registration amount only if you need to change the per-delegate fee.';
      }catch(failure){status.textContent=failure.message;}
      finally {loading=false;if(reload&&!busy){reload=false;refreshFinance();}}
    };
    const data=values=>formData({event_key:model.event_key,...values});
    function failed(failure) {status.textContent=failure.message;if(failure.code==='FINANCE_LOCKED'){model.unlocked=false;controls();}}
    function renderEntries() {
      for(const kind of ['expense','other']) {
        const body=financePanel.querySelector('[data-finance-entry-rows="'+kind+'"]');body.replaceChildren();
        const entries=model.entries.filter(entry=>entry.kind===kind);
        for(const entry of entries) {
          const tr=document.createElement('tr');
          for(const value of [entry.entry_date,entry.label,entry.person,money(entry.amount_cents)]) {
            const td=document.createElement('td');td.textContent=value;tr.append(td);
          }
          const actions=document.createElement('td');
          for(const action of ['Edit','Void']) {
            const button=document.createElement('button');button.type='button';button.className='event-btn '+(action==='Void'?'danger':'secondary');
            button.textContent=action;button.dataset.entryAction=action;
            button.setAttribute('aria-label',action+' '+entry.label+' dated '+entry.entry_date);
            button.addEventListener('click',async()=>{
              if(busy)return;
              const form=entryForms.find(form=>form.dataset.financeEntryForm===kind);
              if(action==='Edit') {
                if(form.dataset.dirty==='true'&&!await confirmStatus('Discard the unfinished transaction and edit this entry?',{title:'Edit transaction',button:'Discard and edit'}))return;
                if(busy)return;
                entryStates.set(form,{key:entry.key,revision:entry.revision});
                for(const field of ['entry_date','label','person'])form.elements[field].value=entry[field];
                form.elements.amount.value=(entry.amount_cents/100).toFixed(2);form.dataset.dirty='true';
                form.querySelector('[data-finance-cancel]').hidden=false;
                form.querySelector('[data-finance-entry-status]').textContent='Editing saved entry. Save to apply changes.';
                form.elements.label.focus();controls();
              }else{
                if(!await confirmStatus('Void '+entry.label+' ('+money(entry.amount_cents)+')? It will be excluded from totals and reports.',{title:'Void transaction',button:'Void entry',danger:true}))return;
                if(busy)return;busy=true;generation++;controls();
                try {
                  await post(financePanel.dataset.url+'/entries/'+entry.key,data({action:'void',revision:entry.revision}));
                  if(entryStates.get(form).key===entry.key)resetEntry(form);
                  status.textContent='Entry voided. Totals and report updated.';
                }catch(failure){failed(failure);}
                finally {busy=false;await refreshFinance();controls();}
              }
            });actions.append(button);
          }
          tr.append(actions);body.append(tr);
        }
        if(!entries.length){const tr=document.createElement('tr'),td=document.createElement('td');td.colSpan=5;td.textContent='No '+(kind==='expense'?'expenses':'other receipts')+' recorded.';tr.append(td);body.append(tr);}
        financePanel.querySelector('[data-finance-entry-total="'+kind+'"]').textContent=money(kind==='expense'?model.expenses_cents:model.other_received_cents);
      }
    }
    newChurchForm.addEventListener('input',()=>{newChurchForm.dataset.dirty=String([...newChurchForm.querySelectorAll('input')].some(input=>input.value!==''));controls();});
    newChurchForm.addEventListener('submit',async event=>{
      event.preventDefault();if(busy||!model)return;busy=true;generation++;controls();
      try {
        const values={};for(const input of newChurchForm.querySelectorAll('input'))values[input.name]=input.value;
        await post(financePanel.dataset.url+'/churches',data(values));
        newChurchForm.reset();newChurchForm.dataset.dirty='false';$('eventFinanceChurchSearch').value='';
        status.textContent='New church and contribution saved.';
      }catch(failure){failed(failure);}
      finally {busy=false;await refreshFinance();controls();}
    });
    entryForms.forEach(form=>{
      form.addEventListener('input',()=>{form.dataset.dirty='true';controls();});
      form.querySelector('[data-finance-cancel]').addEventListener('click',async()=>{
        if(busy)return;
        if(form.dataset.dirty==='true'&&!await confirmStatus('Discard the changes to this transaction?',{title:'Cancel edit',button:'Discard changes'}))return;
        resetEntry(form);controls();
      });
      form.addEventListener('submit',async event=>{
        event.preventDefault();if(busy||!model)return;
        const state=entryStates.get(form);state.key=state.key||crypto.randomUUID().replaceAll('-','');
        const values={kind:form.dataset.financeEntryForm,revision:state.revision};
        for(const input of form.querySelectorAll('input'))values[input.name]=input.value;
        busy=true;generation++;controls();
        try {
          await post(financePanel.dataset.url+'/entries/'+state.key,data(values));resetEntry(form);
          status.textContent='Transaction saved. Totals and report updated.';
        }catch(failure){failed(failure);form.querySelector('[data-finance-entry-status]').textContent=failure.message;}
        finally {busy=false;await refreshFinance();controls();}
      });
    });
    fee.addEventListener('input',()=>{if(!feeDirty)feeRevision=model.fee_revision;feeDirty=true;totals();});
    $('eventFinanceFeeForm').addEventListener('submit',async event=>{
      event.preventDefault();if(busy||!model?.unlocked||!feeDirty)return;
      busy=true;generation++;controls();
      try {await post(financePanel.dataset.url+'/fee',data({amount:fee.value,revision:feeRevision}));feeDirty=false;status.textContent='Registration amount saved. Receipts recalculated for all paid delegates.';}
      catch(failure){failed(failure);}
      finally {busy=false;await refreshFinance();controls();}
    });
    $('eventFinanceSaveChurches').addEventListener('click',async()=>{
      if(busy||!model||!drafts.size)return;
      busy=true;generation++;controls();
      try {const changes=[...drafts.values()].map(({key,amount,revision})=>({key,amount,revision}));await post(financePanel.dataset.url+'/contributions',data({changes:JSON.stringify(changes)}));drafts.clear();status.textContent='Church contributions saved.';}
      catch(failure){failed(failure);}
      finally {busy=false;await refreshFinance();controls();}
    });
    $('eventFinanceUnlock').addEventListener('click',()=>{
      $('eventFinancePassword').value='';if($('eventFinanceVerifyWebsite'))$('eventFinanceVerifyWebsite').checked=!model.password_verified;
      error('eventFinanceUnlockError','');unlockDialog.showModal();$('eventFinancePassword').focus();
    });
    $('eventFinanceUnlockClose').addEventListener('click',()=>unlockDialog.close());
    unlockDialog.addEventListener('close',()=>{$('eventFinancePassword').value='';});
    $('eventFinanceUnlockForm').addEventListener('submit',async event=>{
      event.preventDefault();if(busy)return;
      busy=true;generation++;$('eventFinanceUnlockSubmit').disabled=true;controls();error('eventFinanceUnlockError','');
      try {
        await post(financePanel.dataset.url+'/unlock',data({password:$('eventFinancePassword').value,verify_website:$('eventFinanceVerifyWebsite')?.checked?'yes':'no'}));
        unlockDialog.close();status.textContent='Registration amount unlocked for 15 minutes. Church contributions are ready to edit.';
      }catch(failure){error('eventFinanceUnlockError',failure.message);if(failure.code==='VERIFY_WEBSITE'&&$('eventFinanceVerifyWebsite'))$('eventFinanceVerifyWebsite').checked=true;}
      finally {$('eventFinancePassword').value='';busy=false;$('eventFinanceUnlockSubmit').disabled=false;await refreshFinance();controls();}
    });
    $('eventFinanceLock').addEventListener('click',async()=>{
      if(busy)return;busy=true;generation++;controls();
      try {await post(financePanel.dataset.url+'/lock',data({}));status.textContent='Registration amount locked. Church contributions are still editable.';}
      catch(failure){failed(failure);}
      finally {busy=false;await refreshFinance();controls();}
    });
    $('eventFinanceRefresh').addEventListener('click',async()=>{
      if(busy)return;
      if(unsaved() && !await confirmStatus('Discard unsaved Finance inputs and load the saved amounts?',{title:'Refresh Finance',button:'Discard and refresh'}))return;
      feeDirty=false;drafts.clear();newChurchForm.reset();newChurchForm.dataset.dirty='false';entryForms.forEach(resetEntry);
      status.textContent='Finance refreshed.';await refreshFinance();
    });
    $('eventFinanceChurchSearch').addEventListener('input',filterChurches);
    $('eventFinancePDF').addEventListener('click',event=>{
      if(!model||busy||unsaved()){event.preventDefault();status.textContent='Save or discard all unfinished Finance inputs before downloading the report.';}
    });
    controls();
    window.addEventListener('pagehide',()=>clearTimeout(lockTimer));
  }

  const releaseScanner=$('eventReleaseScanner');
  if (releaseScanner) {
    const video=$('eventReleaseVideo'),start=$('eventReleaseScanStart'),stop=$('eventReleaseScanStop');
    const status=$('eventReleaseScanStatus'),result=$('eventReleaseScanResult');
    const canvas=document.createElement('canvas'),context=canvas.getContext('2d',{willReadFrequently:true});
    const idButton=$('eventReleaseScanID'),couponButton=$('eventReleaseScanCoupon');
    let stream=null,frameTimer=null,generation=0,saving=false,model=null,scannedTicket='';
    function releaseControls() {
      const eligible=!!model?.attendee.paid&&!!model?.attendee.physical_printed;
      idButton.disabled=saving||!eligible||!!model?.attendee.released;
      couponButton.disabled=saving||!eligible||!!model?.coupons.released||!model?.coupons.entitled_quantity;
    }
    function renderRelease(data) {
      model=data;
      const person=data.attendee,coupons=data.coupons,quantity=coupons.quantity;
      $('eventReleaseScanName').textContent=person.name;
      $('eventReleaseScanDetails').textContent='#'+person.number+' · Area '+person.area+' · '+person.church;
      $('eventReleaseScanIDStatus').textContent=person.released?'Physical ID already released.':'Physical ID not yet released.';
      $('eventReleaseScanQuantity').textContent=quantity?quantity+' raffle coupon'+(quantity===1?'':'s'):'Coupon quantity unavailable';
      $('eventReleaseScanCouponStatus').textContent=coupons.released?'Already handed over. No additional coupons are due.':'Hand over the displayed quantity, then confirm below.';
      idButton.textContent=person.released?'ID already released':'Release ID';
      couponButton.textContent=coupons.released?'Coupons already released':'Release '+(quantity||'')+' raffle coupon'+(quantity===1?'':'s');
      result.hidden=false;releaseControls();
    }
    function stopCamera() {
      generation++;clearTimeout(frameTimer);
      if (stream) stream.getTracks().forEach(track=>track.stop());
      stream=null;video.srcObject=null;video.hidden=true;stop.hidden=true;
      start.disabled=saving;releaseControls();
    }
    async function requestRelease(action,ticket=scannedTicket) {
      if(saving||!ticket||(action!=='lookup'&&!model))return;
      const payload={ticket,event_key:releaseScanner.dataset.eventKey,action};
      if(action!=='lookup')Object.assign(payload,{approve:'yes',revision:model.attendee.revision});
      if(action==='coupon')payload.quantity=model.coupons.entitled_quantity;
      saving=true;stopCamera();start.disabled=true;
      status.textContent=action==='lookup'?'Checking the scanned ID on the laptop…':'Saving '+(action==='id'?'physical ID':'raffle coupon')+' handover…';
      try {
        const data=await post(releaseScanner.dataset.url,formData(payload));
        scannedTicket=ticket;renderRelease(data);
        if(action==='lookup')status.textContent=!data.attendee.paid||!data.attendee.physical_printed?'Payment and physical printing must be confirmed before either handover.':data.attendee.released&&data.coupons.released?'ID and raffle coupons already released. No additional handovers are due.':'Choose ID release or raffle coupon release below.';
        else if(action==='id')status.textContent=data.already_released?'ID already released. No status change was needed.':'✓ Released — physical ID handover saved.';
        else status.textContent=(data.already_released?'Already released: ':'✓ Raffle coupons released: ')+data.coupons.quantity+'.';
      } catch (failure) {
        status.textContent=failure.message+(action==='lookup'?' No handover was confirmed.':' Handover was not confirmed here. Scan again and check the saved status before handing out anything else.');
        model=null;scannedTicket='';result.hidden=true;
      } finally {
        saving=false;start.disabled=false;start.textContent='Scan next ID';releaseControls();
        refreshProgress();
      }
    }
    idButton.addEventListener('click',()=>{if(!idButton.disabled)requestRelease('id');});
    couponButton.addEventListener('click',()=>{if(!couponButton.disabled)requestRelease('coupon');});
    function scanFrame(current) {
      if (current!==generation || !releaseScanner.open || document.hidden) return;
      try {
        if (video.readyState>=2 && video.videoWidth && video.videoHeight) {
          const scale=Math.min(1,960/Math.max(video.videoWidth,video.videoHeight));
          canvas.width=Math.round(video.videoWidth*scale);canvas.height=Math.round(video.videoHeight*scale);
          context.drawImage(video,0,0,canvas.width,canvas.height);
          const pixels=context.getImageData(0,0,canvas.width,canvas.height);
          const code=window.jsQR(pixels.data,pixels.width,pixels.height,{inversionAttempts:'dontInvert'});
          if (code?.data) {requestRelease('lookup',code.data);return;}
        }
        frameTimer=setTimeout(()=>scanFrame(current),180);
      } catch (_) {
        stopCamera();status.textContent='The camera image could not be read. Start scanning again or check camera permissions.';
      }
    }
    start.addEventListener('click',async()=>{
      if (saving) return;
      stopCamera();const current=generation;
      start.disabled=true;model=null;scannedTicket='';releaseControls();result.hidden=true;status.textContent='Opening the rear camera…';
      try {
        if (!navigator.mediaDevices?.getUserMedia) throw new Error('Camera access needs the laptop’s secure HTTPS address and a trusted certificate. Open Camera help below.');
        if (typeof window.jsQR!=='function') throw new Error('The QR reader did not load. Reload Admin from the laptop and try again.');
        const camera=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:{ideal:'environment'},width:{ideal:1280},height:{ideal:720}}});
        if (current!==generation || !releaseScanner.open || document.hidden) {camera.getTracks().forEach(track=>track.stop());return;}
        stream=camera;video.srcObject=stream;video.hidden=false;
        await video.play();
        if (current!==generation) return;
        stop.hidden=false;status.textContent='Point at the ID QR. Check the attendee, then choose what to release.';
        scanFrame(current);
      } catch (failure) {
        if (current!==generation) return;
        stopCamera();
        status.textContent=failure.name==='NotAllowedError'?'Camera permission was denied. Allow camera access for this laptop address, then start scanning again.':failure.name==='NotFoundError'?'No camera was found. Use a phone with a camera.':failure.message;
      }
    });
    $('eventScanRelease').addEventListener('click',()=>{
      if (!saving) {model=null;scannedTicket='';result.hidden=true;releaseControls();status.textContent='Ready. Start the camera to look up an ID.';start.textContent='Start QR scan';}
      releaseScanner.showModal();
    });
    stop.addEventListener('click',()=>{stopCamera();status.textContent='Camera stopped. No ID was submitted.';});
    $('eventReleaseScannerClose').addEventListener('click',()=>releaseScanner.close());
    releaseScanner.addEventListener('close',()=>{stopCamera();refreshProgress();});
    document.addEventListener('visibilitychange',()=>{
      if (document.hidden) {stopCamera();if (!saving) status.textContent='Camera paused. Start scanning again when ready to hand over an ID.';}
    });
    window.addEventListener('pagehide',stopCamera);
  }

  const rows = [...document.querySelectorAll('[data-attendee-row]')];
  const printSelection = new Set();
  const releaseSelection = new Set();
  let releaseBusy = false;
  let printBusy = false, syncPrintSelection = () => {};
  function pendingDeletions(count) {
    if (!$('eventPendingDeletionCount')) return;
    $('eventPendingDeletionCount').textContent = count;
    $('eventPendingDeletionNote').hidden = !count;
    if ($('eventBackupButton') && !backupRunning) $('eventBackupButton').disabled = !rows.length && !count && $('eventBackupButton').dataset.hasMeals!=='1';
  }
  if ($('eventSearch')) {
    const admin = shell.dataset.admin === '1', tbody = $('eventAttendeeRows');
    const churchFilter=$('eventFilterChurch');
    let churchChoicesSignature='';
    let stage = 'processing';
    const processed = row => ['paid','printed','released'].every(field => row.dataset[field] === '1');
    function updateChurchChoices(reset=false) {
      if (!churchFilter) return;
      const area=$('eventFilterArea').value,selected=reset?'':churchFilter.value;
      const churches=[...new Set(rows.filter(row=>!area || row.dataset.area===area).map(row=>row.dataset.church).filter(Boolean))];
      // A live edit/deletion must not broaden an operator's selected church.
      if (selected && !churches.includes(selected)) churches.push(selected);
      churches.sort(collator.compare);
      const signature=JSON.stringify(churches);
      if (signature!==churchChoicesSignature) {
        churchFilter.replaceChildren(new Option('All churches',''),...churches.map(church=>new Option(church,church)));
        churchChoicesSignature=signature;
      }
      churchFilter.value=selected;
    }
    function summary() {
      if (!admin) return;
      const completed = rows.filter(processed).length;
      $('eventProcessingCount').textContent = rows.length-completed;
      $('eventCompletedCount').textContent = $('eventTotalCompleted').textContent = completed;
      $('eventTotalRegistered').textContent = rows.length;
      const areas = new Map();
      rows.forEach(row => {
        if (!areas.has(row.dataset.area)) areas.set(row.dataset.area,{registered:0,completed:0});
        const area = areas.get(row.dataset.area);
        area.registered++; if (processed(row)) area.completed++;
      });
      const highest = Math.max(0,...[...areas.values()].map(area=>area.completed));
      const leaders = [...areas].filter(([,area])=>highest && area.completed===highest).map(([area])=>'Area '+area);
      $('eventLeadingArea').textContent = highest ? leaders.join(', ')+' ('+highest+')' : 'No completed delegates yet';
      $('eventAreaSummaryRows').replaceChildren();
      [...areas].sort(([a],[b])=>collator.compare(a,b)).forEach(([name,area])=>{
        const tr = document.createElement('tr');
        ['Area '+name,area.registered,area.completed].forEach(value=>{const td=document.createElement('td');td.textContent=value;tr.append(td);});
        $('eventAreaSummaryRows').append(tr);
      });
    }
    function filter() {
      const query = normalize($('eventSearch').value.trim()), area = $('eventFilterArea').value;
      const byChurch=$('eventSort').value==='church';
      if (churchFilter) {
        $('eventChurchFilterLabel').hidden=!byChurch;churchFilter.disabled=!byChurch;
        churchFilter.closest('.event-filters').classList.toggle('has-church-filter',byChurch);
        if (byChurch) updateChurchChoices();else churchFilter.value='';
      }
      const church=byChurch?churchFilter?.value:'';
      const pendingField={payment:'paid',print:'printed',release:'released'}[$('eventAdminView')?.value];
      let count = 0;
      rows.forEach(row => {
        row.hidden = (admin && (['jobs','finance'].includes(stage) || processed(row)!==(stage==='completed') || (pendingField && row.dataset[pendingField]==='1'))) || !normalize(row.dataset.number+' '+row.dataset.search).includes(query) || !!(area && row.dataset.area !== area) || !!(church && row.dataset.church!==church);
        if (!row.hidden) count++;
      });
      const field = $('eventSort').value;
      const sorted = [...rows].sort((a,b) => collator.compare(a.dataset[field],b.dataset[field]) || Number(a.dataset.number)-Number(b.dataset.number));
      sorted.forEach((row,index) => { if (tbody.children[index]!==row) tbody.insertBefore(row,tbody.children[index]||null); });
      $('eventResultCount').textContent = count;
      $('eventNoResults').hidden = count !== 0;
      summary();
      syncPrintSelection();
      syncReleaseSelection();
    }
    const releaseEligible = row => row.dataset.paid==='1' && row.dataset.printed==='1' && row.dataset.released!=='1';
    const visibleReleaseRows = () => rows.filter(row=>!row.hidden && releaseEligible(row));
    function syncReleaseSelection() {
      if (!admin) return;
      const eligible=new Set(rows.filter(releaseEligible).map(row=>row.dataset.key));
      for (const key of releaseSelection) if (!eligible.has(key)) releaseSelection.delete(key);
      const visible=visibleReleaseRows(),selected=visible.filter(row=>releaseSelection.has(row.dataset.key));
      tbody.querySelectorAll('.event-release-select').forEach(input=>{
        input.checked=releaseSelection.has(input.value);
        input.disabled=releaseBusy || !releaseEligible(input.closest('[data-attendee-row]'));
      });
      const all=$('eventReleaseSelectAll');
      all.checked=!!visible.length && selected.length===visible.length;
      all.indeterminate=!!selected.length && selected.length<visible.length;
      all.disabled=releaseBusy || !visible.length;
      $('eventReleaseSelected').disabled=releaseBusy || !selected.length;
      $('eventReleaseSelectionCount').textContent=selected.length+' ID'+(selected.length===1?'':'s')+' selected for release';
      document.querySelector('.event-bulk-release').hidden=['jobs','finance'].includes(stage);
      $('eventReleaseBatchStatus').hidden=['jobs','finance'].includes(stage);
    }
    $('eventReleaseSelectAll')?.addEventListener('change',event=>{
      visibleReleaseRows().forEach(row=>event.target.checked?releaseSelection.add(row.dataset.key):releaseSelection.delete(row.dataset.key));
      syncReleaseSelection();
    });
    tbody.addEventListener('change',event=>{
      if (!event.target.matches('.event-release-select')) return;
      event.target.checked?releaseSelection.add(event.target.value):releaseSelection.delete(event.target.value);
      syncReleaseSelection();
    });
    $('eventReleaseSelected')?.addEventListener('click',async()=>{
      if (releaseBusy) return;
      const chosen=visibleReleaseRows().filter(row=>releaseSelection.has(row.dataset.key)).map(row=>({...row.dataset}));
      if (!chosen.length) return;
      releaseBusy=true;syncReleaseSelection();
      const status=$('eventReleaseBatchStatus');
      try {
        const names=chosen.map(person=>'#'+person.number+' · '+person.name).join('\n');
        if (!await confirmStatus('Have you handed the physical IDs to all '+chosen.length+' selected attendees?\n\n'+names,
            {title:'Release selected physical IDs',button:'Yes, IDs handed over'})) return;
        let released=0;
        const failures=[];
        for (let index=0;index<chosen.length;index++) {
          const person=chosen[index];
          status.textContent='Saving release '+(index+1)+' of '+chosen.length+': #'+person.number+' · '+person.name;
          try {
            const result=await post(person.statusUrl,formData({field:'released',value:1,confirm:'yes',revision:person.revision}));
            released++;releaseSelection.delete(person.key);
            const row=rows.find(row=>row.dataset.key===person.key);
            if (row) {
              row.dataset.released='1';row.dataset.revision=result.revision;
              const link=row.querySelector('.event-release-link');link.classList.add('on');link.textContent='✓ Released';
            }
          } catch (failure) { failures.push('#'+person.number+' '+person.name+': '+failure.message); }
        }
        status.textContent=released+' of '+chosen.length+' IDs released.'+(failures.length?' Not confirmed: '+failures.join('; '):'');
      } finally {
        // Keep retry disabled until a fresh roster arrives. The shared live
        // refresh can skip an in-flight request or an open confirmation dialog.
        try {
          const response=await fetch(shell.dataset.liveUrl,{credentials:'same-origin',cache:'no-store'});
          if(!response.ok)throw new Error('Refresh attendees before retrying.');
          const current=await response.json();
          if(String(current.event_id)!==shell.dataset.eventId)throw new Error('The event changed. Reload before retrying.');
          applyProgress(current);
        } catch(failure) {status.textContent+=' '+failure.message;}
        finally {releaseBusy=false;filter();}
      }
    });
    function makeRow(person) {
      const row = document.createElement('tr');
      row.dataset.attendeeRow = '';
      Object.assign(row.dataset,{number:person.number,created:person.created_at,name:person.name,area:person.area,church:person.church,
        search:[person.name,person.area,person.church,admin?person.address:''].join(' ')});
      if (admin) Object.assign(row.dataset,{key:person.key,revision:person.revision,paid:person.paid,printed:person.physical_printed,released:person.released,statusUrl:person.status_url,deleteUrl:person.delete_url});
      function cell(text, className='', feature='', label='') {
        const td = document.createElement('td');
        td.textContent = text; td.className = className;
        if (feature) td.dataset.feature = feature;
        if (label) td.dataset.label = label;
        row.append(td); return td;
      }
      cell(person.number,'event-number');
      const name = cell('','event-person'), strong = document.createElement('strong');
      const img=document.createElement('img');img.src=admin?person.photo_url:'/event-registration/thumbnail/'+shell.dataset.eventId+'/'+person.number+'.jpg';img.alt='';img.loading='lazy';img.decoding='async';name.append(img);
      strong.textContent=person.name;name.append(strong);
      cell(person.area,'event-area','','Area');cell(person.church,'event-church','','Church');
      if (admin) {
        cell(person.address,'','extra','Address');
        const paid = document.createElement('button');
        paid.type='button';paid.className='event-status'+(person.paid?' on':'');paid.dataset.field='paid';paid.dataset.value=String(person.paid);
        paid.setAttribute('aria-pressed',String(!!person.paid));paid.textContent=person.paid?'\u2713 Paid':'Payment';cell('','','payment').append(paid);
        const printCell=document.createElement('div');printCell.className='event-print-cell';
        const choose=document.createElement('input');choose.type='checkbox';choose.className='event-print-select';choose.value=person.key;choose.checked=printSelection.has(person.key);choose.setAttribute('aria-label','Select ID for '+person.name);
        const print = document.createElement('a');print.className='event-btn event-print-link'+(person.physical_printed?' printed':'');print.href=person.print_url;print.textContent=person.physical_printed?'\u2713 Printed':'Print';printCell.append(choose,print);cell('','','print').append(printCell);
        const releaseCell=document.createElement('div');releaseCell.className='event-print-cell';
        const releaseChoose=document.createElement('input');releaseChoose.type='checkbox';releaseChoose.className='event-release-select';releaseChoose.value=person.key;releaseChoose.checked=releaseSelection.has(person.key);releaseChoose.setAttribute('aria-label','Select ID for release to '+person.name);releaseChoose.title='Payment and physical printing must be confirmed, and the ID must not already be released.';
        const release = document.createElement('a');release.className='event-status event-release-link'+(person.released?' on':'');release.href=person.release_url;release.target='_blank';release.rel='noopener';release.textContent=person.released?'\u2713 Released':'Release / Share';releaseCell.append(releaseChoose,release);cell('','','release').append(releaseCell);
        const details=document.createElement('button');details.type='button';details.className='event-btn secondary event-delegate-details';details.dataset.url=person.details_url;details.textContent='View details';cell('','','extra').append(details);
        const remove=document.createElement('button');remove.type='button';remove.className='event-btn danger event-delete-attendee';remove.textContent='Delete';cell('','','extra').append(remove);
      }
      return row;
    }
    applyProgress = data => {
      if (!data.attendees) return;
      const existing=new Map(rows.map(row=>[admin?row.dataset.key:row.dataset.number,row]));
      const next=[];
      data.attendees.forEach(person=>{
        const key=String(admin?person.key:person.number), old=existing.get(key);
        const unchanged=old && old.dataset.name===person.name && old.dataset.area===person.area && old.dataset.church===person.church && (!admin || old.dataset.revision===String(person.revision));
        const row=unchanged?old:makeRow(person);
        if (!unchanged) { if(old) old.replaceWith(row); else tbody.append(row); }
        existing.delete(key); next.push(row);
      });
      existing.forEach(row=>row.remove());rows.splice(0,rows.length,...next);
      const select=$('eventFilterArea'), selected=select.value;
      const areas=[...new Set(rows.map(row=>row.dataset.area))];
      if(selected && !areas.includes(selected)) areas.push(selected);
      areas.sort(collator.compare);
      select.replaceChildren(new Option('All areas',''),...areas.map(area=>new Option('Area '+area,area)));
      select.value=selected;
      if(admin) pendingDeletions(data.pending_deletions);
      filter();
      if($('eventFinancePanel') && !$('eventFinancePanel').hidden) refreshFinance();
    };
    document.querySelectorAll('[data-stage]').forEach(button=>button.addEventListener('click',()=>{
      stage = button.dataset.stage;
      document.querySelectorAll('[data-stage]').forEach(tab=>{tab.classList.toggle('active',tab===button);tab.setAttribute(tab.getAttribute('role')==='tab'?'aria-selected':'aria-pressed',String(tab===button));});
      $('eventCompletedSummary').hidden = stage!=='completed';
      if($('eventMealSummary')) $('eventMealSummary').hidden = stage!=='completed';
      if($('eventPrintJobsPanel')) $('eventPrintJobsPanel').hidden = stage!=='jobs';
      if($('eventFinancePanel')) $('eventFinancePanel').hidden=stage!=='finance';
      document.querySelector('.event-roster-wrap').hidden=['jobs','finance'].includes(stage);
      document.querySelector('.event-bulk-print').hidden=stage==='finance';
      $('eventPrintJobStatus').hidden=stage==='finance';
      let setupConfirmed=false;try{setupConfirmed=localStorage.getItem('eventPrinterFirstPrintConfirmed.v1')==='1';}catch(_){}
      document.querySelectorAll('[data-printer-first-use]').forEach(note=>{note.hidden=['jobs','finance'].includes(stage)||setupConfirmed;});
      $('eventStageCaption').textContent = stage==='completed' ? 'completed delegates' : 'delegates for processing';
      filter();
      if(stage==='finance') refreshFinance();
    }));
    const view=$('eventAdminView');
    if(view) {
      try {const saved=localStorage.getItem('eventAdminView');if(['all','payment','print','release'].includes(saved)) view.value=saved;} catch {}
      shell.dataset.mode=view.value;
      view.addEventListener('change',()=>{shell.dataset.mode=view.value;try{localStorage.setItem('eventAdminView',view.value);}catch{}filter();});
    }
    filter();
    $('eventSearch').addEventListener('input',filter);
    $('eventFilterArea').addEventListener('change',()=>{updateChurchChoices(true);filter();});
    churchFilter?.addEventListener('change',filter);
    $('eventSort').addEventListener('change',filter);
    const detailsDialog = $('eventDelegateDialog');
    detailsDialog?.querySelector('[data-close-dialog]').addEventListener('click',()=>detailsDialog.close());
    let detailGeneration = 0;
    tbody.addEventListener('click',async event=>{
      const button=event.target.closest('button'),row=button?.closest('[data-attendee-row]');
      if(!button || !row || !admin || row.dataset.busy) return;
      if(button.matches('.event-status')) {
        const enabled=row.dataset.paid==='1';
        row.dataset.busy='1';
        try {
          if(enabled && !await confirmStatus('Change this attendee back to not paid?')) return;
          button.disabled=true;error('eventGlobalError','');
          const result=await post(row.dataset.statusUrl,formData({field:'paid',value:enabled?0:1,confirm:enabled?'yes':'',revision:row.dataset.revision}));
          row.dataset.revision=result.revision;row.dataset.paid=enabled?'0':'1';button.dataset.value=row.dataset.paid;
          button.classList.toggle('on',!enabled);button.setAttribute('aria-pressed',String(!enabled));button.textContent=enabled?'Payment':'\u2713 Paid';filter();
        } catch(failure) {error('eventGlobalError',failure.message);}
        finally {button.disabled=false;delete row.dataset.busy;refreshProgress();}
      } else if(button.matches('.event-delete-attendee')) {
        row.dataset.busy='1';
        try {
          if(!await confirmStatus('Delete '+row.dataset.name+'? This removes the local registration immediately. Backup Data will remove its Google Sheets row and Google Drive IDs.',{title:'Delete registration?',button:'Yes, delete registration',danger:true})) return;
          button.disabled=true;error('eventGlobalError','');
          const result=await post(row.dataset.deleteUrl,formData({confirm:'yes',revision:row.dataset.revision}));
          rows.splice(rows.indexOf(row),1);row.remove();filter();pendingDeletions(result.pending_deletions);
          if($('eventLiveCount')) $('eventLiveCount').textContent=rows.length;
        } catch(failure) {error('eventGlobalError',failure.message);}
        finally {button.disabled=false;delete row.dataset.busy;refreshProgress();}
      } else if(button.matches('.event-delegate-details')) {
        const current=++detailGeneration,content=$('eventDelegateContent');
        content.textContent='Loading delegate details...';detailsDialog.showModal();
        try {
          const response=await fetch(button.dataset.url,{credentials:'same-origin',cache:'no-store'});
          if(!response.ok || !(response.headers.get('Content-Type')||'').includes('application/json')) throw new Error('Unlock Admin again to view delegate details.');
          const data=await response.json();if(current!==detailGeneration) return;content.replaceChildren();
        const dl = document.createElement('dl'); dl.className='event-details-grid';
        const labels={number:'Attendee number',name:'Full name',birthday:'Birthday',contact:'Contact number',area:'Area',church:'Church',address:'Church address',pastor:'Pastor',created_at:'Registration created',paid:'Paid',physical_printed:'Physical ID printed',released:'Released'};
        Object.entries(labels).forEach(([key,label])=>{
          const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=label;
          dd.textContent=['paid','physical_printed','released'].includes(key)?(data.delegate[key]?'Yes':'No'):(data.delegate[key]||'Not supplied');dl.append(dt,dd);
        }); content.append(dl);
        const heading=document.createElement('h3');heading.textContent='Meal records';content.append(heading);
        if (!data.meals.length) {const p=document.createElement('p');p.textContent='No meal records have been synced for this delegate.';content.append(p);}
        data.meals.forEach(meal=>{
          const p=document.createElement('p');p.className='event-meal-record';
          p.textContent=[meal.meal_name||meal.claim_id,meal.service_date,meal.served_at,'Scanner: '+meal.scanner_id,meal.status.replaceAll('_',' ')].join(' · ');content.append(p);
        });
        if (data.audit.length) {const h=document.createElement('h3');h.textContent='Corrections and disputes';content.append(h);}
        data.audit.forEach(record=>{const p=document.createElement('p');p.textContent=record.occurred_at+' · '+record.action+' · '+record.reason;content.append(p);});

        } catch(failure) {if(current===detailGeneration) content.textContent=failure.message;}
      }
    });
  }
  $('eventAdminSelect')?.addEventListener('change',event => window.location.assign(event.target.value));
  let backupRunning = false;
  const settingsDialog = $('eventSettingsDialog');
  if (settingsDialog) {
    $('eventSettingsButton').addEventListener('click',() => settingsDialog.showModal());
    $('eventSettingsClose').addEventListener('click',() => { if (!backupRunning) settingsDialog.close(); });
    settingsDialog.addEventListener('cancel',event => { if (backupRunning) event.preventDefault(); });
    settingsDialog.addEventListener('close',() => refreshProgress());
  }
  const cleanupDialog = $('eventCleanupDialog');
  if (cleanupDialog) {
    let cleanupBusy = false, cleanupRecords = new Map();
    async function loadCleanup() {
      const response = await fetch(cleanupDialog.dataset.listUrl,{credentials:'same-origin',cache:'no-store'});
      if (!response.ok) throw new Error('Could not load deleted registrations. Unlock Admin again and retry.');
      const data = await response.json();
      cleanupRecords = new Map(data.records.map(record => [record.key,record]));
      pendingDeletions(data.pending_deletions);
      const list = $('eventCleanupList');
      list.replaceChildren();
      $('eventCleanupEmpty').hidden = !!data.records.length;
      data.records.forEach(record => {
        const card = document.createElement('article');card.className='event-cleanup-record';card.dataset.key=record.key;
        const title=document.createElement('h3');title.textContent=record.name;card.append(title);
        const meta=document.createElement('p');meta.className='event-help';
        meta.textContent=[record.number?'#'+record.number:'Unfinished registration',record.area?'Area '+record.area:'',record.church,record.event_name+' (event '+record.event_id+')'].filter(Boolean).join(' · ');card.append(meta);
        if(record.deleted_at) {const date=document.createElement('p');date.className='event-help';date.textContent='Deleted '+new Date(record.deleted_at).toLocaleString();card.append(date);}
        if(record.error) {const detail=document.createElement('details'),summary=document.createElement('summary'),message=document.createElement('p');summary.textContent='Last backup error';message.textContent=record.error;detail.append(summary,message);card.append(detail);}
        const actions=document.createElement('div');actions.className='event-actions';
        for(const [action,label] of [['retry','Retry Google cleanup'],['forget','Delete local record']]) {
          const button=document.createElement('button');button.type='button';button.dataset.cleanupAction=action;button.className='event-btn '+(action==='forget'?'danger':'secondary');button.textContent=label;actions.append(button);
        }
        card.append(actions);list.append(card);
      });
    }
    $('eventPendingReview').addEventListener('click',async () => {
      if(backupRunning || cleanupBusy) return;
      cleanupDialog.showModal();error('eventCleanupError','');$('eventCleanupStatus').textContent='Loading deleted registrations…';
      try {await loadCleanup();$('eventCleanupStatus').textContent='';}
      catch(failure) {error('eventCleanupError',failure.message);}
    });
    $('eventCleanupClose').addEventListener('click',() => {if(!cleanupBusy) cleanupDialog.close();});
    cleanupDialog.addEventListener('cancel',event => {if(cleanupBusy) event.preventDefault();});
    cleanupDialog.addEventListener('click',async event => {
      const button=event.target.closest('[data-cleanup-action]');
      if(!button || cleanupBusy || backupRunning) return;
      const record=cleanupRecords.get(button.closest('[data-key]').dataset.key);
      if(!record) return;
      cleanupBusy=true;error('eventCleanupError','');
      $('eventCleanupList').querySelectorAll('button').forEach(item=>item.disabled=true);
      try {
        if(button.dataset.cleanupAction==='forget') {
          const accepted=await confirmStatus('Delete the local cleanup record for '+record.name+'? This stops retries for this item. It does not change anything in Google Sheets or Drive.',{title:'Delete local cleanup record?',button:'Yes, delete local record',danger:true});
          if(!accepted) return;
          const result=await post(record.forget_url,formData({confirm:'yes',revision:record.revision}));pendingDeletions(result.pending_deletions);
          $('eventCleanupStatus').textContent='Local cleanup record deleted. Google files were not changed.';
        } else {
          $('eventCleanupStatus').textContent='Retrying Google cleanup for '+record.name+'…';
          const result=await post(record.retry_url);pendingDeletions(result.pending_deletions);
          $('eventCleanupStatus').textContent='Google cleanup confirmed for '+record.name+'.';
        }
        await loadCleanup();
      } catch(failure) {
        $('eventCleanupStatus').textContent='';error('eventCleanupError',failure.message);
        try {await loadCleanup();} catch(_) {}
      } finally {
        cleanupBusy=false;$('eventCleanupList').querySelectorAll('button').forEach(item=>item.disabled=false);
      }
    });
  }
  const backupButton = $('eventBackupButton');
  backupButton?.addEventListener('click',async () => {
    if (backupRunning) return;
    backupRunning = true;
    backupButton.disabled = true;
    $('eventAdminSelect').disabled = true;
    const progress = $('eventBackupProgress'), status = $('eventBackupStatus');
    progress.hidden = false;
    progress.value = 0;
    let completed = 0, total = 0, removed = 0, changed = 0, failed = 0, firstError = '', mealError = '';
    try {
      status.textContent = 'Preparing local registrations…';
      const queue = await post(backupButton.dataset.url,formData({event_id:backupButton.dataset.event}));
      total = queue.keys.length;
      const activeKeys = new Set(rows.map(row => row.dataset.key));
      const keys = queue.keys.filter(key => activeKeys.has(key)).concat(queue.keys.filter(key => !activeKeys.has(key)));
      for (const [index,key] of keys.entries()) {
        status.textContent = 'Processing registration '+(index+1)+' of '+total+' · '+(completed-removed)+' backed up'+(failed?' · '+failed+' need retry':'')+'…';
        try {
          const result = await post(backupButton.dataset.url+'/'+encodeURIComponent(key));
          completed++;
          if (result.removed) removed++;
          if (!result.clean) changed++;
          pendingDeletions(result.pending_deletions);
        } catch (failure) {
          failed++;
          if (!firstError) firstError = failure.message;
        }
        progress.value = Math.floor((index+1)/total*100);
      }
      if (backupButton.dataset.event && backupButton.dataset.mealUrl) {
        status.textContent = 'Backing up synced meal and audit records…';
        try { await post(backupButton.dataset.mealUrl,formData({event_id:backupButton.dataset.event})); }
        catch (failure) { mealError = failure.message; }
      }
      progress.value = 100;
      status.textContent = (completed-removed)+' registration'+(completed-removed===1?'':'s')+' backed up.'+(completed>removed?' Printable IDs saved to Google Drive; details saved to Google Sheets.':'')+(removed?' '+removed+' deleted registration'+(removed===1?'':'s')+' cleaned up.':'')+(failed?' '+failed+' record'+(failed===1?'':'s')+' could not be confirmed and remain queued for retry. '+firstError:'')+(changed?' '+changed+' changed during backup. Click Backup Data again to save the latest changes.':'')+(mealError?' Meal/audit backup needs retry: '+mealError:'');
    } catch (failure) { status.textContent = 'Backup could not be prepared. '+failure.message; }
    finally { backupRunning = false; backupButton.disabled = !rows.length && !Number($('eventPendingDeletionCount').textContent) && backupButton.dataset.hasMeals!=='1'; $('eventAdminSelect').disabled = false; refreshProgress(); }
  });
  $('eventDeleteEventButton')?.addEventListener('click',async event => {
    if (backupRunning) { error('eventGlobalError','Wait for the Google submission to finish before deleting this event.'); return; }
    const button = event.currentTarget;
    const confirmation = await confirmStatus('Delete '+button.dataset.name+' and all its registrations? Registration will close, its QR codes will stop working, and Google row removal will be queued. Enter the event admin password to confirm.',
      {title:'Delete event?',button:'Yes, delete event',danger:true,password:true});
    if (!confirmation.accepted) return;
    button.disabled = true;
    try {
      const data = formData({confirm:'yes',updated_at:button.dataset.updated,password:confirmation.password});
      confirmation.password = '';
      const result = await post(button.dataset.url,data);
      window.location.assign(result.redirect);
    } catch (failure) { error('eventGlobalError',failure.message); button.disabled = false; }
  });
  window.addEventListener('beforeunload',event => { if (backupRunning) { event.preventDefault(); event.returnValue = ''; } });

  const configForm = $('eventConfigForm');
  if (configForm) {
    const dialog = $('eventCreateDialog');
    let busy = false, previewURL = null;
    function openConfig(editing) {
      if (backupRunning) return;
      configForm.reset();
      const config = editing ? JSON.parse($('eventSelectedConfig').textContent) : null;
      configForm.elements.event_id.value = config?.id || '';
      for (const field of ['kind','start_date','end_date','theme','scripture']) if (config) configForm.elements[field].value = config[field];
      const keepTemplate = !!config?.background && ['harvest_2026','ready_made'].includes(config.id_design);
      configForm.elements.background.required = !keepTemplate;
      $('eventKeepTemplateNote').hidden = !keepTemplate;
      configForm.elements.end_date.min = config?.start_date || '';
      $('eventDialogTitle').textContent = editing?'Edit Event':'Create Event';
      $('eventConfigSave').textContent = editing?'Save event':'Create Event';
      if (previewURL) { URL.revokeObjectURL(previewURL); previewURL = null; }
      $('eventConfigPreview').hidden = !keepTemplate;
      if (keepTemplate) $('eventConfigPreview').src = '/event-registration/background/' + config.id + '.png?v=' + encodeURIComponent(config.updated_at);
      $('eventPreviewHint').textContent = keepTemplate ? 'Current template. Preview ID adds a sample attendee.' : 'Choose your template picture, then preview the ID with a sample attendee.';
      error('eventConfigError','');
      dialog.showModal();
    }
    $('eventCreateButton').addEventListener('click',() => openConfig(false));
    $('eventEditButton')?.addEventListener('click',() => openConfig(true));
    dialog.querySelectorAll('[data-close-dialog]').forEach(button => button.addEventListener('click',() => { if (!busy) dialog.close(); }));
    dialog.addEventListener('cancel',event => { if (busy) event.preventDefault(); });
    configForm.elements.start_date.addEventListener('change',() => { configForm.elements.end_date.min = configForm.elements.start_date.value; });
    configForm.elements.background.addEventListener('change',() => {
      const picture = configForm.elements.background.files[0];
      if (!picture) return;
      if (previewURL) URL.revokeObjectURL(previewURL);
      previewURL = URL.createObjectURL(picture);
      $('eventConfigPreview').src = previewURL;
      $('eventConfigPreview').hidden = false;
      $('eventPreviewHint').textContent = 'Uploaded template. Preview ID adds the photo, name, area, church and QR.';
    });
    async function sendConfig(preview) {
      if (busy || !configForm.reportValidity()) return;
      busy = true;
      $('eventPreviewButton').disabled = $('eventConfigSave').disabled = true;
      error('eventConfigError','');
      try {
        const data = new FormData(configForm);
        if (preview) {
          const response = await fetch(configForm.dataset.previewUrl,{method:'POST',body:data,credentials:'same-origin',headers:{'X-CSRF-Token':csrf}});
          if (!response.ok || !(response.headers.get('Content-Type') || '').includes('image/png')) {
            const result = (response.headers.get('Content-Type') || '').includes('application/json') ? await response.json() : {};
            throw new Error(result.error || 'Preview could not load. Reload Admin and retry.');
          }
          const blob = await response.blob();
          if (previewURL) URL.revokeObjectURL(previewURL);
          previewURL = URL.createObjectURL(blob);
          $('eventConfigPreview').src = previewURL;
          $('eventConfigPreview').hidden = false;
          $('eventPreviewHint').textContent = 'Sample attendee. The actual ID uses the captured portrait and attendee details.';
        } else { const result = await post(configForm.action,data); window.location.assign(result.redirect); }
      } catch (failure) { error('eventConfigError',failure.message); }
      finally { busy = false; $('eventPreviewButton').disabled = $('eventConfigSave').disabled = false; }
    }
    $('eventPreviewButton').addEventListener('click',() => sendConfig(true));
    configForm.addEventListener('submit',event => { event.preventDefault(); sendConfig(false); });
    window.addEventListener('pagehide',() => { if (previewURL) URL.revokeObjectURL(previewURL); });
  }

  const printResults = $('eventPrintResultsDialog');
  const visiblePrintRows = () => rows.filter(row => !row.hidden && row.dataset.printed !== '1');
  let beginPrint = async () => {}, rememberPrinterSetup = () => {};
  if ($('eventPrintJobsPanel')) {
    const selects=[...document.querySelectorAll('[data-printer-select]')],list=$('eventPrintJobsList'),jobStatus=$('eventPrintJobsStatus');
    const printerKey='eventSelectedPrinter.v1',setupKey='eventPrinterFirstPrintConfirmed.v1';
    let printer='',jobs=[],pollTimer,stopped=false,loadingJobs=false,lastSubmitted='',jobsGeneration=0;
    const busyJobs=new Set(),checked=new Map(),opened=new Map();
    try {printer=localStorage.getItem(printerKey)||'';} catch(_) {}
    function setupHint() {
      let confirmed=false;try{confirmed=localStorage.getItem(setupKey)==='1';}catch(_){}
      document.querySelectorAll('[data-printer-first-use]').forEach(node=>node.hidden=confirmed||$('eventPrintJobsTab')?.classList.contains('active'));
      if($('eventPrinterSetupStatus')) $('eventPrinterSetupStatus').textContent=confirmed?'A successful physical print has been confirmed.':'Confirm a successful physical print in Print jobs to finish setup.';
      if($('eventPrinterSetupBadge')) {$('eventPrinterSetupBadge').textContent=confirmed?'Print confirmed':'Setup pending';$('eventPrinterSetupBadge').classList.toggle('is-confirmed',confirmed);}
    }
    rememberPrinterSetup=()=>{try{localStorage.setItem(setupKey,'1');}catch(_){}setupHint();};
    setupHint();
    $('eventPrinterSetupReset')?.addEventListener('click',()=>{try{localStorage.removeItem(setupKey);}catch(_){}setupHint();});
    const printMessage=text=>{const node=$('eventPrintJobStatus')||$('eventPrintStatus');if(node)node.textContent=text;};
    async function get(url) {
      const response=await fetch(url,{credentials:'same-origin',cache:'no-store',headers:{'X-CSRF-Token':csrf},signal:AbortSignal.timeout(10000)});
      if(!response.ok)throw Error('Could not read printer or job status. Refresh to try again.');
      const result=await response.json();if(!result.ok)throw Error(result.error||'Printer check failed.');return result;
    }
    syncPrintSelection=()=>{
      const available=new Set(rows.filter(row=>row.dataset.printed!=='1').map(row=>row.dataset.key));
      for(const key of printSelection)if(!available.has(key))printSelection.delete(key);
      const visible=visiblePrintRows(),selected=visible.filter(row=>printSelection.has(row.dataset.key));
      document.querySelectorAll('.event-print-select').forEach(input=>{input.checked=printSelection.has(input.value);input.disabled=printBusy||input.closest('[data-attendee-row]')?.dataset.printed==='1';});
      const all=$('eventPrintSelectAll');if(all){all.checked=!!visible.length&&selected.length===visible.length;all.indeterminate=!!selected.length&&selected.length<visible.length;all.disabled=printBusy||!visible.length;}
      if($('eventPrintSelected')){$('eventPrintSelected').disabled=printBusy||!printer||!selected.length;$('eventPrintSelectionCount').textContent=selected.length+' ID'+(selected.length===1?'':'s')+' selected';}
      if($('eventPrinterDialog')){$('eventPrinterDialog').disabled=printBusy||!printer||!selected.length;$('eventPrinterSelectionHint').textContent=selected.length+' IDs selected. Configure paper and quality before sending.';}
      if($('eventPrintNow'))$('eventPrintNow').disabled=printBusy||!printer||!$('eventPrintable').complete||!$('eventPrintable').naturalWidth;
      if($('eventPrintComplete'))$('eventPrintComplete').disabled=printBusy;
    };
    selects.forEach(select=>select.addEventListener('change',()=>{printer=select.value;selects.forEach(other=>other.value=printer);try{localStorage.setItem(printerKey,printer);}catch(_){}syncPrintSelection();}));
    async function loadPrinters() {
      try {
        const result=await get('/event-registration/admin/printers');
        if(!result.native)throw Error('Windows printer selection is available in the desktop software.');
        const printers=result.printers;
        if(!printers.some(item=>item.Name===printer))printer=(printers.find(item=>item.Default)||printers[0])?.Name||'';
        selects.forEach(select=>{select.replaceChildren(new Option(printers.length?'Choose printer':'No installed printers',''),...printers.map(item=>new Option(item.Name+(item.WorkOffline?' (offline)':''),item.Name)));select.value=printer;});
        jobStatus.textContent=printers.length?'':'Install or connect a printer, then refresh printers.';
      }catch(failure){jobStatus.textContent=failure.message;selects.forEach(select=>select.replaceChildren(new Option('Printers unavailable','')));printer='';}
      syncPrintSelection();
    }
    function node(tag,text,className=''){const element=document.createElement(tag);element.textContent=text;element.className=className;return element;}
    const states={preparing:'Preparing / printer settings open',awaiting_confirmation:'Awaiting physical print confirmation',completed:'Physical prints confirmed',cancelled:'Cancelled',failed:'Submission not confirmed',interrupted:'Interrupted — check printer'};
    function renderJobs() {
      list.replaceChildren();
      const visibleJobs=jobs.filter(job=>job.items.some(item=>!item.confirmed));
      if($('eventPrintJobsCount'))$('eventPrintJobsCount').textContent=visibleJobs.length;
      if(!visibleJobs.length){list.append(node('p','No pending print jobs. Select IDs and choose Print selected.','event-help'));return;}
      const groups=new Map();visibleJobs.forEach(job=>{if(!groups.has(job.printer))groups.set(job.printer,[]);groups.get(job.printer).push(job);});
      for(const [name,group] of groups){
        const section=node('section','','event-printer-group');section.append(node('h3',name));
        for(const job of group){
          const detail=document.createElement('details');detail.className='event-print-job';detail.dataset.jobKey=job.key;
          detail.open=opened.has(job.key)?opened.get(job.key):job.state!=='completed';
          detail.addEventListener('toggle',()=>opened.set(job.key,detail.open));
          const pending=job.items.filter(item=>!item.confirmed);
          detail.append(node('summary','Job '+job.key.slice(0,8)+' · '+pending.length+' ID'+(pending.length===1?'':'s')+' remaining · '+(states[job.state]||job.state)));
          detail.append(node('p',new Date(job.created_at).toLocaleString()+(job.parent_key?' · Retry of '+job.parent_key.slice(0,8):''),'event-help'),node('p',job.message,'event-help'));
          const canConfirm=['awaiting_confirmation','failed','interrupted'].includes(job.state),selected=checked.get(job.key)||new Set();checked.set(job.key,selected);
          const pendingKeys=new Set(pending.map(item=>item.key));
          for(const key of selected)if(!pendingKeys.has(key))selected.delete(key);
          for(const item of pending){
            const label=node('label','','event-print-result'),input=document.createElement('input');input.type='checkbox';input.value=item.key;
            input.checked=selected.has(item.key);input.disabled=!canConfirm||busyJobs.has(job.key);
            input.addEventListener('change',()=>{input.checked?selected.add(item.key):selected.delete(item.key);save.disabled=!canConfirm||busyJobs.has(job.key)||!selected.size;});
            const text=node('span','');text.append(node('strong','#'+item.number+' · '+item.name),node('small','Area '+item.area+' · '+item.church),node('small','Confirm only after this physical ID prints successfully.'));
            label.append(input,text);detail.append(label);
          }
          const actions=node('div','','event-actions');
          const save=node('button','Mark selected as printed','event-btn');save.type='button';save.disabled=!canConfirm||busyJobs.has(job.key)||!selected.size;
          save.addEventListener('click',()=>saveJob(job));actions.append(save);
          const remaining=job.items.filter(item=>!item.confirmed).length;
          if(remaining&&job.state!=='preparing'){
            const retry=node('button','Reprint remaining IDs ('+remaining+')','event-btn secondary');retry.type='button';retry.disabled=busyJobs.has(job.key)||printBusy;
            retry.addEventListener('click',async()=>{
              if(!printer){jobStatus.textContent='Choose a printer for the retry first.';return;}
              if(selected.size&&canConfirm&&!await saveJob(job))return;
              const current=jobs.find(item=>item.key===job.key);const keys=current.items.filter(item=>!item.confirmed).map(item=>item.key);
              if(keys.length)beginPrint(keys,job.key);
            });actions.append(retry);
          }
          const cancel=node('button','Cancel print','event-btn danger');cancel.type='button';cancel.dataset.cancelPrint=job.key;
          cancel.disabled=busyJobs.has(job.key)||job.state==='preparing';
          cancel.title=job.state==='preparing'?'Finish or cancel the open printer settings dialog first.':'Remove this entire batch from Print jobs. Attendee records and saved confirmations are kept.';
          cancel.addEventListener('click',()=>cancelJob(job));actions.append(cancel);
          detail.append(actions);section.append(detail);
        }
        list.append(section);
      }
    }
    async function loadJobs() {
      if(loadingJobs||stopped)return;loadingJobs=true;
      const generation=jobsGeneration;
      try {
        const result=await get('/event-registration/admin/print/jobs?event_id='+encodeURIComponent(shell.dataset.eventId));
        if(generation!==jobsGeneration)return;
        jobs=result.jobs;renderJobs();
        const submitted=jobs.find(job=>job.key===lastSubmitted);
        if(submitted&&submitted.state!=='preparing'){
          printMessage(submitted.state==='awaiting_confirmation'?'Batch sent to '+submitted.printer+'. Confirm physical prints in Print jobs.':submitted.message);
          lastSubmitted='';
        }
      }
      catch(failure){jobStatus.textContent=failure.message;}
      finally{loadingJobs=false;scheduleJobs();}
    }
    function scheduleJobs(){clearTimeout(pollTimer);if(!stopped&&jobs.some(job=>job.state==='preparing'))pollTimer=setTimeout(loadJobs,800);}
    async function cancelJob(job) {
      if(busyJobs.has(job.key))return;
      busyJobs.add(job.key);renderJobs();
      try {
        await post('/event-registration/admin/print/jobs/'+job.key+'/cancel',formData({confirm:'yes'}));
        jobsGeneration++;
        jobs=jobs.filter(item=>item.key!==job.key);checked.delete(job.key);opened.delete(job.key);
        if(lastSubmitted===job.key)lastSubmitted='';
        jobStatus.textContent='Print job removed. Attendee records and saved physical print confirmations are kept. Already submitted pages may still print.';
        renderJobs();await loadJobs();
      }catch(failure){jobStatus.textContent=failure.message;}
      finally{busyJobs.delete(job.key);renderJobs();}
    }
    async function saveJob(job) {
      const selected=checked.get(job.key);if(!selected?.size){jobStatus.textContent='Check the IDs that physically printed first.';return false;}
      busyJobs.add(job.key);renderJobs();
      try {
        const data=formData({physical_confirmed:'yes'});selected.forEach(key=>data.append('keys',key));
        const result=await post('/event-registration/admin/print/jobs/'+job.key+'/confirm',data);
        jobsGeneration++;
        Object.assign(job,{items:result.items,state:result.state});
        selected.clear();jobStatus.textContent=result.errors.length?result.errors.join('\n'):'Physical print confirmations saved.';
        await loadJobs();if(jobs.find(item=>item.key===job.key)?.items.some(item=>item.confirmed))rememberPrinterSetup();await refreshProgress();return !result.errors.length;
      }catch(failure){jobStatus.textContent=failure.message;return false;}
      finally{busyJobs.delete(job.key);renderJobs();}
    }
    beginPrint=async(keys,parent='')=>{
      if(printBusy||!keys.length)return;
      if(!printer){jobStatus.textContent='Choose a printer first.';return;}
      printBusy=true;syncPrintSelection();printMessage('Preparing IDs and opening printer settings…');
      try {
        const key=crypto.randomUUID().replaceAll('-','');
        const data=formData({event_id:shell.dataset.eventId,native:'yes',printer,job_key:key,parent_key:parent});keys.forEach(key=>data.append('keys',key));
        await post(shell.dataset.printPrepareUrl,data);keys.forEach(key=>printSelection.delete(key));
        lastSubmitted=key;
        printMessage('Printer settings are opening. After choosing Print, review the batch in Print jobs.');await loadJobs();
      }catch(failure){printMessage(failure.message);}
      finally{printBusy=false;syncPrintSelection();renderJobs();}
    };
    $('eventPrintSelectAll')?.addEventListener('change',event=>{visiblePrintRows().forEach(row=>event.target.checked?printSelection.add(row.dataset.key):printSelection.delete(row.dataset.key));syncPrintSelection();});
    $('eventAttendeeRows')?.addEventListener('change',event=>{if(event.target.matches('.event-print-select')){event.target.checked?printSelection.add(event.target.value):printSelection.delete(event.target.value);syncPrintSelection();}});
    const selectedKeys=()=>visiblePrintRows().filter(row=>printSelection.has(row.dataset.key)).map(row=>row.dataset.key);
    $('eventPrintSelected')?.addEventListener('click',()=>beginPrint(selectedKeys()));
    $('eventPrinterDialog')?.addEventListener('click',()=>{settingsDialog.close();beginPrint(selectedKeys());});
    $('eventAttendeeRows')?.addEventListener('click',event=>{const link=event.target.closest('.event-print-link');if(!link||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;event.preventDefault();beginPrint([link.closest('[data-attendee-row]').dataset.key]);});
    $('eventRefreshPrinters')?.addEventListener('click',loadPrinters);$('eventRefreshPrintJobs').addEventListener('click',loadJobs);
    $('eventPrintJobsTab')?.addEventListener('click',loadJobs);
    window.addEventListener('pagehide',()=>{stopped=true;clearTimeout(pollTimer);});
    window.addEventListener('pageshow',()=>{stopped=false;loadJobs();});
    loadPrinters();loadJobs();
  }
  if (printResults) {
    let printItems = [], printFrame = null, savingPrintResults = false, retryingPrint = false;
    const resultList=$('eventPrintResultsList'), resultSave=$('eventPrintResultsSave');
    const resultRetry=$('eventPrintResultsRetry');
    const printerSetupKey='eventPrinterFirstPrintConfirmed.v1';
    function showPrinterSetupHint() {
      let confirmed=false;
      try {confirmed=localStorage.getItem(printerSetupKey)==='1';} catch(_) {}
      document.querySelectorAll('[data-printer-first-use]').forEach(note=>note.hidden=confirmed);
      if($('eventPrinterSetupStatus')) $('eventPrinterSetupStatus').textContent=confirmed
        ? 'A successful print is confirmed in this browser. You can adjust settings on any print.'
        : 'Confirm a successful physical print to finish setup. Failed or cancelled attempts stay pending.';
      if($('eventPrinterSetupBadge')) {
        $('eventPrinterSetupBadge').textContent=confirmed?'Print confirmed':'Setup pending';
        $('eventPrinterSetupBadge').classList.toggle('is-confirmed',confirmed);
      }
    }
    rememberPrinterSetup = () => {
      // This remembers only that a real print was confirmed. Printer settings
      // belong to the browser/driver; the app never fabricates or saves them.
      try {localStorage.setItem(printerSetupKey,'1');} catch(_) {}
      showPrinterSetupHint();
    };
    showPrinterSetupHint();
    window.addEventListener('storage',event=>{if(event.key===printerSetupKey || event.key===null) showPrinterSetupHint();});
    $('eventPrinterSetupReset')?.addEventListener('click',()=>{
      try {localStorage.removeItem(printerSetupKey);} catch(_) {}
      showPrinterSetupHint();
    });
    const printMessage = message => { const target=$('eventPrintJobStatus') || $('eventPrintStatus'); if(target) target.textContent=message; };
    syncPrintSelection = () => {
      // Bulk selection excludes confirmed physical prints; the row Print link still allows a deliberate reprint.
      const available=new Set(rows.filter(row=>row.dataset.printed!=='1').map(row=>row.dataset.key));
      for(const key of printSelection) if(!available.has(key)) printSelection.delete(key);
      const visible=visiblePrintRows(), selected=visible.filter(row=>printSelection.has(row.dataset.key));
      document.querySelectorAll('.event-print-select').forEach(input=>{input.checked=printSelection.has(input.value);input.disabled=printBusy || input.closest('[data-attendee-row]')?.dataset.printed==='1';});
      if($('eventPrintSelectAll')) { $('eventPrintSelectAll').checked=!!visible.length && selected.length===visible.length; $('eventPrintSelectAll').indeterminate=!!selected.length && selected.length<visible.length; $('eventPrintSelectAll').disabled=printBusy || !visible.length; }
      if($('eventPrintSelected')) { $('eventPrintSelected').disabled=printBusy || !selected.length; $('eventPrintSelectionCount').textContent=selected.length+' ID'+(selected.length===1?'':'s')+' selected'; }
      if($('eventPrinterDialog')) {
        $('eventPrinterDialog').disabled=printBusy || !selected.length;
        $('eventPrinterSelectionHint').textContent=selected.length
          ? selected.length+' selected ID'+(selected.length===1?'':'s')+' ready to print.'
          : 'Select IDs in the attendee list to enable printing.';
      }
      if($('eventPrintNow')) $('eventPrintNow').disabled=printBusy || !$('eventPrintable').complete || !$('eventPrintable').naturalWidth;
      if($('eventPrintComplete')) $('eventPrintComplete').disabled=printBusy;
    };
    $('eventPrintSelectAll')?.addEventListener('change',event=>{
      visiblePrintRows().forEach(row=>event.target.checked?printSelection.add(row.dataset.key):printSelection.delete(row.dataset.key));syncPrintSelection();
    });
    $('eventAttendeeRows')?.addEventListener('change',event=>{
      if(!event.target.matches('.event-print-select')) return;
      event.target.checked?printSelection.add(event.target.value):printSelection.delete(event.target.value);syncPrintSelection();
    });
    const remainingPrintKeys = () => [...resultList.querySelectorAll('input:not(:checked):not(:disabled)')].map(input=>input.closest('[data-key]').dataset.key);
    const resultsReady = () => {
      resultSave.disabled=savingPrintResults || !resultList.querySelector('input:checked:not(:disabled)');
      const remaining=remainingPrintKeys().length;
      resultRetry.disabled=savingPrintResults || retryingPrint || !remaining;
      resultRetry.textContent='Reprint remaining IDs'+(remaining?' ('+remaining+')':'');
    };
    resultList.addEventListener('change',resultsReady);
    function showPrintResults(items) {
      printItems=items;resultList.replaceChildren();$('eventPrintResultsStatus').textContent='';
      $('eventPrintResultsDone').textContent='Nothing printed / Close';
      items.forEach(item=>{
        item.confirmed=!!item.physical_printed;
        const label=document.createElement('label');label.className='event-print-result';label.dataset.key=item.key;
        const checkbox=document.createElement('input');checkbox.type='checkbox';checkbox.checked=item.confirmed;checkbox.disabled=item.confirmed;
        const content=document.createElement('span'),name=document.createElement('strong'),details=document.createElement('small'),state=document.createElement('small');
        name.textContent='#'+item.number+' · '+item.name;details.textContent='Area '+item.area+' · '+item.church;state.dataset.printState='';state.textContent=item.confirmed?'Already marked as physically printed.':'Confirm only if this physical ID printed successfully.';
        content.append(name,details,state);label.append(checkbox,content);resultList.append(label);
        if(item.confirmed) printSelection.delete(item.key);
      });
      resultsReady();printResults.showModal();
    }
    beginPrint = async keys => {
      if(printBusy || !keys.length) return;
      printBusy=true;syncPrintSelection();error('eventGlobalError','');printMessage('Preparing '+keys.length+' ID'+(keys.length===1?'':'s')+' at 93 × 141 mm…');
      try {
        const data=formData({event_id:shell.dataset.eventId});keys.forEach(key=>data.append('keys',key));
        const job=await post(shell.dataset.printPrepareUrl,data);
        printFrame=document.createElement('iframe');printFrame.className='event-print-frame';printFrame.setAttribute('aria-hidden','true');printFrame.tabIndex=-1;
        await new Promise((resolve,reject)=>{
          printFrame.onload=async()=>{try{await Promise.all([...printFrame.contentDocument.images].map(img=>img.decode()));resolve();}catch(_){reject(new Error('An ID image could not load. No printing status was changed.'));}};
          printFrame.srcdoc=job.html;document.body.append(printFrame);
        });
        let shown=false;
        const finished=()=>{if(shown)return;shown=true;printMessage('Select the IDs that physically printed successfully.');showPrintResults(job.items);};
        printFrame.contentWindow.addEventListener('afterprint',finished,{once:true});
        printFrame.contentWindow.focus();printFrame.contentWindow.print();
        // print() blocks until its dialog closes; afterprint is the primary path.
        setTimeout(finished,0);
      } catch(failure) {
        printFrame?.remove();printFrame=null;printBusy=false;syncPrintSelection();printMessage('');error('eventGlobalError',failure.message);
      }
    };
    const selectedPrintKeys = () => visiblePrintRows().filter(row=>printSelection.has(row.dataset.key)).map(row=>row.dataset.key);
    $('eventPrintSelected')?.addEventListener('click',()=>beginPrint(selectedPrintKeys()));
    $('eventPrinterDialog')?.addEventListener('click',async()=>{
      const keys=selectedPrintKeys();
      if(printBusy || !keys.length) return;
      // Close settings before opening the print results dialog. Waiting for the
      // close event prevents its refresh from racing with preparation of the job.
      await new Promise(resolve=>{
        settingsDialog.addEventListener('close',resolve,{once:true});
        settingsDialog.close();
      });
      await beginPrint(keys);
    });
    $('eventAttendeeRows')?.addEventListener('click',event=>{
      const link=event.target.closest('.event-print-link');
      if(!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();beginPrint([link.closest('[data-attendee-row]').dataset.key]);
    });
    function closeResults() {if(!savingPrintResults) printResults.close();}
    $('eventPrintResultsClose').addEventListener('click',closeResults);
    $('eventPrintResultsDone').addEventListener('click',closeResults);
    printResults.addEventListener('cancel',event=>{if(savingPrintResults)event.preventDefault();});
    printResults.addEventListener('close',()=>{printFrame?.remove();printFrame=null;printBusy=false;printMessage(printItems.filter(item=>item.confirmed).length+' of '+printItems.length+' IDs marked as physically printed.');syncPrintSelection();refreshProgress();});
    async function savePrintResults() {
      if(savingPrintResults) return false;
      const chosen=[...resultList.querySelectorAll('input:checked:not(:disabled)')];
      if(!chosen.length) return true;
      savingPrintResults=true;let confirmed=0,failed=0;
      $('eventPrintResultsStatus').textContent='Saving physical print confirmations…';
      $('eventPrintResultsClose').disabled=$('eventPrintResultsDone').disabled=true;
      resultList.querySelectorAll('input').forEach(input=>input.disabled=true);resultsReady();
      for(const checkbox of chosen) {
        const label=checkbox.closest('[data-key]'),item=printItems.find(item=>item.key===label.dataset.key),state=label.querySelector('[data-print-state]');
        try {
          const result=await post(item.status_url,formData({field:'physical_printed',value:1,physical_confirmed:'yes',confirm:'yes',revision:item.revision}));
          item.confirmed=true;item.revision=result.revision;confirmed++;printSelection.delete(item.key);state.textContent='Physical printing confirmed.';state.className='';
          const row=rows.find(row=>row.dataset.key===item.key);
          if(row) {row.dataset.printed='1';row.dataset.revision=result.revision;const link=row.querySelector('.event-print-link');link.classList.add('printed');link.textContent='✓ Printed';}
          if($('eventPrintComplete') && document.querySelector('.event-print-card')?.dataset.key===item.key) { $('eventPrintComplete').checked=true;$('eventPrintComplete').dataset.revision=result.revision;$('eventPrintNow').classList.add('printed'); }
        } catch(failure) {
          failed++;checkbox.checked=false;state.textContent=failure.message;state.className='event-print-result-error';
          try {
            const response=await fetch('/event-registration/progress?admin=1&event='+encodeURIComponent(shell.dataset.eventId),{credentials:'same-origin',cache:'no-store'});
            if(response.ok) {const data=await response.json(),current=data.attendees?.find(person=>person.key===item.key);if(current) {item.revision=current.revision;if(current.physical_printed){item.confirmed=true;checkbox.checked=true;state.textContent='Already confirmed as physically printed.';}}else{item.unavailable=true;}}
          } catch(_) {}
        }
      }
      savingPrintResults=false;
      $('eventPrintResultsClose').disabled=$('eventPrintResultsDone').disabled=false;
      resultList.querySelectorAll('input').forEach(input=>{const item=printItems.find(item=>item.key===input.closest('[data-key]').dataset.key);input.disabled=item.confirmed || item.unavailable;});
      $('eventPrintResultsStatus').textContent=confirmed+' ID'+(confirmed===1?'':'s')+' marked as physically printed.'+(failed?' '+failed+' need review; check their messages before retrying.':'');
      if(confirmed) rememberPrinterSetup();
      $('eventPrintResultsDone').textContent='Done / Close';resultsReady();
      return failed===0;
    }
    resultSave.addEventListener('click',async()=>{
      if(await savePrintResults() && printItems.length && printItems.every(item=>item.confirmed)) closeResults();
    });
    resultRetry.addEventListener('click',async()=>{
      if(savingPrintResults || retryingPrint) return;
      const keys=remainingPrintKeys();
      if(!keys.length) return;
      retryingPrint=true;resultsReady();
      try {
        // Keep successful selections before replacing the result list. If a
        // confirmation fails, leave this popup open so no result is lost.
        if(!await savePrintResults()) return;
        await new Promise(resolve=>{
          printResults.addEventListener('close',resolve,{once:true});
          printResults.close();
        });
        await beginPrint(keys);
      } finally {retryingPrint=false;resultsReady();}
    });
    syncPrintSelection();
  }

  const printable = $('eventPrintable');
  if (printable) {
    document.body.classList.add('event-id-print');
    function ready() { $('eventPrintNow').disabled = !printable.complete || !printable.naturalWidth; }
    printable.addEventListener('load',ready);
    printable.addEventListener('error',() => { ready(); error('eventGlobalError','The ID image could not load. Reload before printing.'); });
    ready();
    $('eventPrintNow').addEventListener('click',() => {
      if (!printable.complete || !printable.naturalWidth) return;
      beginPrint([document.querySelector('.event-print-card').dataset.key]);
    });
    $('eventDownloadID').addEventListener('click',async event => {
      event.preventDefault();
      const button = event.currentTarget;
      if (button.dataset.busy) return;
      button.dataset.busy = '1';
      try {
        const response = await fetch(button.href,{credentials:'same-origin'});
        if (!response.ok || !(response.headers.get('Content-Type') || '').includes('image/png')) throw new Error('The download could not be prepared. Reload Admin and retry.');
        const url = URL.createObjectURL(await response.blob()), link = document.createElement('a');
        link.href = url;
        link.download = 'Event-ID.png';
        document.body.append(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url),30000);
        $('eventPrintStatus').textContent = 'Download prepared. Confirm printing only after the physical ID is printed.';
      } catch (failure) { error('eventGlobalError',failure.message); }
      finally { delete button.dataset.busy; }
    });
    const checkbox = $('eventPrintComplete');
    checkbox.addEventListener('change',async () => {
      const value = checkbox.checked;
      checkbox.disabled = true;
      try {
        if (!await confirmStatus(value ? 'Confirm that the physical ID has been printed successfully. A download alone does not qualify.' : 'Clear the physical ID printing confirmation?',{title:'Physical ID printing',button:value?'Yes, physically printed':'Clear confirmation'})) {
          checkbox.checked = !value; return;
        }
        const result = await post(checkbox.dataset.statusUrl,formData({field:'physical_printed',value:value?1:0,physical_confirmed:value?'yes':'',confirm:'yes',revision:checkbox.dataset.revision}));
        checkbox.dataset.revision = result.revision;
        if(value) rememberPrinterSetup();
        $('eventPrintNow').classList.toggle('printed',value);
        $('eventPrintStatus').textContent = value?'Physical ID printing confirmed.':'Physical printing confirmation cleared.';
      } catch (failure) { checkbox.checked = !value; $('eventPrintStatus').textContent = failure.message; }
      finally { checkbox.disabled = false; }
    });
  }

  const releasePanel = $('eventReleasePanel');
  if (releasePanel) {
    const shareButton=$('eventShareID'),releaseButton=$('eventReleaseID'),undo=$('eventUndoRelease');
    let shareFile=null,shareURL=null,shareGeneration=0,sharing=false,releasing=false;
    async function prepareShare() {
      const generation=++shareGeneration;
      shareFile=null;shareButton.disabled=true;
      $('eventShareStatus').textContent='Preparing the ID picture…';
      try {
        const response=await fetch(releasePanel.dataset.shareUrl,{credentials:'same-origin',cache:'no-store'});
        if(!response.ok || !(response.headers.get('Content-Type')||'').includes('image/png')) throw new Error('The ID picture could not load. Press Refresh to retry.');
        const blob=await response.blob();if(generation!==shareGeneration) return;
        const temporary=releasePanel.dataset.printed!=='1';
        shareFile=new File([blob],temporary?'Temporary-Event-ID.png':'Event-ID.png',{type:'image/png'});
        if(shareURL) URL.revokeObjectURL(shareURL);
        shareURL=URL.createObjectURL(blob);$('eventSharedPreview').src=shareURL;
        shareButton.disabled=false;
        $('eventShareStatus').textContent=temporary?'Temporary ID ready to share. Sharing does not release the physical ID.':'ID picture ready to share.';
      } catch(failure) {if(generation===shareGeneration) $('eventShareStatus').textContent=failure.message;}
    }
    function updateRelease(person) {
      const printed=String(person.physical_printed),changed=releasePanel.dataset.printed!==printed;
      Object.assign(releasePanel.dataset,{revision:person.revision,paid:person.paid,printed,released:person.released});
      releaseButton.disabled=releasing || !!person.released || !person.paid || !person.physical_printed;
      releaseButton.classList.toggle('printed',!!person.released);
      releaseButton.textContent=person.released?'✓ Physical ID released':'Release ID';
      undo.hidden=!person.released;undo.disabled=releasing;
      $('eventReleasePaid').textContent='Payment '+(person.paid?'confirmed':'pending');
      $('eventReleasePaid').classList.toggle('success',!!person.paid);
      $('eventReleasePrinted').textContent='Physical print '+(person.physical_printed?'confirmed':'pending');
      $('eventReleasePrinted').classList.toggle('success',!!person.physical_printed);
      shareButton.textContent=person.physical_printed?'Share ID':'Share Temporary ID';
      if(changed || !shareFile && !shareButton.dataset.loading) {
        shareButton.dataset.loading='1';prepareShare().finally(()=>{delete shareButton.dataset.loading;});
      }
    }
    applyProgress=data=>{
      const person=data.attendees?.find(person=>person.key===releasePanel.dataset.key);
      if(person) updateRelease(person);
      else if(data.attendees) {
        shareGeneration++;shareFile=null;shareButton.disabled=releaseButton.disabled=undo.disabled=true;
        $('eventShareStatus').textContent='This attendee was deleted. Return to the attendee list.';
        $('eventSharedPreview').removeAttribute('src');
      }
    };
    async function setRelease(value) {
      if(releasing) return;releasing=true;
      try {
        if(!await confirmStatus(value?'Have you handed the physical ID to this attendee?':'Undo the physical ID release?',{title:value?'Release physical ID':'Undo release',button:value?'Yes, ID handed over':'Undo release'})) return;
        releaseButton.disabled=undo.disabled=true;
        const result=await post(releasePanel.dataset.statusUrl,formData({field:'released',value:value?1:0,confirm:'yes',revision:releasePanel.dataset.revision}));
        releasing=false;
        updateRelease({revision:result.revision,paid:Number(releasePanel.dataset.paid),physical_printed:Number(releasePanel.dataset.printed),released:value?1:0});
      } catch(failure) {error('eventGlobalError',failure.message);}
      finally {releasing=false;undo.disabled=false;releaseButton.disabled=releasePanel.dataset.released==='1' || releasePanel.dataset.paid!=='1' || releasePanel.dataset.printed!=='1';refreshProgress();}
    }
    releaseButton.addEventListener('click',()=>setRelease(true));undo.addEventListener('click',()=>setRelease(false));
    shareButton.addEventListener('click',async()=>{
      if(!shareFile || sharing) return;
      sharing=true;shareButton.disabled=true;
      try {
        const data={title:'Event ID',files:[shareFile]};
        if(navigator.share && (!navigator.canShare || navigator.canShare({files:[shareFile]}))) {
          await navigator.share(data);$('eventShareStatus').textContent='Share menu completed. Physical release status is unchanged.';
        } else {
          const link=document.createElement('a');link.href=shareURL;link.download=shareFile.name;document.body.append(link);link.click();link.remove();
          $('eventShareStatus').textContent='Picture downloaded. Attach it in your messaging app. Physical release status is unchanged.';
        }
      } catch(failure) {$('eventShareStatus').textContent=failure.name==='AbortError'?'Sharing cancelled.':failure.message;}
      finally {sharing=false;shareButton.disabled=!shareFile;}
    });
    updateRelease({revision:Number(releasePanel.dataset.revision),paid:Number(releasePanel.dataset.paid),physical_printed:Number(releasePanel.dataset.printed),released:Number(releasePanel.dataset.released)});
    $('eventRefresh').addEventListener('click',()=>{if(!shareFile) prepareShare();});
    window.addEventListener('pagehide',()=>{shareGeneration++;if(shareURL) URL.revokeObjectURL(shareURL);});
  }

  let liveCursor='',liveBusy=false,liveStopped=false,liveTimer;
  async function refreshProgress() {
    if(!shell.dataset.liveUrl || liveStopped || liveBusy || document.hidden || pendingWrites || backupRunning || printBusy || document.querySelector('dialog[open]') || document.querySelector('[data-attendee-row][data-busy]')) return;
    liveBusy=true;
    const generation=writeGeneration,button=$('eventRefresh'),status=$('eventLiveStatus');
    if(button) button.disabled=true;
    try {
      const url=new URL(shell.dataset.liveUrl,location.href);if(liveCursor) url.searchParams.set('cursor',liveCursor);
      const response=await fetch(url,{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(12000)});
      if(!response.ok) {
        if(response.status===403) {liveStopped=true;throw new Error('Admin access expired. Unlock Admin again to resume updates.');}
        throw new Error('Updates are temporarily unavailable. Retrying automatically.');
      }
      const data=await response.json();
      if(generation!==writeGeneration || pendingWrites || backupRunning || printBusy || document.querySelector('dialog[open]') || document.querySelector('[data-attendee-row][data-busy]')) return;
      if(String(data.event_id??'')!==shell.dataset.eventId) {
        liveStopped=true;error('eventGlobalError','This event has changed or closed. Reload this page to see the current event. Your entered details have not been cleared.');return;
      }
      if(data.changed) {
        applyProgress(data);
        if($('eventLiveCount')) $('eventLiveCount').textContent=data.count;
      }
      liveCursor=data.cursor;
      if(status) status.textContent='Checked '+new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'})+' · Auto updates on';
    } catch(failure) {if(status) status.textContent=liveStopped?failure.message:'Could not check updates. Retrying automatically; you can also press Refresh.';}
    finally {liveBusy=false;if(button) button.disabled=liveStopped;}
  }
  if(shell.dataset.liveUrl) {
    function schedule() {clearTimeout(liveTimer);if(!document.hidden && !liveStopped) liveTimer=setTimeout(async()=>{await refreshProgress();schedule();},7000);}
    $('eventRefresh')?.addEventListener('click',()=>{liveCursor='';refreshProgress();});
    document.addEventListener('visibilitychange',()=>{if(!document.hidden) refreshProgress();schedule();});
    window.addEventListener('focus',()=>refreshProgress());
    window.addEventListener('pagehide',()=>clearTimeout(liveTimer));
    window.addEventListener('pageshow',()=>{refreshProgress();schedule();});
    refreshProgress();schedule();
  }
})();
