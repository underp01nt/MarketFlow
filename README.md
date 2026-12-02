# MarketFlow

MarketFlow is a cloud-native platform collects five-minute US stock candles from Webull during a configured trading window, stores completed candles in S3, and includes a read-only SRE agent prototype that investigates AWS operational errors and recommends actions for a human.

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

