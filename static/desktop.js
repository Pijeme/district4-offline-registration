(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  let csrf=document.querySelector('meta[name="desktop-csrf"]').content,state={},page='',stepIndex=0,requestBusy=false,initialized=false,qrVersion='',websitePending=false;
  let networkMode='',networkSwitch=false;
  const networkLabels={'laptop-hotspot':'Laptop hotspot',lan:'LAN',wifi:'All Wi-Fi','phone-hotspot':'Phone hotspot'};
  const networkTips={'laptop-hotspot':'Phones join this laptop’s Wi-Fi. Keep this Wi-Fi connection even if the phone says “No internet”; local registration still works. Use the Wi-Fi QR below after preparing the hotspot.',lan:'Connect the laptop by cable and phones to the same router’s Wi-Fi. Select the laptop LAN adapter. The router does not need internet.',wifi:'Connect the laptop and phones to the same trusted router’s Wi-Fi, then select the laptop Wi-Fi adapter. The router does not need internet. If phones join the laptop directly, choose Laptop hotspot instead.','phone-hotspot':'Turn on a phone’s hotspot, then connect Windows and the other phones to it. Select the laptop Wi-Fi adapter. Test registration on the hotspot phone as well.'};
  const steps=[
    {id:'storage',title:'Local data & server',required:true,description:'The software checks your database and starts the laptop workspace automatically. A phone connection and printer are not required.'},
    {id:'password',title:'Software password',required:true,description:'Protect this laptop workspace with exactly six letters. The same password unlocks Admin on connected phones.'},
    {id:'event',title:'Download website event',required:true,description:'Sign in once with the website event-admin password. Its active event, ID design, directory and registrations are downloaded automatically.'},
    {id:'hotspot',title:'Connect phones to Wi-Fi',description:'All Wi-Fi is recommended: connect the laptop and phones to the same router. LAN and hotspot options remain available. Local registration does not require internet.'},
    {id:'firewall',title:'Allow phone connections',description:'Windows must allow the current app and laptop address. Choose Repair phone connections and approve the Windows prompt. Repair verifies the result before completing this step.'},
    {id:'phone',title:'Prepare & test a phone',description:'Join the selected network, open registration, and allow camera access. Try registration and a photo on one phone. Connection help includes advanced certificate setup if needed.'},
    {id:'backup',title:'Prepare backups',description:'Choose a backup folder, preferably on a separate drive, and create a backup. Use Diagnostics to select a verified backup for restoration.'},
    {id:'printer',title:'Connect printer',description:'Optional until printing is needed. Connect the Epson L1300, install its driver, and test a 93 × 141 mm ID on 100 × 148 mm paper.'},
    {id:'sync',title:'Website synchronization',description:'Optional for local registration. Before exchanging records, deploy the website integration and authorize this laptop. Downloads and uploads run only when you choose them.'}
  ];
  async function post(path,data={}) {
    const response=await fetch('/_desktop/'+path,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify(data)});
    let result;try{result=await response.json();}catch(_){throw Error('This action could not finish. Unlock the software or retry.');}
    if(!response.ok||!result.ok)throw Error(result.error||'This action could not finish.');
    if(result.csrf)csrf=result.csrf;
    return result;
  }
  function message(text,error=false){$('notice').hidden=!text;$('notice').textContent=text;$('notice').classList.toggle('error',error);}
  function el(tag,text,className=''){const node=document.createElement(tag);node.textContent=text;if(className)node.className=className;return node;}
  function button(text,handler){const node=el('button',text);node.addEventListener('click',handler);return node;}
  async function perform(operation){if(requestBusy)return;requestBusy=true;try{await operation();await refresh();}catch(error){message(error.message,true);}finally{requestBusy=false;}}
  const completed=step=>state.setup?.[step.id]?.status==='done'&&!ready(step)?undefined:state.setup?.[step.id]?.status;
  function ready(step){switch(step.id){case 'storage':return !!state.server_ready;case 'password':return !!state.password_ready;case 'event':return !!state.website_cached;case 'hotspot':return !!state.hotspot_ready;case 'firewall':return !!state.firewall_ready;case 'printer':return !!state.printer_ready;case 'sync':return !!state.website_authorized&&!!state.website_cached;case 'backup':return state.setup?.backup?.status==='done';default:return true;}}
  function firstIncomplete(start=0){return steps.findIndex((step,index)=>index>=start&&completed(step)!=='done');}
  function showPage(next){
    if(page!==next)message('');
    page=next;
    if(page==='setup'){const unfinished=firstIncomplete();stepIndex=unfinished<0?0:unfinished;}
    document.querySelectorAll('[data-page]').forEach(node=>node.classList.toggle('active',node.dataset.page===page));
    document.querySelectorAll('main>.page').forEach(node=>node.hidden=true);
    $('adminFrame').hidden=true;
    const titles={admin:'Admin workspace',phones:'Connect your phones',setup:'Guided setup',sync:'Sync & backups',updates:'App updates',diagnostics:'Preparation diagnostics',password:'Software password',website:'Website event setup'};
    $('pageTitle').textContent=titles[page];
    if(page==='admin'||page==='sync'){
      const path=page==='admin'?'/event-registration?tab=admin':'/offline/sync';
      $('adminFrame').hidden=false;
      if($('adminFrame').dataset.path!==path){$('adminFrame').src=path;$('adminFrame').dataset.path=path;}
    }else{
      $(page+'Page').hidden=false;
      if(page==='setup')renderStep();if(page==='phones')renderPhones();if(page==='diagnostics')renderDiagnostics();
      if(page==='website'&&!$('websiteAddress').value)$('websiteAddress').value=state.website_url||'https://iowod4tool.coresite.pro';
    }
  }
  function action(label,name){return button(label,()=>perform(async()=>{const result=await post('action/'+name);if(result.message)message(result.message);else if(name==='firewall')message('Approve the Windows prompt. Phone access will be verified when repair finishes.');}));}
  function renderStep(){
    const step=steps[stepIndex];
    $('stepList').replaceChildren(...steps.map((item,index)=>{const status=completed(item),li=el('li','',status==='done'?'done':index===stepIndex?'current':'');const b=button(`${index+1}. ${item.title}`,()=>{stepIndex=index;renderStep();});b.disabled=status==='done';b.append(el('small',status==='done'?'Done':status==='skipped'?'Skipped - available to finish':item.required?'Required':'Available - can be done later'));li.append(b);return li;}));
    $('stepNecessity').textContent=step.required?'Required before registration':step.id==='backup'?'Recommended · can be done later':'Optional · can be done later';$('stepNecessity').classList.toggle('optional',!step.required);
    $('stepPosition').textContent=`STEP ${stepIndex+1} OF ${steps.length}`;$('stepTitle').textContent=step.title;$('stepDescription').textContent=step.description;
    const detail=$('stepDetail'),actions=$('stepActions');detail.replaceChildren();actions.replaceChildren();
    switch(step.id){
      case 'storage':actions.append(action('Recheck local preparation','retry'));break;
      case 'password':detail.append(el('p',state.password_ready?'Your six-letter password is configured.':'Your existing password still works. Choose a six-letter password to finish this upgrade.'));actions.append(button('Set / change password',()=>showPage('password')));break;
      case 'event':if(state.website_cached){const box=el('div','', 'event-summary');box.append(el('strong',state.event.name),el('span',`${state.event.start_date} to ${state.event.end_date}`));detail.append(box);}else detail.append(el('p','Website sign-in and the first event download are required. Existing offline records are preserved.'));actions.append(button('Sign in & download website event',()=>showPage('website')));break;
      case 'hotspot':detail.append(el('p',state.hotspot_ready?'Local network ready: '+state.ssid:'Phone connection is not ready. You may skip for laptop-only use.'));actions.append(button('Choose phone connection',()=>showPage('phones')),action('Retry saved connection','hotspot'));break;
      case 'firewall':detail.append(el('p',state.firewall_ready?'The local phone firewall rule is verified.':state.firewall_message||'Prepare the selected network first, then repair phone access.'));actions.append(action('Repair phone connections','firewall'),action('Verify firewall','verify-firewall'));break;
      case 'phone':actions.append(button('Show connection QR codes',()=>showPage('phones')));detail.append(el('p','Continue after you have tested the connection and camera on a phone. Advanced certificate setup is available in connection help if needed.'));break;
      case 'backup':actions.append(action('Choose backup folder…','backup-folder'),action('Create a backup now','backup'));break;
      case 'printer':detail.append(el('p',state.printer_ready?'Epson L1300 detected. Test its paper settings before live printing.':'Printer can be connected later. Registration is available without it.'));actions.append(action('Check printer','printer'),button('Open Admin for a manual print test',()=>showPage('admin')));break;
      case 'sync':detail.append(el('p',state.website_authorized?'This laptop has a saved website authorization. All exchange remains manual.':'Website authorization is not configured. Local registration does not require it.'));actions.append(button('Open manual synchronization',()=>showPage('sync')));break;
    }
    $('stepStatus').textContent=state.busy?'A preparation check is running…':step.required&&!ready(step)?'Complete this required step to continue.':completed(step)==='skipped'?'Skipped previously. You can complete it now or keep it for later.':ready(step)?'Ready to continue.':'';
    $('stepBack').disabled=!steps.slice(0,stepIndex).some(item=>completed(item)!=='done');$('stepSkip').hidden=!!step.required;$('stepSkip').disabled=state.busy;
    $('stepContinue').disabled=state.busy||!ready(step);$('stepContinue').textContent=stepIndex===steps.length-1?'Finish setup':'Continue';
    actions.querySelectorAll('button').forEach(b=>b.disabled=state.busy);
  }
  async function finishSetup(){await post('finish-setup');showPage('admin');message('Setup choices saved. Completed steps are disabled; skipped settings remain available in Guided setup.');}
  function goNext(start){const next=firstIncomplete(start);if(next<0){perform(finishSetup);return;}stepIndex=next;if(steps[next].id==='event'&&!state.website_cached)showPage('website');else renderStep();}
  async function advance(status){const index=stepIndex;await perform(async()=>{await post('step',{step:steps[index].id,status});await refresh();const next=firstIncomplete(index+1);if(next<0)await finishSetup();else{stepIndex=next;if(steps[next].id==='event'&&!state.website_cached)showPage('website');else renderStep();}});}
  function renderPhones(){
    if(!networkMode)networkMode=state.network_mode||'wifi';
    const laptop=networkMode==='laptop-hotspot',activeMode=state.network_mode||'wifi';
    const switching=networkSwitch||state.busy;
    document.querySelectorAll('[data-network-mode]').forEach(node=>{node.classList.toggle('primary',node.dataset.networkMode===networkMode);node.setAttribute('aria-pressed',String(node.dataset.networkMode===networkMode));node.disabled=switching;});
    $('networkAdvice').textContent=networkTips[networkMode];$('adapterControls').hidden=laptop;
    const select=$('networkAdapter'),previous=select.value,interfaces=(state.network_interfaces||[]).filter(item=>item.kind===(networkMode==='lan'?'lan':'wifi'));
    const signature=JSON.stringify(interfaces);
    if(select.dataset.signature!==signature){select.replaceChildren(...interfaces.map(item=>new Option(item.InterfaceAlias+' · '+item.IPAddress,item.IPAddress)));select.dataset.signature=signature;if(interfaces.some(item=>item.IPAddress===previous))select.value=previous;else if(interfaces.some(item=>item.IPAddress===state.local_address))select.value=state.local_address;}
    if(activeMode===networkMode&&select.dataset.revision!==state.network_revision&&interfaces.some(item=>item.IPAddress===state.local_address)){select.value=state.local_address;select.dataset.revision=state.network_revision;}
    select.disabled=switching;$('connectNetwork').disabled=switching;
    $('phonesPage').querySelectorAll('[data-action]').forEach(node=>node.disabled=switching);
    const matching=activeMode===networkMode&&(laptop||select.value===state.local_address),showCodes=state.phone_ready&&matching&&!switching;
    $('networkStatus').textContent=switching?'Preparing '+networkLabels[networkMode]+' connection…':showCodes?`${networkLabels[activeMode]} · ${state.local_address} · ${state.firewall_ready?'Firewall verified':'Repair phone connections before using these codes'}`:state.error||'No registration codes for '+networkLabels[networkMode]+'. Check the laptop connection and retry.';
    $('phoneAccessWarning').hidden=!state.phone_ready||state.firewall_ready||switching||!matching;
    $('phoneAccessWarning').textContent=state.firewall_message||'Phone access is not verified. Choose Repair phone connections and approve the Windows prompt. A rule for an older app or laptop address will not allow this connection.';
    $('phoneUnavailable').hidden=showCodes||switching;$('phoneCodes').hidden=!showCodes;
    const activeLaptop=activeMode==='laptop-hotspot',hasWifi=showCodes&&state.wifi_qr_available;
    $('wifiCode').hidden=!hasWifi;$('joinNetworkHelp').hidden=hasWifi;
    $('joinNetworkTitle').textContent=activeLaptop?'1 · Join laptop hotspot':activeMode==='lan'?'1 · Join the router’s Wi-Fi':'1 · Join the laptop’s current Wi-Fi';
    $('joinNetworkHelp').textContent=networkTips[activeMode]+(activeMode==='lan'?' Ethernet does not provide a Wi-Fi password; join the router’s Wi-Fi manually.':' Join this Wi-Fi manually; Windows has not supplied a shareable Wi-Fi password.');
    if(showCodes){const version=state.phone_url+state.fingerprint+state.ssid+activeMode+state.network_revision;if(version!==qrVersion){const query=new URLSearchParams({mode:activeMode,address:state.local_address,revision:state.network_revision||''});document.querySelectorAll('[data-qr]').forEach(node=>{if(node.dataset.qr==='wifi'&&!hasWifi)node.removeAttribute('src');else node.src='/_desktop/qr/'+node.dataset.qr+'?'+query;});qrVersion=version;}}
    else{document.querySelectorAll('[data-qr]').forEach(node=>node.removeAttribute('src'));qrVersion='';}
    document.querySelector('.trust-qr').hidden=!showCodes;
    $('registrationAddress').textContent=showCodes?state.phone_url:'';$('setupAddress').textContent=showCodes?state.setup_url:'';
    $('wifiName').textContent=showCodes?(state.ssid||state.adapter_name||''):'';$('fingerprint').textContent=showCodes?state.fingerprint||'':'Prepare the selected connection to show its certificate.';
  }
  async function prepareNetwork(mode,address=''){
    if(requestBusy||state.busy||networkSwitch)return;
    networkMode=mode;networkSwitch=true;renderPhones();
    await perform(()=>post('network',{mode,address}));
    networkSwitch=false;renderPhones();
  }
  function renderDiagnostics(){const list=$('diagnosticList');list.replaceChildren();for(const check of state.checks||[]){const card=el('article','', 'check-card');card.append(el('h2',(check.ok?'✓ ':'Needs attention · ')+check.check),el('p',check.detail));list.append(card);}if(state.error){const card=el('article','', 'check-card');card.append(el('h2','Preparation needs attention'),el('p',state.error));list.append(card);}$('dataFolder').textContent='Data folder: '+state.data_folder;}
  function renderConnectedDevices(){
    const info=state.connected_devices||{},devices=info.devices||[];
    $('connectedDevicesCount').textContent=!info.checked_at?'Checking devices…':info.available?`${info.count} ${info.count===1?'device':'devices'} connected`:'Devices unavailable';
    $('connectedDevicesMessage').textContent=info.message||'Checking connected devices…';
    const signature=JSON.stringify(devices);
    if($('connectedDevicesList').dataset.signature!==signature){
      $('connectedDevicesList').dataset.signature=signature;
      $('connectedDevicesList').replaceChildren(...devices.map(device=>{const row=el('li','', 'connected-device');row.append(el('strong',device.name));const details=[...(device.addresses||[]),device.mac].filter(Boolean);if(details.length)row.append(el('small',details.join(' · ')));return row;}));
    }
    $('connectedDevicesEmpty').hidden=devices.length>0;
    $('connectedDevicesEmpty').textContent=info.available?'No phones or other devices are connected to this hotspot.':'The connected-device list is currently unavailable. It will refresh automatically.';
  }
  async function refresh(){
    const response=await fetch('/_desktop/state',{credentials:'same-origin'});state=await response.json();
    const wasLoading=!$('splash').hidden;
    const loading=state.busy&&state.progress<100&&!initialized;
    $('splash').hidden=!loading;$('loadingText').textContent=state.message||'Preparing…';$('loadingPercent').textContent=(state.progress||0)+'%';$('loadingFill').style.width=(state.progress||0)+'%';
    $('splashError').textContent=state.error||'';$('splashError').hidden=!state.error;
    // On a required startup failure keep a usable recovery/retry screen.
    $('startupRetry').hidden=state.server_ready||state.busy;
    if(!state.server_ready&&!state.busy){$('splash').hidden=false;$('splashError').hidden=false;$('splashError').textContent=state.error||'Local preparation has not finished.';}
    $('login').hidden=loading||state.unlocked||!state.server_ready;
    $('workspace').hidden=loading||!state.unlocked;
    if(!state.unlocked){
      if($('connectedDevicesDialog').open)$('connectedDevicesDialog').close();
      $('connectedDevicesList').replaceChildren();$('connectedDevicesList').dataset.signature='';
      if(initialized){initialized=false;page='';$('adminFrame').removeAttribute('src');$('adminFrame').dataset.path='';}
      const first=!state.password_configured;$('firstConfirm').hidden=!first;$('loginConfirm').required=first;
      $('loginTitle').textContent=first?'Create your software password':'Unlock your registration desk';$('loginHelp').textContent=first?'Choose exactly six letters, A–Z or a–z. Uppercase and lowercase are different.':'Enter your current software password. Existing passwords continue to work during this upgrade.';
      $('unlockButton').textContent=first?'Save password & continue':'Unlock software';
      if(first){$('loginPassword').pattern='[A-Za-z]{6}';$('loginPassword').maxLength=6;}else{$('loginPassword').removeAttribute('pattern');$('loginPassword').removeAttribute('maxlength');}
      return;
    }
    $('connectionStatus').textContent=state.busy?'Checking local preparation…':state.phone_ready&&state.firewall_ready?'Laptop ready · phone access verified':state.phone_ready?'Laptop ready · phone firewall needs attention':'Laptop ready · phone setup available';
    renderConnectedDevices();renderAppUpdate();
    if(!initialized){initialized=true;const incomplete=firstIncomplete();stepIndex=incomplete<0?0:incomplete;showPage(!state.website_cached&&state.password_ready&&completed(steps[0])==='done'?'website':state.wizard_finished&&state.website_cached?'admin':incomplete<0?'admin':'setup');}
    if(page==='setup'&&completed(steps[stepIndex])==='done')goNext(stepIndex+1);
    if(page==='website'){ $('websiteConnect').disabled=state.busy;$('websiteProgress').textContent=state.busy?state.message:state.error||'';if(websitePending&&!state.busy){websitePending=false;if(state.website_cached&&!state.error){showPage('setup');message(state.message);}}}
    if(page==='setup')renderStep();if(page==='phones')renderPhones();if(page==='diagnostics')renderDiagnostics();
    if(state.error)message(state.error,true);
  }
  document.addEventListener('click',event=>{const toggle=event.target.closest('[data-show]');if(toggle){const input=$(toggle.dataset.show),visible=input.type==='password';input.type=visible?'text':'password';toggle.textContent=visible?'Hide':'Show';toggle.setAttribute('aria-pressed',String(visible));}const nav=event.target.closest('[data-page]');if(nav)showPage(nav.dataset.page);const actionButton=event.target.closest('[data-action]');if(actionButton&&(!actionButton.dataset.confirm||confirm(actionButton.dataset.confirm)))perform(async()=>{const result=await post('action/'+actionButton.dataset.action);if(result.message)message(result.message);});});
  function renderAppUpdate(){
    const update=state.app_update||{},busy=['checking','downloading','preparing_install','installing'].includes(update.status);
    $('appCurrentVersion').textContent=state.app_version||update.current_version||'';
    $('appUpdateStatus').textContent=update.message||'Choose Check for updates when you are ready.';
    $('checkAppUpdates').disabled=busy||update.status==='ready';
    $('downloadAppUpdate').hidden=!update.version||!['available','error','cancelled'].includes(update.status);
    $('downloadAppUpdate').textContent='Download '+(update.version||'update');$('downloadAppUpdate').disabled=busy;
    $('installAppUpdate').hidden=update.status!=='ready';$('installAppUpdate').disabled=busy||state.busy;
    $('cancelAppUpdate').hidden=!['checking','downloading'].includes(update.status);
    const showProgress=['downloading','ready'].includes(update.status);
    $('appUpdateProgress').hidden=!showProgress;$('appUpdateProgress').value=update.percent||0;
    $('appUpdateBytes').hidden=!showProgress;
    $('appUpdateBytes').textContent=((update.downloaded||0)/1048576).toFixed(1)+' / '+((update.total||0)/1048576).toFixed(1)+' MB · '+(update.percent||0)+'%';
    $('appUpdateNotes').hidden=!update.notes;$('appUpdateNotesText').textContent=update.notes||'';
  }
  $('checkAppUpdates').addEventListener('click',()=>perform(()=>post('updates/check')));
  $('downloadAppUpdate').addEventListener('click',()=>perform(()=>post('updates/download')));
  $('cancelAppUpdate').addEventListener('click',()=>perform(()=>post('updates/cancel')));
  $('installAppUpdate').addEventListener('click',()=>{
    if(state.app_update?.status==='ready'&&confirm('Install version '+state.app_update.version+' and restart? Finish registration and printing first. A local recovery backup will be made and your records and settings will be kept.'))perform(()=>post('updates/install',{confirm:'yes'}));
  });
  $('loginForm').addEventListener('submit',async event=>{event.preventDefault();$('loginError').textContent='';try{await post(state.password_configured?'login':'password',{password:$('loginPassword').value,confirm:$('loginConfirm').value});$('loginForm').reset();await refresh();}catch(error){$('loginError').textContent=error.message;}});
  $('passwordForm').addEventListener('submit',event=>{event.preventDefault();perform(async()=>{await post('password',{password:$('newPassword').value,confirm:$('newConfirm').value});$('passwordForm').reset();$('adminFrame').removeAttribute('src');$('adminFrame').dataset.path='';await refresh();showPage('setup');stepIndex=1;renderStep();message('Six-letter password saved. Connected phone Admin sessions must sign in again.');});});
  $('websiteForm').addEventListener('submit',event=>{event.preventDefault();perform(async()=>{await post('website',{website_url:$('websiteAddress').value,website_password:$('websitePassword').value});$('websitePassword').value='';websitePending=true;message('Downloading the website active event. Keep the software open.');});});
  $('lockSoftware').addEventListener('click',async()=>{try{await post('lock');location.reload();}catch(error){message(error.message,true);}});
  $('connectedDevicesButton').addEventListener('click',()=>{renderConnectedDevices();$('connectedDevicesDialog').showModal();});
  document.querySelectorAll('[data-network-mode]').forEach(node=>node.addEventListener('click',()=>prepareNetwork(node.dataset.networkMode)));
  $('networkAdapter').addEventListener('change',()=>prepareNetwork(networkMode,$('networkAdapter').value));
  $('connectNetwork').addEventListener('click',()=>prepareNetwork(networkMode,$('networkAdapter').value));
  $('stepBack').addEventListener('click',()=>{for(let index=stepIndex-1;index>=0;index--){if(completed(steps[index])!=='done'){stepIndex=index;renderStep();break;}}});$('stepContinue').addEventListener('click',()=>advance('done'));$('stepSkip').addEventListener('click',()=>advance('skipped'));
  $('startupRetry').addEventListener('click',()=>perform(()=>post('retry')));
  $('adminFrame').addEventListener('load',()=>{try{const frame=$('adminFrame');if(frame.contentWindow.location.pathname.startsWith('/_desktop/')){location.reload();return;}frame.dataset.path=frame.contentWindow.location.pathname+frame.contentWindow.location.search;frame.contentDocument.addEventListener('click',event=>{const link=event.target.closest('a[target="_blank"]');if(link&&new URL(link.href).origin===location.origin){event.preventDefault();frame.contentWindow.location.href=link.href;}});}catch(_){}});
  async function poll(){try{await refresh();}catch(error){message('The local workspace is unavailable. Your saved registrations remain on the laptop.',true);}setTimeout(poll,1000);}poll();
})();
