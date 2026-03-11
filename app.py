from flask import Flask, redirect, request, jsonify, abort, send_file, Response
import sqlite3
import re
from datetime import datetime
import io
import os
import functools
import qrcode

def ensure_scheme(url):
    if url and not url.startswith(('http://', 'https://')):
        return 'https://' + url
    return url

def make_slug(name, conn):
    base = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') or 'code'
    slug, n = base, 2
    while conn.execute('SELECT 1 FROM codes WHERE slug = ?', (slug,)).fetchone():
        slug = f'{base}-{n}'
        n += 1
    return slug

app = Flask(__name__)
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'qr.db')
ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD', 'changeme')

def require_auth(f):
    @functools.wraps(f)
    def decorated(*args, **kwargs):
        auth = request.authorization
        if not auth or auth.password != ADMIN_PASSWORD:
            return Response(
                'Authentication required',
                401,
                {'WWW-Authenticate': 'Basic realm="QR Admin"'}
            )
        return f(*args, **kwargs)
    return decorated

# ── Database ──────────────────────────────────────────────────────────────────

def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS codes (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT    NOT NULL,
                slug        TEXT    UNIQUE NOT NULL,
                default_url TEXT
            );
            CREATE TABLE IF NOT EXISTS slots (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                code_id    INTEGER NOT NULL REFERENCES codes(id) ON DELETE CASCADE,
                label      TEXT,
                start_time TEXT    NOT NULL,
                end_time   TEXT    NOT NULL,
                url        TEXT    NOT NULL
            );
        """)

init_db()

# ── QR redirect ───────────────────────────────────────────────────────────────

@app.route('/qr/<slug>')
def scan(slug):
    conn = get_db()
    code = conn.execute('SELECT * FROM codes WHERE slug = ?', (slug,)).fetchone()
    if not code:
        abort(404)

    now = datetime.now().strftime('%H:%M')
    slots = conn.execute(
        'SELECT * FROM slots WHERE code_id = ? ORDER BY start_time',
        (code['id'],)
    ).fetchall()

    for slot in slots:
        if slot['start_time'] <= now < slot['end_time']:
            return redirect(ensure_scheme(slot['url']), 302)

    if code['default_url']:
        return redirect(ensure_scheme(code['default_url']), 302)

    return f"No redirect configured for this time ({now}).", 200

# ── QR image ──────────────────────────────────────────────────────────────────

@app.route('/qr/<slug>/image')
def qr_image(slug):
    conn = get_db()
    code = conn.execute('SELECT * FROM codes WHERE slug = ?', (slug,)).fetchone()
    if not code:
        abort(404)
    url = request.host_url + 'qr/' + slug
    img = qrcode.make(url)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return send_file(buf, mimetype='image/png',
                     download_name=f'{slug}.png', as_attachment=True)

# ── Admin UI ──────────────────────────────────────────────────────────────────

ADMIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>QR Admin</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: system-ui, sans-serif; background: #f0f2f5; color: #222; padding: 2rem; }
    h1 { margin-bottom: 1.5rem; font-size: 1.5rem; }
    .card { background: white; border-radius: 8px; padding: 1.25rem; margin-bottom: 1rem; box-shadow: 0 1px 3px rgba(0,0,0,.08); }
    label { font-size: .8rem; color: #666; display: block; margin-bottom: .2rem; font-weight: 500; }
    input[type=text], input[type=time] {
      width: 100%; padding: .4rem .6rem; border: 1px solid #ddd; border-radius: 4px; font-size: .9rem;
    }
    input:focus { outline: none; border-color: #4a90e2; box-shadow: 0 0 0 2px rgba(74,144,226,.15); }
    button { padding: .4rem .75rem; border: none; border-radius: 4px; cursor: pointer; font-size: .82rem; font-weight: 500; }
    .btn-primary  { background: #4a90e2; color: white; }
    .btn-primary:hover  { background: #357abd; }
    .btn-danger   { background: #e05252; color: white; }
    .btn-danger:hover   { background: #c0392b; }
    .btn-success  { background: #27ae60; color: white; }
    .btn-success:hover  { background: #219a52; }
    .btn-ghost    { background: #eee; color: #444; }
    .btn-ghost:hover    { background: #ddd; }
    .fields-row { display: grid; grid-template-columns: 1fr 1fr; gap: .75rem; margin-bottom: .75rem; }
    .code-meta { display: flex; align-items: center; gap: .5rem; margin-bottom: 1rem; flex-wrap: wrap; }
    .code-url { font-size: .78rem; color: #888; font-family: monospace; background: #f5f5f5; padding: .2rem .5rem; border-radius: 3px; }
    .divider { border: none; border-top: 1px solid #eee; margin: 1rem 0; }
    .slot-header { font-size: .75rem; font-weight: 700; color: #aaa; text-transform: uppercase; letter-spacing: .06em; margin-bottom: .6rem; }
    .slot-row { display: grid; grid-template-columns: 1fr 110px 110px 1.5fr auto auto; gap: .5rem; align-items: end; margin-bottom: .5rem; }
    .toast { position: fixed; bottom: 1.5rem; right: 1.5rem; background: #222; color: white; padding: .55rem 1rem; border-radius: 6px; font-size: .85rem; opacity: 0; transition: opacity .25s; pointer-events: none; z-index: 999; }
    .toast.show { opacity: 1; }
    #top-bar { display: flex; align-items: center; justify-content: space-between; margin-bottom: 1.5rem; }
    .modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,.45); display: flex; align-items: center; justify-content: center; z-index: 1000; }
    .modal { background: white; border-radius: 10px; padding: 1.5rem; width: 100%; max-width: 400px; box-shadow: 0 8px 30px rgba(0,0,0,.2); }
    .modal-title { font-size: 1.1rem; font-weight: 600; margin-bottom: 1rem; }
    .modal-field { margin-bottom: .75rem; }
    .modal-field label { font-size: .8rem; color: #666; display: block; margin-bottom: .2rem; font-weight: 500; }
    .modal-field input { width: 100%; padding: .4rem .6rem; border: 1px solid #ddd; border-radius: 4px; font-size: .9rem; }
    .modal-field input:focus { outline: none; border-color: #4a90e2; box-shadow: 0 0 0 2px rgba(74,144,226,.15); }
    .modal-error { color: #e05252; font-size: .82rem; min-height: 1.1em; margin-bottom: .25rem; }
    .modal-msg { margin-bottom: 1rem; font-size: .95rem; }
    .modal-actions { display: flex; justify-content: flex-end; gap: .5rem; margin-top: 1rem; }
  </style>
</head>
<body>
  <div id="top-bar">
    <h1>QR Code Admin</h1>
    <button class="btn-primary" id="add-code-btn">+ New QR Code</button>
  </div>
  <div id="codes"></div>
  <div class="toast" id="toast"></div>

  <div id="new-code-modal" class="modal-overlay" style="display:none">
    <div class="modal">
      <div class="modal-title">New QR Code</div>
      <div class="modal-field"><label>Name</label><input type="text" id="nc-name" placeholder='e.g. "Lobby Code"'></div>
      <div class="modal-error" id="nc-error"></div>
      <div class="modal-actions">
        <button class="btn-ghost" id="nc-cancel">Cancel</button>
        <button class="btn-primary" id="nc-create">Create</button>
      </div>
    </div>
  </div>

  <div id="confirm-modal" class="modal-overlay" style="display:none">
    <div class="modal">
      <div class="modal-msg" id="confirm-msg"></div>
      <div class="modal-actions">
        <button class="btn-ghost" id="confirm-cancel">Cancel</button>
        <button class="btn-danger" id="confirm-ok">Delete</button>
      </div>
    </div>
  </div>

  <script>
    function toast(msg) {
      const t = document.getElementById('toast');
      t.textContent = msg;
      t.classList.add('show');
      setTimeout(() => t.classList.remove('show'), 2500);
    }

    function openNewCodeModal() {
      return new Promise(resolve => {
        const modal = document.getElementById('new-code-modal');
        const nameEl = document.getElementById('nc-name');
        const errEl  = document.getElementById('nc-error');
        nameEl.value = ''; errEl.textContent = '';
        modal.style.display = 'flex';
        setTimeout(() => nameEl.focus(), 50);

        function cleanup() { modal.style.display = 'none'; document.onkeydown = null; }

        document.getElementById('nc-cancel').onclick = () => { cleanup(); resolve(null); };
        document.getElementById('nc-create').onclick = () => {
          const name = nameEl.value.trim();
          if (!name) { errEl.textContent = 'Name is required.'; return; }
          cleanup(); resolve({ name });
        };
        document.onkeydown = e => {
          if (e.key === 'Escape') { cleanup(); resolve(null); }
          if (e.key === 'Enter') document.getElementById('nc-create').click();
        };
      });
    }

    function openConfirmModal(msg) {
      return new Promise(resolve => {
        const modal = document.getElementById('confirm-modal');
        document.getElementById('confirm-msg').textContent = msg;
        modal.style.display = 'flex';

        function cleanup() { modal.style.display = 'none'; document.onkeydown = null; }

        document.getElementById('confirm-cancel').onclick = () => { cleanup(); resolve(false); };
        document.getElementById('confirm-ok').onclick    = () => { cleanup(); resolve(true); };
        document.onkeydown = e => {
          if (e.key === 'Escape') { cleanup(); resolve(false); }
          if (e.key === 'Enter') document.getElementById('confirm-ok').click();
        };
      });
    }

    function esc(s) {
      return String(s == null ? '' : s)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;')
        .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    async function api(method, path, body) {
      const r = await fetch(path, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: body !== undefined ? JSON.stringify(body) : undefined
      });
      if (!r.ok) { const e = await r.json().catch(() => ({})); throw new Error(e.error || r.statusText); }
      return r.json();
    }

    async function load() {
      const data = await api('GET', '/api/codes');
      const container = document.getElementById('codes');
      container.innerHTML = '';
      data.forEach(code => container.appendChild(buildCard(code)));
    }

    function buildCard(code) {
      const card = document.createElement('div');
      card.className = 'card';
      const scanUrl = location.origin + '/qr/' + code.slug;

      // Header fields
      const fieldsRow = document.createElement('div');
      fieldsRow.className = 'fields-row';
      fieldsRow.innerHTML =
        '<div><label>Name</label><input type="text" class="f-name" value="' + esc(code.name) + '"></div>' +
        '<div><label>Redirect URL (where scans go)</label><input type="text" class="f-default" placeholder="https://example.com" value="' + esc(code.default_url) + '"></div>';
      card.appendChild(fieldsRow);

      // Meta bar
      const meta = document.createElement('div');
      meta.className = 'code-meta';
      meta.innerHTML = '<span class="code-url">' + esc(scanUrl) + '</span>';

      const copyBtn = document.createElement('button');
      copyBtn.className = 'btn-ghost';
      copyBtn.textContent = 'Copy URL';
      copyBtn.onclick = () => { navigator.clipboard.writeText(scanUrl); toast('Copied!'); };

      const qrBtn = document.createElement('a');
      qrBtn.className = 'btn-ghost';
      qrBtn.style.textDecoration = 'none';
      qrBtn.textContent = 'Download QR';
      qrBtn.href = '/qr/' + code.slug + '/image';
      qrBtn.download = code.slug + '.png';

      const saveBtn = document.createElement('button');
      saveBtn.className = 'btn-primary';
      saveBtn.textContent = 'Save Code';
      saveBtn.onclick = async () => {
        try {
          await api('PUT', '/api/codes/' + code.id, {
            name: card.querySelector('.f-name').value,
            default_url: card.querySelector('.f-default').value || null
          });
          toast('Saved');
          load();
        } catch (e) { toast(e.message); }
      };

      const delBtn = document.createElement('button');
      delBtn.className = 'btn-danger';
      delBtn.textContent = 'Delete';
      delBtn.onclick = async () => {
        if (!await openConfirmModal('Delete "' + code.name + '" and all its time slots?')) return;
        await api('DELETE', '/api/codes/' + code.id);
        load();
      };

      meta.appendChild(copyBtn);
      meta.appendChild(qrBtn);
      meta.appendChild(saveBtn);
      meta.appendChild(delBtn);
      card.appendChild(meta);

      // Slots
      const hr = document.createElement('hr');
      hr.className = 'divider';
      card.appendChild(hr);

      const slotHeader = document.createElement('div');
      slotHeader.className = 'slot-header';
      slotHeader.textContent = 'Time Slots (optional — override redirect URL by time of day)';
      card.appendChild(slotHeader);

      const slotsDiv = document.createElement('div');
      (code.slots || []).forEach(s => slotsDiv.appendChild(buildSlotRow(s)));
      card.appendChild(slotsDiv);

      const addSlotBtn = document.createElement('button');
      addSlotBtn.className = 'btn-ghost';
      addSlotBtn.style.marginTop = '.4rem';
      addSlotBtn.textContent = '+ Add Time Slot';
      addSlotBtn.onclick = async () => {
        const res = await api('POST', '/api/codes/' + code.id + '/slots', {
          label: '', start_time: '09:00', end_time: '10:00', url: ''
        });
        slotsDiv.appendChild(buildSlotRow({ id: res.id, label: '', start_time: '09:00', end_time: '10:00', url: '' }));
      };
      card.appendChild(addSlotBtn);

      return card;
    }

    function buildSlotRow(slot) {
      const row = document.createElement('div');
      row.className = 'slot-row';
      row.innerHTML =
        '<div><label>Label (optional)</label><input type="text" class="sl-label" value="' + esc(slot.label) + '"></div>' +
        '<div><label>Start</label><input type="time" class="sl-start" value="' + esc(slot.start_time) + '"></div>' +
        '<div><label>End</label><input type="time" class="sl-end" value="' + esc(slot.end_time) + '"></div>' +
        '<div><label>Redirect URL</label><input type="text" class="sl-url" value="' + esc(slot.url) + '"></div>';

      const saveBtn = document.createElement('button');
      saveBtn.className = 'btn-success';
      saveBtn.textContent = 'Save';
      saveBtn.onclick = async () => {
        await api('PUT', '/api/slots/' + slot.id, {
          label:      row.querySelector('.sl-label').value,
          start_time: row.querySelector('.sl-start').value,
          end_time:   row.querySelector('.sl-end').value,
          url:        row.querySelector('.sl-url').value
        });
        toast('Slot saved');
      };

      const delBtn = document.createElement('button');
      delBtn.className = 'btn-danger';
      delBtn.textContent = 'Del';
      delBtn.onclick = async () => {
        await api('DELETE', '/api/slots/' + slot.id);
        row.remove();
        toast('Slot deleted');
      };

      row.appendChild(saveBtn);
      row.appendChild(delBtn);
      return row;
    }

    document.getElementById('add-code-btn').onclick = async () => {
      const result = await openNewCodeModal();
      if (!result) return;
      try {
        await api('POST', '/api/codes', { name: result.name });
        load();
      } catch (e) { toast(e.message); }
    };

    load();
  </script>
</body>
</html>"""

