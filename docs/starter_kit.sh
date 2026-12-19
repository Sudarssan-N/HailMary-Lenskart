#!/usr/bin/env bash
# Vision Hack - starter kit. Installs CLIs, stores your keys, checks all four accounts.
# Safe to re-run. No sudo. macOS / Linux / WSL.
set -uo pipefail

B=$'\033[1m'; D=$'\033[2m'; G=$'\033[32m'; Y=$'\033[33m'; R=$'\033[31m'; N=$'\033[0m'
ok(){ printf "  ${G}OK${N}    %s\n" "$1"; }
skip(){ printf "  ${Y}SKIP${N}  %s\n" "$1"; }
bad(){ printf "  ${R}FAIL${N}  %s\n" "$1"; }
ask(){ local prompt="$1" var="$2" val=""
  IFS= read -rsp "  $prompt" val < /dev/tty; echo
  printf -v "$var" '%s' "$val"; }

printf "\n${B}VISION HACK${N} ${D}- starter kit${N}\n"
printf "${D}Installs Claude Code, Antigravity CLI and AWS CLI, stores your keys, checks all four accounts.${N}\n\n"

printf "${B}1/3  Tools${N}\n"
export PATH="$HOME/.local/bin:$PATH"

if command -v claude >/dev/null 2>&1; then ok "Claude Code already installed"
else curl -fsSL https://claude.ai/install.sh 2>/dev/null | bash >/dev/null 2>&1 \
  && ok "Claude Code installed" \
  || bad "Claude Code - run: curl -fsSL https://claude.ai/install.sh | bash"; fi

if command -v agy >/dev/null 2>&1 || [ -d "/Applications/Antigravity.app" ]; then ok "Antigravity already installed"
else curl -fsSL https://antigravity.google/cli/install.sh 2>/dev/null | bash >/dev/null 2>&1 \
  && ok "Antigravity CLI installed" \
  || bad "Antigravity CLI - download the app from antigravity.google/download"; fi

if command -v gcloud >/dev/null 2>&1; then ok "gcloud already installed"
else skip "gcloud not found - use Cloud Shell, or: brew install --cask google-cloud-sdk"; fi

if command -v aws >/dev/null 2>&1; then ok "AWS CLI already installed"
elif command -v brew >/dev/null 2>&1; then brew install awscli >/dev/null 2>&1 \
  && ok "AWS CLI installed" || bad "AWS CLI - brew install awscli"
else skip "AWS CLI - no Homebrew here; install from aws.amazon.com/cli and re-run"; fi

printf "\n${B}2/3  Keys${N} ${D}(from your card, press Return to skip)${N}\n"
ANTHROPIC_KEY="${ANTHROPIC_API_KEY:-}"; OPENAI_KEY="${OPENAI_API_KEY:-}"
AWS_ID="${AWS_ACCESS_KEY_ID:-}"; AWS_SECRET="${AWS_SECRET_ACCESS_KEY:-}"
[ -n "$ANTHROPIC_KEY" ] && skip "Anthropic key already in your environment" || ask "Anthropic API key (sk-ant-...): " ANTHROPIC_KEY
[ -n "$OPENAI_KEY" ] && skip "OpenAI key already in your environment" || ask "OpenAI API key (sk-proj-...): " OPENAI_KEY
if [ -n "$AWS_ID" ] && [ -n "$AWS_SECRET" ]; then skip "AWS keys already in your environment"
else
  printf "  ${D}No AWS keys yet? Console > IAM > your user > Security credentials > Create access key.${N}\n"
  ask "AWS access key id: " AWS_ID; ask "AWS secret access key: " AWS_SECRET
fi

