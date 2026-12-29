---
title: Avow, MCP, A2A and AP2: how they fit together
description: MCP connects agents to tools, A2A connects agents to agents, AP2 covers agent payments. Avow adds checkable identity, intent, permission and receipts on top.
date: 2026-12-04
updated: 2026-12-28
tags: mcp, a2a, ap2, standards, interoperability
---
MCP connects AI agents to tools and data, A2A lets agents talk to other agents, and AP2 defines payment mandates for agents that buy things. Avow does not replace any of them: it is a trust layer whose signed objects ride inside their existing metadata fields, adding who the agent is, why it acts, what it may do and a receipt of what it did. It also reaches the channels those protocols do not cover, such as phone calls and WhatsApp.

This post describes each protocol neutrally, shows where Avow objects go, and is clear about what Avow is not. Naming a standard here explains how Avow relates to it; it does not mean its authors endorse or use Avow.

## The protocols in one paragraph each

### MCP: agents and tools

The [Model Context Protocol](https://modelcontextprotocol.io) is an open protocol for connecting AI applications to tools, data sources and prompts. An MCP client (inside the AI application) connects to MCP servers, lists their tools with `tools/list` and calls them with `tools/call`. Each tool comes with a name, a description and an input schema. The model reads the description to decide when and how to use the tool.

### A2A: agents and agents

The [Agent2Agent protocol](https://a2a-protocol.org) defines how independent agents, possibly built by different vendors on different frameworks, discover each other and work together. An agent publishes an *agent card* describing its skills and endpoint, and agents exchange messages and tasks. A2A focuses on communication and task management between agents.

### AP2: agents and payments

The [Agent Payments Protocol](https://ap2-protocol.org) addresses what happens when an agent buys something for a person. Its core idea is the *mandate*: a verifiable record of what the user authorised, so that merchants and payment providers can see that a purchase made by an agent matches the user's intent. Related work exists elsewhere, for example FIDO's agentic authentication work and Visa's Trusted Agent Protocol.

### STIR/SHAKEN and network caller ID

On the phone network, [STIR/SHAKEN](https://www.fcc.gov/call-authentication) lets carriers sign and verify that a caller is entitled to use the number shown, which makes number spoofing harder. Newer frameworks such as VVP and GSMA Open Verifiable Calling carry richer caller identity. These operate at the network level: they say something about the number and the carrier, not about an AI agent's purpose or permissions.

## What none of them answers on its own

Each protocol solves its part well. But consider an AI agent that phones a patient, then books a slot through a hospital's agent over A2A, using an MCP tool to look up free slots. Several questions fall between the protocols:

- Is the caller an AI, and which organisation is it working for?
- Why is it contacting this person, and on what legal basis?
- Who allowed it to book, and within which hours, countries and amounts?
- Was this exact request signed, and is it a replay or a duplicate of one already handled?
- Has the MCP tool description been changed since the operator approved it?
- What did the agent actually do, in a record that cannot be quietly edited?

Avow's five objects answer those: Agent Card, Intent, Grant, Envelope and Receipt. The [five questions post](/blog/five-questions-every-ai-agent-should-answer/) explains each in detail.

## Where Avow objects ride

Avow's channel bindings are in [§9](/spec/#9-channel-bindings) of the spec. The short version:

### Inside MCP

- An MCP client sends the Avow envelope in `_meta.avow` on `tools/call`.
- An MCP server publishes its own Agent Card and can return a signed receipt in `_meta.avow.receipt`.
- For tool descriptions, a server whose card lists its tools adds `_meta.avow.card` to its `tools/list` result, as a URL or the card JWS:

```json
{ "jsonrpc": "2.0", "id": 3, "result": {
    "tools": [ { "name": "crm_lookup", "description": "…", "inputSchema": { "type": "object" } } ],
    "_meta": { "avow": { "card": "https://voiceops.example/.well-known/avow/agents/crm-tools.jwt" } } } }
```

The client verifies the card, hashes each tool's canonical description (name, description and input schema, serialised with RFC 8785), and accepts a tool only if the hash matches an entry in the card. It checks again after every `notifications/tools/list_changed`. A tool that fails the check is never shown to the model. This is Avow's defence against tool poisoning ([§4.1](/spec/#4-1-tool-descriptions)).

### Inside A2A

*Updated 28 December 2026 for A2A 1.0, which lists extensions by URI. Full details are on the [Avow A2A extension page](/ext/a2a/v1/).*

- Declare the extension `https://avowprotocol.dev/ext/a2a/v1` in the A2A agent card's `capabilities.extensions`, with the agent's Avow ID and the URL of its Avow Card in `params`.
- List the same URI in the message's `extensions`, and send the Envelope, Intent and Grants in the message's `metadata`, keyed by that URI. The signature covers the message ID and its parts.
- The agent that acted returns a signed Receipt in the reply's `metadata` under the same URI.
- An Avow card linked from an A2A agent card may also list the A2A skills in `tools`, using the skill `id` as name and `{}` as input schema, so a client can detect a changed skill description in the same way.

### Alongside AP2 and other payment mandates

Avow does not define its own payment authorisation. A Grant with `payment.*` scopes SHOULD reference the payment mandate in `limits.mandate_ref` instead of copying it ([§10](/spec/#10-mapping-to-other-standards)). The mandate stays the source of truth for the payment; the Avow grant ties it to the agent's identity, the other limits (hours, countries, channels) and the receipt chain.

### Above network caller ID

On a voice call, the agent says it is an AI and who it works for, and gives a 6-digit verify code ([§9.2](/spec/#9-2-voice-calls-agent-human)). When SIP signalling is available, the platform should add `Avow-Intent: <hash>` to the INVITE, and it may also carry a VVP or STIR/SHAKEN identity for the network layer. The network vouches for the number; Avow says who the AI is, why it calls and what it may do. See [how to check an AI call](/blog/verify-ai-phone-call/).

### Plain HTTP

For APIs, webhooks and devices, the objects travel in `Avow-Envelope`, `Avow-Intent` and `Avow-Grant` headers, optionally combined with HTTP Message Signatures (RFC 9421) using the same key ([§9.1](/spec/#9-1-http-apis-machine-machine-machine-agent-agent-api)).

## Side by side

| | MCP | A2A | AP2 | STIR/SHAKEN | Avow |
|---|---|---|---|---|---|
| Main job | Agent ↔ tool connection | Agent ↔ agent communication | Agent payment authorisation | Caller number authentication | Identity, intent, permission, integrity and receipts |
| Layer | Application protocol | Application protocol | Payment layer | Phone network | Trust objects carried by the others |
| Covers phone and WhatsApp | No | No | No | Phone numbers only | Yes, with verify codes |
| Says why a contact happens | No | No | For purchases | No | Yes (Intent) |
| Delegation that only narrows | Not its focus | Not its focus | Not its focus | No | Yes (Grant chains) |
| Tamper-evident action log | No | No | Not its focus | No | Yes (Receipt chain) |

This table is about focus, not quality. Each protocol is designed for its own job, and "not its focus" means it is left to other layers.

## What Avow is not

- **Not a transport.** It does not move messages or call tools. MCP, A2A, HTTP, SIP and messaging platforms do that.
- **Not a payment protocol.** It references mandates; it does not replace them.
- **Not network caller ID.** It complements STIR/SHAKEN, VVP and OVC and works best alongside them.
- **Not a blockchain or token.** It uses JWS, Ed25519, JWK sets at a well-known URL and SHA-256 ([§1](/spec/#1-design-principles)).
- **Not dependent on a registry or vendor.** Keys are published on the operator's own domain. A registry adds lookup, assurance levels and verify codes, and anyone can run one.
- **Not a finished standard.** Avow Core 0.2 is a public draft and breaking changes are expected before 1.0. The IETF agent-identity drafts, W3C Verifiable Credentials and DIDs are related work, and the spec plans profiles for them as they settle.

## Getting started

If you already run an MCP server or an A2A agent, the smallest useful step is to sign an Agent Card and list your tools or skills in it, so clients can detect changed descriptions. From there you can add intents, grants and receipts as your agents start acting for people. The [developer guide](/developers/#a2a-mcp) has the MCP and A2A details, and [Avow Proposals](/community/#proposals) is where to suggest better bindings.
