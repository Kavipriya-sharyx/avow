---
title: Put your LangChain and browser-use agents behind rules you set once
seo_title: Guard LangChain and browser-use agents with Avow
description: The Avow guard now plugs into LangChain, LangGraph and browser-use. Every tool call and browser action is checked against your rules and gets a signed receipt.
date: 2026-12-22
tags: developers, python, langchain, browser-use, guard, tutorial
---

AI agents now send emails, pay invoices and click through websites on their own. Most teams control this with a line in the prompt ("never delete anything") and hope. A prompt is not a rule: a confused model, or a web page with hidden instructions, can talk the agent out of it.

The Avow guard is a rule the model cannot talk its way past. You write what the agent may do once, as a signed Avow **Grant**. The guard checks every action before it happens:

- **allowed** actions run, and get a signed receipt;
- **blocked** actions don't run, and the model is told why, so it can explain or try something else;
- actions you list under `confirm` **wait for a person's yes**, and no answer means no;
- a **stop switch** halts the agent at once.

The Python package `avowprotocol` now has connectors for **LangChain / LangGraph** and **browser-use**, so you can add this to an agent you already have in a few lines.

## The rules: one Grant

This is the part you, the owner, write. It says what the agent may do, what needs your approval, and what never happens:

```json
{
  "sub": "avow:ops.example:agent:assistant",
  "scopes": ["message.send", "data.read:crm", "payment.initiate"],
  "limits": {
    "max_amount": { "value": 5000, "currency": "INR" },
    "max_actions_per_minute": 20
  },
  "confirm": ["payment.initiate"]
}
```

The owner signs it with their key. The guard verifies the signature, the expiry and the agent's Agent Card when it starts, so an agent cannot quietly give itself more rights.

## LangChain and LangGraph

```sh
pip install "avowprotocol[langchain]"
```

Wrap your tools, and map each one to an Avow action:

```python
from avow.guard import Action
from avow.integrations.langchain import guard_tools

tools = guard_tools(guard, [send_email, lookup_customer, pay_invoice, delete_records], actions={
    "send_email": "message.send",
    "lookup_customer": "data.read:crm",
    "pay_invoice": lambda a: Action("payment.initiate", amount={"value": a["amount"], "currency": "INR"}),
})
agent = create_react_agent(llm, tools)
```

`delete_records` is not mapped, so it becomes `tool.delete_records`, which the Grant above does not allow. When the model calls it, the tool does not run and the model gets this as the result:

```text
Blocked by Avow: scope_denied: the grant does not allow tool.delete_records
```

The agent run doesn't crash: the message goes back to the model like any other tool result, and the model can tell the user or choose another step. Paying 1,200 INR waits for approval; paying 9,000 INR is refused (`amount_exceeded`) without asking anyone. Sync and async tools both work. The full example is [`examples/langchain_agent.py`](https://github.com/avowprotocol/avow/blob/main/packages/python/examples/langchain_agent.py).

## browser-use

```sh
pip install "avowprotocol[browser-use]"     # Python 3.11+, browser-use 1.0+
```

```python
from browser_use import Agent, Browser
from avow.integrations.browser_use import allowed_domains, guard_browser

browser = guard_browser(guard, Browser("chromium", allowed_domains=allowed_domains(guard)))
Agent("Download last month's invoices from the CRM", llm=llm, browser=browser).run_sync()
```

Every page action the agent takes becomes an Avow action on the host it happens on: `browser.navigate:crm.example.com`, `browser.click:…`, `browser.type:…`, `browser.submit:…` (pressing Enter), `browser.upload:…`. A Grant that allows `browser.navigate:crm.example.com` lets the agent use the CRM and nothing else. If a link, a redirect or a script takes the page somewhere else, the guard records it, raises an alert and sends the tab back to a blank page.

## What gets recorded, and what doesn't

Each decision is a signed, hash-chained Avow Receipt: the action, the outcome (`done`, `denied`, `failed`), the reason, who approved it. Removing or editing a line breaks the chain, and anyone with the agent's public key can check it.

What is **not** recorded: tool arguments, typed text, page addresses after the `?`. A receipt says the agent typed into the search box on `crm.example.com`, not what it typed.

To watch many agents in one place, run **Avow Monitor**, a small self-hosted dashboard in the same package. It shows today's activity, blocked actions and alerts, emails you about problems, and has a Stop button for each agent. Run `avow-monitor` on your own server, and connect each guard with `MonitorLink`. Nothing leaves your machines.

## Honest limits

A guard only controls what goes through it. browser-use runs Python that the model writes, and browser-use itself says that is not a sandbox: a model that tries hard can open its own connection and go around any hook. The guard is for agents that are well meant but can be wrong or tricked, and it gives you a record you can trust. For agents you don't trust, also run them in their own browser profile, OS user or virtual machine. The connector's [module documentation](https://github.com/avowprotocol/avow/blob/main/packages/python/src/avow/integrations/browser_use.py) lists every limit.

## Try it, and help

- Docs: [Python SDK, guard and connectors](/developers/#python)
- Code: [packages/python](https://github.com/avowprotocol/avow/tree/main/packages/python)
- Next connectors we'd love help with: CrewAI, the OpenAI Agents SDK and a TypeScript guard for Stagehand. Look for issues labelled `help wanted` on [GitHub](https://github.com/avowprotocol/avow/issues).

Built something with it? Tell us in [Show and tell](https://github.com/avowprotocol/avow/discussions/categories/show-and-tell).
