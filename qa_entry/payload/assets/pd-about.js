/* Public gallery contains only photographs explicitly published by an administrator. */
(()=>{
 'use strict';
 const root=document.getElementById('pdAboutRoot');if(!root)return;
 const t=JSON.parse(document.getElementById('pdAboutText').textContent);
 const $=id=>document.getElementById(id);
 let photos=[],filter='all',loaded=false,busy=false;
 const isAdmin=()=>typeof admin!=='undefined'&&admin===true;
 const headers=()=>({'X-Telegram-Init-Data':typeof initData==='string'?initData:''});
 function updateAdmin(){$('pdAboutPhotoAdmin').hidden=!isAdmin()}
 function selectTab(name,focus=false){
  for(const key of ['info','photos']){
   const button=$('pdAbout'+(key==='info'?'Info':'Photos')+'Tab'),selected=key===name;
   button.setAttribute('aria-selected',String(selected));button.tabIndex=selected?0:-1;
   $('pdAbout'+(key==='info'?'Info':'Photos')).hidden=!selected;
   if(selected&&focus)button.focus();
  }
  updateAdmin();if(name==='photos')loadPhotos();
 }
 root.querySelector('.pd-about-tabs').addEventListener('click',event=>{const button=event.target.closest('[data-about-tab]');if(button)selectTab(button.dataset.aboutTab)});
 root.querySelector('.pd-about-tabs').addEventListener('keydown',event=>{
  if(['ArrowLeft','ArrowRight','Home','End'].includes(event.key)){
   event.preventDefault();const active=$('pdAboutInfoTab').getAttribute('aria-selected')==='true';
   selectTab(event.key==='Home'?'info':event.key==='End'?'photos':active?'photos':'info',true);
  }
 });
 root.querySelector('.pd-about-filters').addEventListener('click',event=>{
  const button=event.target.closest('[data-about-filter]');if(!button)return;
  filter=button.dataset.aboutFilter;
  root.querySelectorAll('[data-about-filter]').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
  renderPhotos();
 });
 function status(message){$('pdAboutPhotoStatus').textContent=message}
 function renderPhotos(){
  const grid=$('pdAboutPhotoGrid');grid.replaceChildren();
  const visible=photos.filter(p=>filter==='all'||p.category===filter);
  status(visible.length?'':photos.length?t.filteredEmpty:t.empty);
  for(const photo of visible){
   const figure=document.createElement('figure');figure.className='pd-about-photo';
   const button=document.createElement('button');button.type='button';button.className='pd-about-photo-open';button.setAttribute('aria-label',photo.caption);
   const img=document.createElement('img');img.src=photo.url;img.alt=photo.caption;img.loading='lazy';img.decoding='async';button.append(img);
   button.onclick=()=>{$('pdAboutLargePhoto').src=photo.url;$('pdAboutLargePhoto').alt=photo.caption;$('pdAboutLargeCaption').textContent=photo.caption;$('pdAboutLightbox').showModal()};
   const caption=document.createElement('figcaption'),category=document.createElement('span');category.className='pd-about-photo-category';category.textContent=t[photo.category]||'';caption.append(category,document.createTextNode(photo.caption));figure.append(button,caption);
   if(isAdmin()){
    const hide=document.createElement('button');hide.type='button';hide.className='pd-about-hide';hide.textContent=t.hide;
    hide.onclick=async()=>{hide.disabled=true;try{const response=await fetch('/api/admin/about-photos/'+encodeURIComponent(photo.id)+'/visibility',{method:'POST',headers:{...headers(),'Content-Type':'application/json'},body:JSON.stringify({published:false})});const result=await response.json();if(!response.ok)throw Error(result.error||t.error);photos=photos.filter(p=>p.id!==photo.id);renderPhotos();$('pdAboutUploadStatus').textContent=t.hidden}catch(error){$('pdAboutUploadStatus').textContent=error.message;hide.disabled=false}};
    figure.append(hide);
   }
   grid.append(figure);
  }
 }
 async function loadPhotos(force=false){
  if(busy)return;if(loaded&&!force){renderPhotos();return}busy=true;status(t.loading);$('pdAboutPhotoRetry').hidden=true;
  try{const response=await fetch('/api/about/photos',{cache:'no-store'});if(!response.ok)throw Error(t.error);const data=await response.json();photos=Array.isArray(data.photos)?data.photos:[];loaded=true;renderPhotos()}
  catch(error){status(t.error);$('pdAboutPhotoRetry').hidden=false}
  finally{busy=false}
 }
 $('pdAboutPhotoRetry').onclick=()=>loadPhotos(true);
 $('pdAboutClosePhoto').onclick=()=>$('pdAboutLightbox').close();
 $('pdAboutLightbox').addEventListener('close',()=>{$('pdAboutLargePhoto').removeAttribute('src')});
 $('pdAboutUpload').addEventListener('submit',async event=>{
  event.preventDefault();if(!isAdmin())return;
  const file=$('pdAboutFile').files[0],caption=$('pdAboutCaption').value.trim(),notice=$('pdAboutUploadStatus');
  if(!file||!caption||!$('pdAboutPublishConsent').checked){notice.textContent=t.required;return}
  if(file.size>6*1024*1024){notice.textContent=t.file;return}
  const form=new FormData();form.append('photo',file);form.append('caption',caption);form.append('category',$('pdAboutCategory').value);form.append('publish_confirmed','1');
  const submit=$('pdAboutPublish');submit.disabled=true;notice.textContent=t.publishing;
  try{const response=await fetch('/api/admin/about-photos',{method:'POST',headers:headers(),body:form});const result=await response.json();if(!response.ok)throw Error(result.error||t.error);$('pdAboutUpload').reset();notice.textContent=t.published;root.querySelector('[data-about-filter="all"]').click();await loadPhotos(true)}
  catch(error){notice.textContent=error.message}finally{submit.disabled=false}
 });
 root.querySelector('[data-about-book]').addEventListener('click',event=>{if(typeof go==='function'){event.preventDefault();go(11)}});
 function addNav(){
  const nav=$('mainNav');if(!nav||nav.querySelector('[data-about-nav]'))return;
  const button=document.createElement('button');button.type='button';button.className='secondary';button.dataset.aboutNav='1';button.textContent=t.title;button.onclick=()=>go(15);nav.append(button);
 }
 if(typeof go==='function'){
  const previous=go;go=function(n){previous(n);if(n===15){updateAdmin();if(!$('pdAboutPhotos').hidden)loadPhotos()}};
  addNav();const nav=$('mainNav');if(nav)new MutationObserver(addNav).observe(nav,{childList:true});
 }
 updateAdmin();if(location.hash==='#photos')selectTab('photos');
})();
