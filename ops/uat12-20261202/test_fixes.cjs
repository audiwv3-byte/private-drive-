'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {JSDOM}=require(process.env.PD_JSDOM||'../launch-review-20261109/node_modules/jsdom');
const root=__dirname,checks=[];
const source=fs.readFileSync(process.env.PD_CABINET_FILE||path.join(root,'pilot-cabinet.js'),'utf8');new vm.Script(source);
const docs=['license_front','license_back','car_front','car_rear','car_interior','registration_front','ltsa','activity','insurance','portrait'];
const applicant=(status='approved',stage=2)=>({id:101,registered:true,admin:false,driver_application:{name:"Synthetic Driver",phone:'+37060000000',city:'Vilnius',vehicle:'Test Car',vehicle_year:2020,plate:'ABC123',seats:4,stage,status,document_sides:docs}});
function setup(user,lang='ru'){
 const dom=new JSDOM('<body><header class="pd-branded-header"></header><main id="passenger">Passenger</main></body>',{url:'https://private-drive.test',runScripts:'outside-only',pretendToBeVisual:true}),w=dom.window,calls=[],revoked=[];
 let current=user,posted=false;
 w.HTMLDialogElement.prototype.showModal=function(){this.open=true};w.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new w.Event('close'))};w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.URL.createObjectURL=()=> 'blob:synthetic';w.URL.revokeObjectURL=value=>revoked.push(value);
 Object.assign(w,{PD_LANG:lang,pdOnboardingUser:user,initData:'SYNTHETIC_LOCAL_ONLY',setInterval:()=>{},message:()=>{},pdL:x=>x,
 api:async url=>{calls.push({url});if(url==='/api/me')return structuredClone(current);if(url==='/api/driver/work')return {orders:[{id:24,status:'Подтверждена',origin:'Vilnius',destination:'Trakai'}]};throw Error('Unexpected API '+url)},
 pdOpenLiveTripV4:async id=>calls.push({trip:id}),
 fetch:async(url,options)=>{calls.push({url,options});if(options.method==='POST'){posted=true;const body=JSON.parse(options.body.get('application'));current={...current,driver_application:{...current.driver_application,...body,status:'pending'}};return {ok:true,json:async()=>({ok:true})}}return {ok:true,blob:async()=>new w.Blob(['synthetic-photo'])}}
 });
 w.eval(source);return {w,d:w.document,calls,revoked,close:()=>w.close(),setUser:value=>{current=value},get posted(){return posted}};
}
const click=async(s,text)=>{const b=[...s.d.querySelectorAll('button')].find(x=>x.textContent===text);assert(b,'Missing button '+text);await b.onclick()};
(async()=>{
 for(const user of [{id:202,registered:true},{...applicant(),admin:true}]){const s=setup(user);assert(s.d.getElementById('pdPilotAccountEntry').hidden);await assert.rejects(()=>s.w.pdOpenPilotAccount());assert(!s.d.getElementById('pdPilotAccount'));s.close()}
 checks.push('passenger_and_admin_cannot_open_pilot_account');
 for(const lang of ['ru','en','lt']){
  const s=setup(applicant(),lang);assert(!s.d.getElementById('pdPilotAccountEntry').hidden);await s.w.pdOpenPilotAccount();
  assert(s.d.getElementById('pdPilotOwnForm'));assert(s.d.body.classList.contains('pd-pilot-cabinet'));
  assert.equal(s.d.querySelector('.pd-pilot-identity-name').textContent,"Synthetic Driver");
  assert.equal(s.d.querySelector('.pd-pilot-identity-plate').textContent,'ABC123');
  const portrait=s.calls.find(c=>c.url==='/api/driver/documents/101/portrait');assert(portrait);assert.equal(portrait.options.cache,'no-store');assert.equal(portrait.options.headers['X-Telegram-Init-Data'],'SYNTHETIC_LOCAL_ONLY');
  assert.equal(s.d.getElementById('pdPilotOwn_name').value,"Synthetic Driver");
  assert.equal(s.d.getElementById('pdPilotOwn_insurance').disabled,false);
  assert.equal(s.d.getElementById('pdPilotOwn_insurance').required,false);
  assert.equal(s.d.querySelectorAll('#pdPilotAccount input[type=file]').length,11);
  const form=s.d.getElementById('pdPilotOwnForm');s.d.getElementById('pdPilotOwn_name').value="Changed Driver";
  await form.onsubmit({preventDefault(){}});assert(s.posted);assert.equal(s.d.getElementById('pdPilotOwn_name').value,"Changed Driver");
  assert.equal(s.d.querySelector('.pd-pilot-identity-name').textContent,"Changed Driver");
  const post=s.calls.find(c=>c.options?.method==='POST');assert.equal(post.options.headers['X-Telegram-Init-Data'],'SYNTHETIC_LOCAL_ONLY');
  const payload=JSON.parse(post.options.body.get('application'));assert(!('telegram_id'in payload));assert(!('status'in payload));assert(!('admin'in payload));
  s.d.getElementById('pdPilotAccount').close();assert(!s.d.body.classList.contains('pd-pilot-cabinet'));assert(!s.d.getElementById('pdPilotAccount'));s.close();
 }
 checks.push('ru_en_lt_profile_and_documents_save_own_fields_with_telegram_auth_and_review_status');
 {
  const s=setup(applicant());await s.w.pdOpenPilotAccount();await new Promise(resolve=>setImmediate(resolve));
  assert(s.d.querySelector('#pdPilotIdentity img'));assert(s.d.querySelector('.pd-pilot-photo-placeholder').hidden);
  s.d.getElementById('pdPilotAccount').close();assert(s.revoked.includes('blob:synthetic'));s.close();
  const user=applicant();user.driver_application.document_sides=[];const missing=setup(user);await missing.w.pdOpenPilotAccount();
  assert(!missing.calls.some(c=>c.url.includes('/portrait')));assert(!missing.d.querySelector('.pd-pilot-photo-placeholder').hidden);missing.close();
 }
 checks.push('identity_photo_uses_own_private_portrait_cleans_up_on_close_and_shows_placeholder_when_missing');
 {
  const s=setup(applicant('pending',1));await s.w.pdOpenPilotAccount();
  assert(!s.d.getElementById('pdPilotOwnSave'));assert(s.d.getElementById('pdPilotOwn_name').disabled);
  await click(s,'Назначенные поездки');assert(!s.calls.some(c=>c.url==='/api/driver/work'));s.close();
 }
 checks.push('first_stage_pending_is_read_only_and_cannot_access_trips');
 {
  const user=applicant('stage2',1);user.driver_application.document_sides=docs.slice(0,5);
  const s=setup(user);await s.w.pdOpenPilotAccount();assert(s.d.getElementById('pdPilotOwn_insurance').required);assert(!s.d.getElementById('pdPilotOwn_registration_back').required);
  await click(s,'Посмотреть сохранённое фото');const doc=s.calls.find(c=>c.url.includes('/api/driver/documents/'));
  assert.equal(doc.url,'/api/driver/documents/101/license_front');assert.equal(doc.options.cache,'no-store');
  s.d.getElementById('pdPilotAccount').close();assert.deepEqual(s.revoked,['blob:synthetic']);s.close();
 }
 checks.push('stage_two_unlocks_missing_required_documents_and_previews_own_photo_without_cache');
 {
  const s=setup(applicant());await s.w.pdOpenPilotAccount();await click(s,'Назначенные поездки');assert(s.calls.some(c=>c.url==='/api/driver/work'));
  await click(s,'Открыть поездку и карту');assert(s.calls.some(c=>c.trip===24));
  s.setUser(applicant('pending'));await click(s,'Обновить поездки');assert(![...s.d.querySelectorAll('button')].some(b=>b.textContent==='Открыть поездку и карту'));s.close();
 }
 checks.push('approved_pilot_sees_assigned_trips_and_revocation_removes_work_controls');
 const notices=fs.readFileSync(path.join(root,'release/pd_passenger_notices.js'),'utf8');new vm.Script(notices);
 async function noticeTest(payment,options={}){
  const dom=new JSDOM('<body></body>',{url:'https://private-drive.test',runScripts:'outside-only',pretendToBeVisual:true}),w=dom.window;let poll;const calls=[];
  Object.assign(w,{PD_LANG:'ru',initData:'SYNTHETIC',pdOnboardingUser:{id:101,registered:true},admin:false,setInterval:()=>{},setTimeout:fn=>{poll=fn},
  api:async url=>{calls.push(url);if(url==='/api/passenger/notices')return {events:[{kind:'payment',key:'synthetic-payment',order_id:24,amount:'1'},...(options.next?[{kind:'arrived',key:'synthetic-arrived',order_id:24}]:[])]};if(options.offline)throw Error('offline');if(options.pilot)w.document.body.classList.add('pd-pilot-cabinet');return payment},
  pdSimpleDialog:title=>{const d=w.document.createElement('dialog');d.append(title);w.document.body.append(d);return d}});
  w.eval(notices);await poll();const result={dialogs:w.document.querySelectorAll('dialog').length,text:w.document.body.textContent,calls};w.close();return result;
 }
 for(const payment_status of ['Оплачено','Перевод на проверке','Криптоперевод на проверке','Возвращено','unrecognized'])assert.equal((await noticeTest({status:'Подтверждена',payment_status,price:'125'})).dialogs,0);
 for(const status of ['Отменена','Выполнена','В пути','Новая'])assert.equal((await noticeTest({status,payment_status:'Не оплачено',price:'125'})).dialogs,0);
 for(const price of ['',0,-1,'bad'])assert.equal((await noticeTest({status:'Подтверждена',payment_status:'Не оплачено',price})).dialogs,0);
 const due=await noticeTest({status:'Подтверждена',payment_status:'Не оплачено',price:'125'});assert.equal(due.dialogs,1);assert.match(due.text,/125 €/);
 assert.equal((await noticeTest(null,{offline:true})).dialogs,0);
 assert.equal((await noticeTest({status:'Подтверждена',payment_status:'Не оплачено',price:'125'},{pilot:true})).dialogs,0);
 const next=await noticeTest({status:'Подтверждена',payment_status:'Оплачено',price:'125'},{next:true});assert.equal(next.dialogs,1);assert.match(next.text,/Машина прибыла/);
 checks.push('payment_notice_rechecks_current_ledger_skips_paid_review_cancelled_and_invalid_amounts_and_preserves_later_events');
 const result={passed:true,checks};fs.writeFileSync(path.join(root,'fix-test-report.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));
})().catch(error=>{console.error(error);process.exitCode=1});
