// ── Tab Switching ──
function showTab(name) {
  document.querySelectorAll('.tab-content').forEach(t => t.classList.remove('active'));
  document.querySelectorAll('.snav-item').forEach(n => n.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  event.currentTarget.classList.add('active');
  if (name === 'mygarden') loadGarden();
  if (name === 'crops') loadCropLibrary();
}

// ── Init ──
window.addEventListener('DOMContentLoaded', async () => {
  loadUserInfo();
  loadWeather();
  loadGardenOverview();
  setupReminders();
});

// ── Care reminders (water / feed / harvest + weather alerts) ──
let remindersData = null;

function userLocation() {
  const user = JSON.parse(localStorage.getItem('et_user') || 'null');
  return user?.location || 'Chennai';
}

async function refreshReminders() {
  const box = document.getElementById('overviewReminders');
  try {
    remindersData = await EcoReminders.fetchData(userLocation());
    EcoReminders.renderList(box, remindersData, { onChange: refreshAll });
    EcoReminders.renderBell(remindersData);
    EcoReminders.notifyDue(remindersData);
    if (document.getElementById('tab-mygarden').classList.contains('active')) loadGarden();
  } catch (e) {
    box.textContent = 'Could not load reminders right now.';
  }
}

function refreshAll() {
  refreshReminders();
  loadGardenOverview();
}

function setupReminders() {
  EcoReminders.setupEnableButton(
    document.getElementById('enableNotifBtn'), document.getElementById('notifStatus'), () => remindersData);
  refreshReminders();
  setInterval(() => { if (!document.hidden) refreshReminders(); }, 5 * 60 * 1000);
}

function loadUserInfo() {
  const user = JSON.parse(localStorage.getItem('et_user') || 'null');
  if (user) {
    document.getElementById('sidebarName').textContent = user.name;
  }
}

async function loadWeather() {
  const user = JSON.parse(localStorage.getItem('et_user') || 'null');
  const location = user?.location || 'Chennai';
  document.getElementById('sidebarLoc').textContent = '📍 ' + location;

  try {
    const res = await fetch('/api/weather?location=' + encodeURIComponent(location));
    const data = await res.json();
    if (data.success) {
      const w = data.weather;
      document.getElementById('sidebarWeather').innerHTML = `
        <div style="font-size:0.75rem;text-transform:uppercase;letter-spacing:0.05em;opacity:0.6;margin-bottom:0.5rem">Weather</div>
        <div style="font-size:1.4rem;font-weight:700">${Math.round(w.temperature)}°C</div>
        <div style="opacity:0.8;font-size:0.85rem">${w.description}</div>
        <div style="opacity:0.7;font-size:0.8rem;margin-top:0.25rem">💧 Humidity: ${w.humidity}%</div>
      `;
    }
  } catch (e) {
    document.getElementById('sidebarWeather').innerHTML = '<div style="opacity:0.5;font-size:0.8rem">Weather unavailable</div>';
  }
}

function gardenItem(p, tasksNode) {
  const item = document.createElement('div');
  item.className = 'garden-item';
  const info = document.createElement('div');
  info.className = 'gi-info';
  const name = document.createElement('div');
  name.className = 'gi-name';
  name.textContent = '🌱 ' + p.crop_name;
  const date = document.createElement('div');
  date.className = 'gi-date';
  date.textContent = 'Planted: ' + new Date(p.planted_date).toLocaleDateString() + (p.notes ? ' · ' + p.notes : '');
  info.appendChild(name);
  info.appendChild(date);
  if (tasksNode) info.appendChild(tasksNode);
  const status = document.createElement('span');
  status.className = 'gi-status';
  status.textContent = p.status;
  item.appendChild(info);
  item.appendChild(status);
  return item;
}

async function loadGardenOverview() {
  try {
    const res = await fetch('/api/garden');
    const data = await res.json();
    const plants = data.schedules || [];
    document.getElementById('kpiPlants').textContent = plants.filter(p => p.status === 'growing').length;

    const container = document.getElementById('overviewPlants');
    container.replaceChildren();
    if (plants.length === 0) {
      container.innerHTML = '<p class="empty-state">No plants added yet. <span onclick="showTabDirect(\'mygarden\')">Add one →</span></p>';
    } else {
      plants.slice(0, 4).forEach(p => container.appendChild(gardenItem(p)));
    }
  } catch (e) {}
}

async function loadGarden() {
  try {
    const list = document.getElementById('gardenList');
    const res = await fetch('/api/garden');
    const data = await res.json();
    const plants = data.schedules || [];
    if (plants.length === 0) {
      list.innerHTML = '<p class="empty-state">Your garden is empty. Add your first plant above!</p>';
      return;
    }
    const rem = remindersData || await EcoReminders.fetchData(userLocation());
    const rows = Object.fromEntries(rem.plants.map(r => [r.id, r]));
    list.replaceChildren();
    plants.forEach(p => {
      let tasks = null;
      if (rows[p.id]) {
        tasks = document.createElement('div');
        EcoReminders.renderPlantTasks(tasks, rows[p.id], refreshAll);
      }
      list.appendChild(gardenItem(p, tasks));
    });
  } catch (e) {}
}

async function addPlant() {
  const name = document.getElementById('newCropName').value.trim();
  const notes = document.getElementById('newCropNotes').value.trim();
  const planted = document.getElementById('newCropDate').value;
  if (!name) return;

  const user = JSON.parse(localStorage.getItem('et_user') || 'null');
  if (!user) { openModal('loginModal'); return; }

  const body = { crop_name: name, notes };
  if (planted) body.planted_date = planted;
  const res = await fetch('/api/garden', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  });
  const data = await res.json();
  if (!data.success) { alert(data.message || 'Could not add the plant'); return; }

  document.getElementById('newCropName').value = '';
  document.getElementById('newCropNotes').value = '';
  document.getElementById('newCropDate').value = '';
  loadGarden();
  refreshAll();
}

