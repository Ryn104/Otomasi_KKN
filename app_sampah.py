"""
UI Input Pendataan Sampah - KKN Tematik Sampah Tuntas (LLDIKTI IV)

Instalasi (sekali saja):
    pip install playwright
    playwright install chromium

Jalankan:
    python app_sampah.py
Browser akan terbuka otomatis di http://127.0.0.1:8765
"""
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

URL = "https://kknt-sampahtuntas.lldikti4.id/home/kota%20bandung"
SESSION_DIR = "sesi_browser"   # login tersimpan di sini
PORT = 8765

LOCK = threading.Lock()
LOGIN_OK = threading.Event()
STOP = threading.Event()
STATE = {"status": "idle", "log": [], "done": 0, "total": 0, "gagal": None}


def log(msg):
    with LOCK:
        STATE["log"].append(msg)


def setstate(**kw):
    with LOCK:
        STATE.update(kw)


# ---------------------------------------------------------------- otomasi
def isi_form(page, d, simpan):
    page.get_by_text("Tambah Log Harian").first.click()
    modal = page.locator("[role=dialog], .modal, .modal-dialog").filter(
        has_text="Tambah Log Harian").last
    modal.wait_for(state="visible", timeout=10000)
    modal.get_by_text("Pendataan Sampah Penduduk", exact=True).click()
    modal.locator("input[type=date]").fill(d["tanggal"])

    kolom = modal.locator(
        "input:not([type=radio]):not([type=checkbox]):not([type=date])"
        ":not([type=hidden]):not([readonly]):not([aria-hidden=true]), "
        "textarea:not([aria-hidden=true]):not([readonly])")
    if kolom.count() < 8:
        raise RuntimeError(f"Kolom isian ditemukan {kolom.count()}, seharusnya 8.")

    urutan = [d["nama"], d["anggota"], d["alamat"], d["rt"], d["rw"],
              d["organik"], d["anorganik"], d["residu"]]
    for idx, nilai in enumerate(urutan):
        el = kolom.nth(idx)
        el.scroll_into_view_if_needed()
        el.click()
        el.fill(str(nilai))

    modal.locator("input[type=radio]").nth(2 if d["memilah"] == "Ya" else 3).check(force=True)

    if not simpan:
        page.wait_for_timeout(1500)
        modal.get_by_role("button", name="Tutup").last.click()
        modal.wait_for(state="hidden", timeout=5000)
        return

    modal.get_by_role("button", name="Simpan").click()

    notif = ""
    selektor = [".swal2-popup", "[role=alert]", ".toast", ".Toastify", ".notyf", ".alert", ".swal2-container"]
    for _ in range(20):
        page.wait_for_timeout(500)
        for sel in selektor:
            try:
                loc = page.locator(sel).first
                if loc.is_visible():
                    t = " ".join(loc.inner_text().split())
                    if t:
                        notif = t
                        break
            except Exception:
                pass
        if notif:
            break
    if notif:
        log(f"   Notifikasi situs: {notif[:200]}")

    try:
        ok = page.locator(".swal2-confirm")
        if ok.is_visible():
            ok.click()
    except Exception:
        pass
    page.wait_for_timeout(800)

    if notif and "berhasil" not in notif.lower():
        page.screenshot(path="setelah_simpan.png", full_page=True)
        raise RuntimeError(f"Situs menolak data: {notif}")
    if not notif and modal.is_visible():
        page.screenshot(path="setelah_simpan.png", full_page=True)
        raise RuntimeError("Tidak ada notifikasi dan modal masih terbuka (lihat setelah_simpan.png)")

    if modal.is_visible():
        try:
            modal.get_by_role("button", name="Tutup").last.click(timeout=3000)
            modal.wait_for(state="hidden", timeout=3000)
        except Exception:
            page.goto(URL)
            page.wait_for_load_state("networkidle")
    page.wait_for_timeout(800)


