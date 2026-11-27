"""Can the AI's code inside a table VM reach the internet? It should not.

    python tests/egress_test.py               # VM like the orchestrator's: the no-internet connector
    python tests/egress_test.py --default     # VM without egressNetworkConnectors (AWS default)
    python tests/egress_test.py --empty       # egressNetworkConnectors = [] (also the AWS default!)

Launches one throwaway table VM (same image, ingress and limits as the orchestrator),
runs a small order() that tries DNS + HTTPS as the "guest" user, prints what happened,
and terminates the VM. Uses your AWS credentials; never prints tokens. Costs < 1 cent.
Run --default once to see the difference live (it is the "before" picture).
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.request

import boto3

PROBE = r'''
def order(menu, history):
    # Three ways out, in parallel threads with one shared 1.5 s budget, so a hanging
    # lookup (no DNS resolver) can't eat the VM's 5 s limit, even on a cold VM where
    # starting Python alone can take over a second.
    import json, socket, threading, time, urllib.request
    out, threads = {}, []

    def probe(name, fn):
        out[name] = "blocked: timed out"
        def run():
            try:
                out[name] = "REACHED " + fn()
            except Exception as e:
                out[name] = "blocked: " + type(e).__name__
        t = threading.Thread(target=run, daemon=True)
        t.start()
        threads.append(t)

    def tcp():  # straight to an IP: no DNS needed
        socket.create_connection(("1.1.1.1", 443), timeout=1.2).close()
        return "(TCP 1.1.1.1:443)"

    def tcp_google():  # Google Public DNS, also straight to an IP
        socket.create_connection(("8.8.8.8", 443), timeout=1.2).close()
        return "(TCP 8.8.8.8:443)"

    def dns():
        return "(" + socket.gethostbyname("example.com") + ")"

    def https():
        with urllib.request.urlopen("https://example.com", timeout=1.2) as r:
            return "(HTTP %d)" % r.status

    probe("tcp", tcp)
    probe("tcp_google", tcp_google)
    probe("dns", dns)
    probe("https", https)
    deadline = time.monotonic() + 1.5
    for t in threads:
        t.join(max(0.0, deadline - time.monotonic()))
    return {"items": [], "message": json.dumps(out)}
'''


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--region", default="eu-central-1")
    p.add_argument("--name", default="ai-barista")
    p.add_argument("--default", action="store_true", help="leave out egressNetworkConnectors")
    p.add_argument("--empty", action="store_true", help="egressNetworkConnectors = []")
    args = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    ssm = boto3.client("ssm", region_name=args.region)
    vms = boto3.client("lambda-microvms", region_name=args.region)
    image = ssm.get_parameter(Name=f"/{args.name}/table-image-arn")["Parameter"]["Value"]
    if not image.startswith("arn:"):
        sys.exit("No table image yet: run ./up.sh first")

    kwargs = dict(
        imageIdentifier=image, imageVersion="1.0",
        ingressNetworkConnectors=[
            f"arn:aws:lambda:{args.region}:aws:network-connector:aws-network-connector:HTTP_INGRESS"],
        idlePolicy={"maxIdleDurationSeconds": 60, "suspendedDurationSeconds": 60,
                    "autoResumeEnabled": True},
        maximumDurationInSeconds=300,
    )
    if args.empty:
        kwargs["egressNetworkConnectors"] = []
        mode = "egressNetworkConnectors = []"
    elif args.default:
        mode = "AWS default egress"
    else:
        connector = subprocess.run(["terraform", "-chdir=infra", "output", "-raw", "egress_connector_arn"],
                                   capture_output=True, text=True).stdout.strip()
        if not connector.startswith("arn:"):
            sys.exit("No egress_connector_arn output: run ./up.sh first")
        kwargs["egressNetworkConnectors"] = [connector]
        mode = "no-internet VPC connector"
    print(f"==> launch a test VM ({mode})", flush=True)
    try:
        run = vms.run_microvm(**kwargs)
    except Exception as e:
        sys.exit(f"    RunMicrovm refused it: {type(e).__name__}: {str(e)[:300]}")
    vm_id, endpoint = run["microvmId"], run["endpoint"]
    try:
        for _ in range(90):
            state = vms.get_microvm(microvmIdentifier=vm_id)["state"]
            if state == "RUNNING":
                break
            if state in ("TERMINATING", "TERMINATED"):
                sys.exit(f"    VM {state}")
            time.sleep(1)
        print(f"    VM {state}", flush=True)
        token = vms.create_microvm_auth_token(
            microvmIdentifier=vm_id, expirationInMinutes=5,
            allowedPorts=[{"port": 8080}])["authToken"]["X-aws-proxy-auth"]

        def post(code, job_id):
            req = urllib.request.Request(
                f"https://{endpoint}/run", method="POST",
                data=json.dumps({"job_id": job_id, "code": code, "menu": []}).encode(),
                headers={"X-aws-proxy-auth": token, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())

        try:
            # Warm-up: a trivial job first, so the probe's 5 s limit is not eaten by a cold
            # VM (the first Python start can take seconds). The result is ignored.
            try:
                post("def order(menu, history): return {'items': []}", "egress-warmup")
            except Exception:
                pass
            result = post(PROBE, "egress-test")
        except Exception as e:
            print(f"    POST /run failed: {type(e).__name__}: {str(e)[:200]}")
            sys.exit(1)
        if "proposal" not in result:
            print(f"    the probe did not finish: {result.get('error')}")
            sys.exit(1)
        net = json.loads(result["proposal"]["message"])
        print(f"    TCP   1.1.1.1:443  : {net['tcp']}  (Cloudflare)")
        print(f"    TCP   8.8.8.8:443  : {net['tcp_google']}  (Google)")
        print(f"    DNS   example.com  : {net['dns']}")
        print(f"    HTTPS example.com  : {net['https']}")
        closed = all(v.startswith("blocked") for v in net.values())
        print()
        print("OK   no internet from the VM" if closed else "OPEN the AI code can reach the internet")
        sys.exit(0 if closed or args.default or args.empty else 1)
    finally:
        try:
            vms.terminate_microvm(microvmIdentifier=vm_id)
            print("    test VM terminated")
        except Exception as e:
            print(f"    could not terminate {vm_id}: {type(e).__name__} (it stops itself after 5 min)")


if __name__ == "__main__":
    main()
