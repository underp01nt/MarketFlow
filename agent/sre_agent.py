from agent.aws_tools import read_ecs_context, read_recent_errors, read_schedule
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import boto3
import json
import os

AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
PROMPT = Path(__file__).with_name("prompt.md").read_text(encoding="utf-8")

# agent config
BEDROCK_MODEL_ID = os.getenv("BEDROCK_MODEL_ID", "us.amazon.nova-lite-v1:0")

def collect_evidence(session: Any = None) -> dict[str, Any]:
    if session is None:
        # allows us to call different clients: boto3.client("ecs"), boto3.client("logs"), e.t.c.
        session = boto3.Session(region_name=AWS_REGION)

    return {
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "cloudwatch_errors": read_recent_errors(session.client("logs")),
        "ecs": read_ecs_context(session.client("ecs")),
        "schedule": read_schedule(session.client("scheduler")),
    }

def _call_bedrock(user_message: str, session: Any) -> str:
    bedrock = session.client("bedrock-runtime")
    response = bedrock.converse(
        modelId=BEDROCK_MODEL_ID,
        system=[{"text": PROMPT}],
        messages=[
            {
                "role": "user",
                "content": [{"text": user_message}],
            }
        ],
        inferenceConfig={"temperature": 0.2, "maxTokens": 1500},
    )
    return response["output"]["message"]["content"][0]["text"]

def investigate(evidence, session) -> str:
    user_message = ("Investigate this AWS evidence and recommend next steps:\n"
        + json.dumps(evidence, default=str)
    )

    report = _call_bedrock(user_message, session)

    if not report: raise RuntimeError("The SRE model returned an empty report")
    return report

def run_agent(session: Any = None) -> str:
    if session is None:
        session = boto3.Session(region_name=AWS_REGION)

    evidence = collect_evidence(session)
    return investigate(evidence, session=session)

if __name__ == "__main__":
    print(run_agent())
