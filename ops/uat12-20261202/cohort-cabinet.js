/* Existing Telegram applicants: own application, documents and assigned trips. */
(()=>{
'use strict';
if(window.pdPilotCabinet20261202)return;window.pdPilotCabinet20261202=true;
const t=(ru,en,lt)=>window.PD_LANG==='en'?en:window.PD_LANG==='lt'?lt:ru;
const sides={
 license_front:['Права — лицевая сторона','Licence — front','Pažymėjimas — priekis'],
 license_back:['Права — обратная сторона','Licence — back','Pažymėjimas — kita pusė'],
 car_front:['Автомобиль спереди','Car front','Automobilio priekis'],
 car_rear:['Автомобиль сзади','Car rear','Automobilio galas'],
 car_interior:['Салон автомобиля','Car interior','Automobilio salonas'],
 registration_front:['Техпаспорт — лицевая сторона','Vehicle registration — front','Registracijos liudijimas — priekis'],
 registration_back:['Техпаспорт — обратная сторона (при наличии данных)','Vehicle registration — back (if applicable)','Registracijos liudijimas — kita pusė (jei yra duomenų)'],
 ltsa:['Регистрация LTSA','LTSA registration','LTSA registracija'],
 activity:['Свидетельство индивидуальной деятельности','Individual activity certificate','Individualios veiklos pažyma'],
 insurance:['Страховка','Insurance','Draudimas'],
 portrait:["Фото для карточки водителя","Driver card photo","Vairuotojo kortelės nuotrauka"]
};
const first=Object.keys(sides).slice(0,5);
let entry=null,panel=null,content=null,notice=null,person=null,tab='profile',busy=false;
let registrationMode=false,reviewEntry=null,reviewDialog=null;
let identityUrl=null,identityVersion=0;
const urls=new Set();
const el=(tag,text,parent)=>{const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(parent)parent.append(node);return node};
function status(text,error=false){if(!notice){if(typeof message==='function')message(text,error);return}notice.textContent=text;notice.setAttribute('role',error?'alert':'status')}
function button(text,action,parent){const b=el('button',text,parent);b.type='button';b.className='secondary';b.onclick=async()=>{b.disabled=true;try{await action()}catch(error){status(error.message||t('Не удалось выполнить запрос','Request failed','Užklausos klaida'),true)}finally{b.disabled=false}};return b}
function second(a){return a.stage===2||a.status==='stage2'}
function approved(a){return second(a)&&a.status==='approved'}
function canWork(user){return approved(user.driver_application)&&user.pilot_access!==false}
function hasApplication(user){return user&&!user.admin&&user.driver_application}
function revoke(){for(const url of urls)URL.revokeObjectURL(url);urls.clear()}
function clearIdentityPhoto(){identityVersion++;if(identityUrl){URL.revokeObjectURL(identityUrl);identityUrl=null}}
async function identity(){
 const host=panel?.querySelector('#pdPilotIdentity');if(!host||!person)return;
 clearIdentityPhoto();const version=identityVersion,owner=person.id,a=person.driver_application;
 host.replaceChildren();
 const frame=el('div',undefined,host);frame.className='pd-pilot-identity-photo';
 const placeholder=el('span',t("Фото водителя","Driver photo","Vairuotojo nuotrauka"),frame);placeholder.className='pd-pilot-photo-placeholder';
 const icon=document.createElementNS('http://www.w3.org/2000/svg','svg');icon.setAttribute('viewBox','0 0 64 64');icon.setAttribute('aria-hidden','true');
 const head=document.createElementNS(icon.namespaceURI,'circle');head.setAttribute('cx','32');head.setAttribute('cy','21');head.setAttribute('r','11');
 const body=document.createElementNS(icon.namespaceURI,'path');body.setAttribute('d','M10 58c0-15 9-22 22-22s22 7 22 22');icon.append(head,body);placeholder.prepend(icon);
 el('strong',a.name||t("Водитель","Driver","Vairuotojas"),host).className='pd-pilot-identity-name';
 el('span',a.plate||t('Номер авто не указан','Plate not provided','Numeris nenurodytas'),host).className='pd-pilot-identity-plate';
 if(!(a.document_sides||[]).includes('portrait'))return;
 try{
  const response=await fetch('/api/driver/documents/'+Number(owner)+'/portrait',{headers:{'X-Telegram-Init-Data':initData},cache:'no-store'});
  if(!response.ok)return;
  const data=await response.blob();if(!panel||version!==identityVersion||person?.id!==owner)return;
  identityUrl=URL.createObjectURL(data);const image=el('img');image.alt=t("Личное фото водителя ","Driver photo: ","Vairuotojo nuotrauka: ")+(a.name||'');image.src=identityUrl;
  image.onerror=()=>{if(version===identityVersion){image.remove();placeholder.hidden=false;clearIdentityPhoto()}};
  placeholder.hidden=true;frame.append(image);
 }catch(_){/* The name and placeholder remain if the private photo is unavailable. */}
}
function syncEntry(){
 const host=document.querySelector('.pd-branded-header');if(!host)return;
 if(!entry){entry=button(t("Кабинет водителя","Driver account","Vairuotojo paskyra"),open,host);entry.id='pdPilotAccountEntry';entry.hidden=true}
 entry.hidden=!hasApplication(window.pdOnboardingUser);
 const user=window.pdOnboardingUser;
 if(!reviewEntry){reviewEntry=button(t('Заявки водителей','Driver applications','Vairuotojų paraiškos'),openReview,host);reviewEntry.id='pdDriverReviewEntry'}
 reviewEntry.hidden=!user?.admin;
 for(const link of document.querySelectorAll('#step14 a[href]')){
  const url=new URL(link.href,location.href);if(url.origin!==location.origin||url.pathname!=='/pilot-registration'||!user?.registered||user.admin)continue;
  link.textContent=hasApplication(user)?t('Кабинет водителя','Driver account','Vairuotojo paskyra'):t('Стать водителем','Become a driver','Tapti vairuotoju');
  link.removeAttribute('target');link.onclick=async event=>{event.preventDefault();try{await open(!hasApplication(window.pdOnboardingUser))}catch(error){status(error.message,true)}};
 }
}
async function me(){
 const user=await api('/api/me');
 if(!hasApplication(user)&&!(registrationMode&&user.registered&&!user.admin))throw Error(t('Анкета водителя недоступна для этой учётной записи','Driver application unavailable for this account','Šiai paskyrai vairuotojo paraiška nepasiekiama'));
 person=user.driver_application?user:{...user,driver_application:{status:'draft',stage:1,name:user.name||'',phone:user.phone||'',document_sides:[]}};
 window.pdOnboardingUser=user;syncEntry();return user;
}
function close(){if(busy)return;panel?.close()}
async function open(newApplication=false){
 if(panel){panel.focus();return}
 if(typeof initData==='undefined'||!initData)throw Error(t('Откройте приложение через Telegram','Open the app through Telegram','Atidarykite per Telegram'));
 registrationMode=newApplication===true;
 await me();
 panel=el('dialog');panel.id='pdPilotAccount';panel.setAttribute('aria-labelledby','pdPilotAccountTitle');
 const header=el('div',undefined,panel);header.className='pd-pilot-account-toolbar';
 const heading=el('div',undefined,header);heading.className='pd-pilot-account-heading';
 el('h1',t("Кабинет водителя","Driver account","Vairuotojo paskyra"),heading).id='pdPilotAccountTitle';
 button(t('Закрыть кабинет','Close account','Uždaryti paskyrą'),close,heading);
 const card=el('div',undefined,header);card.id='pdPilotIdentity';card.setAttribute('aria-label',t("Водитель и автомобиль","Driver and vehicle","Vairuotojas ir automobilis"));
 const nav=el('nav',undefined,panel);nav.setAttribute('aria-label',t("Разделы водителя","Driver sections","Vairuotojo skyriai"));
 button(t('Анкета и документы','Application and documents','Paraiška ir dokumentai'),()=>show('profile'),nav);
 button(t('Назначенные поездки','Assigned trips','Priskirtos kelionės'),()=>show('work'),nav);
 notice=el('p','',panel);notice.setAttribute('role','status');content=el('div',undefined,panel);
 panel.addEventListener('cancel',event=>{if(busy)event.preventDefault()});
 panel.addEventListener('close',()=>{revoke();clearIdentityPhoto();panel.remove();panel=null;content=null;notice=null;person=null;registrationMode=false;if(!reviewDialog)document.body.classList.remove('pd-pilot-cabinet')},{once:true});
 document.body.append(panel);document.body.classList.add('pd-pilot-cabinet');panel.showModal();await show('profile',false);
}
async function show(view,refresh=true){
 if(busy)return;busy=true;
 try{if(refresh)await me();tab=view;revoke();void identity();content.replaceChildren();status('');
  if(tab==='work')await work();else profile();
 }catch(error){content.replaceChildren();status(error.message,true)}finally{busy=false}
}
function profile(){
 const a=person.driver_application;
 const labels={draft:t('Новая заявка — первый этап','New application — step one','Nauja paraiška — pirmas etapas'),approved:t('Одобрена','Approved','Patvirtinta'),pending:t('На проверке','Under review','Tikrinama'),stage2:t('Первый этап подтверждён — заполните второй','Step one approved — complete step two','Pirmas etapas patvirtintas — užpildykite antrą'),rejected:t('Требуются исправления','Changes required','Reikia pataisyti')};
 el('h2',t('Моя анкета','My application','Mano paraiška'),content);
 el('p',t('Статус: ','Status: ','Būsena: ')+(labels[a.status]||t('Уточните статус у диспетчера','Contact dispatch about the status','Dėl būsenos kreipkitės į dispečerį')),content);
 const locked=a.stage===1&&a.status==='pending';
 el('p',a.status==='draft'?t('Укажите имя, фамилию и телефон. Загрузите обе стороны прав и три разных фото автомобиля: спереди, сзади и салон. После проверки откроется второй этап.','Enter your full name and phone. Upload both sides of your licence and three different car photos: front, rear and interior. Step two opens after review.','Įveskite vardą, pavardę ir telefoną. Įkelkite abi pažymėjimo puses ir tris skirtingas automobilio nuotraukas: priekį, galą ir saloną. Po patikros atsivers antras etapas.'):locked?t('Первый этап на проверке. После подтверждения здесь откроется второй этап.','Step one is under review. Step two opens here after approval.','Pirmas etapas tikrinamas. Antras atsivers po patvirtinimo.'):t('Сохранённые документы можно просмотреть и заменить. Изменения вернут анкету на проверку.','View or replace saved documents. Changes return the application for review.','Išsaugotus dokumentus galite peržiūrėti ir pakeisti. Pakeitimai grąžins paraišką patikrai.'),content);
 const form=el('form',undefined,content);form.id='pdPilotOwnForm';const fields={};
 const definitions=[['name',t('Имя и фамилия','Full name','Vardas ir pavardė'),'text',80],['phone',t('Телефон','Phone','Telefonas'),'tel',40]];
 if(second(a))definitions.push(['city',t('Город работы','City','Miestas'),'text',120],['vehicle',t('Марка и модель автомобиля','Vehicle make and model','Automobilio markė ir modelis'),'text',120],['vehicle_year',t('Год выпуска','Vehicle year','Pagaminimo metai'),'number'],['plate',t('Номер автомобиля','Licence plate','Valstybinis numeris'),'text',16],['seats',t('Пассажирских мест','Passenger seats','Keleivių vietos'),'number']);
 for(const [key,label,type,max]of definitions){
  const id='pdPilotOwn_'+key;const labelNode=el('label',label,form);labelNode.htmlFor=id;
  const input=el('input',undefined,form);input.id=id;input.name=key;input.type=type;input.required=true;input.disabled=locked;input.value=a[key]??'';
  if(max){input.maxLength=max;input.minLength=2}
  if(key==='vehicle_year'){input.min='1980';input.max=String(new Date().getFullYear()+1)}
  if(key==='seats'){input.min='1';input.max='8'}fields[key]=input;
 }
 const saved=new Set(a.document_sides||[]);const uploads={};
 el('h2',t('Мои документы','My documents','Mano dokumentai'),form);
 el('p',t('JPEG, PNG, WebP или HEIC · до 10 МБ · минимум 1200 × 800. Три разных фото автомобиля.','JPEG, PNG, WebP or HEIC · up to 10 MB · at least 1200 × 800. Three different car photos.','JPEG, PNG, WebP arba HEIC · iki 10 MB · bent 1200 × 800. Trys skirtingos automobilio nuotraukos.'),form);
 for(const side of second(a)?Object.keys(sides):first){
  const card=el('div',undefined,form);card.className='pd-pilot-account-document';
  const label=el('label',t(...sides[side]),card);label.htmlFor='pdPilotOwn_'+side;
  if(saved.has(side))button(t('Посмотреть сохранённое фото','View saved photo','Peržiūrėti išsaugotą nuotrauką'),()=>preview(side),card);
  const input=el('input',undefined,card);input.type='file';input.id=label.htmlFor;input.accept='image/jpeg,image/png,image/webp,image/heic,image/heif';input.disabled=locked;
  input.required=!locked&&side!=='registration_back'&&!saved.has(side);uploads[side]=input;
 }
 let consent=null;
 if(a.status==='draft'){
  const label=el('label',undefined,form);label.className='pd-driver-new-consent';consent=el('input',undefined,label);consent.type='checkbox';consent.required=true;consent.id='pdDriverNewConsent';
  const words=el('span',undefined,label);words.append(t('Ознакомился с ','I have read the ','Susipažinau su '));
  const privacy=el('a',t('правилами обработки документов водителя','driver document privacy policy','vairuotojo dokumentų privatumo taisyklėmis'),words);privacy.href='/driver-privacy?lang='+(window.PD_LANG||'ru');privacy.target='_blank';privacy.rel='noopener noreferrer';
 }
 if(!locked){const submit=el('button',t('Сохранить и отправить на проверку','Save and submit for review','Išsaugoti ir pateikti patikrai'),form);submit.type='submit';submit.id='pdPilotOwnSave'}
 form.onsubmit=async event=>{
  event.preventDefault();if(busy||locked)return;if(consent&&!consent.checked){consent.reportValidity();return}if(!form.reportValidity())return;
  for(const [side,input]of Object.entries(uploads))if(input.required&&!input.files[0]){status(t('Добавьте обязательное фото: ','Add the required photo: ','Pridėkite privalomą nuotrauką: ')+t(...sides[side]),true);return}
  const data={};for(const [key,input]of Object.entries(fields))data[key]=input.type==='number'?Number(input.value):input.value.trim();
  const body=new FormData();body.append('application',JSON.stringify(data));
  for(const [side,input]of Object.entries(uploads)){const file=input.files[0];if(file){if(file.size>10*1024*1024){status(t('Фото больше 10 МБ: ','Photo exceeds 10 MB: ','Nuotrauka didesnė nei 10 MB: ')+t(...sides[side]),true);return}body.append(side,file)}}
  busy=true;form.setAttribute('aria-busy','true');for(const control of form.elements)control.disabled=true;
  status(t('Сохраняем анкету…','Saving application…','Išsaugoma paraiška…'));let savedSuccessfully=false;
  try{
   const response=await fetch('/api/driver/application',{method:'POST',headers:{'X-Telegram-Init-Data':initData},body,signal:AbortSignal.timeout(60000)});
   const result=await response.json();if(!response.ok)throw Error(result.error||t('Не удалось сохранить','Could not save','Nepavyko išsaugoti'));
   savedSuccessfully=true;await me();revoke();void identity();content.replaceChildren();profile();status(t('Сохранено. Анкета ожидает проверки диспетчером.','Saved. Awaiting dispatcher review.','Išsaugota. Laukiama dispečerio patikros.'));
  }catch(error){
   status(savedSuccessfully?t('Анкета сохранена. Обновите кабинет, чтобы получить текущий статус.','Application saved. Refresh the account to see its current status.','Paraiška išsaugota. Atnaujinkite paskyrą būsenai peržiūrėti.'):t('Сохранение не подтверждено. Обновите кабинет перед повторной отправкой. ','Save not confirmed. Refresh the account before retrying. ','Išsaugojimas nepatvirtintas. Prieš bandydami vėl atnaujinkite paskyrą. ')+(error.message||''),true);
   button(t('Обновить кабинет','Refresh account','Atnaujinti paskyrą'),()=>show('profile'),content);
  }finally{busy=false;form.removeAttribute('aria-busy')}
 };
}
async function preview(side){
 const owner=person.id;
 const response=await fetch('/api/driver/documents/'+Number(owner)+'/'+side,{headers:{'X-Telegram-Init-Data':initData},cache:'no-store'});
 if(!response.ok)throw Error(t('Фото недоступно. Обновите кабинет.','Photo unavailable. Refresh the account.','Nuotrauka nepasiekiama. Atnaujinkite paskyrą.'));
 const data=await response.blob();if(!panel||person?.id!==owner)return;
 const url=URL.createObjectURL(data);urls.add(url);
 let image=content.querySelector('[data-pilot-preview]');if(!image){image=el('img',undefined,content);image.dataset.pilotPreview='true'}
 if(image.dataset.objectUrl){URL.revokeObjectURL(image.dataset.objectUrl);urls.delete(image.dataset.objectUrl)}
 image.dataset.objectUrl=url;image.src=url;image.alt=t(...sides[side]);image.scrollIntoView({block:'nearest'});
}
async function work(){
 el('h2',t('Мои назначенные поездки','My assigned trips','Man priskirtos kelionės'),content);
 if(!canWork(person)){el('p',t('Работа с поездками доступна после окончательного одобрения анкеты.','Trips are available after final application approval.','Kelionės pasiekiamos galutinai patvirtinus paraišką.'),content);return}
 const result=await api('/api/driver/work');
 if(!result.orders?.length)el('p',t('Назначенных поездок пока нет.','No trips assigned yet.','Priskirtų kelionių dar nėra.'),content);
 for(const order of result.orders||[]){
  const card=el('article',undefined,content);card.className='item';
  el('h3','№'+order.id+' · '+(typeof pdL==='function'?pdL(order.status):order.status),card);
  el('p',[order.origin,order.stop_address,order.destination].filter(Boolean).join(' → '),card);
  el('p',[order.trip_date,order.trip_time].filter(Boolean).join(' · '),card);
  button(t('Открыть поездку и карту','Open trip and map','Atidaryti kelionę ir žemėlapį'),async()=>{await me();if(!canWork(person))throw Error(t('Анкета ожидает проверки','Application awaits review','Paraiška laukia patikros'));if(typeof pdOpenLiveTripV4!=='function')throw Error(t('Переоткройте приложение','Reopen the app','Atidarykite programėlę iš naujo'));await pdOpenLiveTripV4(Number(order.id))},card);
 }
 button(t('Обновить поездки','Refresh trips','Atnaujinti keliones'),()=>show('work'),content);
}
const css=el('style');css.id='pd-pilot-account-style';css.textContent='#pdPilotAccount{position:fixed;inset:0;width:min(760px,100%);height:100dvh;max-height:100dvh;box-sizing:border-box;margin:auto;padding:20px;border:1px solid #aa874b;border-radius:12px;background:#14120f;color:#f5e7cc;overflow:auto}#pdPilotAccount nav,.pd-pilot-account-toolbar{display:flex;flex-wrap:wrap;gap:12px;align-items:center}#pdPilotAccount h1{flex:1;font-size:26px}#pdPilotAccount input{box-sizing:border-box;width:100%;margin:8px 0 16px;min-height:44px}#pdPilotAccount label{display:block}.pd-pilot-account-document{padding:14px 0;border-top:1px solid #655033}#pdPilotAccount img{max-width:100%;height:auto}#pdPilotAccountEntry[hidden]{display:none!important}';document.head.append(css);
window.pdOpenPilotAccount=open;
window.pdOpenDriverRegistration=()=>open(true);
async function openReview(){
 if(reviewDialog){reviewDialog.focus();return}
 const user=await api('/api/me');if(!user.admin)throw Error(t('Нет доступа','Access denied','Prieiga negalima'));
 if(typeof pdLoadDriverApplications!=='function')throw Error(t('Переоткройте приложение','Reopen the app','Atidarykite programėlę iš naujo'));
 let area=document.getElementById('pdDriverApplicationsList');const created=!area;
 if(!area){area=el('div');area.id='pdDriverApplicationsList'}
 const previousParent=area.parentNode,previousNext=area.nextSibling;
 const dialog=el('dialog');reviewDialog=dialog;dialog.id='pdDriverReview';
 el('h1',t('Заявки водителей','Driver applications','Vairuotojų paraiškos'),dialog);
 button(t('Закрыть','Close','Uždaryti'),()=>dialog.close(),dialog);
 button(t('Обновить заявки','Refresh applications','Atnaujinti paraiškas'),()=>pdLoadDriverApplications(),dialog);
 dialog.append(area);document.body.append(dialog);document.body.classList.add('pd-pilot-cabinet');
 dialog.addEventListener('close',()=>{if(!created&&previousParent)previousParent.insertBefore(area,previousNext?.parentNode===previousParent?previousNext:null);dialog.remove();reviewDialog=null;if(!panel)document.body.classList.remove('pd-pilot-cabinet')},{once:true});
 dialog.showModal();await pdLoadDriverApplications();
}
window.pdOpenDriverReview=openReview;
css.textContent+='#pdDriverReview{position:fixed;inset:0;width:min(760px,100%);height:100dvh;max-height:100dvh;box-sizing:border-box;margin:auto;padding:20px;border:1px solid #aa874b;border-radius:12px;background:#14120f;color:#f5e7cc;overflow:auto}#pdDriverReviewEntry[hidden]{display:none!important}#pdPilotAccount .pd-driver-new-consent{display:flex;align-items:flex-start;gap:12px;margin:18px 0}#pdPilotAccount .pd-driver-new-consent input{width:20px;min-height:20px;margin:0;flex:none}';
css.textContent+='#pdPilotAccount .pd-pilot-account-toolbar{display:grid;grid-template-columns:minmax(0,1fr) 136px;gap:14px;align-items:start;margin-bottom:20px}#pdPilotAccount .pd-pilot-account-heading{min-width:0}#pdPilotAccount .pd-pilot-account-heading h1{margin-top:0;line-height:1.2}#pdPilotIdentity{display:flex;flex-direction:column;align-items:center;gap:7px;min-width:0;text-align:center}#pdPilotIdentity .pd-pilot-identity-photo{width:100px;height:110px;border:1px solid #aa874b;border-radius:14px;background:#28231b;overflow:hidden}#pdPilotIdentity img{width:100%;height:100%;object-fit:cover;object-position:center 25%;display:block}#pdPilotIdentity .pd-pilot-photo-placeholder{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;color:#d4be91;font-size:11px}#pdPilotIdentity .pd-pilot-photo-placeholder[hidden]{display:none}#pdPilotIdentity svg{width:48px;height:48px;fill:currentColor}#pdPilotIdentity .pd-pilot-identity-name{font-size:14px;line-height:1.3;overflow-wrap:anywhere;max-width:100%}#pdPilotIdentity .pd-pilot-identity-plate{font-size:13px;font-weight:700;letter-spacing:1px;color:#f3d28e;overflow-wrap:anywhere;max-width:100%}@media(max-width:420px){#pdPilotAccount .pd-pilot-account-toolbar{grid-template-columns:minmax(0,1fr) 118px;gap:10px}#pdPilotAccount .pd-pilot-account-heading h1{font-size:24px}#pdPilotAccount .pd-pilot-account-heading button{font-size:12px;padding:10px}}';
syncEntry();document.addEventListener('DOMContentLoaded',syncEntry);setInterval(syncEntry,1500);
})();
