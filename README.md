# AI Barista

A live demo for a developer meetup in a coffee shop. Attendees order their coffee by typing what they want on their phone. Claude writes a Python function `order()`, the code runs in the **table's Lambda MicroVM**, and **durable functions** wait for the customer to confirm and for the barista to press "Ready". The big screen shows it live: wish → code → drink.

Region: **eu-central-1 (Frankfurt)**. Infrastructure: **Terraform**. Budget: **10 USD** with email alerts.

## What is where

```
ai-barista/
├── up.sh                 everything up with one command
├── down.sh               everything down with one command
├── infra/                Terraform: one file per topic
│   ├── main.tf             database, S3, secret, pointer to the image
│   ├── iam.tf              one role per function, the VMs have no role
│   ├── lambda.tf           3 functions (2 durable)
│   ├── api.tf              HTTP API (the public URL)
│   ├── budget.tf           10 USD budget, email alerts
│   ├── network.tf          VPC with no internet, for the VMs' egress
│   ├── variables.tf        all the limits in one place
│   └── terraform.tfvars.example
├── table-box/            what runs inside each MicroVM (app.py, Dockerfile)
├── functions/            Lambda code
│   ├── api.py              pages + endpoints
│   ├── orchestrator.py     durable: the life of one order
│   ├── service_host.py     durable: the ordering windows
│   ├── ai.py               Claude API (key from Secrets Manager)
│   ├── menu.py             validation and price, OUTSIDE the VM
│   ├── pages.py, common.py
│   └── config/             menu.json, tables.json  ← the coffee shop's
└── scripts/              package_lambdas.sh, build_image.sh, make_qr.py
```

## 1. What you need

| What | Note |
| --- | --- |
| AWS account | With permission to create IAM roles, Lambda, MicroVMs, DynamoDB, S3, API Gateway, Secrets Manager, SSM, VPC and Budgets (in practice: admin). MicroVMs and durable functions must be available in your region (Frankfurt works) |
| Recent AWS CLI | Must have the `aws lambda-microvms` commands |
| Terraform ≥ 1.6 | The AWS provider ≥ 6.25 is downloaded automatically |
| Python 3, `zip`, `jq`, `gzip` | For packaging and the scripts |
| Anthropic API key (meetup) | From console.anthropic.com (`sk-ant-api...`), with a spend limit. It is stored in AWS Secrets Manager |
| Email | For the budget alerts |

### AWS credentials

There are no credentials in this repo, and none go in a file. `up.sh`, `down.sh` and Terraform use whatever the AWS CLI on your machine is already logged in with:

- `aws login`, `aws configure`, or SSO (`aws configure sso`), or
- environment variables `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` (plus `AWS_SESSION_TOKEN` for temporary credentials), and optionally `AWS_PROFILE`.

Check that it works before you start: `aws sts get-caller-identity` should print your account. The region is set in `infra/terraform.tfvars` (`region = "eu-central-1"`), not in the AWS CLI config; every script reads it from Terraform.

The Anthropic API key is not stored in a file either: `up.sh` asks for it (hidden) or reads `$ANTHROPIC_API_KEY`, and puts it in AWS Secrets Manager.

### Linux and macOS

The scripts are plain bash, so `./up.sh` and `./down.sh` run as they are. You need the tools from the table above, and `python3` must be able to import `boto3` (the QR script and the tests use it). A virtual environment keeps it tidy:

```bash
# Ubuntu / Debian (other distros: use your package manager; macOS: brew install awscli terraform jq)
sudo apt update && sudo apt install -y python3 python3-venv python3-pip zip unzip jq curl
# AWS CLI v2:  https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html
# Terraform:   https://developer.hashicorp.com/terraform/install

python3 -m venv .venv
source .venv/bin/activate                      # do this in every new terminal
pip install -r functions/requirements.txt      # boto3 (and the durable SDK)

aws sts get-caller-identity                    # credentials work?
aws lambda-microvms help >/dev/null && echo ok # the CLI is recent enough?

cp infra/terraform.tfvars.example infra/terraform.tfvars   # put your email in
./up.sh
```

