/* The payment method was chosen at booking; do not ask again. */
(()=>{
'use strict';
const t=(ru,en,lt)=>window.PD_LANG==='en'?en:window.PD_LANG==='lt'?lt:ru;
let openId=null,checking=false;
openPay=async function(id){
 id=Number(id);openId=id;window.currentPayment=null;if(step!==8)go(8);
 const panel=document.getElementById('paymentBox'),content=document.getElementById('paymentContent');panel.classList.remove('hidden');content.replaceChildren();const state=document.createElement('p');state.setAttribute('role','status');state.textContent=t('Загружаем оплату…','Loading payment…','Įkeliamas mokėjimas…');content.append(state);panel.scrollIntoView({block:'start',behavior:'smooth'});
 try{const p=await api('/api/payment/'+id);if(openId!==id)return;p.id=id;window.currentPayment=p;
  if(p.payment_status==='Оплачено'){state.textContent=t('✓ Оплачено. Поступление подтверждено.','✓ Paid. Receipt confirmed.','✓ Apmokėta. Gavimas patvirtintas.');return}
  if(p.status!=='Подтверждена'){state.textContent=p.status==='Отменена'?t('Заказ отменён. Новая оплата недоступна.','Order cancelled. New payment unavailable.','Užsakymas atšauktas. Naujas mokėjimas negalimas.'):t('Ожидайте подтверждения заказа диспетчером и назначения пилота.','Await dispatcher confirmation and pilot assignment.','Laukite dispečerio patvirtinimo ir piloto priskyrimo.');return}
  if(!p.price){state.textContent=t('Диспетчер ещё не подтвердил стоимость.','The dispatcher has not confirmed the fare yet.','Dispečeris dar nepatvirtino kainos.');return}
  state.textContent=t('Заказ №','Order #','Užsakymas Nr. ')+id+' · '+p.price+' € · '+pdL(p.payment_method||'');
  const action=document.createElement('button');action.type='button';action.className='pay-choice';action.textContent=t('Оплатить ','Pay ','Apmokėti ')+p.price+' €';
  const detail=document.createElement('div');detail.id='paymentDetail';content.append(action,detail);
  action.onclick=async()=>{action.disabled=true;try{const method=p.payment_method;if(method==='Банковский перевод')await pdBankDetails(id,!p.bank_transfer_active);else if(method==='Криптовалюта')await cryptoNotice(id);else if(['Наличные','Наличными'].includes(method))await cashNotice();else throw Error(t('Этот способ оплаты пока недоступен. Обратитесь к диспетчеру.','This payment method is unavailable. Contact the dispatcher.','Šis mokėjimo būdas nepasiekiamas. Susisiekite su dispečeriu.'))}catch(e){detail.textContent=e.message}finally{action.disabled=false}};
  if(p.payment_status==='Перевод на проверке'||p.payment_status==='Криптоперевод на проверке'){action.remove();detail.textContent=t('Платёж на проверке у диспетчера. Повторно платить не нужно.','The dispatcher is checking your payment. Do not pay again.','Dispečeris tikrina mokėjimą. Nemokėkite dar kartą.');return}
  if(p.bank_transfer_active){action.textContent=t('Показать реквизиты','Show bank details','Rodyti rekvizitus')}
 }catch(e){state.textContent=t('Не удалось открыть оплату: ','Unable to open payment: ','Nepavyko atidaryti mokėjimo: ')+e.message}
};
setInterval(async()=>{if(checking||!openId||document.hidden||document.getElementById('paymentBox')?.classList.contains('hidden'))return;checking=true;try{const p=await api('/api/payment/'+openId);if(p.payment_status==='Оплачено'&&window.currentPayment?.payment_status!=='Оплачено')await openPay(openId)}catch(_){}finally{checking=false}},8000);
})();