@app.route('/admin')
@require_auth
def admin():
    return ADMIN_HTML, 200, {'Content-Type': 'text/html'}

# ── Admin API ─────────────────────────────────────────────────────────────────

@app.route('/api/codes', methods=['GET'])
@require_auth
def list_codes():
    conn = get_db()
    codes = conn.execute('SELECT * FROM codes ORDER BY name').fetchall()
    result = []
    for c in codes:
        slots = conn.execute(
            'SELECT * FROM slots WHERE code_id = ? ORDER BY start_time',
            (c['id'],)
        ).fetchall()
        result.append({**dict(c), 'slots': [dict(s) for s in slots]})
    return jsonify(result)

@app.route('/api/codes', methods=['POST'])
@require_auth
def create_code():
    data = request.json
    with get_db() as conn:
        slug = make_slug(data['name'], conn)
        cur = conn.execute(
            'INSERT INTO codes (name, slug, default_url) VALUES (?, ?, ?)',
            (data['name'], slug, data.get('default_url'))
        )
    return jsonify({'id': cur.lastrowid, 'slug': slug}), 201

@app.route('/api/codes/<int:code_id>', methods=['PUT'])
@require_auth
def update_code(code_id):
    data = request.json
    with get_db() as conn:
        conn.execute(
            'UPDATE codes SET name=?, default_url=? WHERE id=?',
            (data['name'], data.get('default_url'), code_id)
        )
    return jsonify({'ok': True})