def jalankan(rows, simpan, mulai):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        log("Playwright belum terpasang. Jalankan: pip install playwright && playwright install chromium")
        setstate(status="gagal")
        return
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(SESSION_DIR, headless=False)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.set_default_timeout(10000)
            page.goto(URL)
            log("Jendela Chrome terbuka. Login di sana jika diminta.")
            LOGIN_OK.wait()
            if STOP.is_set():
                ctx.close()
                setstate(status="dihentikan")
                return
            setstate(status="berjalan")
            log("Mode SIMPAN sungguhan." if simpan else "Mode UJI: form diisi, tidak disimpan.")
            total = len(rows)
            akhir = "selesai"
            for i, d in enumerate(rows, start=1):
                if i < mulai:
                    continue
                if STOP.is_set():
                    akhir = "dihentikan"
                    break
                try:
                    isi_form(page, d, simpan)
                    log(f"[{i}/{total}] OK  - {d['nama']}")
                    setstate(done=i)
                except Exception as e:
                    log(f"[{i}/{total}] GAGAL - {d['nama']}: {e}")
                    page.screenshot(path=f"error_baris_{i}.png")
                    setstate(gagal=i)
                    akhir = "gagal"
                    break
            ctx.close()
            setstate(status=akhir)
    except Exception as e:
        log(f"Error: {e}")
        setstate(status="gagal")


# ---------------------------------------------------------------- server
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/status":
            with LOCK:
                self._send(200, json.dumps(STATE))
        else:
            self._send(200, HTML, "text/html")

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        data = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/mulai":
            rows = data.get("rows") or []
            if not rows:
                return self._send(400, json.dumps({"error": "Tidak ada data."}))
            with LOCK:
                if STATE["status"] in ("tunggu_login", "berjalan"):
                    return self._send(409, json.dumps({"error": "Proses sedang berjalan."}))
                STATE.update(status="tunggu_login", log=[], done=0, total=len(rows), gagal=None)
            LOGIN_OK.clear()
            STOP.clear()
            threading.Thread(target=jalankan, daemon=True,
                             args=(rows, bool(data.get("simpan")), int(data.get("mulai") or 1))).start()
        elif self.path == "/login-ok":
            LOGIN_OK.set()
        elif self.path == "/stop":
            STOP.set()
            LOGIN_OK.set()
        self._send(200, "{}")


