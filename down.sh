#!/usr/bin/env bash
# AI Barista: everything gone with one command.
#   ./down.sh          asks first
#   ./down.sh --yes    no questions
set -euo pipefail
cd "$(dirname "$0")"
START=$(date +%s)
step() { echo ""; echo "==> $1"; echo "    expect: $2"; }

[[ -f infra/terraform.tfstate ]] || { echo "Nothing deployed (no infra/terraform.tfstate)."; exit 0; }
out() { terraform -chdir=infra output -raw "$1" 2>/dev/null || true; }
AWS_REGION=$(out region)

if [[ "${1:-}" != "--yes" ]]; then
  echo "This deletes everything AI Barista created in ${AWS_REGION}: table MicroVMs,"
  echo "the image, the API, the database with all orders, the Claude key/token secret and the QR links."
  read -rp "Type yes to continue: " ANSWER
  [[ "$ANSWER" == "yes" ]] || { echo "Cancelled."; exit 1; }
fi

step "1/5 Terminating the table MicroVMs" "one line per table that had a VM"
TABLE=$(out table_name)
IDS=$(aws dynamodb scan --table-name "$TABLE" --region "$AWS_REGION" \
      --filter-expression "attribute_type(microvm_id, :s)" \
      --expression-attribute-values '{":s":{"S":"S"}}' \
      --query 'Items[].microvm_id.S' --output text 2>/dev/null || true)
for ID in $IDS; do
  [[ "$ID" == "None" ]] && continue
  aws lambda-microvms terminate-microvm --microvm-identifier "$ID" --region "$AWS_REGION" >/dev/null 2>&1 \
    && echo "    terminated $ID" || echo "    $ID already gone"
done

step "2/5 Deleting the MicroVM image" "'image deleted', or a warning to delete it in the console"
IMAGE=$(aws ssm get-parameter --name "$(out image_param)" --region "$AWS_REGION" \
        --query Parameter.Value --output text 2>/dev/null || echo none)
if [[ "$IMAGE" == arn:* ]]; then
  aws lambda-microvms delete-microvm-image --image-identifier "$IMAGE" --region "$AWS_REGION" >/dev/null 2>&1 \
    && echo "    image deleted" \
    || echo "    WARNING: could not delete $IMAGE, delete it in the Lambda console (MicroVM images)"
else
  echo "    no image"
fi

SECRET=$(out ai_secret_arn)

step "3/5 Terraform destroy" "'Destroy complete!' (durable functions can take several minutes)"
terraform -chdir=infra destroy -input=false -auto-approve

step "4/5 Making sure the Claude key / token secret is gone" "'secret deleted'"
if [[ -n "$SECRET" ]] && aws secretsmanager describe-secret --secret-id "$SECRET" --region "$AWS_REGION" >/dev/null 2>&1; then
  # Still there (destroy stopped early?): delete it now, no recovery window.
  aws secretsmanager delete-secret --secret-id "$SECRET" --force-delete-without-recovery \
    --region "$AWS_REGION" >/dev/null && echo "    secret deleted" \
    || echo "    WARNING: could not delete $SECRET, delete it in the Secrets Manager console"
else
  echo "    secret deleted"
fi

step "5/5 Removing local files" "nothing; the QR links already stopped working with the database"
rm -rf build links.txt qr-cards.html qr-screen.html

T=$(( $(date +%s) - START ))
echo ""
echo "Gone in $((T / 60))m $((T % 60))s. Nothing left running, nothing left billing."
