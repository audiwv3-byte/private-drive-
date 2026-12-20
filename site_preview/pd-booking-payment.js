(()=>{
'use strict';
const dialog=document.getElementById('pdBookingPay'), options=document.getElementById('pdBookingPayOptions');
if(!dialog||!options)return;
const methods=new Map([['visa','Visa'],['mastercard','Mastercard'],['apple-pay','Apple Pay'],['google-pay','Google Pay']]);
const copy={
 ru:['Способы оплаты','Закрыть способы оплаты','Без предпочтения','Это пожелание к заявке. Оплата не запускается.','Об оплате','Предпочтительный способ оплаты: '],
 lt:['Mokėjimo būdai','Uždaryti mokėjimo būdus','Nėra pageidavimo','Tai kelionės pageidavimas. Mokėjimas nepradedamas.','Apie mokėjimą','Pageidaujamas mokėjimo būdas: '],
 en:['Payment methods','Close payment methods','No preference','This is a booking preference. No payment is started.','About payments','Preferred payment method: ']
};
const t=()=>copy[document.documentElement.lang.slice(0,2)]||copy.ru;
const key='pd.booking.paymentPreference.v1';
let current='',opener=null;
try{current=sessionStorage.getItem(key)||'';}catch{}
const selected=()=>methods.get(current)||'';
function summary(){const words=t();document.querySelectorAll('[data-pd-pay-summary]').forEach(b=>{const value=selected()?words[0]+': '+selected():words[0];if(b.textContent!==value)b.textContent=value;});}
function render(){
 const words=t();
 dialog.querySelector('h2').textContent=words[0];
 dialog.querySelector('button').setAttribute('aria-label',words[1]);
 options.setAttribute('aria-label',words[0]);
 document.getElementById('pdBookingPayNotice').textContent=words[3];
 document.getElementById('pdBookingPayLearn').textContent=words[4];
 options.replaceChildren();
 for(const [key,title] of [['',words[2]],...methods]){
  const label=document.createElement('label'),radio=document.createElement('input');
  radio.type='radio';radio.name='pdBookingPayOption';radio.value=key;radio.checked=key===(selected()?current:'');
  label.append(radio,document.createTextNode(title));options.append(label);
 }
 summary();
}
options.addEventListener('change',e=>{
 const id=e.target.value;if(id&&!methods.has(id))return;
 current=id;try{if(id)sessionStorage.setItem(key,id);else sessionStorage.removeItem(key);}catch{}
 summary();
});
document.addEventListener('click',e=>{
 const trigger=e.target.closest('[data-pd-pay-open]');if(!trigger)return;
 e.preventDefault();const parent=trigger.closest('dialog');
 opener=parent?.open?document.getElementById('pdHomeQaMenu'):trigger;
 if(parent?.open)parent.close();
 render();if(!dialog.open)dialog.showModal();
},true);
dialog.addEventListener('close',()=>opener?.focus());
let renderedLang=document.documentElement.lang;
new MutationObserver(()=>{const lang=document.documentElement.lang;if(lang!==renderedLang){renderedLang=lang;render();}}).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
window.pdBookingPayment=Object.freeze({draftLine:()=>selected()?'Предпочтительный способ оплаты: '+selected():''});
render();
})();
