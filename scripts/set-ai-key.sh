#!/usr/bin/env bash
# Store your Anthropic API key in SSM Parameter Store (SecureString). The key is read
# without echoing and never written to disk. Run it yourself; nobody else needs to see the key.
set -euo pipefail
REGION="${AWS_REGION:-us-east-1}"
NAME="${KEY_PARAM:-/owlery/anthropic-key}"
read -rsp "Paste your Anthropic API key, then press Enter: " KEY; echo
[ -n "$KEY" ] || { echo "No key given." >&2; exit 1; }
aws ssm put-parameter --region "$REGION" --name "$NAME" --type SecureString --overwrite \
  --value "$KEY" --query Version --output text >/dev/null
unset KEY
echo "Saved to $NAME in $REGION. Gift ideas switch on at the next request."
