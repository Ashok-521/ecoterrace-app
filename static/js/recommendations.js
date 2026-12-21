async function getRecommendations() {
  const btn = document.getElementById('recBtnText');
  btn.textContent = '⏳ Analysing your terrace…';

  const payload = {
    size: document.getElementById('recSize').value,
    soil: document.getElementById('recSoil').value,
    sunlight: document.getElementById('recSunlight').value,
    location: document.getElementById('recLocation').value || 'Chennai'
  };

  try {
    const res = await fetch('/api/recommendations', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const data = await res.json();

    if (data.success) {
      renderWeather(data.weather, 'weatherInfo');
      renderCrops(data.recommended_crops, 'cropCards');
      showRecNote('cropCards', data.note);
      document.getElementById('recResults').style.display = 'block';
      document.getElementById('recResults').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } else {
      alert(data.message || 'Could not get recommendations. Check your inputs.');
    }
  } catch (err) {
    console.error(err);
  }
  btn.textContent = '🔍 Get AI Recommendations';
}

function renderWeather(w, containerId) {
  const el = document.getElementById(containerId);
  if (!w) { el.style.display = 'none'; return; }
  el.innerHTML = `
    <span>📍 ${w.city}</span>
    <span>🌡️ ${Math.round(w.temperature)}°C</span>
    <span>💧 Humidity: ${w.humidity}%</span>
    <span>☁️ ${w.description}</span>
  `;
}

function renderCrops(crops, containerId) {
  const el = document.getElementById(containerId);
  if (!crops || crops.length === 0) {
    el.innerHTML = '<p style="color:var(--text-muted);text-align:center;padding:2rem">No crops matched your conditions. Try adjusting your inputs.</p>';
    return;
  }
  el.innerHTML = crops.map(c => `
    <div class="crop-card">
      <div class="crop-card-emoji">${c.emoji}</div>
      <div class="crop-card-name">${c.name}</div>
      <div class="crop-card-score">✅ ${c.success_probability}% fit for your terrace</div>
      <div class="crop-card-desc">${c.description}</div>
      <div class="crop-card-tags">
        <span class="tag">⏱ ${c.days_to_harvest} days</span>
        <span class="tag">💧 ${c.water_needs}</span>
        <span class="tag">📊 ${c.difficulty}</span>
      </div>
      <button class="add-btn" onclick="addToGarden('${c.name}')">+ Add to My Garden</button>
    </div>
  `).join('');
}

function addToGarden(cropName) {
  const user = JSON.parse(localStorage.getItem('et_user') || 'null');
  if (!user) {
    openModal('registerModal');
    return;
  }
  fetch('/api/garden', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ crop_name: cropName })
  }).then(() => {
    alert(`🌱 ${cropName} added to your garden!`);
  });
}

// Warning line above the crop cards (e.g. "nothing fits your terrace well")
function showRecNote(gridId, note) {
  const grid = document.getElementById(gridId);
  let el = document.getElementById(gridId + 'Note');
  if (!el) {
    el = document.createElement('p');
    el.id = gridId + 'Note';
    el.style.cssText = 'margin:0 0 .75rem;padding:.6rem .8rem;border-radius:8px;background:#fff7e0;color:#7a5b00;font-size:.9rem';
    grid.parentNode.insertBefore(el, grid);
  }
  el.textContent = note ? '⚠️ ' + note : '';
  el.style.display = note ? 'block' : 'none';
}
