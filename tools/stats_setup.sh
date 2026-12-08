#!/bin/zsh
# Creates (or updates) the usage report endpoint: tools/stats_setup.sh
# A DynamoDB table (on-demand, rows expire after 400 days), a Lambda running tools/stats_lambda.py that may only
# write to it, and a public function URL, which it prints: that goes in Stats.PING. At most 5 copies of the Lambda
# run at once, so a flood of fake reports is slowed down instead of costing money (needs an account Lambda limit
# above 10: ask Service Quotas, then rerun). Needs the AWS CLI signed in.
set -euo pipefail
cd "${0:A:h}/.."
NAME=thordex-stats REGION=${AWS_REGION:-us-east-1}
export AWS_REGION=$REGION AWS_PAGER=""
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)

if ! aws dynamodb describe-table --table-name ${NAME} >/dev/null 2>&1; then
  aws dynamodb create-table --table-name ${NAME} --billing-mode PAY_PER_REQUEST \
    --attribute-definitions AttributeName=id,AttributeType=S AttributeName=day,AttributeType=S \
    --key-schema AttributeName=id,KeyType=HASH AttributeName=day,KeyType=RANGE >/dev/null
  aws dynamodb wait table-exists --table-name ${NAME}
  aws dynamodb update-time-to-live --table-name ${NAME} --time-to-live-specification Enabled=true,AttributeName=ttl >/dev/null
fi

if ! aws iam get-role --role-name ${NAME}-lambda >/dev/null 2>&1; then
  aws iam create-role --role-name ${NAME}-lambda --assume-role-policy-document \
    '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
  aws iam attach-role-policy --role-name ${NAME}-lambda --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
  sleep 10 # a new role takes a moment before Lambda accepts it
fi
aws iam put-role-policy --role-name ${NAME}-lambda --policy-name write-reports --policy-document \
  "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"dynamodb:PutItem\",\"Resource\":\"arn:aws:dynamodb:${REGION}:${ACCOUNT}:table/${NAME}\"}]}"

ZIP=$(mktemp -d)/stats.zip
(cd tools && zip -q $ZIP stats_lambda.py)
if aws lambda get-function --function-name ${NAME} >/dev/null 2>&1; then
  aws lambda update-function-code --function-name ${NAME} --zip-file fileb://$ZIP >/dev/null
else
  aws lambda create-function --function-name ${NAME} --runtime python3.13 --handler stats_lambda.handler \
    --role arn:aws:iam::${ACCOUNT}:role/${NAME}-lambda --zip-file fileb://$ZIP --timeout 5 --memory-size 128 \
    --environment "Variables={TABLE=${NAME}}" >/dev/null
  aws lambda wait function-active-v2 --function-name ${NAME}
  aws logs create-log-group --log-group-name /aws/lambda/${NAME} 2>/dev/null || true
  aws logs put-retention-policy --log-group-name /aws/lambda/${NAME} --retention-in-days 7
  aws lambda put-function-concurrency --function-name ${NAME} --reserved-concurrent-executions 5 >/dev/null \
    || echo "warning: couldn't cap the Lambda at 5 copies (new accounts may not allow reserved concurrency)"
  aws lambda create-function-url-config --function-name ${NAME} --auth-type NONE >/dev/null
  aws lambda add-permission --function-name ${NAME} --statement-id public-url --action lambda:InvokeFunctionUrl \
    --principal '*' --function-url-auth-type NONE >/dev/null
  aws lambda add-permission --function-name ${NAME} --statement-id public-url-invoke --action lambda:InvokeFunction \
    --principal '*' --invoked-via-function-url >/dev/null
fi
echo "endpoint: $(aws lambda get-function-url-config --function-name ${NAME} --query FunctionUrl --output text)"
