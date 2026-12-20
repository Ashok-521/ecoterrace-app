// ═══════════════════════════════════════════
// 🔔 EcoTerrace care reminders (shared by the dashboard and the /demo page)
// Talks to GET /api/reminders and POST /api/garden/<id>/done.
// Everything from the server is inserted with textContent, never innerHTML.
// ═══════════════════════════════════════════
const EcoReminders = (() => {
  const today = () => new Date().toLocaleDateString('en-CA');   // YYYY-MM-DD in the user's own timezone

  (function injectStyle() {
    if (document.getElementById('rm-style')) return;
    const s = document.createElement('style');
    s.id = 'rm-style';
    s.textContent = `
      .rm-section{font-size:.75rem;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:var(--text-muted,#777);margin:.9rem 0 .4rem}
      .rm-section:first-child{margin-top:0}
      .rm-task,.rm-alert{display:flex;align-items:center;gap:.6rem;padding:.6rem .8rem;border-radius:8px;font-size:.9rem;margin-bottom:.45rem;background:var(--green-bg,#e8f5e9);color:var(--text,#222)}
      .rm-task.overdue{background:#fdecea}
      .rm-task .rm-msg{flex:1}
      .rm-task .rm-when{font-size:.75rem;color:var(--text-muted,#777);white-space:nowrap}
      .rm-done{border:none;border-radius:6px;padding:.3rem .7rem;font-size:.8rem;cursor:pointer;background:var(--green-mid,#2e7d32);color:#fff}
      .rm-done:disabled{opacity:.5;cursor:default}
      .rm-alert{background:#fff8e1}
      .rm-alert.info{background:#e3f2fd}
      .rm-empty{color:var(--text-muted,#777);font-style:italic;font-size:.9rem;padding:.4rem 0}
      .rm-chip{display:inline-flex;align-items:center;gap:.3rem;background:var(--green-bg,#e8f5e9);border-radius:20px;padding:.2rem .6rem;font-size:.78rem;margin:.2rem .3rem 0 0}
      .rm-chip.overdue{background:#fdecea}
      .rm-chip button{margin-left:.2rem}
    `;
    document.head.appendChild(s);
  })();

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  async function fetchData(location) {
    const url = '/api/reminders?today=' + today() + '&location=' + encodeURIComponent(location || 'Chennai');
    const res = await fetch(url);
    const data = await res.json();
    if (!data.success) throw new Error(data.message || 'Could not load reminders');
    return data;
  }

  async function markDone(scheduleId, task) {
    const body = { task, done_date: today() };
    if (task === 'harvest') {
      const kg = window.prompt('How many kg did you harvest? (leave empty if you did not weigh it)');
      if (kg === null) return false;                       // cancelled
      if (kg.trim() !== '') body.kg = kg.trim();
    }
    const res = await fetch('/api/garden/' + scheduleId + '/done', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
    });
    const data = await res.json();
    if (!data.success) { window.alert(data.message || 'Could not save'); return false; }
    return true;
  }

  function doneButton(t, onChange) {
    const b = el('button', 'rm-done', t.task === 'harvest' ? 'Harvested' : 'Done');
    b.addEventListener('click', async () => {
      b.disabled = true;
      const ok = await markDone(t.schedule_id, t.task);
      if (ok && onChange) onChange(); else b.disabled = false;
    });
    return b;
  }

  function whenText(t) {
    return t.days < 0 ? (-t.days) + ' d late' : t.days === 0 ? 'today' : 'in ' + t.days + ' d';
  }

  function taskRow(t, onChange, withButton) {
    const row = el('div', 'rm-task ' + t.status);
    row.appendChild(el('span', '', t.emoji + t.icon));
    row.appendChild(el('span', 'rm-msg', t.message));
    if (withButton) row.appendChild(doneButton(t, onChange));
    else row.appendChild(el('span', 'rm-when', whenText(t)));
    return row;
  }

  // Full reminder list: weather alerts, what is due now, what is coming in the next 7 days.
  function renderList(container, data, opts) {
    const onChange = opts && opts.onChange;
    container.replaceChildren();
    if (!data.plants.length) {
      container.appendChild(el('p', 'rm-empty', 'No plants yet. Add what you have planted and reminders will appear here.'));
      return;
    }
    data.alerts.forEach(a => container.appendChild(el('div', 'rm-alert ' + a.level, a.icon + ' ' + a.message)));
    container.appendChild(el('div', 'rm-section', 'Due now'));
    if (!data.due.length) container.appendChild(el('p', 'rm-empty', 'Nothing due today. 🎉'));
    data.due.forEach(t => container.appendChild(taskRow(t, onChange, true)));
    if (data.upcoming.length) {
      container.appendChild(el('div', 'rm-section', 'Coming up (next 7 days)'));
      data.upcoming.forEach(t => container.appendChild(taskRow(t, onChange, false)));
    }
  }

  // One line of task chips for a single plant (used by the My Garden tab).
  function renderPlantTasks(container, plantRow, onChange) {
    container.replaceChildren();
    plantRow.tasks.forEach(t => {
      const chip = el('span', 'rm-chip ' + t.status);
      chip.appendChild(el('span', '', t.icon + ' ' + ({ water: 'Water', fertilize: 'Feed', harvest: 'Harvest' })[t.task] + ' ' + whenText(t)));
      if (t.status === 'overdue' || t.status === 'today') {
        t.schedule_id = plantRow.id; t.emoji = plantRow.emoji;
        chip.appendChild(doneButton(t, onChange));
      }
      container.appendChild(chip);
    });
  }

  // Dashboard bell: shows the same due tasks and alerts, with a real count.
  function renderBell(data) {
    const items = document.getElementById('notifItems');
    const count = document.getElementById('notifCount');
    if (!items || !count) return;
    items.replaceChildren();
    const rows = data.due.map(t => t.icon + ' ' + t.message).concat(data.alerts.map(a => a.icon + ' ' + a.message));
    rows.forEach((r, i) => items.appendChild(el('div', 'notif-item' + (i < data.due.length ? ' unread' : ''), r)));
    if (!rows.length) items.appendChild(el('div', 'notif-item', 'You are all caught up. 🌿'));
    count.textContent = data.due.length;
    count.style.display = data.due.length ? '' : 'none';
  }

  // Browser notifications (only while the site is open; real push needs the PWA step).
  function notifySupported() { return 'Notification' in window; }

  function notifyDue(data) {
    if (!notifySupported() || Notification.permission !== 'granted' || !data.due.length) return;
    const key = 'et_notified_' + data.today;
    let seen = [];
    try { seen = JSON.parse(localStorage.getItem(key) || '[]'); } catch (e) {}
    const fresh = data.due.filter(t => !seen.includes(t.schedule_id + ':' + t.task));
    if (!fresh.length) return;
    fresh.slice(0, 3).forEach(t => new Notification('EcoTerrace', { body: t.emoji + ' ' + t.message, tag: key + t.schedule_id + t.task }));
    if (fresh.length > 3) new Notification('EcoTerrace', { body: '…and ' + (fresh.length - 3) + ' more care tasks today.' });
    try { localStorage.setItem(key, JSON.stringify(seen.concat(fresh.map(t => t.schedule_id + ':' + t.task)))); } catch (e) {}
  }

  function setupEnableButton(btn, statusEl, getData) {
    if (!btn) return;
    const paint = () => {
      if (!notifySupported()) { btn.style.display = 'none'; statusEl.textContent = 'This browser does not support notifications.'; return; }
      const p = Notification.permission;
      btn.style.display = p === 'granted' ? 'none' : '';
      statusEl.textContent = p === 'granted' ? '🔔 Browser notifications are on (while this page is open).'
        : p === 'denied' ? 'Notifications are blocked. Allow them in your browser settings for this site.' : '';
    };
    btn.addEventListener('click', async () => {
      await Notification.requestPermission();
      paint();
      const d = getData && getData();
      if (d) notifyDue(d);
    });
    paint();
  }

  return { today, fetchData, markDone, renderList, renderPlantTasks, renderBell, notifyDue, setupEnableButton };
})();
