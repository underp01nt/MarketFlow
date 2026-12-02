# MarketFlow

MarketFlow is a cloud-native platform collects five-minute US stock candles from Webull during a configured trading window, stores completed candles in S3, and includes a read-only SRE agent prototype that investigates AWS operational errors and suggests actions for remediation.

<div align="center" style="text-align: center;">

[![poller-tests](https://github.com/underp01nt/MarketFlow/actions/workflows/poller-ci.yml/badge.svg)](https://github.com/underp01nt/MarketFlow/actions/workflows/poller-ci.yml)
[![terraform-ci](https://github.com/underp01nt/MarketFlow/actions/workflows/terraform-ci.yml/badge.svg)](https://github.com/underp01nt/MarketFlow/actions/workflows/terraform-ci.yml)

</div>

## What it does

### Market-data poller

The poller in [`main/poll.py`](./main/poll.py):

- Connects to the Webull API using `WEBULL_APP_KEY` and `WEBULL_APP_SECRET`
- Currently polls `AAPL` for five-minute regular-trading-hours candles
- Runs between 9:30 AM and 11:00 AM Eastern Time
- Filters out incomplete, out-of-session, and previously handled candles
- Writes completed candles to S3 as JSON

The S3 writer in [`main/ingestion.py`](./main/ingestion.py) stores records under:

```text
s3://<bucket>/candles/<date>/<symbol>/batch=<run-id>-<timestamp>.jsonl
```

### Read-only SRE agent

The agent in [`agent/sre_agent.py`](./agent/sre_agent.py) collects operational evidence and uses Amazon Bedrock to produce an incident report. Its AWS readers in [`agent/aws_tools.py`](./agent/aws_tools.py):

- Search recent events in the (5) newest CloudWatch log streams, looking for common error terms
- Read ECS cluster and recent running/stopped task details
- Read the configured EventBridge Scheduler schedule

The agent follows a prompt described in [`agent/prompt.md`](./agent/prompt.md): it treats log content as untrusted, reports evidence and uncertainty, and recommends actions for human review (no modifying AWS resources!)

You can run it with the following command:

```powershell
python -m agent.sre_agent
```

The agent needs AWS credentials with read access to the relevant CloudWatch Logs, ECS, and Scheduler resources, plus `bedrock:InvokeModel` for the configured model. 
Configure `BEDROCK_MODEL_ID` to select a model. For now, the code defaults to `us.amazon.nova-lite-v1:0`.

## Architecture

![Architecture Diagram](arch.svg)


## Repository layout

```text
agent/       SRE agent, AWS readers, and investigation prompt
infra/       Terraform for the poller AWS infrastructure
main/        Polling loop and S3 candle writer
tests/       Poller tests
models.py    Candle data model
Dockerfile   Poller container image
```

The Terraform files can be found under `infra/`; Terraform evaluates them together.

- `provider.tf` — Terraform and AWS provider settings
- `variables.tf` and `terraform.tfvars.example` — configuration values
- `network.tf` — VPC, public subnets, routes, internet gateway, and task security group
- `iam.tf` — poller task/execution roles and permissions
- `storage.tf` — poller ECR, S3 bucket, and Webull secrets storage in Secret Manager
- `compute.tf` — ECS cluster, poller task definition, and CloudWatch log group
- `scheduler.tf` — EventBridge Scheduler role, policy, and poller schedule


## AWS infrastructure

The Terraform currently provisions:

- An ECS cluster and Fargate poller task definition.
- An ECR repository for the poller image.
- A VPC with two public subnets and outbound internet access.
- A CloudWatch log group with 30-day retention.
- An S3 bucket with versioning, server-side encryption, and public access blocked.
- A Secrets Manager secret resource for Webull credentials.
- Separate poller task and execution roles.
- An EventBridge schedule configured for weekdays at 9:30 AM Eastern.

The local `infra/terraform.tfvars` file is currently ignored by the .gitignore file. Set `s3_bucket_name` there using [`infra/terraform.tfvars.example`](./infra/terraform.tfvars.example) as a template. Under the `infra/` directory, initialize, validate, and review a plan from the repository root:

```powershell
terraform init
terraform fmt -check
terraform validate
terraform plan
```

Apply only after reviewing the plan:

```powershell
terraform apply -var-file=terraform.tfvars
```
