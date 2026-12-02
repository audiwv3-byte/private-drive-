/* Translate display copy while retaining technical identifiers, routes and role values. */
'use strict';
const acorn=require(process.env.PD_ACORN||'./wording-tools/node_modules/acorn');
const parse5=require(process.env.PD_PARSE5||'./wording-tools/node_modules/parse5');
const words={
 'пилот':'водитель','пилота':'водителя','пилоту':'водителю','пилотом':'водителем','пилоте':'водителе','пилоты':'водители','пилотов':'водителей','пилотам':'водителям','пилотами':'водителями','пилотах':'водителях',
 'pilot':'driver','pilots':'drivers',
 'pilotas':'vairuotojas','piloto':'vairuotojo','pilotui':'vairuotojui','pilotą':'vairuotoją','pilotu':'vairuotoju','pilote':'vairuotojau','pilotai':'vairuotojai','pilotų':'vairuotojų','pilotams':'vairuotojams','pilotus':'vairuotojus','pilotais':'vairuotojais','pilotuose':'vairuotojuose'
};
const wordPattern=new RegExp('(?<![\\p{L}\\p{N}_./:-])('+Object.keys(words).sort((a,b)=>b.length-a.length).join('|')+')(?![\\p{L}\\p{N}_/-])','giu');
function prose(text,{technical=false}={}){
 return text.replace(wordPattern,word=>{
  const key=word.toLowerCase();if(technical&&['pilot','pilots'].includes(key)&&word===key)return word;
  const value=words[key];if(word===word.toUpperCase())return value.toUpperCase();
  return word[0]===word[0].toUpperCase()?value[0].toUpperCase()+value.slice(1):value;
 });
}
function edits(source,changes){
 const sorted=changes.sort((a,b)=>b.start-a.start);let last=source.length;
 for(const change of sorted){if(change.end>last)throw Error('Overlapping wording replacements');source=source.slice(0,change.start)+change.value+source.slice(change.end);last=change.start}
 return source;
}
function literal(value){
 if(/^\s*(?:SELECT|INSERT|CREATE|UPDATE|DELETE|ALTER|PRAGMA)\b/i.test(value))return prose(value,{technical:true});
 if(/<(?:!doctype|html|div|script|section|p|button|a|form|input|label|table|span|h[1-6]|style|main|body)\b/i.test(value))return html(value);
 const technical=!/\s/.test(value)||/^[.#/\[]/.test(value)||/\b(?:role|class|id)\s*=|\bfunction\b|=>|document\./.test(value);
 return prose(value,{technical});
}
function javascript(source){
 const protectedRanges=[];
 const masked=source.replace(/{{[\s\S]*?}}|{%[\s\S]*?%}/g,(value,start)=>{protectedRanges.push([start,start+value.length]);return value.startsWith('{{')?'0'+' '.repeat(value.length-1):' '.repeat(value.length)});
 let tree;try{tree=acorn.parse(masked,{ecmaVersion:'latest',sourceType:'script',allowReturnOutsideFunction:true})}catch(error){
  // Incomplete JavaScript fragments embedded in Python strings retain Latin protocol values.
  return prose(source,{technical:true});
 }
 const changes=[];
 function walk(node){
  if(!node||typeof node!=='object')return;
  if(node.type==='Literal'&&typeof node.value==='string'&&!protectedRanges.some(([a,b])=>node.start<b&&node.end>a)){
   const next=literal(node.value);if(next!==node.value)changes.push({start:node.start,end:node.end,value:JSON.stringify(next)});return;
  }
  if(node.type==='TemplateElement'){
   const raw=source.slice(node.start,node.end);const next=/<[a-z]/i.test(raw)?html(raw):literal(raw);
   if(next!==raw)changes.push({start:node.start,end:node.end,value:next});return;
  }
  for(const [key,value]of Object.entries(node))if(!['start','end'].includes(key)){if(Array.isArray(value))value.forEach(walk);else if(value&&typeof value==='object')walk(value)}
 }
 walk(tree);const result=edits(source,changes);
 // Parsing masked output confirms that changing labels has not broken executable JavaScript.
 acorn.parse(result.replace(/{{[\s\S]*?}}|{%[\s\S]*?%}/g,v=>v.startsWith('{{')?'0'+' '.repeat(v.length-1):' '.repeat(v.length)),{ecmaVersion:'latest',allowReturnOutsideFunction:true});return result;
}
function html(source){
 const document=parse5.parseFragment(source,{sourceCodeLocationInfo:true}),changes=[];
 const escapeText=value=>value.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
 function walk(node){
  const location=node.sourceCodeLocation;
  if(node.nodeName==='#text'&&location){
   const parent=node.parentNode?.tagName;
   if(parent==='style')return;
   const raw=source.slice(location.startOffset,location.endOffset);
   const next=parent==='script'?javascript(raw):escapeText(prose(node.value));
   if(parent==='script'?next!==raw:prose(node.value)!==node.value)changes.push({start:location.startOffset,end:location.endOffset,value:next});return;
  }
  for(const attribute of node.attrs||[]){
   if(!['title','alt','placeholder','aria-label'].includes(attribute.name))continue;
   const next=prose(attribute.value);const range=location?.attrs?.[attribute.name];
   if(range&&next!==attribute.value)changes.push({start:range.startOffset,end:range.endOffset,value:attribute.name+'="'+escapeText(next).replace(/"/g,'&quot;')+'"'});
  }
  for(const child of node.childNodes||[])walk(child);if(node.content)walk(node.content);
 }
 walk(document);return edits(source,changes);
}
module.exports={prose,literal,javascript,html};
if(require.main===module){let input='';process.stdin.setEncoding('utf8');process.stdin.on('data',chunk=>input+=chunk);process.stdin.on('end',()=>{try{const request=JSON.parse(input);const fn={literal,javascript,html,prose}[request.kind];if(!fn)throw Error('Unknown source kind');process.stdout.write(JSON.stringify(request.values.map(value=>fn(value))))}catch(error){process.stderr.write(error.stack);process.exitCode=1}})}
