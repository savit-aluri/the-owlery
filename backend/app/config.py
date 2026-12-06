"""Runtime settings, read once per Lambda container from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    table_name: str
    kms_key_id: str
    origin_secret: str
    anthropic_key_param: str
    ai_model: str
    ai_monthly_cap: int
    ai_per_giver: int
    ai_fake: bool
    max_people: int
    delete_after_days: int
    max_guests: int = 25  # a new party's guest limit unless the host picks one (people with their own page; +1s don't count)
    request_topic_arn: str = ""  # SNS topic that emails the owner each invite code request

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ.get
        return cls(
            table_name=env("TABLE_NAME", "santa"),
            kms_key_id=env("KMS_KEY_ID", ""),
            origin_secret=env("ORIGIN_SECRET", ""),
            anthropic_key_param=env("ANTHROPIC_KEY_PARAM", ""),
            ai_model=env("AI_MODEL", "claude-opus-5-5"),
            ai_monthly_cap=int(env("AI_MONTHLY_CAP", "300")),
            ai_per_giver=int(env("AI_PER_GIVER", "3")),
            ai_fake=env("AI_FAKE", "") == "1",
            max_people=int(env("MAX_PEOPLE", "200")),
            delete_after_days=int(env("DELETE_AFTER_DAYS", "30")),
            max_guests=int(env("MAX_GUESTS", "25")),
            request_topic_arn=env("REQUEST_TOPIC_ARN", ""),
        )
