#!/usr/bin/env bash
# Make a host invite code. Only its SHA-256 is stored, so write the code down.
#   scripts/invite.sh            one party
#   scripts/invite.sh 3          good for three parties
set -euo pipefail
STACK="${STACK:-owlery}"
REGION="${AWS_REGION:-us-east-1}"
USES="${1:-1}"
case "$USES" in ''|*[!0-9]*) echo "Uses must be a number." >&2; exit 1 ;; esac

TABLE="$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='TableName'].OutputValue" --output text)"
CODE="$(python3 -c 'import secrets; w="abcdefghjkmnpqrstuvwxyz23456789"; print("-".join("".join(secrets.choice(w) for _ in range(4)) for _ in range(3)))')"
HASH="$(printf '%s' "$CODE" | tr '[:upper:]' '[:lower:]' | shasum -a 256 | cut -d' ' -f1)"

aws dynamodb put-item --region "$REGION" --table-name "$TABLE" \
  --item "{\"pk\":{\"S\":\"INVITE#$HASH\"},\"sk\":{\"S\":\"INVITE\"},\"uses\":{\"N\":\"$USES\"}}" \
  --condition-expression "attribute_not_exists(pk)"

echo "Invite code: $CODE  (good for $USES part$( [ "$USES" = 1 ] && echo y || echo ies ))"
