/* A return link is a locator, never payment evidence or Telegram credentials. */
(()=>{'use strict';
 const locator=new URLSearchParams(location.search).get('state')||'';
 const state=/^trip_[A-Za-z0-9_-]{32}$/.test(locator)?locator:'trips';
 const link=document.getElementById('returnToTrip');
 const target='https://t.me/Privatdraivbot/paymentqa?startapp='+encodeURIComponent(state);
 link.href=target;
 // Invoke Telegram's OS handler without navigating away to a t.me web page.
 // The HTTPS button stays on this page if automatic activation is blocked.
 const native='tg://resolve?domain=Privatdraivbot&appname=paymentqa&startapp='+encodeURIComponent(state);
 try{location.assign(native);}catch(_){}
})();