@app.route('/api/codes/<int:code_id>', methods=['DELETE'])
@require_auth
def delete_code(code_id):
    with get_db() as conn:
        conn.execute('DELETE FROM codes WHERE id=?', (code_id,))
    return jsonify({'ok': True})

@app.route('/api/codes/<int:code_id>/slots', methods=['POST'])
@require_auth
def create_slot(code_id):
    data = request.json
    with get_db() as conn:
        cur = conn.execute(
            'INSERT INTO slots (code_id, label, start_time, end_time, url) VALUES (?, ?, ?, ?, ?)',
            (code_id, data.get('label'), data['start_time'], data['end_time'], data['url'])
        )
    return jsonify({'id': cur.lastrowid}), 201

@app.route('/api/slots/<int:slot_id>', methods=['PUT'])
@require_auth
def update_slot(slot_id):
    data = request.json
    with get_db() as conn:
        conn.execute(
            'UPDATE slots SET label=?, start_time=?, end_time=?, url=? WHERE id=?',
            (data.get('label'), data['start_time'], data['end_time'], data['url'], slot_id)
        )
    return jsonify({'ok': True})

@app.route('/api/slots/<int:slot_id>', methods=['DELETE'])
@require_auth
def delete_slot(slot_id):
    with get_db() as conn:
        conn.execute('DELETE FROM slots WHERE id=?', (slot_id,))
    return jsonify({'ok': True})

# ─────────────────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    app.run(debug=True)
