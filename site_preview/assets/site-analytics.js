(() => {
  'use strict';

  const endpoint = 'https://private-drive-dispatcher-staging.onrender.com/site-events';
  const preference = 'pd-site-analytics-v1';
  const sessionKey = 'pd-site-visit-v1';
  const label = /^[a-z0-9][a-z0-9_.-]{0,47}$/i;
  const page = location.pathname.replace(/^\/index\.html$/, '/');
  let storage;
  try {
    storage = { choices: window.localStorage, visits: window.sessionStorage };
    storage.choices.getItem(preference);
  } catch (_) { return; }

  function attribution() {
    const params = new URLSearchParams(location.search);
    const tag = params.get('utm_source');
    const campaign = params.get('utm_campaign');
    let source = 'direct';
    if (tag && label.test(tag)) {
      source = tag;
    } else if (document.referrer) {
      try {
        const referrer = new URL(document.referrer);
        if (referrer.origin !== location.origin && label.test(referrer.hostname)) {
          source = referrer.hostname;
        }
      } catch (_) {}
    }
    return { source, campaign: campaign && label.test(campaign) ? campaign : '' };
  }

  function visit() {
    const now = Date.now();
    const stored = JSON.parse(storage.visits.getItem(sessionKey) || 'null');
    const current = stored && now - stored.seen < 30 * 60 * 1000
      ? stored : { visit: crypto.randomUUID().replaceAll('-', ''), ...attribution() };
    current.seen = now;
    storage.visits.setItem(sessionKey, JSON.stringify(current));
    return current;
  }

  function send(event) {
    try {
      if (storage.choices.getItem(preference) !== 'allow') return;
      const { visit: id, source, campaign } = visit();
      fetch(endpoint, {
        method: 'POST', keepalive: true, credentials: 'omit',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ visit: id, page, event, source, campaign }),
      }).catch(() => {});
    } catch (_) {}
  }

  function viewed() {
    send('view');
    if (page === '/order-map.html') send('booking');
  }

  const panel = document.createElement('dialog');
  panel.className = 'pd-analytics-consent';
  panel.setAttribute('aria-labelledby', 'pd-analytics-title');
  panel.setAttribute('aria-describedby', 'pd-analytics-description');
  panel.innerHTML = '<h2 id="pd-analytics-title" tabindex="-1">Разрешить аналитику?</h2>' +
    '<p id="pd-analytics-description">Собираем статистику посещений, источников перехода и открытий формы заказа. Без аналитики сайт и бронирование работают как обычно.</p>' +
    '<div class="pd-analytics-actions">' +
    '<button type="button" data-analytics="allow">Разрешить</button>' +
    '<button type="button" data-analytics="deny">Отклонить</button></div>' +
    '<a href="/privacy.html#site-analytics">Подробнее об аналитике</a>';

  const settings = document.createElement('button');
  settings.className = 'pd-analytics-settings';
  settings.type = 'button';
  settings.textContent = 'Настройки аналитики';
  settings.setAttribute('aria-haspopup', 'dialog');

  function openPanel() {
    if (panel.open) return;
    panel.showModal();
    panel.querySelector('h2').focus();
  }

  function applyChoice(choice) {
    try {
      const previous = storage.choices.getItem(preference);
      storage.choices.setItem(preference, choice);
      if (choice === 'deny') storage.visits.removeItem(sessionKey);
      else if (previous !== 'allow') viewed();
    } catch (_) {
      // If the preference cannot be saved, do not start analytics.
    } finally {
      panel.close();
      settings.focus({ preventScroll: true });
    }
  }

  settings.addEventListener('click', openPanel);
  panel.addEventListener('click', event => {
    const choice = event.target.closest('button[data-analytics]')?.dataset.analytics;
    if (choice === 'allow' || choice === 'deny') applyChoice(choice);
  });
  panel.addEventListener('cancel', event => {
    event.preventDefault();
    // Closing a first-visit prompt does not grant consent. In settings, Escape leaves the previous choice alone.
    if (!storage.choices.getItem(preference)) applyChoice('deny');
    else panel.close();
  });

  document.body.append(settings, panel);
  window.pdSiteEvent = send;
  const savedChoice = storage.choices.getItem(preference);
  // A direct link to the booking map should remain unobstructed.
  if (page !== '/order-map.html' && savedChoice !== 'allow' && savedChoice !== 'deny') openPanel();
  viewed();
})();
