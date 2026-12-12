/* Focused JS unit contracts with a tiny DOM fixture. No browser/Telegram claims. */
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=name=>fs.readFileSync(path.join(__dirname,'integrated',name),'utf8');
const state='trip_'+'x'.repeat(32);
const link='https://t.me/Privatdraivbot/paymentqa?startapp='+state;
const native='tg://resolve?domain=Privatdraivbot&appname=paymentqa&startapp='+state;
function handoff(query,blocked=false){
 const anchor={hidden:false},targets=[];
 const sandbox={URLSearchParams,encodeURIComponent,document:{getElementById:()=>anchor},
  location:{search:query,assign:u=>{targets.push(u);if(blocked)throw Error('activation blocked');}}};
 vm.runInNewContext(source('return.js'),sandbox);
 return {anchor,targets};
}
test('return automatically targets the existing named Mini App',()=>{
 const r=handoff('?state='+state+'&paid=true');assert.deepEqual(r.targets,[native]);assert.equal(r.anchor.href,link);assert.equal(r.anchor.hidden,false);
});
test('blocked activation preserves the return button',()=>{
 const r=handoff('?state='+state,true);assert.equal(r.anchor.hidden,false);assert.equal(r.anchor.href,link);
});
test('missing or malformed legacy locator opens My Trips in the same Mini App',()=>{
 for(const query of ['','?state=unknown','?state=https://untrusted.invalid&paid=true']){
  const r=handoff(query);assert.deepEqual(r.targets,['tg://resolve?domain=Privatdraivbot&appname=paymentqa&startapp=trips']);
  assert.equal(r.anchor.href,'https://t.me/Privatdraivbot/paymentqa?startapp=trips');assert.equal(r.anchor.hidden,false);
 }
});
async function bridge({start='',pending=null,deny=false,denySession=false}={}){
 const ids=new Map(),events={},listeners={},calls=[],opened=[],screens=[],navigations=[],stored=new Map(),nodes=[];
 if(pending)stored.set('pdQaPaymentTrip',JSON.stringify(pending));
 function node(tag){return {tag,style:{},children:[],classList:{contains:()=>false},
  append(...items){this.children.push(...items);for(const n of items)if(n.id)ids.set(n.id,n);},
  prepend(...items){this.append(...items);},setAttribute(){},addEventListener(){},querySelector(){return null;}};}
 const document={hidden:false,body:node('body'),getElementById:id=>ids.get(id)||null,
  createElement:tag=>{const n=node(tag);nodes.push(n);return n;},querySelector:()=>null,querySelectorAll:()=>[],
  addEventListener:(name,fn)=>{listeners[name]=fn;}};
 const window={Telegram:{WebApp:{initData:'fixture=valid&auth_date=123'+(start?'&start_param='+start:''),
  ready(){},onEvent:(name,fn)=>{events[name]=fn;}}},pdOpenTripProgress:async id=>{opened.push(id);},go:n=>screens.push(n)};
 const reply=(data,status=200)=>({ok:status<400,json:async()=>data,clone(){return this;}});
 window.fetch=async (url,options={})=>{
  calls.push({url,options});
  if(url==='/integrated/session')return denySession?reply({error:'telegram_launch_required'},401):reply({csrf:'local-csrf',url:JSON.parse(options.body).role==='passenger'?'/payment-qa/':'/dispatch'});
  if(url==='/integrated/resume'||url.startsWith('/qa/orders/by-uuid/'))return deny?reply({error:'order_not_found'},404):reply({order:{id:42,dispatch_order_id:'local-owned-uuid'}});
  if(url==='/api/route')return JSON.parse(options.body).broken?reply({available:false},503):reply({available:true,quote_id:'local-quote-id'});
  if(url==='/api/order')return reply({order_id:42,dispatch_order_id:'local-owned-uuid'});
  throw Error('unexpected fixture URL '+url);
 };
 const sandbox={window,document,URL,URLSearchParams,encodeURIComponent,JSON,Error,
  location:{pathname:'/payment-qa/',search:'',href:'https://qa.invalid/payment-qa/',assign:u=>navigations.push(u)},
  sessionStorage:{getItem:k=>stored.get(k)||null,setItem:(k,v)=>stored.set(k,v),removeItem:k=>stored.delete(k)},
  setInterval:()=>1,clearInterval(){},alert(){}};
 vm.runInNewContext(source('bridge.js'),sandbox);
 const settle=async()=>{for(let i=0;i<5;i++)await new Promise(setImmediate);};
 await settle();return {window,document,calls,opened,screens,navigations,stored,events,listeners,ids,settle};
}
test('verified-start handoff opens that order once; passenger QA controls stay hidden',async()=>{
 const b=await bridge({start:state});assert.deepEqual(b.opened,[42]);
 const req=b.calls.find(c=>c.url==='/integrated/resume');assert.deepEqual(JSON.parse(req.options.body),{start_param:state});
 assert.match(req.options.headers['X-Telegram-Init-Data'],/start_param=trip_/);
 b.events.activated();b.listeners.visibilitychange();await b.settle();assert.deepEqual(b.opened,[42]);
 assert.equal(b.ids.has('pdIntegratedRoles'),false);
});

