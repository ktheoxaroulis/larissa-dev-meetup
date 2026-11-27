#!/usr/bin/env bash
# AI Barista: everything up with one command.
#
#   ./up.sh                first run builds everything; later runs only apply changes
#   ./up.sh --rebuild      also builds a new MicroVM image (after editing table-box/)
#   ./up.sh --new-secret   replace the Claude key / token in Secrets Manager
set -euo pipefail
cd "$(dirname "$0")"
REBUILD=0; NEW_SECRET=0
for a in "$@"; do
  case "$a" in
    --rebuild) REBUILD=1 ;;
    --new-secret) NEW_SECRET=1 ;;
    *) echo "Unknown option: $a"; exit 1 ;;
  esac
done
START=$(date +%s)
step() { echo ""; echo "==> $1"; echo "    expect: $2"; }

step "1/6 Checking tools" "no output means all good"
for t in aws terraform python3 zip jq gzip; do
  command -v "$t" >/dev/null || { echo "Missing tool: $t"; exit 1; }
done
aws lambda-microvms help >/dev/null 2>&1 || { echo "Your AWS CLI has no 'lambda-microvms' commands. Update it."; exit 1; }
[[ -f infra/terraform.tfvars ]] || { echo "Create infra/terraform.tfvars from infra/terraform.tfvars.example first."; exit 1; }

step "2/6 Packaging the Lambda code" "build/functions.zip, a few MB"
bash scripts/package_lambdas.sh

step "3/6 Terraform: database, API, durable functions, IAM, budget" \
     "'Apply complete!' (about 1-2 minutes the first time)"
terraform -chdir=infra init -input=false -upgrade >/dev/null
terraform -chdir=infra apply -input=false -auto-approve
out() { terraform -chdir=infra output -raw "$1"; }
export AWS_REGION; AWS_REGION=$(out region)

WHAT="Anthropic API key"; ENV_NAME="ANTHROPIC_API_KEY"; PREFIX="sk-ant-api"
step "4/6 ${WHAT} in AWS Secrets Manager" "'stored' or 'already there'"
SECRET=$(out ai_secret_arn)
HAVE=$(aws secretsmanager get-secret-value --secret-id "$SECRET" --region "$AWS_REGION" \
       --query SecretString --output text 2>/dev/null || true)
if [[ "$HAVE" == ${PREFIX}* && "$NEW_SECRET" == "0" ]]; then
  echo "    ${WHAT} already there   (./up.sh --new-secret to replace it)"
else
  [[ -n "$HAVE" && "$NEW_SECRET" == "0" ]] && echo "    the secret holds something else (not a ${WHAT}): replacing it"
  VALUE="${!ENV_NAME:-}"
  if [[ -n "$VALUE" ]]; then
    echo "    using \$${ENV_NAME} from this shell"
  else
    read -rsp "    Paste your ${WHAT} (not shown): " VALUE; echo
  fi
  [[ -n "$VALUE" ]] || { echo "    nothing pasted, stopping"; exit 1; }
  [[ "$VALUE" == ${PREFIX}* ]] || echo "    warning: a ${WHAT} usually starts with ${PREFIX}..., storing it anyway"
  # Through a private temp file: the value never appears on a command line (ps, history).
  VALFILE=$(mktemp); chmod 600 "$VALFILE"; printf '%s' "$VALUE" > "$VALFILE"; unset VALUE
  # Git Bash on Windows: aws.exe needs a Windows path (C:/...), not /tmp/...
  AWSFILE="$VALFILE"; command -v cygpath >/dev/null && AWSFILE=$(cygpath -m "$VALFILE")
  aws secretsmanager put-secret-value --secret-id "$SECRET" --secret-string "file://$AWSFILE" \
    --region "$AWS_REGION" >/dev/null
  rm -f "$VALFILE"
  echo "    ${WHAT} stored (not in Terraform state, not in this folder; ./down.sh deletes it)"
fi
unset HAVE

step "5/6 MicroVM image for the tables (workshop Module 1)" \
     "PENDING ... SUCCESSFUL in 1-2 minutes, or 'image already built'"
export ARTIFACTS_BUCKET IMAGE_PARAM BUILD_ROLE_ARN
ARTIFACTS_BUCKET=$(out artifacts_bucket); IMAGE_PARAM=$(out image_param)
BUILD_ROLE_ARN=$(out image_build_role_arn)
CURRENT=$(aws ssm get-parameter --name "$IMAGE_PARAM" --region "$AWS_REGION" --query Parameter.Value --output text)
if [[ "$CURRENT" == "none" || "$REBUILD" == "1" ]]; then
  bash scripts/build_image.sh
else
  echo "    image already built: $CURRENT   (./up.sh --rebuild for a new one)"
fi

step "6/6 QR cards for the tables" "qr-cards.html with one card per table"
# links.txt first: make_qr.py runs make_presenter.py, which reads it.
{
  echo "Screen (projector):  $(out screen_url)"
  echo "Bar (tablet):        $(out bar_url)"
  echo "Admin (you):         $(out admin_url)"
} > links.txt
chmod 600 links.txt
python3 scripts/make_qr.py --table "$(out table_name)" --url "$(out api_url)" --region "$AWS_REGION" --screen
python3 scripts/make_presenter.py

T=$(( $(date +%s) - START ))
echo ""
echo "Up in $((T / 60))m $((T % 60))s."
echo "Open the links in links.txt (private: the bar and admin links contain their keys)."
echo "Print qr-cards.html, one card per table."
echo "Presenting: open presenter.html (arrow keys switch QR / screen / bar / admin, F = fullscreen)."
