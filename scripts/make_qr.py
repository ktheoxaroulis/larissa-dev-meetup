"""Create a secret token per table, store only its hash, and write qr-cards.html.

Usage (deploy.sh runs it for you):
  python3 scripts/make_qr.py --table <DynamoDB table> --url <ApiUrl> --region <region>
  python3 scripts/make_qr.py ... --only t03      # new card for one table (old one stops working)
  python3 scripts/make_qr.py ... --screen        # also qr-screen.html: big QRs for the projector

Open qr-cards.html in a browser and print it: one card per table.
Treat the printed cards like keys: anyone with a card can order on that table's tab.
"""

import argparse
import base64
import hashlib
import html
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "qr-tokens.json"   # table id -> card URL (secret, gitignored): lets --only keep the others
TABLES = json.loads((ROOT / "functions/config/tables.json").read_text(encoding="utf-8"))["tables"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--table", required=True)
    p.add_argument("--url", required=True)
    p.add_argument("--region", required=True)
    p.add_argument("--only", help="table id, e.g. t03")
    p.add_argument("--screen", action="store_true",
                   help="also write qr-screen.html: one big QR per table, for the projector")
    args = p.parse_args()

    db = boto3.resource("dynamodb", region_name=args.region).Table(args.table)
    expires = int(time.time()) + 24 * 3600
    try:
        urls = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    except ValueError:
        urls = {}
    for t in TABLES:
        if args.only and t["id"] != args.only:
            continue
        old = db.get_item(Key={"pk": f"table#{t['id']}"}).get("Item", {}).get("token_hash")
        if old:
            db.delete_item(Key={"pk": f"tok#{old}"})
        token = secrets.token_urlsafe(16)
        digest = hashlib.sha256(token.encode()).hexdigest()
        db.put_item(Item={"pk": f"tok#{digest}", "table_id": t["id"], "expires_at": expires})
        db.update_item(Key={"pk": f"table#{t['id']}"},
                       UpdateExpression="SET token_hash = :h, #token = :tok, #n = :n, seats = :s, expires_at = :e",
                       ExpressionAttributeNames={"#n": "name", "#token": "token"},
                       ExpressionAttributeValues={":h": digest, ":tok": token, ":n": t["name"],
                                                  ":s": t["seats"], ":e": expires})
        urls[t["id"]] = f"{args.url.rstrip('/')}/t/{token}"
        print(f"  {t['id']} {t['name']}: card created")
    STATE.write_text(json.dumps(urls), encoding="utf-8")
    # All tables that have a URL, not just --only: qr-cards/qr-screen/presenter stay complete.
    cards = [(t["name"], urls[t["id"]]) for t in TABLES if t["id"] in urls]

    logo_file = ROOT / "functions/config/larissa-devs.png"
    logo = ("data:image/png;base64," + base64.b64encode(logo_file.read_bytes()).decode()
            if logo_file.exists() else "")
    venue = json.loads((ROOT / "functions/config/menu.json").read_text(encoding="utf-8")).get("venue", "")
    top = f'<img class="logo" src="{logo}" alt="Larissa Devs">' if logo else ""
    # Small logo in the middle of the QR: error correction H tolerates ~30% damage, the
    # logo covers ~5% of the code, so phones still scan it.
    mid = f'<img class="mid" src="{logo}" alt="">' if logo else ""
    items = "\n".join(
        f'<div class="card">{top}<h2>Τραπέζι {html.escape(name)}</h2>'
        f'<a href="{html.escape(url)}" target="_blank" rel="noopener" title="Άνοιγμα στον browser">'
        f'<div class="qr" data-url="{html.escape(url)}">{mid}</div></a>'
        f'<p>Σκάναρε για να παραγγείλεις από τον AI barista</p>'
        f'<p class="small"><a href="{html.escape(url)}" target="_blank" rel="noopener">Άνοιγμα εδώ</a></p>'
        f'<p class="small">Larissa Devs{" · " + html.escape(venue) if venue else ""}</p></div>'
        for name, url in cards)
    page = f"""<!doctype html><html lang="el"><meta charset="utf-8"><title>AI Barista QR</title>
<style>body{{font-family:Georgia,serif;margin:0;background:#fff;color:#111}} .grid{{display:grid;grid-template-columns:1fr 1fr;gap:12mm;padding:12mm}}
.card{{border:1px dashed #999;padding:8mm;text-align:center;break-inside:avoid}}
.logo{{width:22mm;height:22mm;display:block;margin:0 auto 3mm}}
.qr{{display:inline-block;position:relative;line-height:0}}
.mid{{position:absolute;left:50%;top:50%;width:44px;height:44px;margin:-22px 0 0 -22px;background:#fff;padding:3px;border-radius:6px}}
h2{{margin:0 0 5mm}} p{{font-family:Arial,sans-serif;font-size:12pt;margin:4mm 0 0}} .small{{font-size:9pt;color:#555;margin-top:2mm}}</style>
<div class="grid">{items}</div>
<script src="https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js"></script>
<script>document.querySelectorAll('.qr').forEach(el=>new QRCode(el,{{text:el.dataset.url,width:200,height:200,correctLevel:QRCode.CorrectLevel.H}}));</script>
</html>"""
    out = ROOT / "qr-cards.html"
    out.write_text(page, encoding="utf-8")
    print(f"Wrote {out} ({len(cards)} cards). It contains the secret links: do not share it.")
    if args.screen or (ROOT / "qr-screen.html").exists():
        write_screen(cards, logo, venue)
    subprocess.run([sys.executable, str(ROOT / "scripts/make_presenter.py")], check=False)


def write_screen(cards, logo, venue):
    """One room, a few tables: big QRs side by side for the projector.
    Anyone who photographs the screen can order on that table until ./down.sh."""
    mid = f'<img class="mid" src="{logo}" alt="">' if logo else ""
    cols = "\n".join(
        f'<div class="t" data-i="{i}"><h2>{html.escape(name)}</h2>'
        f'<a href="{html.escape(url)}" target="_blank" rel="noopener">'
        f'<div class="qr" data-url="{html.escape(url)}">{mid}</div></a>'
        f'</div>'
        for i, (name, url) in enumerate(cards))
    head = f'<img class="logo" src="{logo}" alt="Larissa Devs">' if logo else ""
    page = f"""<!doctype html><html lang="el"><meta charset="utf-8"><title>AI Barista QR</title>
<style>body{{margin:0;background:#fff;color:#111;font-family:Arial,sans-serif;text-align:center}}
header{{padding:3vh 0 1vh}} .logo{{height:9vh;vertical-align:middle;margin-right:2vw}}
header h1{{display:inline;font-size:5vh;vertical-align:middle}}
.row{{display:flex;justify-content:space-around;padding:2vh 2vw}}
.t h2{{font-size:6vh;margin:1vh 0 2vh}} .qr{{display:inline-block;position:relative;line-height:0}}
.mid{{position:absolute;left:50%;top:50%;width:14%;margin:-7% 0 0 -7%;background:#fff;padding:4px;border-radius:8px}}
footer{{font-size:2.6vh;color:#555;padding-top:2vh}}
.open{{font-size:2.4vh;margin:1.5vh 0 0}} .open a{{color:#555}}</style>
<header>{head}<h1>Σκάναρε το τραπέζι σου και παράγγειλε από τον AI barista</h1></header>
<div class="row">{cols}</div>
<script src="https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js"></script>
<script>const only=location.hash.slice(1);  // qr-screen.html#1 shows just the second table
if(only)document.querySelectorAll('.t').forEach(t=>{{if(t.dataset.i!==only)t.style.display='none'}});
const s=Math.min(innerHeight*0.55,innerWidth/{max(len(cards),1)}*0.8)*(only?1.6:1);
document.querySelectorAll('.qr').forEach(el=>new QRCode(el,{{text:el.dataset.url,width:s,height:s,correctLevel:QRCode.CorrectLevel.H}}));</script>
</html>"""
    out = ROOT / "qr-screen.html"
    out.write_text(page, encoding="utf-8")
    print(f"Wrote {out}: big QRs for the projector (secret links: run ./down.sh after the talk).")


if __name__ == "__main__":
    main()