Packaging (`scripts/package_lambdas.sh`) uses `uv` when it is installed, otherwise `pip`. Both work. The Linux and macOS steps are written from reading the scripts; they were only run on Windows (Git Bash) so far.

### Windows

`up.ps1` and `down.ps1` run the bash scripts through Git Bash. In addition to the tools above you need:

- Git for Windows and GnuWin32 Zip (`winget`).
- A virtual environment named `workshop` in the repo folder:

```powershell
uv venv --python 3.13 --seed workshop
uv pip install --python workshop\Scripts\python.exe -r functions\requirements.txt
Copy-Item workshop\Scripts\python.exe workshop\Scripts\python3.exe
```

Then use `.\up.ps1` and `.\down.ps1` instead of `./up.sh` and `./down.sh`.

## 2. Setup, step by step

```bash
cp infra/terraform.tfvars.example infra/terraform.tfvars   # put your email in
./up.sh
```

`up.sh` runs six steps and prints what you should expect to see in each one:

| Step | What runs | What to expect |
| --- | --- | --- |
| 1. Tool check | `aws`, `terraform`, `python3`, `zip`, `jq` | Nothing. If something is missing, it tells you what |
| 2. Packaging | `scripts/package_lambdas.sh` | `build/functions.zip`, a few MB |
| 3. Terraform | `terraform apply` | `Apply complete!` in 1-2 minutes |
| 4. API key | Asks for the Anthropic key (hidden while you type) | `key stored`. Next time: `key already there` |
| 5. MicroVM image | `scripts/build_image.sh` (workshop Module 1) | `PENDING … SUCCESSFUL` in 1-2 minutes. Next time: `image already built` |
| 6. QR codes | `scripts/make_qr.py --screen` | `qr-cards.html` (cards) and `qr-screen.html` (big QR codes for the screen) |

At the end it writes `links.txt` with three links:

- **Screen**: for the projector.
- **Bar**: for the barista's tablet. The key is inside the link, the barista just opens it.
- **Admin**: for you.

The key goes after the `#` of the link, so the browser never sends it to the server and it never ends up in logs. `links.txt` is private: don't show it on the screen.

For later changes, run `./up.sh` again and only what changed is updated. If you changed something in `table-box/`: `./up.sh --rebuild`.

## 3. How to share the URL without your own DNS

You don't need a domain. API Gateway gives you a public HTTPS URL like `https://abc123.execute-api.eu-central-1.amazonaws.com`, with an AWS certificate.

- **Attendees** never type it: they scan the table's QR code, which carries the URL and the table's key.
- **The barista and you** open the links in `links.txt` (send them to yourself or to the tablet).
- **The screen** opens the Screen link.

If you want something nicer for the slide, put a short link in front of it, but it isn't needed for anything to work.

## 4. Budget: no more than 10 €

Two layers, from the fastest to the slowest:

1. **Limits in the code** (in `infra/variables.tf`): one VM per table (3 tables: Left, Center, Right, 30 seats each), 2 orders per seat per window (60 per table), 10 orders at the same time, 20 requests/second on the API, 400 tokens per answer. A VM suspends after 1 minute without an order and is terminated 15 minutes later.
2. **Budget alerts** by email at 30%, 60%, 90% and a 100% forecast. Nothing stops automatically: if an email arrives, press **Kill VMs** in `/admin` or run `down`.

Three things to know:
- AWS cost data arrives hours late. That is why the real protection is the limits in the code; the budget is the early warning.
- The budget counts the **whole** AWS account, not only this project.
- Claude's cost is billed by **Anthropic**, not AWS. Set a limit in the Anthropic Console too.

What it will really cost: measure it in the rehearsal (Cost Explorer, filter on tag `Project = ai-barista`, the next day). Running `down.sh` after each use means you pay nothing in between.

