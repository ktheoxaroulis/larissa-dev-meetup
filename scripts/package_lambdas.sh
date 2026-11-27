#!/usr/bin/env bash
# Builds build/functions.zip: our Python code + its two dependencies.
# Pure-Python packages, installed for Lambda's arm64 / Python 3.13.
set -euo pipefail
cd "$(dirname "$0")/.."

# Install Linux ARM64 / Python 3.13 wheels into a folder. uv when available: it
# evaluates markers like sys_platform for the TARGET, so it also works on Windows
# (pip would ask for pywin32 there). Otherwise pip, which is fine on Linux/macOS.
lambda_install() {
  local target="$1"; shift
  if command -v uv >/dev/null; then
    uv pip install --quiet --target "$target" --python 3.13 \
      --python-platform aarch64-manylinux_2_28 --python-version 3.13 --only-binary :all: "$@"
  else
    python3 -m pip install --quiet --upgrade --target "$target" \
      --platform manylinux2014_aarch64 --platform manylinux_2_17_aarch64 --platform manylinux_2_28_aarch64 \
      --implementation cp --python-version 3.13 --only-binary=:all: "$@"
  fi
}

rm -rf build && mkdir -p build/pkg
lambda_install build/pkg -r functions/requirements.txt
cp functions/*.py build/pkg/
cp -r functions/config build/pkg/
# Same inputs -> byte-identical zip: fixed timestamps, no extra attributes. Then
# Terraform sees the same hash and does not re-upload or update the functions.
same_bytes() { find "$1" -exec touch -h -t 202001010000 {} + ; }
same_bytes build/pkg
(cd build/pkg && zip -qrX ../functions.zip . -x '*__pycache__*')
echo "    build/functions.zip ($(du -h build/functions.zip | cut -f1))"

