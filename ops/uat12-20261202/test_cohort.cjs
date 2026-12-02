'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {JSDOM}=require(process.env.PD_JSDOM||'../launch-review-20261109/node_modules/jsdom');
const source=fs.readFileSync(path.join(__dirname,'cohort-cabinet.js'),'utf8'),first=['license_front','license_back','car_front','car_rear','car_interior'];
function setup(user){
 const dom=new JSDOM('<body><header class="pd-branded-header"></header><section id="step14"><a href="/pilot-registration">Стать водителем</a></section><section id="adminHidden"><div id="pdDriverApplicationsList"></div></section></body>',{url:'https://private-drive.test',runScripts:'outside-only',pretendToBeVisual:true}),w=dom.window,calls=[];
 let current=structuredClone(user),reviews=0;
 w.HTMLDialogElement.prototype.showModal=function(){this.open=true};w.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new w.Event('close'))};w.HTMLElement.prototype.scrollIntoView=()=>{};
 Object.assign(w,{PD_LANG:'ru',initData:'SYNTHETIC_OWN_AUTH',pdOnboardingUser:structuredClone(user),setInterval:()=>{},pdL:x=>x,message:()=>{},
  api:async url=>{calls.push({url});if(url==='/api/me')return structuredClone(current);if(url==='/api/driver/work')return {orders:[]};throw Error('Unexpected API')},
  fetch:async(url,options)=>{calls.push({url,options});if(options.method==='POST'){const application=JSON.parse(options.body.get('application'));current={...current,driver_application:{...application,stage:1,status:'pending',document_sides:first}};return {ok:true,json:async()=>({ok:true})}}return {ok:false}},
  pdLoadDriverApplications:async()=>{reviews++;w.document.getElementById('pdDriverApplicationsList').textContent='Synthetic owner review'}
 });
 w.eval(source);return {w,d:w.document,calls,close:()=>w.close(),get reviews(){return reviews}};
}
const passenger={id:101,registered:true,admin:false,name:'Test Driver',phone:'+37060000000'};
(async()=>{
 for(const user of [{...passenger,registered:false},{...passenger,admin:true}]){const s=setup(user);await assert.rejects(()=>s.w.pdOpenDriverRegistration());assert(!s.d.getElementById('pdPilotAccount'));s.close()}
 {
  const s=setup(passenger);assert.equal(s.d.querySelector('#step14 a').textContent,'Стать водителем');await s.d.querySelector('#step14 a').onclick({preventDefault(){}});
  assert(s.d.getElementById('pdPilotAccount'));assert(!s.w.pdOnboardingUser.driver_application,'Draft must not become a server-side approval');
  assert.equal(s.d.querySelectorAll('#pdPilotAccount input[type=file]').length,5);
  assert(s.d.getElementById('pdDriverNewConsent').required);assert(!s.d.getElementById('pdPilotOwn_vehicle'));
  const form=s.d.getElementById('pdPilotOwnForm');await form.onsubmit({preventDefault(){}});assert(!s.calls.some(c=>c.options?.method==='POST'));
  s.d.getElementById('pdDriverNewConsent').checked=true;form.reportValidity=()=>true;
  await form.onsubmit({preventDefault(){}});assert(!s.calls.some(c=>c.options?.method==='POST'),'Missing documents must block submission');
  for(const side of first)Object.defineProperty(s.d.getElementById('pdPilotOwn_'+side),'files',{value:[new s.w.File(['synthetic-image'],side+'.jpg',{type:'image/jpeg'})]});
  await form.onsubmit({preventDefault(){}});
  const sent=s.calls.find(c=>c.options?.method==='POST');assert(sent);assert.equal(sent.url,'/api/driver/application');assert.equal(sent.options.headers['X-Telegram-Init-Data'],'SYNTHETIC_OWN_AUTH');
  const body=JSON.parse(sent.options.body.get('application'));assert.deepEqual(body,{name:'Test Driver',phone:'+37060000000'});assert(first.every(side=>sent.options.body.get(side)));
  assert.equal(s.w.pdOnboardingUser.driver_application.status,'pending');assert(!s.d.getElementById('pdPilotOwnSave'));assert.equal(s.d.querySelector('#step14 a').textContent,'Кабинет водителя');s.close();
 }
 {
  const s=setup(passenger);assert(s.d.getElementById('pdDriverReviewEntry').hidden);await assert.rejects(()=>s.w.pdOpenDriverReview());assert.equal(s.reviews,0);s.close();
  const owner=setup({...passenger,admin:true});assert(!owner.d.getElementById('pdDriverReviewEntry').hidden);await owner.w.pdOpenDriverReview();
  assert(owner.d.querySelector('#pdDriverReview #pdDriverApplicationsList'));assert.equal(owner.reviews,1);
  owner.d.getElementById('pdDriverReview').close();assert(owner.d.querySelector('#adminHidden #pdDriverApplicationsList'));assert(!owner.d.getElementById('pdDriverReview'));owner.close();
 }
 {
  const s=setup({...passenger,pilot_access:false,driver_application:{status:'approved',stage:2,name:'Test Driver',phone:passenger.phone,document_sides:first}});await s.w.pdOpenPilotAccount();
  const work=[...s.d.querySelectorAll('#pdPilotAccount button')].find(b=>b.textContent==='Назначенные поездки');await work.onclick();assert(!s.calls.some(c=>c.url==='/api/driver/work'));s.close();
 }
 console.log('PASS UAT12 onboarding: signed registered applicant, consent and five required photos, pending review, owner-only review UI, revoked work access');
})().catch(error=>{console.error(error);process.exitCode=1});