ENVDIR="$HOME/.config/vision-hack"; ENVF="$ENVDIR/env"
mkdir -p "$ENVDIR"; chmod 700 "$ENVDIR"; : > "$ENVF"; chmod 600 "$ENVF"
printf '# Vision Hack - written by the starter kit. Do not commit.\n' >> "$ENVF"
[ -n "$ANTHROPIC_KEY" ] && printf 'export ANTHROPIC_API_KEY=%q\n' "$ANTHROPIC_KEY" >> "$ENVF"
[ -n "$OPENAI_KEY" ]    && printf 'export OPENAI_API_KEY=%q\n' "$OPENAI_KEY" >> "$ENVF"
if [ -n "$AWS_ID" ] && [ -n "$AWS_SECRET" ]; then
  printf 'export AWS_ACCESS_KEY_ID=%q\n' "$AWS_ID" >> "$ENVF"
  printf 'export AWS_SECRET_ACCESS_KEY=%q\n' "$AWS_SECRET" >> "$ENVF"
  printf 'export AWS_DEFAULT_REGION=us-east-1\nexport AWS_REGION=us-east-1\n' >> "$ENVF"
  if command -v aws >/dev/null 2>&1; then
    aws configure set aws_access_key_id "$AWS_ID"
    aws configure set aws_secret_access_key "$AWS_SECRET"
    aws configure set default.region us-east-1
    aws configure set default.output json
  fi
fi
. "$ENVF"
HOOK='[ -f "$HOME/.config/vision-hack/env" ] && . "$HOME/.config/vision-hack/env"'
if ! grep -qF 'vision-hack/env' "$HOME/.zshrc" 2>/dev/null; then
  printf '\n# Vision Hack\n%s\n' "$HOOK" >> "$HOME/.zshrc"
fi
ok "Keys stored in $ENVF (chmod 600), shell loads them on every new tab"

printf "\n${B}3/3  Checking accounts${N}\n"
G_STATUS=SKIP; A_STATUS=SKIP; O_STATUS=SKIP; W_STATUS=SKIP

if command -v agy >/dev/null 2>&1 || [ -d "/Applications/Antigravity.app" ]; then
  ok "Antigravity ready - finish the Google sign-in in the app"; G_STATUS=OK
else bad "Antigravity not installed - antigravity.google/download"; G_STATUS=FAIL; fi

if [ -n "$ANTHROPIC_KEY" ]; then
  CODE=$(curl -s -m 15 -o /dev/null -w "%{http_code}" https://api.anthropic.com/v1/models \
    -H "x-api-key: $ANTHROPIC_KEY" -H "anthropic-version: 2023-06-01")
  [ "$CODE" = "200" ] && { ok "Anthropic API key works"; A_STATUS=OK; } || { bad "Anthropic key rejected ($CODE)"; A_STATUS=FAIL; }
else skip "Anthropic key - add it later in $ENVF"; fi

if [ -n "$OPENAI_KEY" ]; then
  CODE=$(curl -s -m 15 -o /dev/null -w "%{http_code}" https://api.openai.com/v1/models \
    -H "Authorization: Bearer $OPENAI_KEY")
  [ "$CODE" = "200" ] && { ok "OpenAI API key works"; O_STATUS=OK; } || { bad "OpenAI key rejected ($CODE) - 429 means no credit on the account"; O_STATUS=FAIL; }
else skip "OpenAI key - add it later in $ENVF"; fi

if [ -n "$AWS_ID" ] && [ -n "$AWS_SECRET" ]; then
  if command -v aws >/dev/null 2>&1; then
    ARN=$(aws sts get-caller-identity --region us-east-1 --query Arn --output text 2>/dev/null)
    [ -n "$ARN" ] && { ok "AWS: $ARN"; W_STATUS=OK; } || { bad "AWS keys rejected - re-check them on your card"; W_STATUS=FAIL; }
  else skip "AWS keys saved, but install the AWS CLI to use them"; fi
else skip "AWS keys - add them later in $ENVF"; fi

KIT_CODE="VH1-G:$G_STATUS-A:$A_STATUS-O:$O_STATUS-W:$W_STATUS"
printf "\n${B}Kit code${N}  %s\n" "$KIT_CODE"
if command -v pbcopy >/dev/null 2>&1; then
  printf "%s" "$KIT_CODE" | pbcopy && printf "${D}Copied to your clipboard.${N}\n"
fi
printf "\n${B}Done.${N} Two things the kit cannot click for you:\n"
printf "  1. Antigravity: open it and sign in with the hackathon Gmail (not @lenskart.com).\n"
printf "  2. AWS console: first login asks for a new password and MFA.\n"
printf "${D}Paste the kit code into the setup page to turn your four tiles green.${N}\n\n"