HTML = r"""<!doctype html>
<html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Input Sampah KKN Tematik</title>
<style>
:root{--bg:#f4f5f9;--card:#fff;--tx:#1f2430;--mut:#6b7280;--bd:#e3e6ee;--pr:#5b5bd6;--ok:#16a34a;--er:#dc2626;--wr:#d97706;--okbg:#e8f7ee;--erbg:#fdecec;--wrbg:#fff4e0}
@media(prefers-color-scheme:dark){:root{--bg:#14161c;--card:#1d2028;--tx:#e8eaf0;--mut:#9aa1b0;--bd:#2c303b;--pr:#8b8bf0;--okbg:#163323;--erbg:#3a1c1c;--wrbg:#3a2b12}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:15px/1.5 system-ui,Segoe UI,Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:28px 16px 60px}
h1{margin:0;font-size:24px}header p{margin:2px 0 22px;color:var(--mut)}
.card{background:var(--card);border:1px solid var(--bd);border-radius:14px;padding:20px;margin-bottom:16px}
h2{margin:0 0 6px;font-size:17px;display:flex;align-items:center;gap:10px}
.n{background:var(--pr);color:#fff;width:26px;height:26px;border-radius:50%;display:grid;place-items:center;font-size:13px}
p.s{margin:0 0 14px;color:var(--mut)}
button{font:inherit;border:0;border-radius:10px;padding:10px 16px;cursor:pointer;background:var(--pr);color:#fff;font-weight:600}
button.g{background:transparent;color:var(--pr);border:1px solid var(--pr)}
button.d{background:var(--er)}button:disabled{opacity:.45;cursor:not-allowed}
.drop{display:block;margin-top:14px;border:2px dashed var(--bd);border-radius:12px;padding:26px;text-align:center;cursor:pointer}
.drop:hover,.drop.on{border-color:var(--pr);background:color-mix(in srgb,var(--pr) 7%,transparent)}
.drop span{display:block;color:var(--mut);font-size:13px;margin-top:4px}
.sum{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px}
.chip{padding:5px 12px;border-radius:99px;font-size:13px;font-weight:600}
.c-ok{background:var(--okbg);color:var(--ok)}.c-er{background:var(--erbg);color:var(--er)}.c-wr{background:var(--wrbg);color:var(--wr)}
.tw{overflow-x:auto;max-height:380px;border:1px solid var(--bd);border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:7px 10px;text-align:left;border-bottom:1px solid var(--bd);white-space:nowrap}
th{position:sticky;top:0;background:var(--card);color:var(--mut)}
tr.e td{background:var(--erbg)}tr.w td{background:var(--wrbg)}
.row{display:flex;gap:18px;flex-wrap:wrap;align-items:center;margin-bottom:14px}
.row label{display:flex;gap:8px;align-items:center}
input[type=number]{width:70px;padding:6px 8px;border-radius:8px;border:1px solid var(--bd);background:var(--bg);color:var(--tx);font:inherit}
.bar{height:10px;background:var(--bd);border-radius:99px;overflow:hidden;margin:12px 0 4px}
.bar i{display:block;height:100%;width:0;background:var(--pr);transition:width .3s}
.msg{padding:12px 14px;border-radius:10px;margin:12px 0;background:var(--wrbg);color:var(--tx)}
pre{background:var(--bg);border:1px solid var(--bd);border-radius:10px;padding:12px;max-height:220px;overflow:auto;font-size:12.5px;margin:10px 0 0;white-space:pre-wrap}
[hidden]{display:none!important}
</style></head><body><main>
<header><h1>Input Pendataan Sampah</h1><p>KKN Tematik Sampah Tuntas · LLDIKTI IV</p></header>

<section class="card">
 <h2><span class="n">1</span>Siapkan file CSV</h2>
 <p class="s">Belum punya formatnya? Unduh contoh, isi datanya, lalu unggah di bawah.</p>
 <button class="g" id="btnContoh">↓ Unduh contoh CSV</button>
 <label class="drop" id="drop"><input type="file" id="file" accept=".csv,text/csv" hidden>
  <b>Klik atau seret file CSV ke sini</b><span id="fname">Belum ada file dipilih</span></label>
</section>

<section class="card" id="secPrev" hidden>
 <h2><span class="n">2</span>Periksa data</h2>
 <p class="s">Baris bermasalah ditandai merah. Perbaiki di CSV lalu unggah ulang.</p>
 <div class="sum" id="sum"></div>
 <div class="tw"><table><thead><tr><th>#</th><th>Tanggal</th><th>Nama</th><th>Anggota</th><th>Alamat</th><th>RT/RW</th><th>Memilah</th><th>Organik</th><th>Anorganik</th><th>Residu</th><th>Catatan</th></tr></thead><tbody id="tb"></tbody></table></div>
</section>

<section class="card" id="secRun" hidden>
 <h2><span class="n">3</span>Kirim ke situs</h2>
 <div class="row">
  <label><input type="checkbox" id="uji" checked> Mode uji (isi form, tidak menyimpan)</label>
  <label>Mulai dari baris <input type="number" id="mulai" min="1" value="1"></label>
 </div>
 <button id="btnMulai">Buka browser &amp; mulai</button>
 <div class="msg" id="login" hidden>Jendela Chrome sudah terbuka. <b>Login di sana</b> sampai halaman Dashboard tampil, lalu klik:
  <div style="margin-top:10px"><button id="btnLogin">Saya sudah login, lanjutkan</button></div></div>
 <div id="prog" hidden>
  <div class="bar"><i id="bar"></i></div>
  <div style="display:flex;justify-content:space-between;color:var(--mut);font-size:13px"><span id="ptxt"></span><button class="d" id="btnStop" style="padding:5px 12px">Hentikan</button></div>
 </div>
 <div class="msg" id="hasil" hidden></div>
 <pre id="log" hidden></pre>
</section>
</main>
<script>
const $=id=>document.getElementById(id);
const COLS=['TANGGAL','NAMA KEPALA KELUARGA','ANGGOTA KELUARGA','ALAMAT RUMAH','RT','RW','MEMILAH','ORGANIK (KG)','ANORGANIK (KG)','RESIDU (KG)'];
const YA=['ya','sudah','y','iya','true','1'],TDK=['tidak','belum','t','tdk','no','false','0'];
let rowsOK=[];

// ---- contoh CSV
$('btnContoh').onclick=()=>{
  const n=new Date(),t=String(n.getDate()).padStart(2,'0')+'-'+String(n.getMonth()+1).padStart(2,'0')+'-'+n.getFullYear();
  const L=[['NO',...COLS],
   [1,t,'Budi Santoso',4,'Rw 10','005','010','Ya','0.76','0.152','0'],
   [2,t,'Siti Aminah',3,'Rw 10','005','010','Tidak','0.57','0.114','0'],
   [3,t,'Asep Sunandar',5,'Rw 10','002','010','Ya','0.95','0.19','0']];
  const csv='\uFEFF'+L.map(r=>r.join(',')).join('\r\n')+'\r\n';
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));
  a.download='contoh_data_warga.csv';a.click();
};

// ---- baca & validasi CSV
function parseCSV(t){
  t=t.replace(/^\uFEFF/,'');
  const f=t.split(/\r?\n/)[0]||'',d=f.split(';').length>f.split(',').length?';':',';
  const rows=[];let r=[],c='',q=false;
  for(let i=0;i<t.length;i++){const ch=t[i];
    if(q){if(ch=='"'){if(t[i+1]=='"'){c+='"';i++}else q=false}else c+=ch}
    else if(ch=='"')q=true;else if(ch==d){r.push(c);c=''}
    else if(ch=='\n'){r.push(c);rows.push(r);r=[];c=''}
    else if(ch!='\r')c+=ch}
  if(c!==''||r.length){r.push(c);rows.push(r)}
  return rows;
}
function tgl(s){
  let m=s.match(/^(\d{1,2})[-\/.](\d{1,2})[-\/.](\d{4})$/),y,mo,d;
  if(m){d=+m[1];mo=+m[2];y=+m[3]}else{m=s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);if(!m)return null;y=+m[1];mo=+m[2];d=+m[3]}
  const dt=new Date(y,mo-1,d);if(dt.getFullYear()!=y||dt.getMonth()!=mo-1||dt.getDate()!=d)return null;
  return y+'-'+String(mo).padStart(2,'0')+'-'+String(d).padStart(2,'0');
}
function num(s){const n=s.replace(',','.');return(n===''||isNaN(n)||+n<0)?null:n}
function olah(text){
  const all=parseCSV(text);
  if(!all.length)return{err:'File kosong.'};
  const head=all[0].map(h=>h.trim().toUpperCase()),idx={};
  const hilang=COLS.filter(c=>{idx[c]=head.indexOf(c);return idx[c]<0});
  if(hilang.length)return{err:'Kolom tidak ditemukan: '+hilang.join(', ')+'. Unduh contoh CSV untuk melihat format yang benar.'};
  const out=[];
  all.slice(1).forEach((r,k)=>{
    const g=c=>(r[idx[c]]||'').trim();
    if(COLS.every(c=>!g(c)))return;           // baris kosong
    const e=[],w=[],x={};
    x.tanggal=tgl(g('TANGGAL'));if(!x.tanggal)e.push('tanggal tidak valid');
    x.nama=g('NAMA KEPALA KELUARGA');if(!x.nama)e.push('nama kosong');
    x.anggota=g('ANGGOTA KELUARGA');if(!/^[1-9]\d*$/.test(x.anggota))e.push('anggota harus angka ≥ 1');
    x.alamat=g('ALAMAT RUMAH');if(!x.alamat)e.push('alamat kosong');
    x.rt=g('RT');x.rw=g('RW');if(!x.rt||!x.rw)e.push('RT/RW kosong');
    const m=g('MEMILAH').toLowerCase();
    if(YA.includes(m)){x.memilah='Ya';if(m!='ya')w.push(`"${g('MEMILAH')}" dibaca Ya`)}
    else if(TDK.includes(m)){x.memilah='Tidak';if(m!='tidak')w.push(`"${g('MEMILAH')}" dibaca Tidak`)}
    else e.push('memilah harus Ya/Tidak');
    for(const[c,k2]of[['ORGANIK (KG)','organik'],['ANORGANIK (KG)','anorganik'],['RESIDU (KG)','residu']]){
      let v=num(g(c));
      if(v===null&&g(c)===''&&k2=='residu'){v='0';w.push('residu kosong → 0')}
      if(v===null)e.push(c.split(' ')[0].toLowerCase()+' tidak valid');x[k2]=v}
    out.push({no:out.length+1,x,e,w});
  });
  return{rows:out};
}
const esc=s=>String(s??'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
function tampil(rows){
  const bad=rows.filter(r=>r.e.length).length,warn=rows.filter(r=>!r.e.length&&r.w.length).length;
  $('sum').innerHTML=`<span class="chip c-ok">${rows.length-bad} baris siap</span>`+
   (bad?`<span class="chip c-er">${bad} bermasalah</span>`:'')+(warn?`<span class="chip c-wr">${warn} disesuaikan otomatis</span>`:'');
  $('tb').innerHTML=rows.map(r=>{const x=r.x,cat=[...r.e,...r.w].join('; ');
   return`<tr class="${r.e.length?'e':r.w.length?'w':''}"><td>${r.no}</td><td>${esc(x.tanggal)}</td><td>${esc(x.nama)}</td><td>${esc(x.anggota)}</td><td>${esc(x.alamat)}</td><td>${esc(x.rt)}/${esc(x.rw)}</td><td>${esc(x.memilah)}</td><td>${esc(x.organik)}</td><td>${esc(x.anorganik)}</td><td>${esc(x.residu)}</td><td>${esc(cat)}</td></tr>`}).join('');
  $('secPrev').hidden=false;
  rowsOK=bad?[]:rows.map(r=>r.x);
  $('secRun').hidden=!rowsOK.length;
  $('btnMulai').disabled=!rowsOK.length;
  $('mulai').max=rowsOK.length;
}
function muat(f){
  if(!f)return;$('fname').textContent=f.name;
  f.text().then(t=>{const h=olah(t);
    if(h.err){$('secPrev').hidden=true;$('secRun').hidden=true;alert(h.err);return}
    if(!h.rows.length){alert('Tidak ada baris data di file ini.');return}
    tampil(h.rows)});
}
$('file').onchange=e=>muat(e.target.files[0]);
const dz=$('drop');
dz.ondragover=e=>{e.preventDefault();dz.classList.add('on')};
dz.ondragleave=()=>dz.classList.remove('on');
dz.ondrop=e=>{e.preventDefault();dz.classList.remove('on');muat(e.dataTransfer.files[0])};

// ---- kirim & pantau
async function api(p,b){const r=await fetch(p,{method:b!==undefined?'POST':'GET',headers:{'Content-Type':'application/json'},body:b!==undefined?JSON.stringify(b):undefined});return r.json()}
$('btnMulai').onclick=async()=>{
  const simpan=!$('uji').checked;
  if(simpan&&!confirm('Data akan DISIMPAN sungguhan ke situs. Lanjutkan?'))return;
  const r=await api('/mulai',{rows:rowsOK,simpan,mulai:+$('mulai').value||1});
  if(r.error)alert(r.error);
};
$('btnLogin').onclick=()=>api('/login-ok',{});
$('btnStop').onclick=()=>api('/stop',{});
const PESAN={selesai:'Selesai. Semua data berhasil diproses.',dihentikan:'Proses dihentikan.',gagal:'Proses berhenti karena error. Lihat log di bawah.'};
async function poll(){
  try{
    const s=await api('/status'),aktif=s.status=='tunggu_login'||s.status=='berjalan';
    $('btnMulai').disabled=aktif||!rowsOK.length;
    $('login').hidden=s.status!='tunggu_login';
    $('prog').hidden=!aktif;
    $('bar').style.width=(s.total?s.done/s.total*100:0)+'%';
    $('ptxt').textContent=`${s.done} dari ${s.total} data`;
    const h=$('hasil');h.hidden=!PESAN[s.status];
    if(PESAN[s.status]){h.textContent=PESAN[s.status]+(s.gagal?` Perbaiki lalu mulai ulang dari baris ${s.gagal}.`:'');
      if(s.gagal&&document.activeElement!=$('mulai'))$('mulai').value=s.gagal}
    $('log').hidden=!s.log.length;$('log').textContent=s.log.join('\n');
    $('log').scrollTop=1e9;
  }catch(e){}
}
setInterval(poll,1000);
</script></body></html>
"""


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    alamat = f"http://127.0.0.1:{PORT}"
    print(f"UI berjalan di {alamat}  (tekan Ctrl+C untuk berhenti)")
    threading.Timer(0.8, lambda: webbrowser.open(alamat)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nDihentikan.")


if __name__ == "__main__":
    main()