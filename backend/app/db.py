"""A thin wrapper over one DynamoDB table, plus the key layout.

Key layout (single table, pk/sk strings):
  EVENT#<eid>   META                            party details, status, guest-list version, draw id
  EVENT#<eid>   PERSON#<pid>                    a guest or a family member
  EVENT#<eid>   NAME#<casefolded name>          keeps guest names unique within a party
  EVENT#<eid>   DRAW#<drawId>#GIVER#<pid>       who that giver gives to, sealed with KMS
  EVENT#<eid>   IDEAS#<pid>                     cached AI gift ideas for a giver
  EVENT#<eid>   SECRET#<pid>                    someone found the hidden candle
  SLUG#<slug>   SLUG                            public party link -> event id
  TOKEN#<sha256 of private link>  TOKEN         private link -> role, event, person
  INVITE#<sha256 of code>  INVITE               host invite code with uses left
  USAGE#<yyyymm>  GLOBAL                        AI calls this month
  RL#<key>      <window>                        rate-limit counter
GSI1 (gsi1pk="DUE", gsi1sk="<when>#<eid>") lists every party by its next deadline.
"""
from __future__ import annotations

import random
import time
from typing import Any, Callable, Dict, Iterable, List, Optional

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from .errors import ApiError

# Pauses (seconds, before jitter) between tries of a write that lost a race for an item.
RACE_PAUSES = (0.025, 0.05, 0.1, 0.2, 0.4)


def ev(eid: str) -> str:
    return f"EVENT#{eid}"


def is_condition_failure(err: ClientError) -> bool:
    return err.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"


def lost_race(err: ClientError) -> bool:
    """True when DynamoDB turned a write down only because another write held one of its items at that moment.

    Nothing was applied and no condition failed, so the same write can simply be sent again.
    """
    code = err.response.get("Error", {}).get("Code")
    if code == "TransactionConflictException":  # a single write that met a transaction in progress
        return True
    if code != "TransactionCanceledException":
        return False
    reasons = [r.get("Code", "None") for r in err.response.get("CancellationReasons", [])]
    return "TransactionConflict" in reasons and set(reasons) <= {"None", "TransactionConflict"}


def cancel_codes(err: ClientError) -> List[str]:
    """Per-item reason codes of a cancelled transaction ("None" for items that were fine)."""
    if err.response.get("Error", {}).get("Code") != "TransactionCanceledException":
        raise err
    return [r.get("Code", "None") for r in err.response.get("CancellationReasons", [])]


class Db:
    def __init__(self, table_name: str, resource: Any = None, sleep: Callable[[float], None] = time.sleep):
        self.resource = resource or boto3.resource("dynamodb")
        self.sleep = sleep
        self.table = self.resource.Table(table_name)
        # The resource's client marshals native Python types, transactions included.
        self.client = self.resource.meta.client
        self.name = table_name

    def get(self, pk: str, sk: str, consistent: bool = True) -> Optional[Dict[str, Any]]:
        return self.table.get_item(Key={"pk": pk, "sk": sk}, ConsistentRead=consistent).get("Item")

    def query(self, pk: str, prefix: str = "", consistent: bool = True) -> List[Dict[str, Any]]:
        cond = Key("pk").eq(pk)
        if prefix:
            cond = cond & Key("sk").begins_with(prefix)
        items: List[Dict[str, Any]] = []
        kwargs: Dict[str, Any] = {"KeyConditionExpression": cond, "ConsistentRead": consistent}
        while True:
            page = self.table.query(**kwargs)
            items.extend(page.get("Items", []))
            if "LastEvaluatedKey" not in page:
                return items
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def due(self, upto: str) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        kwargs: Dict[str, Any] = {"IndexName": "GSI1",
                                  "KeyConditionExpression": Key("gsi1pk").eq("DUE") & Key("gsi1sk").lte(upto)}
        while True:
            page = self.table.query(**kwargs)
            items.extend(page.get("Items", []))
            if "LastEvaluatedKey" not in page:
                return items
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def put(self, item: Dict[str, Any], cond: Optional[str] = None,
            values: Optional[Dict[str, Any]] = None, names: Optional[Dict[str, str]] = None) -> None:
        self._write(lambda: self.table.put_item(Item=item, **_expr(cond=cond, values=values, names=names)))

    def update(self, pk: str, sk: str, expr: str, values: Optional[Dict[str, Any]] = None,
               names: Optional[Dict[str, str]] = None, cond: Optional[str] = None) -> Dict[str, Any]:
        out = self._write(lambda: self.table.update_item(
            Key={"pk": pk, "sk": sk}, UpdateExpression=expr, ReturnValues="ALL_NEW",
            **_expr(cond=cond, values=values, names=names)))
        return out.get("Attributes", {})

    def delete(self, pk: str, sk: str) -> None:
        self._write(lambda: self.table.delete_item(Key={"pk": pk, "sk": sk}))

    def batch_put(self, items: Iterable[Dict[str, Any]]) -> None:
        with self.table.batch_writer() as writer:
            for item in items:
                writer.put_item(Item=item)

    def batch_delete(self, keys: Iterable[Dict[str, str]]) -> None:
        with self.table.batch_writer(overwrite_by_pkeys=["pk", "sk"]) as writer:
            for key in keys:
                writer.delete_item(Key={"pk": key["pk"], "sk": key["sk"]})

    # Transaction building blocks. Each returns one TransactItems entry.
    def op_put(self, item: Dict[str, Any], cond: Optional[str] = None,
               values: Optional[Dict[str, Any]] = None, names: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        return {"Put": {"TableName": self.name, "Item": item, **_expr(cond=cond, values=values, names=names)}}

    def op_update(self, pk: str, sk: str, expr: str, values: Optional[Dict[str, Any]] = None,
                  names: Optional[Dict[str, str]] = None, cond: Optional[str] = None) -> Dict[str, Any]:
        return {"Update": {"TableName": self.name, "Key": {"pk": pk, "sk": sk}, "UpdateExpression": expr,
                           **_expr(cond=cond, values=values, names=names)}}

    def op_delete(self, pk: str, sk: str, cond: Optional[str] = None) -> Dict[str, Any]:
        return {"Delete": {"TableName": self.name, "Key": {"pk": pk, "sk": sk}, **_expr(cond=cond)}}

    def transact(self, ops: List[Dict[str, Any]]) -> None:
        self._write(lambda: self.client.transact_write_items(TransactItems=ops))

    def _write(self, send: Callable[[], Any]) -> Any:
        """Send a write; if it only lost a race for an item (say, six letters for the last place at once), send it
        again after a short random pause. Conditions are checked afresh each time, so the losers then get their
        real answer ("full", "name taken"). Gives up with a friendly 503 if the item stays busy."""
        for pause in (*RACE_PAUSES, None):
            try:
                return send()
            except ClientError as err:
                if not lost_race(err):
                    raise
                if pause is None:
                    raise ApiError(503, "busy", "Lots of people are doing this at once. "
                                                "Give it a few seconds and try again.") from None
                self.sleep(pause * (0.5 + random.random()))
        return None  # not reached


def _expr(cond: Optional[str] = None, values: Optional[Dict[str, Any]] = None,
          names: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if cond:
        out["ConditionExpression"] = cond
    if values:
        out["ExpressionAttributeValues"] = values
    if names:
        out["ExpressionAttributeNames"] = names
    return out
