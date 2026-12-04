"""Seals each draw pair with KMS so nobody reading the table can see who gives to whom.

The encryption context binds a sealed value to its event, draw and giver: a sealed pair
copied onto another giver's record will not open. Every unseal is a KMS Decrypt call,
which CloudTrail records.
"""
from __future__ import annotations

from typing import Any, Dict

import boto3


def as_bytes(value: Any) -> bytes:
    """DynamoDB returns binary attributes wrapped in boto3's Binary type."""
    return bytes(getattr(value, "value", value))


class Sealer:
    def __init__(self, key_id: str, kms: Any = None):
        self.key_id = key_id
        self.kms = kms or boto3.client("kms")

    @staticmethod
    def _context(event_id: str, draw_id: str, giver_id: str) -> Dict[str, str]:
        return {"event": event_id, "draw": draw_id, "giver": giver_id}

    def seal(self, event_id: str, draw_id: str, giver_id: str, giftee_id: str) -> bytes:
        out = self.kms.encrypt(KeyId=self.key_id, Plaintext=giftee_id.encode(),
                               EncryptionContext=self._context(event_id, draw_id, giver_id))
        return out["CiphertextBlob"]

    def open(self, event_id: str, draw_id: str, giver_id: str, sealed: Any) -> str:
        out = self.kms.decrypt(KeyId=self.key_id, CiphertextBlob=as_bytes(sealed),
                               EncryptionContext=self._context(event_id, draw_id, giver_id))
        return out["Plaintext"].decode()