test('operator start exposes existing QA roles only after authenticated bootstrap',async()=>{
 const b=await bridge({start:'qa_debug'});assert.equal(b.ids.has('pdIntegratedRoles'),true);
 assert.deepEqual(b.screens,[8]);assert.equal(b.calls.some(c=>c.url==='/api/order'),false);
 await b.ids.get('pdIntegratedRoles').children.find(n=>n.textContent==='Пассажир').onclick();
 assert.deepEqual(b.navigations,['/payment-qa/?qa_debug=1']);
 const denied=await bridge({start:'qa_debug',denySession:true});assert.equal(denied.ids.has('pdIntegratedRoles'),false);
 assert.deepEqual(denied.screens,[]);
});
test('existing WebView activation resumes stored UUID and clears local locator',async()=>{
 const b=await bridge();b.stored.set('pdQaPaymentTrip',JSON.stringify({order_id:'local-owned-uuid'}));
 b.events.activated();await b.settle();assert.deepEqual(b.opened,[42]);assert.equal(b.stored.has('pdQaPaymentTrip'),false);
 assert.equal(b.calls.filter(c=>c.url==='/qa/orders/by-uuid/local-owned-uuid').length,1);
});
test('denied ownership never opens progress and shows a notice',async()=>{
 const b=await bridge({start:state,deny:true});assert.deepEqual(b.opened,[]);assert.deepEqual(b.screens,[8]);
 assert.match(b.ids.get('pdQaReturnNotice').textContent,/только ваши поездки/);
 b.events.activated();await b.settle();assert.equal(b.calls.filter(c=>c.url==='/integrated/resume').length,1);
 assert.equal(b.calls.some(c=>c.url==='/api/order'),false);
});

test('unknown or generic signed return opens own trips without an order mutation',async()=>{
 for(const start of ['trips','trip_bad','unknown']){
  const b=await bridge({start,pending:{order_id:'stale-local-order'}});
  assert.deepEqual(b.opened,[]);assert.deepEqual(b.screens,[8]);assert.equal(b.stored.has('pdQaPaymentTrip'),false);
  assert.deepEqual(b.calls.map(c=>c.url),['/integrated/session']);
 }
});

test('stale saved UUID falls back once and never creates an order',async()=>{
 const b=await bridge({pending:{order_id:'old-owned-uuid'},deny:true});
 assert.deepEqual(b.opened,[]);assert.deepEqual(b.screens,[8]);assert.equal(b.stored.has('pdQaPaymentTrip'),false);
 b.events.activated();await b.settle();assert.equal(b.calls.length,2);
});

test('return replaces a previously open card with the returned owned order',async()=>{
 const b=await bridge();let closed=0;
 b.ids.set('pdTripStatusQA',{open:true,close(){closed++;b.ids.delete('pdTripStatusQA');}});
 b.stored.set('pdQaPaymentTrip',JSON.stringify({order_id:'local-owned-uuid'}));
 b.events.activated();await b.settle();assert.equal(closed,1);assert.deepEqual(b.opened,[42]);
});
test('order gets last successful server quote; failed recalculation clears it',async()=>{
 const b=await bridge();
 await b.window.fetch('/api/route',{method:'POST',body:'{}'});
 await b.window.fetch('/api/order',{method:'POST',body:'{"request_key":"local-key"}'});
 assert.equal(JSON.parse(b.calls.at(-1).options.body).quote_id,'local-quote-id');
 await b.window.fetch('/api/route',{method:'POST',body:'{"broken":true}'});
 await b.window.fetch('/api/order',{method:'POST',body:'{"request_key":"local-key"}'});
 assert.equal(JSON.parse(b.calls.at(-1).options.body).quote_id,undefined);
});
