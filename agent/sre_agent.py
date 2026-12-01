from agent.aws_tools import read_ecs_context, read_recent_errors, read_schedule
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import boto3
import json
import ollama
import os

AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
PROMPT = Path(__file__).with_name("prompt.md").read_text(encoding="utf-8")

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


def investigate(evidence=None) -> str:
    if evidence is None: evidence = collect_evidence()

    response = ollama.chat(
        model=os.getenv("OLLAMA_MODEL", "llama3.1"),
        messages=[
            {"role": "system", "content": PROMPT},
            {
                "role": "user",
                "content": "Investigate this AWS evidence and recommend next steps:\n"
                + json.dumps(evidence, default=str),
            },
        ],
    )
    report = response.message.content

    if not report:
        raise RuntimeError("The SRE model returned an empty report")
    return report

def run_agent(session: Any = None) -> str:
    evidence = collect_evidence(session)

    return investigate(evidence)

if __name__ == "__main__":
    print(run_agent())