## 5. The evening

| What you do | Where | What you should see |
| --- | --- | --- |
| Open the evening | Admin | Screen: "open" and a 20-minute countdown (one window for the whole interactive part) |
| Attendees scan the QR code for their side of the room (`qr-screen.html` on the screen) and type | Phones | Screen: the wish, then the code, then VM start time and price |
| They press "Order" | Phones | The order appears on the tablet |
| The barista presses "Ready" | Tablet | Phone: "Come to the bar" |
| Break | – | Screen: the VMs go to "sleeping" after 1 minute |
| "The same as before" | Phones | The VM wakes up and remembers what was served at the table (the barista must have pressed "Ready") |
| Chaos round | Phones | Screen: the AI's code and why it was rejected |
| End | Terminal | `./down.sh` and everything is deleted |

If someone writes something inappropriate: **Hide requests** in Admin, and the screen shows only code and drinks.

**If something goes wrong**
- *Claude doesn't answer:* the phone offers a choice from the menu by itself.
- *The MicroVMs don't start:* **No VM: ON** in Admin. Menu-only orders, straight to the bar.
- *An order is stuck:* every wait has a limit (customer 90 seconds, bar 30 minutes), so it closes by itself.

## 6. Security at a glance

| Attempt | What stops it |
| --- | --- |
| "Give me a free coffee" | The price comes from `menu.json`, not from the AI's code |
| "Charge table Right" | The table comes from the QR token (stored only as a hash) |
| "Read everyone's orders" | Every table has its own VM, and the VM has no AWS keys |
| Stealing the Anthropic key | The key stays in the Lambda. Only the code Claude wrote reaches the VM |
| Infinite loop, fork bomb, 500 MB | `guest` user, CPU/memory/process limits, 5 s timeout |
| A hidden process for the next order | After every run, all of `guest`'s processes are killed |
| "Send the orders to a URL" | The VM only reaches a VPC with no internet and no DNS (`infra/network.tf`, `tests/egress_test.py`) |

The files with secrets (`terraform.tfvars`, `terraform.tfstate`, `links.txt`, `qr-cards.html`, `qr-screen.html`) are in `.gitignore`. The state contains the barista/admin keys: keep it local.

## 7. Check it in the rehearsal

Already checked (against the AWS SDK model `boto3==1.43.123` and the AWS documentation):
- The IAM permissions for MicroVMs have the `lambda:` prefix (e.g. `lambda:RunMicrovm`).
- All the calls in the code (`run_microvm`, `create_microvm_auth_token`, `create-microvm-image`, `delete-microvm-image`, the hooks, the idle policy) have correct names and fields.
- `create-microvm-image` needs a build role: Terraform now creates it (`ai-barista-image-build`).
- The table box was tested locally with an infinite loop, a fork bomb, 1 GB of memory, an output flood, 50 MB of disk and reading keys: all of them are stopped, and the next order works.

Left for your account:
- [x] `run-microvm` works without an execution role, and the `HTTP_INGRESS` ingress connector exists (the documentation shows `ALL_INGRESS`).
- [ ] Durable functions exist in eu-central-1 (`terraform apply` fails immediately if not).
- [ ] After suspend/resume, "the same as before" works.
- [ ] Account limit of concurrent MicroVMs ≥ number of tables.
- [x] No internet inside the VM: `python tests/egress_test.py` → TCP, DNS, HTTPS all `blocked` (2026-11-04). With `--empty`: REACHED.
- [ ] 30 people at one table: ~10 simultaneous orders all finish.
- [ ] How much the rehearsal cost (Cost Explorer the next day), for the slide.

## 8. Tear down

```bash
./down.sh
```

It terminates the VMs, deletes the image, runs `terraform destroy`, **checks that the secret with the key was deleted** (and deletes it if not) and deletes the local files. The durable functions can take a few minutes to be deleted.
