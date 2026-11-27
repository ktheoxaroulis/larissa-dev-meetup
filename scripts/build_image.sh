#!/usr/bin/env bash
# Builds the Table Box MicroVM image (table-box/app.py + Dockerfile) and writes
# its ARN to the SSM parameter the orchestrator reads.
#
# This is Module 1 of the workshop: zip -> S3 -> create-microvm-image ->
# AWS runs the Dockerfile, starts the app, calls /ready, takes the snapshot.
#
# Env (up.sh sets them from Terraform outputs):
#   AWS_REGION, ARTIFACTS_BUCKET, IMAGE_PARAM, BUILD_ROLE_ARN
set -euo pipefail
cd "$(dirname "$0")/../table-box"
: "${AWS_REGION:?}" ; : "${ARTIFACTS_BUCKET:?}" ; : "${IMAGE_PARAM:?}" ; : "${BUILD_ROLE_ARN:?}"

STAMP=$(date +%Y%m%d-%H%M%S)
IMAGE_NAME="ai-barista-table-${STAMP}"   # unique name per build, no clashes
IMAGE_VERSION="1.0"
S3_KEY="images/${IMAGE_NAME}.zip"

# run/terminate/ready follow the workshop. suspend/resume use the same naming;
# if the build rejects them, run with HOOKS_JSON set without those two keys.
DEFAULT_HOOKS='{"port":9000,"microvmHooks":{"run":"ENABLED","runTimeoutInSeconds":5,"resume":"ENABLED","resumeTimeoutInSeconds":5,"suspend":"ENABLED","suspendTimeoutInSeconds":5,"terminate":"ENABLED","terminateTimeoutInSeconds":5},"microvmImageHooks":{"ready":"ENABLED","readyTimeoutInSeconds":60}}'
HOOKS_JSON="${HOOKS_JSON:-$DEFAULT_HOOKS}"
# Smallest VM that fits: the app (~50 MB) + one guest job capped at 256 MB.
TABLE_MEMORY_MIB="${TABLE_MEMORY_MIB:-512}"

rm -f table-box.zip
zip -q table-box.zip app.py Dockerfile
aws s3 cp table-box.zip "s3://${ARTIFACTS_BUCKET}/${S3_KEY}" --region "${AWS_REGION}" --only-show-errors
rm -f table-box.zip

RESP=$(aws lambda-microvms create-microvm-image \
  --name "${IMAGE_NAME}" \
  --code-artifact "uri=s3://${ARTIFACTS_BUCKET}/${S3_KEY}" \
  --base-image-arn "arn:aws:lambda:${AWS_REGION}:aws:microvm-image:al2023-1" \
  --build-role-arn "${BUILD_ROLE_ARN}" \
  --hooks "${HOOKS_JSON}" \
  --resources "[{\"minimumMemoryInMiB\":${TABLE_MEMORY_MIB}}]" \
  --region "${AWS_REGION}")
IMAGE_ARN=$(echo "${RESP}" | jq -r '.imageArn')
[[ -n "${IMAGE_ARN}" && "${IMAGE_ARN}" != "null" ]] || { echo "ERROR: ${RESP}"; exit 1; }
echo "    image: ${IMAGE_ARN}"

for i in $(seq 1 60); do   # up to 10 minutes
  if ! STATE=$(aws lambda-microvms get-microvm-image-version \
        --image-identifier "${IMAGE_ARN}" --image-version "${IMAGE_VERSION}" \
        --region "${AWS_REGION}" --query 'state' --output text 2>&1); then
    # Show real errors instead of hiding them; stop on permission problems.
    [[ "${STATE}" == *AccessDenied* || "${STATE}" == *Validation* ]] && { echo "ERROR: ${STATE}"; exit 1; }
    STATE="PENDING"
  fi
  echo "    [$((i * 10))s] ${STATE}"
  case "${STATE}" in
    SUCCESSFUL) break ;;
    FAILED) echo "ERROR: image build failed"; exit 1 ;;
  esac
  [[ $i -eq 60 ]] && { echo "ERROR: build timed out"; exit 1; }
  sleep 10
done

aws ssm put-parameter --name "${IMAGE_PARAM}" --value "${IMAGE_ARN}" --overwrite \
  --region "${AWS_REGION}" >/dev/null
echo "    saved to SSM ${IMAGE_PARAM}"
