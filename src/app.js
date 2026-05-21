async function loadUserInfo() {
  try {
    const r = await fetch('/.auth/me');
    const data = await r.json();
    const user = data.clientPrincipal;
    if (user) document.getElementById('userName').textContent = user.userDetails || '';
  } catch(e) {}
}

function handleKey(e) {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendQuery(); }
}

function sendChip(el) {
  document.getElementById('queryInput').value = el.textContent;
  sendQuery();
}

function addMessage(role, content, sources=[]) {
  const w = document.getElementById('welcome');
  if (w) w.remove();
  const area = document.getElementById('chatArea');
  const div = document.createElement('div');
  div.className = `message ${role}`;
  div.innerHTML = content.replace(/\n/g,'<br>');
  if (sources.length > 0) {
    const s = document.createElement('div');
    s.className = 'sources';
    s.innerHTML = '<strong>📄 Sumber:</strong><br>' +
      sources.map(s => `<a class="source-item" href="${s.path}" target="_blank">• ${s.name}</a>`).join('<br>');
    div.appendChild(s);
  }
  area.appendChild(div);
  area.scrollTop = area.scrollHeight;
}

function showTyping() {
  const area = document.getElementById('chatArea');
  const div = document.createElement('div');
  div.className = 'message assistant';
  div.id = 'typing';
  div.innerHTML = '<span class="dot"></span><span class="dot"></span><span class="dot"></span>';
  area.appendChild(div);
  area.scrollTop = area.scrollHeight;
}

async function sendQuery() {
  const input = document.getElementById('queryInput');
  const btn = document.getElementById('sendBtn');
  const query = input.value.trim();
  if (!query) return;
  input.value = '';
  btn.disabled = true;
  addMessage('user', query);
  showTyping();
  try {
    const r = await fetch('/api/search_docs', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({query})
    });
    const data = await r.json();
    document.getElementById('typing')?.remove();
    if (data.error) addMessage('assistant', '❌ ' + data.error);
    else addMessage('assistant', data.answer, data.sources || []);
  } catch(e) {
    document.getElementById('typing')?.remove();
    addMessage('assistant', '❌ Koneksi gagal. Coba lagi.');
  }
  btn.disabled = false;
  input.focus();
}

document.getElementById('queryInput').addEventListener('input', function() {
  this.style.height = 'auto';
  this.style.height = Math.min(this.scrollHeight, 120) + 'px';
});

loadUserInfo();
