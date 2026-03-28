# ═══════════════════════════════════════════════════════════
#  MACRO REMOTE — Cloud Relay Server
#  Ανεβαίνει στο Railway. Κάνει relay εντολές μεταξύ
#  κινητού και PC χρησιμοποιώντας μοναδικό SESSION CODE.
# ═══════════════════════════════════════════════════════════

from flask import Flask, request, jsonify, render_template_string
import time, threading, random, string, os

app = Flask(__name__)

# ── Αποθήκη sessions ──────────────────────────────────────
# { code: { 'commands': [...], 'status': {...}, 'last_seen': time } }
_sessions = {}
_lock = threading.Lock()
SESSION_TIMEOUT = 300  # seconds — αν το PC δεν κάνει poll, session λήγει
ONLINE_THRESHOLD = 30  # seconds — PC θεωρείται online αν έστειλε μήνυμα τα τελευταία 30 δευτ.

def _new_code():
    """Δημιουργεί μοναδικό 6-ψήφιο κωδικό π.χ. XK7-29F"""
    chars = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    raw = ''.join(random.choices(chars, k=6))
    return f'{raw[:3]}-{raw[3:]}'

def _cleanup():
    """Διαγράφει sessions που έχουν λήξει."""
    while True:
        time.sleep(30)
        now = time.time()
        with _lock:
            expired = [c for c, s in _sessions.items()
                       if now - s['last_seen'] > SESSION_TIMEOUT]
            for c in expired:
                del _sessions[c]

threading.Thread(target=_cleanup, daemon=True).start()

# ═══════════════════════════════════════════════════════════
#  PC endpoints  (καλούνται από το macro_recorder)
# ═══════════════════════════════════════════════════════════

@app.route('/pc/register', methods=['POST'])
def pc_register():
    """PC ζητά νέο session code."""
    code = _new_code()
    with _lock:
        # Βεβαιώσου ότι ο κωδικός είναι μοναδικός
        while code in _sessions:
            code = _new_code()
        _sessions[code] = {
            'commands': [],
            'status':   {'status': 'Έτοιμο', 'playing': False,
                         'recording': False, 'macro': ''},
            'last_seen': time.time()
        }
    return jsonify({'code': code})

@app.route('/pc/poll/<code>', methods=['GET'])
def pc_poll(code):
    """PC κάνει poll για νέες εντολές (long-ish poll)."""
    with _lock:
        s = _sessions.get(code)
        if not s:
            return jsonify({'error': 'invalid_code'}), 404
        s['last_seen'] = time.time()
        cmds = s['commands'][:]
        s['commands'] = []
    return jsonify({'commands': cmds})

@app.route('/pc/status/<code>', methods=['POST'])
def pc_status(code):
    """PC στέλνει τρέχουσα κατάσταση."""
    with _lock:
        s = _sessions.get(code)
        if not s:
            return jsonify({'error': 'invalid_code'}), 404
        s['status'] = request.json or {}
        s['last_seen'] = time.time()
    return jsonify({'ok': True})

# ═══════════════════════════════════════════════════════════
#  Mobile endpoints  (καλούνται από το mobile UI)
# ═══════════════════════════════════════════════════════════

@app.route('/mobile/status/<code>', methods=['GET'])
def mobile_status(code):
    """Κινητό παίρνει κατάσταση PC."""
    with _lock:
        s = _sessions.get(code)
        if not s:
            return jsonify({'error': 'invalid_code', 'online': False}), 404
        online = (time.time() - s["last_seen"]) < ONLINE_THRESHOLD
        return jsonify({**s['status'], 'online': online})

@app.route('/mobile/cmd/<code>/<action>', methods=['POST'])
def mobile_cmd(code, action):
    """Κινητό στέλνει εντολή στο PC."""
    allowed = {'play', 'stop', 'record', 'save', 'load', 'hotkey'}
    if action not in allowed:
        return jsonify({'error': 'unknown_action'}), 400
    with _lock:
        s = _sessions.get(code)
        if not s:
            return jsonify({'error': 'invalid_code'}), 404
        online = (time.time() - s["last_seen"]) < ONLINE_THRESHOLD
        if not online:
            return jsonify({'error': 'pc_offline'}), 503
        data = request.json or {}
        s['commands'].append({'action': action, **data})
    return jsonify({'ok': True, 'msg': f'✓ {action}'})

@app.route('/mobile/hotkeys/<code>', methods=['GET'])
def mobile_hotkeys(code):
    """Κινητό παίρνει λίστα hotkeys."""
    with _lock:
        s = _sessions.get(code)
        if not s:
            return jsonify({'error': 'invalid_code'}), 404
        return jsonify({'hotkeys': s['status'].get('hotkeys', {})})

