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
 portrait:['Фото для карточки пилота','Pilot card photo','Piloto kortelės nuotrauka']
};
const first=Object.keys(sides).slice(0,5);
let entry=null,panel=null,content=null,notice=null,person=null,tab='profile',busy=false;
const urls=new Set();
const el=(tag,text,parent)=>{const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(parent)parent.append(node);return node};
function status(text,error=false){if(!notice){if(typeof message==='function')message(text,error);return}notice.textContent=text;notice.setAttribute('role',error?'alert':'status')}
function button(text,action,parent){const b=el('button',text,parent);b.type='button';b.className='secondary';b.onclick=async()=>{b.disabled=true;try{await action()}catch(error){status(error.message||t('Не удалось выполнить запрос','Request failed','Užklausos klaida'),true)}finally{b.disabled=false}};return b}
function second(a){return a.stage===2||a.status==='stage2'}
function approved(a){return second(a)&&a.status==='approved'}
function hasApplication(user){return user&&!user.admin&&user.driver_application}
function revoke(){for(const url of urls)URL.revokeObjectURL(url);urls.clear()}
function syncEntry(){
 const host=document.querySelector('.pd-branded-header');if(!host)return;
 if(!entry){entry=button(t('Кабинет пилота','Pilot account','Piloto paskyra'),open,host);entry.id='pdPilotAccountEntry';entry.hidden=true}
 entry.hidden=!hasApplication(window.pdOnboardingUser);
}
async function me(){const user=await api('/api/me');if(!hasApplication(user))throw Error(t('Анкета пилота недоступна для этой учётной записи','Pilot application unavailable for this account','Šiai paskyrai piloto paraiška nepasiekiama'));person=user;window.pdOnboardingUser=user;syncEntry();return user}
function close(){if(busy)return;panel?.close()}
async function open(){
 if(panel){panel.focus();return}
 if(typeof initData==='undefined'||!initData)throw Error(t('Откройте приложение через Telegram','Open the app through Telegram','Atidarykite per Telegram'));
 await me();
 panel=el('dialog');panel.id='pdPilotAccount';panel.setAttribute('aria-labelledby','pdPilotAccountTitle');
 const header=el('div',undefined,panel);header.className='pd-pilot-account-toolbar';
 el('h1',t('Кабинет пилота','Pilot account','Piloto paskyra'),header).id='pdPilotAccountTitle';
 button(t('Закрыть кабинет','Close account','Uždaryti paskyrą'),close,header);
 const nav=el('nav',undefined,panel);nav.setAttribute('aria-label',t('Разделы пилота','Pilot sections','Piloto skyriai'));
 button(t('Анкета и документы','Application and documents','Paraiška ir dokumentai'),()=>show('profile'),nav);
 button(t('Назначенные поездки','Assigned trips','Priskirtos kelionės'),()=>show('work'),nav);
 notice=el('p','',panel);notice.setAttribute('role','status');content=el('div',undefined,panel);
 panel.addEventListener('cancel',event=>{if(busy)event.preventDefault()});
 panel.addEventListener('close',()=>{revoke();panel.remove();panel=null;content=null;notice=null;person=null;document.body.classList.remove('pd-pilot-cabinet')},{once:true});
 document.body.append(panel);document.body.classList.add('pd-pilot-cabinet');panel.showModal();await show('profile',false);
}
async function show(view,refresh=true){
 if(busy)return;busy=true;
 try{if(refresh)await me();tab=view;revoke();content.replaceChildren();status('');
  if(tab==='work')await work();else profile();
 }catch(error){content.replaceChildren();status(error.message,true)}finally{busy=false}
}
function profile(){
 const a=person.driver_application;
 const labels={approved:t('Одобрена','Approved','Patvirtinta'),pending:t('На проверке','Under review','Tikrinama'),stage2:t('Первый этап подтверждён — заполните второй','Step one approved — complete step two','Pirmas etapas patvirtintas — užpildykite antrą'),rejected:t('Требуются исправления','Changes required','Reikia pataisyti')};
 el('h2',t('Моя анкета','My application','Mano paraiška'),content);
 el('p',t('Статус: ','Status: ','Būsena: ')+(labels[a.status]||t('Уточните статус у диспетчера','Contact dispatch about the status','Dėl būsenos kreipkitės į dispečerį')),content);
 const locked=a.stage===1&&a.status==='pending';
 el('p',locked?t('Первый этап на проверке. После подтверждения здесь откроется второй этап.','Step one is under review. Step two opens here after approval.','Pirmas etapas tikrinamas. Antras atsivers po patvirtinimo.'):t('Сохранённые документы можно просмотреть и заменить. Изменения вернут анкету на проверку.','View or replace saved documents. Changes return the application for review.','Išsaugotus dokumentus galite peržiūrėti ir pakeisti. Pakeitimai grąžins paraišką patikrai.'),content);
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
 if(!locked){const submit=el('button',t('Сохранить и отправить на проверку','Save and submit for review','Išsaugoti ir pateikti patikrai'),form);submit.type='submit';submit.id='pdPilotOwnSave'}
 form.onsubmit=async event=>{
  event.preventDefault();if(busy||locked||!form.reportValidity())return;
  const data={};for(const [key,input]of Object.entries(fields))data[key]=input.type==='number'?Number(input.value):input.value.trim();
  const body=new FormData();body.append('application',JSON.stringify(data));
  for(const [side,input]of Object.entries(uploads)){const file=input.files[0];if(file){if(file.size>10*1024*1024){status(t('Фото больше 10 МБ: ','Photo exceeds 10 MB: ','Nuotrauka didesnė nei 10 MB: ')+t(...sides[side]),true);return}body.append(side,file)}}
  busy=true;form.setAttribute('aria-busy','true');for(const control of form.elements)control.disabled=true;
  status(t('Сохраняем анкету…','Saving application…','Išsaugoma paraiška…'));let savedSuccessfully=false;
  try{
   const response=await fetch('/api/driver/application',{method:'POST',headers:{'X-Telegram-Init-Data':initData},body,signal:AbortSignal.timeout(60000)});
   const result=await response.json();if(!response.ok)throw Error(result.error||t('Не удалось сохранить','Could not save','Nepavyko išsaugoti'));
   savedSuccessfully=true;await me();revoke();content.replaceChildren();profile();status(t('Сохранено. Анкета ожидает проверки диспетчером.','Saved. Awaiting dispatcher review.','Išsaugota. Laukiama dispečerio patikros.'));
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
 if(!approved(person.driver_application)){el('p',t('Работа с поездками доступна после окончательного одобрения анкеты.','Trips are available after final application approval.','Kelionės pasiekiamos galutinai patvirtinus paraišką.'),content);return}
 const result=await api('/api/driver/work');
 if(!result.orders?.length)el('p',t('Назначенных поездок пока нет.','No trips assigned yet.','Priskirtų kelionių dar nėra.'),content);
 for(const order of result.orders||[]){
  const card=el('article',undefined,content);card.className='item';
  el('h3','№'+order.id+' · '+(typeof pdL==='function'?pdL(order.status):order.status),card);
  el('p',[order.origin,order.stop_address,order.destination].filter(Boolean).join(' → '),card);
  el('p',[order.trip_date,order.trip_time].filter(Boolean).join(' · '),card);
  button(t('Открыть поездку и карту','Open trip and map','Atidaryti kelionę ir žemėlapį'),async()=>{await me();if(!approved(person.driver_application))throw Error(t('Анкета ожидает проверки','Application awaits review','Paraiška laukia patikros'));if(typeof pdOpenLiveTripV4!=='function')throw Error(t('Переоткройте приложение','Reopen the app','Atidarykite programėlę iš naujo'));await pdOpenLiveTripV4(Number(order.id))},card);
 }
 button(t('Обновить поездки','Refresh trips','Atnaujinti keliones'),()=>show('work'),content);
}
const css=el('style');css.id='pd-pilot-account-style';css.textContent='#pdPilotAccount{position:fixed;inset:0;width:min(760px,100%);height:100dvh;max-height:100dvh;box-sizing:border-box;margin:auto;padding:20px;border:1px solid #aa874b;border-radius:12px;background:#14120f;color:#f5e7cc;overflow:auto}#pdPilotAccount nav,.pd-pilot-account-toolbar{display:flex;flex-wrap:wrap;gap:12px;align-items:center}#pdPilotAccount h1{flex:1;font-size:26px}#pdPilotAccount input{box-sizing:border-box;width:100%;margin:8px 0 16px;min-height:44px}#pdPilotAccount label{display:block}.pd-pilot-account-document{padding:14px 0;border-top:1px solid #655033}#pdPilotAccount img{max-width:100%;height:auto}#pdPilotAccountEntry[hidden]{display:none!important}';document.head.append(css);
window.pdOpenPilotAccount=open;
syncEntry();document.addEventListener('DOMContentLoaded',syncEntry);setInterval(syncEntry,1500);
})();
