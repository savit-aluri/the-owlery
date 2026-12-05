#!/usr/bin/env bash
# Build and deploy the whole site: the AWS stack, then the pages.
# Needs: AWS CLI v2, SAM CLI, python3 with pip. No Docker.
#   STACK=owlery AWS_REGION=us-east-1 scripts/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/.."

# The live site is always exactly GitHub's main: push first, then deploy. The auto-fixer pushes fixes to main and
# deploys them, so deploying anything else would either undo its fixes or be undone by its next deploy.
if git rev-parse --git-dir >/dev/null 2>&1; then
  if ! git fetch --quiet origin main 2>/dev/null; then
    echo "Couldn't reach GitHub to check this checkout matches main. Try again when it's back." >&2
    exit 1
  fi
  if [ -n "$(git status --porcelain)" ]; then
    echo "This checkout has changes that aren't committed. Commit and push them (or set them aside), then deploy." >&2
    exit 1
  fi
  if [ -n "$(git rev-list HEAD..origin/main)" ]; then
    echo "GitHub has commits this checkout doesn't (maybe an auto-fix). Run: git pull, then deploy again." >&2
    exit 1
  fi
  if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then
    echo "This checkout has commits that aren't on GitHub's main. Push them first, then deploy." >&2
    exit 1
  fi
fi

STACK="${STACK:-owlery}"
REGION="${AWS_REGION:-us-east-1}"
AI_MODEL="${AI_MODEL:-claude-opus-5-5}"

echo "==> Packaging the API code"
rm -rf build && mkdir -p build/function build/layer/python
cp -R backend/app build/function/app
find build/function -name '__pycache__' -prune -exec rm -rf {} +

echo "==> Installing the Anthropic SDK for Lambda (Python 3.13, arm64)"
"${PYTHON:-python3}" -m pip install --quiet --upgrade --target build/layer/python \
  --platform manylinux2014_aarch64 --platform manylinux_2_17_aarch64 --platform manylinux_2_28_aarch64 --implementation cp --python-version 3.13 --only-binary=:all: \
  -r backend/requirements-lambda.txt

# Keep the custom domain on later deploys: reuse the stack's own values unless new ones are given.
if [ -z "${DOMAIN:-}" ] && aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" >/dev/null 2>&1; then
  param() {
    aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
      --query "Stacks[0].Parameters[?ParameterKey=='$1'].ParameterValue" --output text
  }
  DOMAIN="$(param DomainName)"; CERT_ARN="$(param CertificateArn)"
  if [ "$DOMAIN" = "None" ]; then DOMAIN=""; fi
  if [ "$CERT_ARN" = "None" ]; then CERT_ARN=""; fi
  if [ -n "$DOMAIN" ]; then echo "    (Keeping the domain $DOMAIN.)"; fi
fi

# Keep the alert email too (it lives only in the stack, never in the code).
if [ -z "${ALERT_EMAIL:-}" ] && aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" >/dev/null 2>&1; then
  ALERT_EMAIL="$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
    --query "Stacks[0].Parameters[?ParameterKey=='AlertEmail'].ParameterValue" --output text)"
  if [ "$ALERT_EMAIL" = "None" ]; then ALERT_EMAIL=""; fi
fi
if [ -z "${ALERT_EMAIL:-}" ]; then echo "    (No ALERT_EMAIL: alarms and invite code requests won't be emailed.)"; fi

echo "==> Deploying stack $STACK to $REGION"
sam deploy --template-file template.yaml --stack-name "$STACK" --region "$REGION" \
  --resolve-s3 --capabilities CAPABILITY_IAM CAPABILITY_AUTO_EXPAND --no-fail-on-empty-changeset \
  --parameter-overrides "AiModel=$AI_MODEL" ${DOMAIN:+"DomainName=$DOMAIN"} ${CERT_ARN:+"CertificateArn=$CERT_ARN"} \
    ${ALERT_EMAIL:+"AlertEmail=$ALERT_EMAIL"} ${GITHUB_REPO:+"GitHubRepo=$GITHUB_REPO"} ${GITHUB_SUBJECT:+"GitHubSubject=$GITHUB_SUBJECT"}

output() {
  aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
BUCKET="$(output WebBucketName)"
DIST="$(output DistributionId)"
SITE="$(output SiteUrl)"

if [ ! -f web/assets/fonts/magic-school.ttf ]; then
  echo "    (No web/assets/fonts/magic-school.ttf: headings fall back to Cormorant Garamond.)"
fi

echo "==> Building the pages"
scripts/build_web.sh "$SITE"

echo "==> Uploading pages to $BUCKET"
aws s3 sync build/web/ "s3://$BUCKET/" --delete --region "$REGION" --exclude ".DS_Store" --exclude "*/.DS_Store" \
  --cache-control "public, max-age=300"
aws cloudfront create-invalidation --distribution-id "$DIST" --paths "/*" --query Invalidation.Id --output text >/dev/null

echo
echo "Done. Your site: $SITE"
echo "Make a host invite code with: scripts/invite.sh"