# ═══════════════════════════════════════════════════════════
#  Mobile Web UI
# ═══════════════════════════════════════════════════════════

MOBILE_HTML = """<!DOCTYPE html>
<html lang="el">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no"/>
<title>Macro Remote</title>
<style>
  @import url('https://fonts.googleapis.com/css2?family=Share+Tech+Mono&family=Exo+2:wght@300;600;800&display=swap');
  :root{--bg:#06080f;--panel:#0c1220;--border:#1a2540;--accent:#00e5ff;--green:#00ff88;--red:#ff3355;--orange:#ff8c00;--yellow:#ffe000;--text:#c8d8f0;--dim:#3a5070;--mono:'Share Tech Mono',monospace;--sans:'Exo 2',sans-serif}
  *,*::before,*::after{box-sizing:border-box;margin:0;padding:0}
  body{background:var(--bg);color:var(--text);font-family:var(--sans);min-height:100dvh;display:flex;flex-direction:column;align-items:center;padding:0 0 40px;overflow-x:hidden}
  header{width:100%;background:linear-gradient(135deg,#080d1a,#0c1528);border-bottom:1px solid var(--border);padding:16px 20px 12px;display:flex;flex-direction:column;align-items:center}
  .logo{font-family:var(--mono);font-size:10px;letter-spacing:4px;color:var(--dim);text-transform:uppercase;margin-bottom:3px}
  h1{font-size:20px;font-weight:800;color:var(--accent);text-shadow:0 0 20px rgba(0,229,255,.4)}

  /* Connect screen */
  #connect-screen{width:calc(100% - 32px);max-width:400px;margin-top:32px;display:flex;flex-direction:column;align-items:center;gap:16px}
  .connect-box{width:100%;background:var(--panel);border:1px solid var(--border);border-radius:14px;padding:24px;text-align:center}
  .connect-box p{font-family:var(--mono);font-size:11px;color:var(--dim);margin-bottom:16px;line-height:1.6}
  #code-input{width:100%;background:#08101e;border:1px solid var(--border);border-radius:8px;color:var(--accent);font-family:var(--mono);font-size:26px;font-weight:bold;text-align:center;padding:12px;outline:none;letter-spacing:6px;text-transform:uppercase}
  #code-input:focus{border-color:var(--accent)}
  #connect-btn{width:100%;margin-top:12px;padding:14px;background:#003a50;color:var(--accent);font-family:var(--sans);font-size:14px;font-weight:700;border:1px solid var(--accent);border-radius:10px;cursor:pointer;letter-spacing:1px}
  #connect-btn:active{background:#004a60}
  #connect-error{font-family:var(--mono);font-size:11px;color:var(--red);display:none}

  /* Remote screen */
  #remote-screen{width:100%;display:none;flex-direction:column;align-items:center}
  .status-bar{width:calc(100% - 32px);max-width:420px;margin:14px 0 4px;background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:10px 16px;display:flex;align-items:center;gap:10px}
  .status-dot{width:8px;height:8px;border-radius:50%;background:var(--dim);flex-shrink:0;transition:background .3s,box-shadow .3s}
  .status-dot.playing{background:var(--accent);box-shadow:0 0 8px var(--accent);animation:pulse 1.2s infinite}
  .status-dot.recording{background:var(--red);box-shadow:0 0 8px var(--red);animation:pulse .8s infinite}
  .status-dot.offline{background:var(--red)}
  @keyframes pulse{0%,100%{opacity:1}50%{opacity:.3}}
  #status-text{font-family:var(--mono);font-size:12px;flex:1}
  #code-badge{font-family:var(--mono);font-size:10px;color:var(--dim);cursor:pointer}
  .loop-row{width:calc(100% - 32px);max-width:420px;margin-top:10px;background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:10px 16px;display:flex;align-items:center;gap:12px}
  .loop-row label{font-family:var(--mono);font-size:11px;color:var(--dim);flex-shrink:0}
  #loop-input{flex:1;background:#08101e;border:1px solid var(--border);border-radius:6px;color:var(--accent);font-family:var(--mono);font-size:16px;text-align:center;padding:6px;outline:none;-webkit-appearance:none}
  #loop-input:focus{border-color:var(--accent)}
  .grid{width:calc(100% - 32px);max-width:420px;margin-top:12px;display:grid;grid-template-columns:1fr 1fr;gap:10px}
  .grid.triple{grid-template-columns:1fr 1fr 1fr}
  .btn{position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:5px;padding:20px 10px 16px;background:var(--panel);border:1px solid var(--border);border-radius:14px;cursor:pointer;user-select:none;-webkit-tap-highlight-color:transparent;transition:transform .12s,border-color .2s,background .2s;overflow:hidden}
  .btn:active{transform:scale(.94)}
  .btn .icon{font-size:30px;line-height:1}
  .btn .label{font-weight:600;font-size:13px;letter-spacing:.5px;color:var(--text)}
  .btn .sub{font-family:var(--mono);font-size:9px;color:var(--dim)}
  .btn-play{border-color:#0d3020}.btn-play:active{border-color:var(--green);background:#0a1f14}
  .btn-stop{border-color:#2a0d14}.btn-stop:active{border-color:var(--red);background:#1a080c}
  .btn-record{border-color:#2a0d14}.btn-record:active{border-color:var(--red);background:#1a080c}
  .btn-save{border-color:#2a2000}.btn-save:active{border-color:var(--yellow);background:#1a1500}
  .btn-load{border-color:#2a1800}.btn-load:active{border-color:var(--orange);background:#1a1000}
  .section-title{width:calc(100% - 32px);max-width:420px;margin:20px 0 6px;font-family:var(--mono);font-size:10px;letter-spacing:3px;color:var(--dim);text-transform:uppercase}
  #hotkey-list{width:calc(100% - 32px);max-width:420px;display:flex;flex-direction:column;gap:8px}
  .hk-btn{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:12px 16px;display:flex;align-items:center;gap:12px;cursor:pointer;-webkit-tap-highlight-color:transparent;transition:border-color .15s,background .15s,transform .1s}
  .hk-btn:active{transform:scale(.97);border-color:var(--accent);background:#081520}
  .hk-badge{font-family:var(--mono);font-size:10px;color:var(--accent);background:rgba(0,229,255,.08);border:1px solid rgba(0,229,255,.2);border-radius:6px;padding:3px 8px;min-width:60px;text-align:center;flex-shrink:0}
  .hk-name{font-size:13px;font-weight:600;color:var(--text);flex:1}
  #toast{position:fixed;bottom:28px;left:50%;transform:translateX(-50%) translateY(20px);background:#0c2030;border:1px solid var(--accent);border-radius:20px;padding:10px 22px;font-family:var(--mono);font-size:12px;color:var(--accent);opacity:0;transition:opacity .25s,transform .25s;pointer-events:none;white-space:nowrap;z-index:999;box-shadow:0 4px 24px rgba(0,229,255,.15)}
  #toast.show{opacity:1;transform:translateX(-50%) translateY(0)}
  #toast.err{border-color:var(--red);color:var(--red);background:#1a080c}
</style>
</head>
<body>
<header>
  <div class="logo">Macro Recorder Remote</div>
  <h1>⚡ REMOTE CONTROL</h1>
</header>

<!-- Σύνδεση με κωδικό -->
<div id="connect-screen">
  <div class="connect-box">
    <p>Άνοιξε το Macro Recorder στον υπολογιστή σου,<br>πάτα <strong style="color:var(--accent)">📱 Mobile Remote</strong><br>και γράψε τον κωδικό που εμφανίζεται.</p>
    <input id="code-input" type="text" maxlength="7" placeholder="XXX-XXX" autocomplete="off" autocorrect="off" spellcheck="false"/>
    <button id="connect-btn" onclick="connect()">🔗 ΣΥΝΔΕΣΗ</button>
    <div id="connect-error">⚠ Λάθος κωδικός ή PC εκτός σύνδεσης</div>
  </div>
</div>

<!-- Remote UI -->
<div id="remote-screen">
  <div class="status-bar">
    <div class="status-dot" id="status-dot"></div>
    <div id="status-text" style="font-family:var(--mono);font-size:12px;flex:1">Σύνδεση…</div>
    <div id="code-badge" onclick="disconnect()">✕ αποσύνδεση</div>
  </div>
  <div class="loop-row">
    <label>LOOPS</label>
    <input id="loop-input" type="number" min="1" max="9999" value="1"/>
  </div>
  <div class="grid" style="margin-top:14px">
    <button class="btn btn-play" onclick="cmd('play')"><div class="icon">▶</div><div class="label">PLAY</div><div class="sub">εκτέλεση</div></button>
    <button class="btn btn-stop" onclick="cmd('stop')"><div class="icon">⏹</div><div class="label">STOP</div><div class="sub">διακοπή</div></button>
  </div>
  <div class="grid triple" style="margin-top:10px">
    <button class="btn btn-record" onclick="cmd('record')"><div class="icon">⏺</div><div class="label">REC</div><div class="sub">εγγραφή</div></button>
    <button class="btn btn-save" onclick="cmd('save')"><div class="icon">💾</div><div class="label">SAVE</div><div class="sub">αποθήκευση</div></button>
    <button class="btn btn-load" onclick="cmd('load')"><div class="icon">📂</div><div class="label">LOAD</div><div class="sub">φόρτωση</div></button>
  </div>
  <div class="section-title">MACRO HOTKEYS</div>
  <div id="hotkey-list"><div style="font-family:var(--mono);font-size:11px;color:var(--dim)">Φόρτωση…</div></div>
</div>

<div id="toast"></div>

<script>
const RELAY = '';  // same origin
let SESSION_CODE = localStorage.getItem('macro_remote_code') || '';
let _pollTimer = null;

function showToast(msg, err=false){
  const t=document.getElementById('toast');
  t.textContent=msg; t.className='show'+(err?' err':'');
  clearTimeout(t._t); t._t=setTimeout(()=>t.className='',2000);
}

async function connect(){
  const inp = document.getElementById('code-input');
  const code = inp.value.toUpperCase().replace(/[^A-Z0-9]/g,'');
  const fmt = code.length===6 ? code.slice(0,3)+'-'+code.slice(3) : inp.value.toUpperCase().trim();
  document.getElementById('connect-error').style.display='none';
  try {
    const res = await fetch(`${RELAY}/mobile/status/${fmt}`);
    const d = await res.json();
    if(!res.ok || !d.online){ throw new Error('offline'); }
    SESSION_CODE = fmt;
    localStorage.setItem('macro_remote_code', fmt);
    showRemote();
  } catch(e){
    document.getElementById('connect-error').style.display='block';
  }
}

function disconnect(){
  SESSION_CODE='';
  localStorage.removeItem('macro_remote_code');
  clearInterval(_pollTimer);
  document.getElementById('remote-screen').style.display='none';
  document.getElementById('connect-screen').style.display='flex';
  document.getElementById('code-input').value='';
}

function showRemote(){
  document.getElementById('connect-screen').style.display='none';
  const rs=document.getElementById('remote-screen');
  rs.style.display='flex'; rs.style.flexDirection='column';
  document.getElementById('code-badge').textContent='✕ '+SESSION_CODE;
  refreshStatus(); loadHotkeys();
  clearInterval(_pollTimer);
  _pollTimer = setInterval(()=>{refreshStatus();}, 2500);
}

async function refreshStatus(){
  try{
    const res=await fetch(`${RELAY}/mobile/status/${SESSION_CODE}`);
    const d=await res.json();
    const dot=document.getElementById('status-dot');
    document.getElementById('status-text').textContent=d.online?(d.status||'Έτοιμο'):'⚠ PC εκτός σύνδεσης';
    dot.className='status-dot';
    if(!d.online) dot.classList.add('offline');
    else if(d.playing) dot.classList.add('playing');
    else if(d.recording) dot.classList.add('recording');
  }catch(e){}
}

async function loadHotkeys(){
  try{
    const res=await fetch(`${RELAY}/mobile/hotkeys/${SESSION_CODE}`);
    const d=await res.json();
    const list=document.getElementById('hotkey-list');
    if(!d.hotkeys||!Object.keys(d.hotkeys).length){
      list.innerHTML='<div style="font-family:var(--mono);font-size:11px;color:var(--dim)">Δεν υπάρχουν hotkeys</div>';
      return;
    }
    list.innerHTML='';
    for(const [hk,fp] of Object.entries(d.hotkeys)){
      const name=fp.split(/[\\\\/]/).pop().replace(/\.macro$/,'');
      const el=document.createElement('div');
      el.className='hk-btn';
      el.innerHTML=`<div class="hk-badge">${hk}</div><div class="hk-name">${name}</div><div style="color:var(--dim)">▶</div>`;
      el.onclick=()=>cmd('hotkey',{key:hk});
      list.appendChild(el);
    }
  }catch(e){}
}

async function cmd(action, extra={}){
  const loops=parseInt(document.getElementById('loop-input').value)||1;
  try{
    const res=await fetch(`${RELAY}/mobile/cmd/${SESSION_CODE}/${action}`,{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({loops,...extra})
    });
    const d=await res.json();
    if(!res.ok) showToast(d.error==='pc_offline'?'⚠ PC εκτός σύνδεσης':'⚠ Σφάλμα',true);
    else showToast(d.msg||'✓ OK');
  }catch(e){showToast('⚠ Σφάλμα δικτύου',true);}
}

// Auto-reconnect αν υπάρχει αποθηκευμένος κωδικός
if(SESSION_CODE){
  fetch(`${RELAY}/mobile/status/${SESSION_CODE}`)
    .then(r=>r.json())
    .then(d=>{ if(d.online) showRemote(); else disconnect(); })
    .catch(()=>disconnect());
}
</script>
</body>
</html>"""

@app.route('/')
def index():
    return render_template_string(MOBILE_HTML)

@app.route('/health')
def health():
    return jsonify({'ok': True, 'sessions': len(_sessions)})

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8080))
    app.run(host='0.0.0.0', port=port)
