from agent.aws_tools import read_ecs_context, read_recent_errors, read_schedule
from agent.sre_agent import collect_evidence, investigate
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import json

AGENT_DIR = Path(__file__).parents[1] / "agent"


def test_cloudwatch_errors_are_filtered_timestamped_and_redacted():
    logs = Mock()
    logs.describe_log_streams.return_value = {
        "logStreams": [{"logStreamName": "ecs/poller/task-id"}]
    }
    logs.get_log_events.return_value = {
        "events": [
            {
                "timestamp": int(datetime.now(timezone.utc).timestamp() * 1000),
                "message": "INFO: poll started",
            },
            {
                "timestamp": int(datetime.now(timezone.utc).timestamp() * 1000) + 1_000,
                "message": "ERROR: api_key=private Bearer abc123",
            },
        ]
    }

    events = read_recent_errors(logs)

    assert len(events) == 1
    assert events[0]["timestamp"].endswith("+00:00")
    assert events[0]["log_stream"] == "ecs/poller/task-id"
    assert events[0]["message"] == "ERROR: api_key=[REDACTED] Bearer [REDACTED]"
    logs.describe_log_streams.assert_called_once()
    logs.get_log_events.assert_called_once()


def test_cloudwatch_returns_no_errors_when_there_are_no_streams():
    logs = Mock()
    logs.describe_log_streams.return_value = {"logStreams": []}

    assert read_recent_errors(logs) == []
    logs.get_log_events.assert_not_called()


def test_ecs_context_contains_cluster_and_stopped_task_reason():
    ecs = Mock()
    ecs.describe_clusters.return_value = {
        "clusters": [{"clusterName": "marketflow-cluster", "status": "ACTIVE"}]
    }
    ecs.list_tasks.side_effect = [
        {"taskArns": []},
        {"taskArns": ["task-arn"]},
    ]
    ecs.describe_tasks.return_value = {
        "tasks": [
            {
                "taskArn": "task-arn",
                "lastStatus": "STOPPED",
                "stoppedReason": "Essential container exited",
                "containers": [{"name": "poller", "exitCode": 1}],
            }
        ]
    }

    evidence = read_ecs_context(ecs)

    assert evidence["cluster"][0]["status"] == "ACTIVE"
    assert evidence["tasks"][0]["stopped_reason"] == "Essential container exited"
    assert evidence["tasks"][0]["containers"][0]["exit_code"] == 1


def test_schedule_context_reports_state():
    scheduler = Mock()
    scheduler.get_schedule.return_value = {
        "Name": "marketflow-market-open",
        "GroupName": "default",
        "State": "DISABLED",
    }

    schedule = read_schedule(scheduler)

    assert schedule["state"] == "DISABLED"
    scheduler.get_schedule.assert_called_once_with(
        Name="marketflow-market-open", GroupName="default"
    )


def test_collect_evidence_uses_mocked_aws_readers():
    session = Mock()
    session.client.side_effect = ["logs", "ecs", "scheduler"]
    with (
        patch("agent.sre_agent.read_recent_errors", return_value=[]),
        patch("agent.sre_agent.read_ecs_context", return_value={"tasks": []}),
        patch("agent.sre_agent.read_schedule", return_value={"state": "ENABLED"}),
    ):
        evidence = collect_evidence(session)

    assert evidence["cloudwatch_errors"] == []
    assert evidence["ecs"] == {"tasks": []}
    assert evidence["schedule"] == {"state": "ENABLED"}
    assert "collected_at" in evidence
    assert [call.args[0] for call in session.client.call_args_list] == [
        "logs",
        "ecs",
        "scheduler",
    ]


@patch("agent.sre_agent.BEDROCK_MODEL_ID", "test-model")
def test_investigate_uses_prompt_and_returns_model_recommendation():
    mock_session = MagicMock()
    mock_bedrock = mock_session.client.return_value
    mock_bedrock.converse.return_value = {
        "output": {
            "message": {
                "content": [
                    {"text": "Review the stopped task before restarting."}
                ]
            }
        }
    }

    evidence = {"cloudwatch_errors": [{"message": "ERROR: poll failed"}]}

    report = investigate(evidence, session=mock_session)

    assert report.startswith("Review the stopped task")
    request = mock_bedrock.converse.call_args.kwargs
    assert request["modelId"] == "test-model"
    assert "human review and approval" in request["system"][0]["text"].lower()
    assert "ERROR: poll failed" in request["messages"][0]["content"][0]["text"]


def test_iam_policy_grants_only_required_read_permissions():
    policy = json.loads((AGENT_DIR / "iam_policy.json").read_text(encoding="utf-8"))
    actions = {
        action
        for statement in policy["Statement"]
        for action in (
            statement["Action"]
            if isinstance(statement["Action"], list)
            else [statement["Action"]]
        )
    }

    assert policy["Version"] == "2012-10-17"
    assert actions == {
        "logs:DescribeLogStreams",
        "logs:GetLogEvents",
        "ecs:DescribeClusters",
        "ecs:DescribeTasks",
        "ecs:ListTasks",
        "scheduler:GetSchedule",
        "bedrock:InvokeModel",
    }