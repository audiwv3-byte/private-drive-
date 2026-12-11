'use strict';
const app=window.Telegram?.WebApp;
const status=document.querySelector('#status'), action=document.querySelector('#action'), refresh=document.querySelector('#refresh');
let busy=false, next=null, checkoutUrl=null;
const labels={order:'Создать тестовый заказ',confirm:'Подтвердить поездку',checkout:'Подготовить тестовую оплату',open:'Открыть Stripe Checkout'};
async function request(path,method='GET'){
 const headers={'X-Telegram-Init-Data':app.initData};
 if(method==='POST')headers['Content-Type']='application/json';
 const response=await fetch('/payment-qa/api/'+path,{method,headers,body:method==='POST'?'{}':undefined});
 if(!response.ok)throw Error(response.status===401?'Открой закрытый тестовый вход в Telegram.':'Действие пока недоступно.');
 return response.json();
}
async function state(){
 if(busy)return;
 try{
  const {order}=await request('order');next=null;refresh.hidden=false;
  if(!order){status.textContent='Создай тестовый заказ.';next='order';}
  else if(order.qa_simulated_paid){checkoutUrl=null;status.textContent=order.server_status==='finished'?'Тестовая поездка выполнена.':'Тестовая оплата подтверждена.';}
  else if(order.server_status==='assigned'&&order.qa_confirmed){status.textContent='Тестовая сумма: '+order.price+' €';next=checkoutUrl?'open':'checkout';}
  else if(order.server_status==='assigned'){status.textContent='Тестовый водитель назначен.';next='confirm';}
  else status.textContent='Ожидаем назначения тестового водителя.';
  action.disabled=!next;action.hidden=!next;if(next)action.textContent=labels[next];
 }catch(e){status.textContent=e.message;action.disabled=true;}
}
action.addEventListener('click',async ()=>{
 if(!next||busy)return;
 if(next==='open'&&checkoutUrl){app.openLink(checkoutUrl);return;}
 busy=true;action.disabled=true;
 try{
  const res=await request(next,'POST');
  if(next==='checkout'){
   const url=new URL(res.checkout_url);
   if(res.sandbox_only!==true||url.origin!=='https://checkout.stripe.com'||!/^\/[cg]\/pay\/cs_test_/.test(url.pathname))throw Error('Не получен тестовый адрес.');
   checkoutUrl=url.href;
  }
  busy=false;await state();
 }catch(e){busy=false;status.textContent=e.message;action.disabled=false;}
});
refresh.addEventListener('click',state);
if(app?.initData){app.ready();state();setInterval(state,10000);}
else status.textContent='Открой закрытый тестовый вход в Telegram.';
