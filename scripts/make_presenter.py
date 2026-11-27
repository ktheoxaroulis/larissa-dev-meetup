"""Write presenter.html: QR, screen, bar and admin in one page, switch with arrow keys.

Usage (up.sh runs it for you, after links.txt and qr-screen.html exist):
  python3 scripts/make_presenter.py

Keys: left/right (or PageUp/PageDown) = previous/next (V = show 1, 2, 3 or 4 slides side by side), 1-9 = jump, F = fullscreen.
presenter.html contains the bar and admin keys (like links.txt): never share or commit it.
"""

import html
import json
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABELS = {"Screen": "Οθόνη", "Bar": "Μπάρα", "Admin": "Admin"}


VER = int(time.time())   # changes on every run: presenter.html reloads itself when it sees a newer one


def main():
    links = {}
    for line in (ROOT / "links.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"(Screen|Bar|Admin)\b[^:]*:\s*(\S+)", line)
        if m:
            links[m.group(1)] = m.group(2)
    slides = []
    tables = json.loads((ROOT / "functions/config/tables.json").read_text(encoding="utf-8"))["tables"]
    # QR slides come live from the API (/qr), so a new QR from anywhere (up, make_qr, Admin "Νέο QR")
    # shows up within 3 s. They need the admin key from links.txt; without it fall back to the static files.
    m = re.match(r"(https://[^/]+)/admin#key=(\S+)", links.get("Admin", ""))
    if m:
        base, k = m.groups()
        slides.append(("QR", f"{base}/qr#key={k}"))
        for t in tables:
            slides.append((f"QR {t['name']}", f"{base}/qr#key={k}&t={t['id']}"))
        for t in tables:
            slides.append((f"Τραπέζι {t['name']}", f"{base}/qr#key={k}&go={t['id']}"))
    elif (ROOT / "qr-screen.html").exists():
        slides.append(("QR", f"qr-screen.html?v={VER}"))
        urls = []
        for u in re.findall(r'data-url="([^"]+)"', (ROOT / "qr-screen.html").read_text(encoding="utf-8")):
            u = html.unescape(u)
            if u not in urls:
                urls.append(u)
        for i, t in enumerate(tables):
            slides.append((f"QR {t['name']}", f"qr-screen.html?v={VER}#{i}"))
        for i, t in enumerate(tables):
            if i < len(urls):
                slides.append((f"Τραπέζι {t['name']}", urls[i]))
    slides += [(LABELS[k], links[k]) for k in ("Screen", "Bar", "Admin") if k in links]

    def tab_class(n):
        if n.startswith("QR"):
            return "q"
        if n.startswith("Τραπέζι"):
            return "t"
        return {LABELS["Screen"]: "s", LABELS["Bar"]: "b", LABELS["Admin"]: "a"}.get(n, "")

    tabs = "".join(f'<button data-i="{i}" class="{tab_class(n)}">{i + 1} · {html.escape(n)}</button>'
                   for i, (n, _) in enumerate(slides))
    frames = "".join(f'<iframe data-src="{html.escape(u)}" title="{html.escape(n)}"></iframe>'
                     for n, u in slides)
    page = f"""<!doctype html><meta charset="utf-8"><title>Presenter · AI Barista</title>
<style>
html,body{{margin:0;height:100%;background:#111;font-family:system-ui,sans-serif}}
nav{{position:fixed;top:0;left:0;right:0;height:36px;display:flex;gap:6px;align-items:center;
 padding:0 8px;background:#000;opacity:.25;transition:opacity .2s;z-index:2}}
nav:hover{{opacity:1}}
button{{background:#222;color:#ddd;border:0;border-radius:6px;padding:5px 12px;cursor:pointer}}
button.q{{background:#fff;color:#000}} button.t{{background:#e8a33d;color:#000}}
button.s{{background:#8e5bd6;color:#fff}} button.b{{background:#2e9d57;color:#fff}} button.a{{background:#d63a3a;color:#fff}}
button.on{{outline:3px solid #4da3ff;outline-offset:1px;font-weight:700}}
main{{position:absolute;top:36px;left:0;right:0;bottom:0;display:grid;gap:3px}}
iframe{{width:100%;height:100%;border:0;background:#fff;display:none;min-height:0}}
iframe.on{{display:block}}
button.in{{outline:2px dashed #888;outline-offset:1px}}
</style>
<nav>{tabs}<span style="color:#888;margin-left:auto;font-size:12px">← → · 1-{len(slides)} · V = 1/2/3/4 μαζί · F</span></nav>
<main>{frames}</main>
<script>
const fr=[...document.querySelectorAll('iframe')], bt=[...document.querySelectorAll('button')],
 main=document.querySelector('main');
let [c0,n0]=location.hash.slice(1).split('.');
let cur=+(c0||0), n=Math.min(+(n0||1),fr.length);   // cur = first visible slide, n = how many at once
const cols={{1:'1fr',2:'1fr 1fr',3:'1fr 1fr 1fr',4:'1fr 1fr'}};
function show(i){{cur=(i+fr.length)%fr.length;
 const vis=[...Array(n).keys()].map(k=>(cur+k)%fr.length);
 main.style.gridTemplateColumns=cols[n]; main.style.gridTemplateRows=n===4?'1fr 1fr':'1fr';
 fr.forEach((f,j)=>{{const k=vis.indexOf(j);f.classList.toggle('on',k>=0);
  if(k>=0){{f.style.order=k;if(!f.src)f.src=f.dataset.src}}}});
 bt.forEach((b,j)=>{{b.classList.toggle('on',j===cur);b.classList.toggle('in',j!==cur&&vis.includes(j))}});
 history.replaceState(null,'','#'+cur+'.'+n);
 document.activeElement.blur();window.focus()}}
bt.forEach(b=>b.onclick=()=>show(+b.dataset.i));
addEventListener('keydown',e=>{{
 if(e.key==='ArrowRight'||e.key==='PageDown')show(cur+1);
 else if(e.key==='ArrowLeft'||e.key==='PageUp')show(cur-1);
 else if(e.key==='v'||e.key==='V'){{n=n%Math.min(4,fr.length)+1;show(cur)}}
 else if(/^[1-9]$/.test(e.key)&&+e.key<=fr.length)show(+e.key-1);
 else if(e.key==='f'||e.key==='F')document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen()}});
show(cur<fr.length?cur:0);
// Auto-refresh: make_presenter.py rewrites presenter-version.js on every run (new QR = new number).
// A script tag works from file:// where fetch() does not.
setInterval(()=>{{const s=document.createElement('script');s.src='presenter-version.js?t='+Date.now();
 s.onload=()=>{{if(window.PRESENTER_VERSION&&window.PRESENTER_VERSION!=={VER})location.reload()}};
 s.onerror=()=>s.remove();document.head.appendChild(s)}},3000);
</script>"""
    (ROOT / "presenter-version.js").write_text(f"window.PRESENTER_VERSION={VER};\n", encoding="utf-8")
    (ROOT / "presenter.html").write_text(page, encoding="utf-8")
    names = ', '.join(n for n, _ in slides).encode("ascii", "replace").decode()  # Windows cp1252 consoles can't print Greek
    print(f"  presenter.html: {len(slides)} slides ({names})")


if __name__ == "__main__":
    main()
