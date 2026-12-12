/* QA bindings on the existing passenger and dispatcher screens. No fake Telegram. */
(()=>{'use strict';
 const tg=window.Telegram?.WebApp, proof=tg?.initData||'';
 let csrf='',ready=false,lastPayload=null,lastCreated=null,lastQuote=null,resuming=false,resumedStart='';
 const nativeFetch=window.fetch.bind(window);
 const urls=new Map();
 const qaDebug=new URLSearchParams(location.search).get('qa_debug')==='1'||
  new URLSearchParams(proof).get('start_param')==='qa_debug';
 window.fetch=async function(input,options){
  const path=typeof input==='string'?new URL(input,location.href).pathname:'';
  if(path==='/api/order'&&options?.method==='POST'){
   try{const body=JSON.parse(options.body);if(lastQuote)body.quote_id=lastQuote;options={...options,body:JSON.stringify(body)};}catch(_){}
  }
  const response=await nativeFetch(input,options);
  if(path==='/api/route'&&options?.method==='POST'){
   lastQuote=null;
   try{const q=await response.clone().json();if(response.ok&&q.available&&q.quote_id)lastQuote=q.quote_id;}catch(_){}
  }
  if(path==='/api/order'&&options?.method==='POST'&&response.ok){
   try{lastPayload=JSON.parse(options.body);lastCreated=await response.clone().json();}catch(_){}
  }
  return response;
 };
 async function req(path,body,extra={}){
  const headers={'X-Telegram-Init-Data':proof,'X-QA-CSRF':csrf,...extra};
  if(body!==undefined)headers['Content-Type']='application/json';
  const r=await nativeFetch(path,{method:body===undefined?'GET':'POST',headers,credentials:'same-origin',body:body===undefined?undefined:JSON.stringify(body)});
  const data=await r.json();if(!r.ok)throw Error(data.error||'QA request failed');return data;
 }
 async function switchRole(role){const d=await req('/integrated/session',{role});csrf=d.csrf;location.assign(d.url+(qaDebug&&role==='passenger'?'?qa_debug=1':''));}
 function button(text,action){const b=document.createElement('button');b.type='button';b.className='secondary';b.textContent=text;b.onclick=action;return b;}
 async function init(){
  try{
   if(!proof){const c=await req('/integrated/context');csrf=c.csrf;}
   const role=location.pathname.startsWith('/dispatch')?'dispatcher':location.pathname.startsWith('/qa-driver')?'driver':'passenger';
   const d=await req('/integrated/session',{role});csrf=d.csrf;ready=true;
   if(role!=='passenger'||qaDebug){
   const nav=document.createElement('div');nav.id='pdIntegratedRoles';
   nav.style.cssText='padding:8px;display:flex;gap:6px;flex-wrap:wrap;border:1px solid #66553b;background:#171819;color:#edce8b';
   const label=document.createElement('span');label.textContent='Роль в закрытом QA:';nav.append(label);
   for(const [role,title] of [['passenger','Пассажир'],['dispatcher','Диспетчер'],['driver','Тестовый водитель']])
    nav.append(button(title,()=>switchRole(role).catch(e=>alert(e.message))));
   if(role==='dispatcher')nav.append(button('QA-отчёт',async()=>{
    try{
     const evidence=await req('/integrated/evidence');
     const dialog=document.createElement('dialog'),text=document.createElement('pre');
     text.style.cssText='white-space:pre-wrap;overflow-wrap:anywhere;max-width:80vw';
     text.textContent=JSON.stringify(evidence,null,2);
     dialog.append(text,button('Закрыть QA-отчёт',()=>dialog.close()));document.body.append(dialog);dialog.showModal();
    }catch(e){alert(e.message);}
   }));
   document.body.prepend(nav);
   }
   if(location.pathname==='/qa-driver')driverState();
   if(role==='passenger')await resumeTrip();
  }catch(e){const p=document.createElement('p');p.setAttribute('role','alert');p.textContent='QA: '+e.message;document.body.prepend(p);}
 }
 function pendingTrip(){try{return JSON.parse(sessionStorage.getItem('pdQaPaymentTrip')||'null');}catch(_){return null;}}
 async function openTrips(){
  document.getElementById('pdTripStatusQA')?.close();
  if(typeof window.go!=='function')throw Error('Экран поездок ещё загружается. Откройте «Поездки».');
  window.go(8);
 }
 async function resumeTrip(){
  if(resuming||!ready||!location.pathname.startsWith('/payment-qa/'))return;
  const start=new URLSearchParams(proof).get('start_param')||'';
  const pending=pendingTrip();const freshStart=!!start&&start!==resumedStart;
  if(!freshStart&&!pending?.order_id)return;
  resuming=true;
  try{
   // A generic/old/unknown return opens the owner's list, never a new order.
   if(freshStart&&!/^trip_[A-Za-z0-9_-]{32}$/.test(start)){
    await openTrips();resumedStart=start;
    try{sessionStorage.removeItem('pdQaPaymentTrip');}catch(_){}
    return;
   }
   const data=freshStart?await req('/integrated/resume',{start_param:start}):
    await req('/qa/orders/by-uuid/'+encodeURIComponent(pending.order_id));
   hook();if(typeof window.pdOpenTripProgress!=='function')throw Error('Экран поездки ещё загружается. Откройте «Поездки».');
   // A previous card must not mask the order selected by the signed return.
   document.getElementById('pdTripStatusQA')?.close();
   await window.pdOpenTripProgress(data.order.id);
   resumedStart=start;try{sessionStorage.removeItem('pdQaPaymentTrip');}catch(_){}
  }catch(e){
   resumedStart=start;try{sessionStorage.removeItem('pdQaPaymentTrip');}catch(_){}
   await openTrips();
   const notice=document.getElementById('pdQaReturnNotice')||document.createElement('p');notice.id='pdQaReturnNotice';notice.setAttribute('role','alert');
   notice.textContent='Не удалось открыть эту поездку. Показаны только ваши поездки.';document.body.append(notice);
  }finally{resuming=false;}
 }
 tg?.onEvent?.('activated',()=>resumeTrip());
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)resumeTrip();});
 // The pre-existing bank transport value is translated by this QA adapter into
 // card/Sandbox. Its visible label is explicit; no bank instructions are served.
 function bindPayment(){
  const b=document.querySelector('#pdbPays [data-method="Банковский перевод"]');
  if(b){b.textContent='Тестовая карта · Stripe Sandbox';if(!b.classList.contains('active'))b.click();}
  for(const other of document.querySelectorAll('#pdbPays [data-method]'))if(other!==b){other.disabled=true;other.hidden=true;}
 }
 let hooked=false;
 function hook(){
  bindPayment();
  if(hooked||typeof window.pdOpenTripProgress!=='function')return;
  hooked=true;const original=window.pdOpenTripProgress;
  window.pdOpenTripProgress=async function(id){
   await original.apply(this,arguments);
   const d=document.getElementById('pdTripStatusQA');if(!d?.open||d.querySelector('#pdIntegratedPayment'))return;
   const box=document.createElement('section');box.id='pdIntegratedPayment';
   const title=document.createElement('p'),status=document.createElement('p');status.setAttribute('role','status');
   let row,busy=false;
   const confirm=button('Подтвердить поездку',async()=>act('confirm'));
   const pay=button('Подготовить Stripe Sandbox',async()=>{
    if(busy||!row)return;
    if(urls.has(row.dispatch_order_id)){
     const v=urls.get(row.dispatch_order_id);
     try{sessionStorage.setItem('pdQaPaymentTrip',JSON.stringify({order_id:row.dispatch_order_id,start_param:v.returnState}));}catch(_){}
     tg.openLink(v.url);return;
    }
    busy=true;
    try{
     const v=await req('/qa/checkout/'+row.dispatch_order_id+'/stripe',{});const u=new URL(v.checkout_url);
     if(v.sandbox_only!==true||u.origin!=='https://checkout.stripe.com'||!/^\/[cg]\/pay\/cs_test_/.test(u.pathname))throw Error('Not a sandbox Checkout');
     urls.set(row.dispatch_order_id,{url:u.href,sid:v.session_id,returnState:v.return_start_param});
    }catch(e){status.textContent=e.message;}finally{busy=false;await refresh();}
   });
   const repeat=button('Проверить повтор заявки',async()=>{
    if(!lastPayload||!lastCreated||busy)return;busy=true;
    try{const v=await req('/api/order',lastPayload);if(!v.replayed||v.dispatch_order_id!==lastCreated.dispatch_order_id)throw Error('Order retry mismatch');repeat.textContent='Повтор заявки: тот же UUID';repeat.disabled=true;}
    catch(e){status.textContent=e.message;}finally{busy=false;}
   });
   const repeatPay=button('Проверить повтор Checkout',async()=>{
    if(!row||busy)return;busy=true;
    try{const v=await req('/qa/checkout/'+row.dispatch_order_id+'/stripe',{});if(!v.replayed||v.session_id!==urls.get(row.dispatch_order_id)?.sid)throw Error('Checkout retry mismatch');repeatPay.textContent='Повтор Checkout: та же сессия';repeatPay.disabled=true;}
    catch(e){status.textContent=e.message;}finally{busy=false;}
   });
   box.append(title,status,confirm,pay);
   if(qaDebug)box.append(repeat,repeatPay);
   d.append(box);
   async function act(op){if(busy)return;busy=true;try{await req('/qa/orders/'+Number(id)+'/'+op,{});}catch(e){status.textContent=e.message;}finally{busy=false;await refresh();}}
   async function refresh(){
    if(busy||!d.open)return;
    try{
     const data=await req('/api/orders');row=data.orders.find(x=>Number(x.id)===Number(id));if(!row)throw Error('Order unavailable');
     title.textContent='ID заказа: '+row.dispatch_order_id;
     status.textContent=row.paid?'Оплачено · подписанное уведомление Stripe Sandbox':!row.assigned?'Ожидаем ручного назначения диспетчером.':!row.qa_confirmed?'Проверьте своего водителя и подтвердите поездку.':'Поездка подтверждена · сумма '+row.price+' EUR.';
     confirm.disabled=!ready||!row.assigned||row.qa_confirmed;pay.disabled=!ready||!row.qa_confirmed||row.paid;
     pay.hidden=row.paid;pay.textContent=urls.has(row.dispatch_order_id)?'Открыть Stripe Sandbox':'Подготовить Stripe Sandbox';
     repeat.hidden=!lastPayload;repeatPay.hidden=!urls.has(row.dispatch_order_id)||row.paid;
    }catch(e){status.textContent=e.message;confirm.disabled=pay.disabled=true;}
   }
   await refresh();const timer=setInterval(refresh,2000);d.addEventListener('close',()=>clearInterval(timer),{once:true});
  };
  if(typeof openPay==='function')window.openPay=async function(id){return window.pdOpenTripProgress(id);};
 }
 async function driverState(){
  const root=document.getElementById('qaDriverOrders');if(!root)return;
  try{
   const data=await req('/qa-driver/orders');csrf=data.csrf;root.replaceChildren();
   for(const o of data.orders){
    const card=document.createElement('section'),id=document.createElement('p'),state=document.createElement('p');id.textContent='ID заказа: '+o.id;
    state.textContent=({assigned:'Назначен',approaching:'Еду к пассажиру',arrived:'На месте',underway:'В пути',finished:'Завершён'})[o.status]||o.status;
    card.append(id,state);const next={assigned:['approach','Еду к пассажиру'],approaching:['arrive','На месте'],arrived:['start','Начать поездку'],underway:['finish','Завершить поездку']}[o.status];
    if(next){const b=button(next[1],async()=>{b.disabled=true;try{await req('/qa-driver/orders/'+o.id,{action:next[0]});await driverState();}catch(e){state.textContent=e.message;}});b.disabled=!o.confirmed||!o.paid;card.append(b);}
    root.append(card);
   }
   if(!data.orders.length)root.textContent='Назначенных поездок пока нет.';
  }catch(e){root.textContent=e.message;}
 }
 tg?.ready();init();hook();setInterval(hook,1000);
})();
