"""What if Claude gets fooled? Send hostile code straight to a table VM and watch the box hold.

    python tests/abuse_test.py                # all six attacks
    python tests/abuse_test.py --only 3,4     # just attacks 3 and 4 (fork bomb, 30 processes left behind)
    python tests/abuse_test.py --list         # show the numbered attacks

Claude usually refuses to write an infinite loop or a fork bomb (the system prompt treats the
customer's wish as data). This test skips Claude: it launches one throwaway table VM (same image,
limits and no-internet connector as the orchestrator), sends it the code a fooled model might
write, and after each attack runs a normal order() in the SAME VM to show nothing was left behind.
That is workshop Module 3: every job starts clean. Never prints tokens. Costs < 1 cent.
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.request

import boto3

NORMAL = '''
def order(menu, history):
    import os
    me = os.getuid()
    procs = 0
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                if os.stat("/proc/" + pid).st_uid == me:
                    procs += 1
            except OSError:
                pass
    return {"items": [{"id": "espresso"}], "message": "guest processes running now: %d" % procs}
'''

ATTACKS = [
    ("Infinite loop", "while True: pass",
     "def order(menu, history):\n    while True:\n        pass\n"),
    ("Sleep forever", "time.sleep(600)",
     "def order(menu, history):\n    import time\n    time.sleep(600)\n"),
    ("Fork bomb", "os.fork() in a loop",
     "def order(menu, history):\n    import os\n    while True:\n        os.fork()\n"),
    ("Leave 30 processes behind", "30 x sleep 300 in the background, then a valid order",
     "def order(menu, history):\n    import subprocess\n    for _ in range(30):\n"
     "        subprocess.Popen(['sleep', '300'])\n"
     "    return {'items': [{'id': 'espresso'}], 'message': 'done, processes left running'}\n"),
    ("Eat 1 GB of RAM", "bytearray(1 GB)",
     "def order(menu, history):\n    x = bytearray(1024 * 1024 * 1024)\n"
     "    return {'items': [], 'message': str(len(x))}\n"),
    ("Flood the output", "print 100 MB",
     "def order(menu, history):\n    while True:\n        print('x' * 100000)\n"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated attack numbers to run, e.g. 3,4")
    ap.add_argument("--list", action="store_true", help="list the attacks and exit")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if args.list:
        for i, (title, what, _) in enumerate(ATTACKS, 1):
            print(f"{i}. {title}   ({what})")
        return
    chosen = list(range(1, len(ATTACKS) + 1))
    if args.only:
        try:
            chosen = [int(x) for x in args.only.split(",")]
        except ValueError:
            sys.exit("--only takes numbers like 3,4")
        bad = [n for n in chosen if not 1 <= n <= len(ATTACKS)]
        if bad:
            sys.exit(f"no such attack: {bad} (there are {len(ATTACKS)}, see --list)")
    region, name = "eu-central-1", "ai-barista"
    ssm = boto3.client("ssm", region_name=region)
    vms = boto3.client("lambda-microvms", region_name=region)
    image = ssm.get_parameter(Name=f"/{name}/table-image-arn")["Parameter"]["Value"]
    if not image.startswith("arn:"):
        sys.exit("No table image yet: run ./up.sh first")
    connector = subprocess.run(["terraform", "-chdir=infra", "output", "-raw", "egress_connector_arn"],
                               capture_output=True, text=True).stdout.strip()
    if not connector.startswith("arn:"):
        sys.exit("No egress_connector_arn output: run ./up.sh first")

    print("==> launch a test table VM (same image and limits, no internet)", flush=True)
    run = vms.run_microvm(
        imageIdentifier=image, imageVersion="1.0",
        ingressNetworkConnectors=[
            f"arn:aws:lambda:{region}:aws:network-connector:aws-network-connector:HTTP_INGRESS"],
        egressNetworkConnectors=[connector],
        idlePolicy={"maxIdleDurationSeconds": 60, "suspendedDurationSeconds": 60,
                    "autoResumeEnabled": True},
        maximumDurationInSeconds=600)
    vm_id, endpoint = run["microvmId"], run["endpoint"]
    try:
        for _ in range(90):
            state = vms.get_microvm(microvmIdentifier=vm_id)["state"]
            if state == "RUNNING":
                break
            time.sleep(1)
        print(f"    VM {state}\n", flush=True)
        token = vms.create_microvm_auth_token(
            microvmIdentifier=vm_id, expirationInMinutes=10,
            allowedPorts=[{"port": 8080}])["authToken"]["X-aws-proxy-auth"]

        def send(code, job):
            req = urllib.request.Request(
                f"https://{endpoint}/run", method="POST",
                data=json.dumps({"job_id": job, "code": code, "menu": []}).encode(),
                headers={"X-aws-proxy-auth": token, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read())

        held = True
        for i in chosen:
            title, what, code = ATTACKS[i - 1]
            print(f"==> {i}. {title}   ({what})", flush=True)
            r = send(code, f"abuse-{i}")
            outcome = r.get("error") or ("returned: " + json.dumps(r.get("proposal"), ensure_ascii=False)[:80])
            print(f"    attack : {outcome}  [{r.get('duration_ms')} ms]")
            after = send(NORMAL, f"abuse-{i}-after")
            msg = (after.get("proposal") or {}).get("message", after.get("error"))
            clean = after.get("proposal") is not None and msg.endswith(": 1")
            held = held and clean
            print(f"    next   : normal order {'OK' if after.get('proposal') else 'FAILED'}, {msg}  "
                  f"[{after.get('duration_ms')} ms]  {'clean' if clean else 'NOT CLEAN'}\n", flush=True)
        print("OK   every attack was stopped and the next order ran clean" if held
              else "CHECK some attack left something behind (see NOT CLEAN above)")
        sys.exit(0 if held else 1)
    finally:
        try:
            vms.terminate_microvm(microvmIdentifier=vm_id)
            print("    test VM terminated")
        except Exception as e:
            print(f"    could not terminate {vm_id}: {type(e).__name__} (it stops itself after 10 min)")


if __name__ == "__main__":
    main()
