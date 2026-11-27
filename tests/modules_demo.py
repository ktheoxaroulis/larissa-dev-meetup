"""The four workshop modules, live from the console.

    python tests/modules_demo.py             # all four, in order
    python tests/modules_demo.py --module 1  # Sandbox: launch a VM from the image, run code over HTTP
    python tests/modules_demo.py --module 2  # Event-driven agent: one order = one durable run (real API)
    python tests/modules_demo.py --module 3  # Ephemeral CI: nothing survives into the next job
    python tests/modules_demo.py --module 4  # Multi-tenant: one VM per table, only its own data
    python tests/modules_demo.py --module ingress  # who can reach the VM: only a caller with a token
    python tests/modules_demo.py --module egress   # what the VM can reach: nothing (tests/egress_test.py)

Modules 1, 3 and 4 launch throwaway table VMs (same image, limits and no-internet connector as the
orchestrator), send them code directly (no Claude), and terminate them. Module 2 goes through the
public API like a guest and the barista, so it calls Claude (a few cents) and needs links.txt and
qr-cards.html from ./up.sh. Never prints keys or tokens.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parent))
REGION, NAME = "eu-central-1", "ai-barista"

LEAVE_STUFF = '''
def order(menu, history):
    import subprocess
    open("/tmp/left_behind.txt", "w").write("I was here")
    subprocess.Popen(["sleep", "300"])
    subprocess.Popen(["sleep", "300"])
    return {"items": [{"id": "espresso"}], "message": "job 1: wrote a file and started 2 background processes"}
'''

LOOK_AROUND = '''
def order(menu, history):
    import os
    me = os.getuid()
    procs = sum(1 for p in os.listdir("/proc")
                if p.isdigit() and os.stat("/proc/" + p).st_uid == me)
    file_there = os.path.exists("/tmp/left_behind.txt")
    msg = "job 2 sees: file %s, guest processes %d (itself only)" % (
        "STILL THERE" if file_there else "gone", procs)
    return {"items": [{"id": "espresso"}], "message": msg}
'''

SHOW_HISTORY = '''
def order(menu, history):
    return {"items": [], "message": "history this VM can see: " + repr([h.get("who") for h in history])}
'''

ORDER_FOR = '''
def order(menu, history):
    return {"items": [{"id": "espresso"}], "message": "order for the table"}
'''


class Vm:
    def __init__(self, vms, image, connector, label):
        self.vms, self.label = vms, label
        run = vms.run_microvm(
            imageIdentifier=image, imageVersion="1.0",
            ingressNetworkConnectors=[
                f"arn:aws:lambda:{REGION}:aws:network-connector:aws-network-connector:HTTP_INGRESS"],
            egressNetworkConnectors=[connector],
            idlePolicy={"maxIdleDurationSeconds": 60, "suspendedDurationSeconds": 60,
                        "autoResumeEnabled": True},
            maximumDurationInSeconds=600)
        self.id, self.endpoint = run["microvmId"], run["endpoint"]
        for _ in range(90):
            if vms.get_microvm(microvmIdentifier=self.id)["state"] == "RUNNING":
                break
            time.sleep(1)
        self.token = vms.create_microvm_auth_token(
            microvmIdentifier=self.id, expirationInMinutes=10,
            allowedPorts=[{"port": 8080}])["authToken"]["X-aws-proxy-auth"]

    def call(self, method, path, body=None):
        req = urllib.request.Request(
            f"https://{self.endpoint}{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"X-aws-proxy-auth": self.token, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read())

    def run(self, code, job):
        return self.call("POST", "/run", {"job_id": job, "code": code, "menu": []})

    def message(self, code, job):
        r = self.run(code, job)
        return (r.get("proposal") or {}).get("message") or r.get("error")

    def terminate(self):
        try:
            self.vms.terminate_microvm(microvmIdentifier=self.id)
        except Exception as e:
            print(f"    could not terminate {self.id}: {type(e).__name__} (it stops itself after 10 min)")


def module1(make_vm):
    print("==> MODULE 1: Sandbox. Launch a VM from the image, run code over HTTP.\n")
    t0 = time.time()
    vm = make_vm("table")
    try:
        print(f"    VM {vm.id[-12:]} RUNNING after {time.time() - t0:.1f} s (from the pre-built image)")
        print("    GET /health  ->", vm.call("GET", "/health"))
        r = vm.run(ORDER_FOR, "m1-1")
        proposal = r.get("proposal")
        print(f"    POST /run    -> {json.dumps(proposal, ensure_ascii=False)}   [{r.get('duration_ms')} ms]")
        ok = proposal is not None
        print("\n" + ("OK   untrusted code ran in the VM and came back as data" if ok
                      else f"CHECK the code did not run: {r.get('error')}"))
        return ok
    finally:
        vm.terminate()


def module2():
    import smoke_test as st
    print("==> MODULE 2: Event-driven agent. One order = one durable run that waits for people.\n")
    base, admin_key, tokens = st.load_secrets()
    api = st.Api(base, admin_key)
    if not st.open_orders(api):
        return False
    print("    watch the stages: the run waits for the guest (confirm) and for the barista (Ready)")
    print("    while it waits, nothing is running and nothing is billed\n")
    o = st.order(api, tokens[0], "ένα espresso")
    ok = o.get("status") == "READY"
    print("\n" + ("OK   the order went THINKING -> PROPOSED -> AT_BAR -> READY as one durable run" if ok
                  else f"CHECK the order ended as {o.get('status')} {o.get('reason') or ''}"))
    return ok


def module_ingress(make_vm):
    print("==> INGRESS: who can reach the VM? Only a caller that holds a short-lived token.\n")
    vm = make_vm("table")
    try:
        def status(token):
            headers = {"Content-Type": "application/json"}
            if token:
                headers["X-aws-proxy-auth"] = token
            req = urllib.request.Request(
                f"https://{vm.endpoint}/run", method="POST", headers=headers,
                data=json.dumps({"job_id": "ingress", "code": ORDER_FOR, "menu": []}).encode())
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    return resp.status
            except urllib.error.HTTPError as e:
                return e.code
            except Exception as e:
                return type(e).__name__
        no_token = status(None)
        bad_token = status("not-a-real-token")
        good_token = status(vm.token)
        print(f"    POST /run, no token        -> {no_token}")
        print(f"    POST /run, made-up token   -> {bad_token}")
        print(f"    POST /run, valid 5-min token -> {good_token}")
        ok = no_token != 200 and bad_token != 200 and good_token == 200
        print("\n" + ("OK   only the caller with a valid token gets in" if ok
                      else "CHECK the VM answered without a valid token (see above)"))
        return ok
    finally:
        vm.terminate()


def module_egress():
    print("==> EGRESS: what can the VM reach? Nothing (no internet, no DNS).\n")
    script = str(Path(__file__).resolve().parent / "egress_test.py")
    root = str(Path(__file__).resolve().parent.parent)
    code = subprocess.run([sys.executable, script], cwd=root).returncode
    return code == 0


def module3(make_vm):
    print("==> MODULE 3: Ephemeral CI. A fresh runner per job, thrown away after.\n")
    vm = make_vm("table")
    try:
        print("    job 1 (hostile or sloppy code):", vm.message(LEAVE_STUFF, "m3-1"))
        m = vm.message(LOOK_AROUND, "m3-2")
        print("    job 2 (the next order, same VM):", m)
        clean = "gone" in m and "processes 1" in m
        print("\n" + ("OK   nothing from job 1 survived into job 2" if clean
                      else "CHECK something survived into the next job (see above)"))
        return clean
    finally:
        vm.terminate()


def module4(make_vm):
    print("==> MODULE 4: Multi-tenant. Each table gets its own VM and only its own data.\n")
    left, right = make_vm("Left"), make_vm("Right")
    try:
        for vm in (left, right):
            print(f"    table {vm.label:<5} -> its own VM {vm.id[-12:]}")
        left.run(ORDER_FOR, "m4-left")
        left.call("POST", "/remember", {"job_id": "m4-left",
                                         "order": {"who": "Left's confirmed order"}})
        l_state, r_state = left.call("GET", "/state"), right.call("GET", "/state")
        print(f"\n    after Left confirms one order:")
        print(f"      Left  remembers {l_state['orders_in_memory']} order(s)")
        print(f"      Right remembers {r_state['orders_in_memory']} order(s)")
        print("      Left  code sees:", left.message(SHOW_HISTORY, "m4-left-2"))
        print("      Right code sees:", right.message(SHOW_HISTORY, "m4-right-1"))
        ok = (l_state["orders_in_memory"] == 1 and r_state["orders_in_memory"] == 0
              and left.id != right.id)
        print("\n" + ("OK   Right cannot see anything of Left" if ok
                      else "CHECK the tables are not isolated (see above)"))
        return ok
    finally:
        left.terminate()
        right.terminate()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", choices=["1", "2", "3", "4", "ingress", "egress"], help="run only this module (default: both)")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    ssm = boto3.client("ssm", region_name=REGION)
    vms = boto3.client("lambda-microvms", region_name=REGION)
    image = ssm.get_parameter(Name=f"/{NAME}/table-image-arn")["Parameter"]["Value"]
    if not image.startswith("arn:"):
        sys.exit("No table image yet: run ./up.sh first")
    connector = subprocess.run(["terraform", "-chdir=infra", "output", "-raw", "egress_connector_arn"],
                               capture_output=True, text=True).stdout.strip()
    if not connector.startswith("arn:"):
        sys.exit("No egress_connector_arn output: run ./up.sh first")

    def make_vm(label):
        print(f"    launching VM for {label} ...", flush=True)
        return Vm(vms, image, connector, label)

    results = []
    if args.module in (None, "1"):
        results.append(module1(make_vm))
        print()
    if args.module in (None, "2"):
        results.append(module2())
        print()
    if args.module in (None, "3"):
        results.append(module3(make_vm))
        print()
    if args.module in (None, "4"):
        results.append(module4(make_vm))
        print()
    if args.module in (None, "ingress"):
        results.append(module_ingress(make_vm))
        print()
    if args.module in (None, "egress"):
        results.append(module_egress())
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