async function loadCropLibrary() {
  try {
    const res = await fetch('/api/crops');
    const data = await res.json();
    const crops = data.crops || [];
    document.getElementById('cropLibrary').innerHTML = crops.map(c => `
      <div class="crop-card">
        <div class="crop-card-emoji">${c.emoji}</div>
        <div class="crop-card-name">${c.name}</div>
        <div class="crop-card-desc">${c.description}</div>
        <div class="crop-card-tags">
          <span class="tag">⏱ ${c.days_to_harvest} days</span>
          <span class="tag">📊 ${c.difficulty}</span>
        </div>
        <button class="add-btn" onclick="quickAddPlant('${c.name}')">+ Add to Garden</button>
      </div>
    `).join('');
  } catch (e) {}
}

async function quickAddPlant(name) {
  const user = JSON.parse(localStorage.getItem('et_user') || 'null');
  if (!user) { openModal('loginModal'); return; }
  await fetch('/api/garden', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ crop_name: name })
  });
  alert(`🌱 ${name} added to your garden!`);
  refreshAll();
}

// Dashboard recommender
async function getDashRecommendations() {
  const payload = {
    size: document.getElementById('dRecSize').value,
    soil: document.getElementById('dRecSoil').value,
    sunlight: document.getElementById('dRecSunlight').value,
    location: document.getElementById('dRecLocation').value || 'Chennai'
  };

  const res = await fetch('/api/recommendations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  });
  const data = await res.json();
  if (data.success) {
    renderDashWeather(data.weather);
    renderDashCrops(data.recommended_crops);
    showRecNote('dCropCards', data.note);
    document.getElementById('dRecResults').style.display = 'block';
  } else {
    alert(data.message || 'Could not get recommendations. Check your inputs.');
  }
}


function renderDashWeather(w) {
  const el = document.getElementById('dWeatherInfo');
  if (!w) return;
  el.innerHTML = `<span>📍 ${w.city}</span> <span>🌡️ ${Math.round(w.temperature)}°C</span> <span>💧 ${w.humidity}%</span> <span>☁️ ${w.description}</span>`;
}

function renderDashCrops(crops) {
  const el = document.getElementById('dCropCards');
  if (!crops || crops.length === 0) {
    el.innerHTML = '<p style="color:var(--text-muted)">No matching crops found. Try adjusting your inputs.</p>';
    return;
  }
  el.innerHTML = crops.map(c => `
    <div class="crop-card">
      <div class="crop-card-emoji">${c.emoji}</div>
      <div class="crop-card-name">${c.name}</div>
      <div class="crop-card-score">✅ ${c.success_probability}% fit</div>
      <div class="crop-card-desc">${c.description}</div>
      <div class="crop-card-tags">
        <span class="tag">⏱ ${c.days_to_harvest}d</span>
        <span class="tag">💧 ${c.water_needs}</span>
        <span class="tag">📊 ${c.difficulty}</span>
      </div>
      <button class="add-btn" onclick="quickAddPlant('${c.name}')">+ Add to Garden</button>
    </div>
  `).join('');
}

function showTabDirect(name) {
  document.querySelectorAll('.tab-content').forEach(t => t.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  if (name === 'mygarden') loadGarden();
}

// ── Harvest forecast (LSTM) on the Yield tab ──
async function loadForecastCrops() {
  const sel = document.getElementById('fcCrop');
  if (!sel || sel.options.length) return;
  try {
    const data = await (await fetch('/api/yield-crops')).json();
    data.crops.forEach(c => {
      const o = document.createElement('option');
      o.value = c.name;
      o.textContent = c.emoji + ' ' + c.name;
      sel.appendChild(o);
    });
  } catch (e) {}
}

async function forecastHarvest() {
  const err = document.getElementById('fcError');
  const box = document.getElementById('fcResult');
  err.style.display = 'none';
  box.style.display = 'none';
  const payload = {
    crop: document.getElementById('fcCrop').value,
    area_sqft: parseFloat(document.getElementById('fcArea').value),
    sunlight: document.getElementById('fcSun').value,
    location: document.getElementById('fcLoc').value || 'Chennai'
  };
  try {
    const res = await fetch('/api/yield-predict', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
    });
    const d = await res.json();
    if (!d.success) { err.textContent = d.message || 'Could not forecast.'; err.style.display = 'block'; return; }
    document.getElementById('fcTotal').textContent = d.estimated_total_kg + ' kg';
    document.getElementById('fcDetail').textContent =
      '≈ ' + d.predicted_kg_m2 + ' kg per m² from ' + d.area_sqft + ' sq ft · ready in about ' + d.days_to_harvest + ' days';
    const sign = d.vs_typical_pct >= 0 ? '+' : '';
    document.getElementById('fcVs').textContent =
      d.emoji + ' ' + d.name + ': ' + sign + d.vs_typical_pct + '% vs a typical terrace (' + d.typical_kg_m2 + ' kg/m²)';
    const warn = document.getElementById('fcWarn');
    warn.textContent = d.warning ? '⚠️ ' + d.warning : '';
    warn.style.display = d.warning ? 'block' : 'none';
    const m = d.model;
    document.getElementById('fcNote').textContent = 'History used: ' + d.history_source + '. ' +
      (m ? 'LSTM trained on ' + m.data + ' data · test error ' + m.metrics.mape_pct + '%.' : '');
    box.style.display = 'block';
  } catch (e) {
    err.textContent = 'Server error: ' + e.message;
    err.style.display = 'block';
  }
}

document.addEventListener('DOMContentLoaded', loadForecastCrops);
