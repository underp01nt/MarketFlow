from datetime import datetime, timedelta, timezone
from typing import Any

import os, re

CLUSTER = os.getenv("ECS_CLUSTER", "marketflow-cluster")
TASK_FAMILY = os.getenv("ECS_TASK_FAMILY", "marketflow-poller")
LOG_GROUP = os.getenv("CLOUDWATCH_LOG_GROUP", "/ecs/marketflow-poller")
SCHEDULE_NAME = os.getenv("SRE_SCHEDULE_NAME", "marketflow-market-open")
SCHEDULE_GROUP = os.getenv("SRE_SCHEDULE_GROUP", "default")

# defined log message patterns to trigger the agent
ERROR_PATTERN = re.compile(r"\b(error|exception|traceback|failed|failure)\b", re.IGNORECASE)
SECRET_PATTERN = re.compile(
    r"\b(authorization|password|secret(?:[_-]?access[_-]?key)?|token|"
    r"api[_-]?key|access[_-]?key(?:[_-]?id)?)\b(\s*[:=]\s*)"
    r'("[^"]*"|\'[^\']*\'|[^\s,;]+)',
    re.IGNORECASE,
)
BEARER_PATTERN = re.compile(r"\bBearer\s+\S+", re.IGNORECASE)
AWS_KEY_PATTERN = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")

def _redact(message: str) -> str:
    """ 
    Redacts secrets and other credentials before passing log message to agent 
    """

    message = SECRET_PATTERN.sub(r"\1\2[REDACTED]", message)
    message = BEARER_PATTERN.sub("Bearer [REDACTED]", message)
    return AWS_KEY_PATTERN.sub("[REDACTED]", message)


def read_schedule(client: Any) -> dict[str, Any]:
    schedule = client.get_schedule(Name=SCHEDULE_NAME, GroupName=SCHEDULE_GROUP)
    return {
        "name": schedule.get("Name"),
        "group": schedule.get("GroupName"),
        "state": schedule.get("State"),
        "expression": schedule.get("ScheduleExpression"),
        "timezone": schedule.get("ScheduleExpressionTimezone"),
        "last_modified": schedule.get("LastModificationDate"),
    }


def read_recent_errors(client, hours: int = 24, limit: int = 100) -> list[dict]:
    """ 
    Fetches recent error log events from CloudWatch 
    """

    start_time = int((datetime.now(timezone.utc) - timedelta(hours=hours)).timestamp() * 1000)

    streams = client.describe_log_streams(
        logGroupName=LOG_GROUP,
        orderBy="LastEventTime",
        descending=True,
        limit=5,
    ).get("logStreams", [])
    errors = []

    for stream in streams:
        response = client.get_log_events(
            logGroupName=LOG_GROUP,
            logStreamName=stream["logStreamName"],
            startTime=start_time,
            startFromHead=False,
            limit=limit,
        )

        # filter and collect error logs
        for event in response.get("events", []):
            message = event["message"]
            if ERROR_PATTERN.search(message):
                errors.append(
                    {
                        "timestamp": datetime.fromtimestamp(
                            event["timestamp"] / 1000, timezone.utc
                        ).isoformat(),
                        "log_stream": stream["logStreamName"],
                        "message": _redact(message),
                    }
                )

    return sorted(errors, key=lambda event: event["timestamp"])[-limit:]


def read_ecs_context(client: Any) -> dict[str, Any]:
    """
    Method to extract log context for the agent
    """
    cluster_response = client.describe_clusters(clusters=[CLUSTER])
    tasks = []
    failures = []

    for status in ("RUNNING", "STOPPED"):
        task_arns = client.list_tasks(
            cluster=CLUSTER,
            family=TASK_FAMILY,
            desiredStatus=status,
            maxResults=10,
        ).get("taskArns", [])
        if task_arns:
            response = client.describe_tasks(cluster=CLUSTER, tasks=task_arns)
            tasks.extend(response.get("tasks", []))
            failures.extend(response.get("failures", []))

    return {
        "cluster": [
            {
                "name": cluster.get("clusterName"),
                "status": cluster.get("status"),
                "running_tasks": cluster.get("runningTasksCount"),
                "pending_tasks": cluster.get("pendingTasksCount"),
                "active_services": cluster.get("activeServicesCount"),
            }
            for cluster in cluster_response.get("clusters", [])
        ],
        "cluster_failures": cluster_response.get("failures", []),
        "tasks": [
            {
                "task_arn": task.get("taskArn"),
                "last_status": task.get("lastStatus"),
                "desired_status": task.get("desiredStatus"),
                "started_at": task.get("startedAt"),
                "stopped_at": task.get("stoppedAt"),
                "stopped_reason": task.get("stoppedReason"),
                "containers": [
                    {
                        "name": container.get("name"),
                        "last_status": container.get("lastStatus"),
                        "exit_code": container.get("exitCode"),
                        "reason": container.get("reason"),
                    }
                    for container in task.get("containers", [])
                ],
            }
            for task in tasks
        ],
        "task_failures": failures,
    }
