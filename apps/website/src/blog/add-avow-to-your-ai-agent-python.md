---
title: Add Avow to your AI agent in 5 minutes (Python)
description: A short Python tutorial for the Avow SDK: install it, create keys, sign an Agent Card and a Grant, guard one action, and read the signed receipt.
date: 2026-12-22
tags: developers, python, sdk, tutorial
---

This guide adds Avow to an AI agent with the Python SDK `avowprotocol`. In about five minutes you will give your agent a signed identity, a permission, a guard that checks each action, and a signed, chained log of what happened.

Avow Core 0.2 is a draft, and so is the SDK. Function names are stable enough to build with, but argument shapes may change before 1.0.

## What you will build

A fictional dental practice, Acme Dental, runs an AI receptionist called **Robin**. Robin opens the CRM, then tries to delete a folder there. The guard allows the first action and blocks the second, and both decisions end up in the receipt log.

## Step 0: install

```sh
pip install avowprotocol
```

## Step 1: keys and signers

Every Avow object is a compact JWS signed with Ed25519. You need one key for the organisation (it signs cards and grants) and one for the agent (it signs receipts).

```python
import time

from avow import generate_key_pair

AGENT = "avow:acme-dental.example:agent:robin"
ACME = "avow:acme-dental.example:org:acme-dental"
now = int(time.time())

operator_keys = generate_key_pair()
owner_keys = generate_key_pair()
agent_keys = generate_key_pair()


def signer(keys, iss):
    return {"private_jwk": keys["private_jwk"], "kid": keys["kid"], "iss": iss}
```

A **signer** is a dict with `private_jwk`, `kid` and `iss`. `iss` is an [Avow ID](/spec/#3-1-avow-ids) of the form `avow:<domain>:<kind>:<name>`. Keep private keys in a KMS or HSM in production, and never commit them.

## Step 2: the Agent Card

The organisation signs the card. It says who the agent is, that it is an AI, and the most it may ever be allowed to do.

```python
from avow import create_card

card = create_card({
    "sub": AGENT, "kind": "agent", "name": "Robin", "ai": True,
    "operator": {"id": ACME, "name": "Acme Dental"},
    "principal": {"id": ACME, "name": "Acme Dental"},
    "channels": [{"type": "https"}],
    "purposes": ["appointment"],
    "max_scopes": ["browser.*", "payment.initiate"],
    "keys": {"keys": [agent_keys["public_jwk"]]},
}, signer(operator_keys, ACME))
```

`max_scopes` is the ceiling: no grant for Robin can allow more than this. The card holds only public keys. Acme Dental is both the operator (it runs Robin) and the principal (Robin acts for it) here; in a larger setup they are two organisations.

## Step 3: the Grant

The grant is the owner's decision about what Robin may do, and within which limits. It is short-lived: one hour here.

```python
from avow import create_grant

grant = create_grant({
    "sub": AGENT, "exp": now + 3600, "parent": None,
    "scopes": ["browser.*", "payment.initiate"],
    "limits": {"deny": ["browser.delete"], "max_amount": {"value": 5000, "currency": "INR"}},
    "confirm": [],
}, signer(owner_keys, ACME))
```

`browser.*` covers every browser action. `deny` wins even when a scope covers the action, and `max_amount` caps payments. `confirm` lists actions that need a person's yes first; it is empty here so the script needs no input.

## Step 4: guard one action

The guard checks each action against the grant, runs it when it is allowed, and records a receipt either way.

```python
from avow import static_resolver
from avow.guard import Action, ActionBlocked, ActionGuard

resolve = static_resolver({
    "acme-dental.example": [
        operator_keys["public_jwk"],
        owner_keys["public_jwk"],
        agent_keys["public_jwk"],
    ],
})

guard = ActionGuard(
    grants=[grant], card=card, signer=signer(agent_keys, AGENT), resolve_key=resolve,
)

for action in [
    Action("browser.navigate", "crm.example.com", "open the CRM"),
    Action("browser.delete", "crm.example.com", "delete the invoices"),
]:
    try:
        guard.perform(action, lambda: None)
        print(f"ALLOWED  {action.describe()}")
    except ActionBlocked as blocked:
        print(f"BLOCKED  {action.describe()} ({blocked.decision.code})")
```

An `Action` is `(name, resource, target)`. `resolve` is where public keys come from; we pass them directly, and in production they come from the organisation's `/.well-known/avow/jwks.json`. The second action is inside `browser.*`, but the deny limit refuses it first: that is `scope_denied`.

## Step 5: read the receipts

```python
for receipt in guard.log.entries():
    print(receipt["seq"], receipt["action"], receipt["outcome"])

print("chain valid:", guard.log.verify(resolve).ok)
```

Each receipt is signed and carries the hash of the one before it, so the log is a hash chain. `verify` checks every signature and the chain: if anyone edits, removes or reorders a receipt, it says so.

## The output

```text
ALLOWED  browser.navigate:crm.example.com (open the CRM)
BLOCKED  browser.delete:crm.example.com (delete the invoices) (scope_denied)
1 browser.navigate:crm.example.com done
2 browser.delete:crm.example.com denied
chain valid: True
```

## Where to go next

- The [spec](/spec/) explains cards, grants, envelopes and receipts in full.
- The [TypeScript tutorial](/blog/add-avow-to-your-ai-agent-typescript/) covers signed requests between two parties.
- Run the [conformance vectors](/developers/#conformance) if you write your own implementation.
