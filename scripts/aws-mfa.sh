#!/usr/bin/env bash
# Use the workshop IAM profile and leave the default credentials unchanged.
set -euo pipefail
set +x
umask 077
export AWS_PAGER="" AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
if [[ -r "$HOME/.config/vision-hack/env" ]]; then
    # shellcheck disable=SC1091
    source "$HOME/.config/vision-hack/env"
fi
export AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
base_key=$(aws configure get aws_access_key_id --profile default)
if [[ -z "${AWS_ACCESS_KEY_ID:-}" || "$base_key" != "$AWS_ACCESS_KEY_ID" ]]; then
    echo "The default AWS profile does not match the workshop key. Stopping." >&2
    exit 1
fi
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_SECURITY_TOKEN
username=$(aws sts get-caller-identity --profile default --query Arn --output text)
serial=$(aws iam list-mfa-devices --profile default --user-name "${username##*/}" \
    --query 'MFADevices[].SerialNumber' --output text)
if [[ "$serial" != arn:*:mfa/* || "$serial" == *$'\t'* ]]; then
    echo "Expected one registered virtual MFA device." >&2
    exit 1
fi
case "${1:-}" in
    --check)
        echo "Workshop profile authenticated. One MFA device found."
        exit 0 ;;
    "") ;;
    *) echo "Usage: $0 [--check]" >&2; exit 2 ;;
esac
aws configure mfa-login --profile default --serial-number "$serial" \
    --update-profile vision-hack-mfa --duration-seconds 3600
session_user=$(aws sts get-caller-identity --profile vision-hack-mfa --query Arn --output text)
[[ "$session_user" == "$username" ]] || { echo "Unexpected session identity." >&2; exit 1; }
echo "MFA session ready in profile vision-hack-mfa."
