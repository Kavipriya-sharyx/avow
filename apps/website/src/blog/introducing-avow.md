---
title: "Introducing Avow: an open trust layer for AI agents"
description: Avow is an open, Apache-2.0 protocol that lets AI agents prove who they are, why they contact you, what they may do and what they did. Why we built it.
date: 2026-12-01
tags: announcement, agent identity, open standards
---

Avow is an open protocol, published under the Apache-2.0 licence, that lets an AI agent or machine prove five things to whoever it contacts. It says who it is, why it is making contact, what it is allowed to do, that the message was not forged or replayed, and what it actually did. Today we are publishing the second public draft, Avow Core 0.2, with a TypeScript SDK, a command-line tool, an open-source registry and a public page where anyone can check a 6-digit verify code from a call or message.

This post explains the problem, what Avow is and isn't, and what we would like from you.

## The problem: AI agents act, but nobody can check them

AI agents are no longer just chat windows. They phone people to confirm appointments, follow up on enquiries, chase payments and handle support. They send WhatsApp and SMS messages. They call other agents and APIs to book, buy and look things up. They act for a business, often through a platform run by another company, with some autonomy.

The person or system at the other end usually has no way to check any of this. A phone call from "your clinic's assistant" sounds the same whether it is genuine, a misconfigured bot calling for the third time today, or a scammer with a cloned voice. An API receiving a booking request from an agent knows the request arrived. It does not know which organisation stands behind the agent, what that organisation allowed it to do, or whether the same lead was already handled. Afterwards, when someone asks "what did the AI actually say and do?", the answer usually sits in logs that can be quietly edited.

Regulators have noticed. The US Federal Communications Commission ruled in 2024 that [AI-generated voices in robocalls count as "artificial" under the TCPA](https://www.fcc.gov/document/fcc-makes-ai-generated-voices-robocalls-illegal). The EU AI Act includes [transparency obligations (Article 50)](https://eur-lex.europa.eu/eli/reg/2024/1689/oj) for systems that interact with people. Rules like these say an AI should disclose itself. They don't define a format anyone can check.

## Five questions, five signed objects

Avow breaks trust into five questions. Each one is answered by a small signed object:

| Pillar | Question | Avow object |
|---|---|---|
| Identity | Who is acting, and who stands behind it? | Agent Card |
| Intent | Why is it contacting me, for whom, on what basis? | Intent |
| Permission | What may it do, and who allowed it? | Grant |
| Security | Can this be forged, altered or replayed? | Envelope |
| Accountability | What did it actually do, and can it be proven later? | Receipt |

An **Agent Card** is signed by the company that runs the agent. It names the agent, states that it is an AI, names the organisation it works for, and lists every phone number and endpoint it uses. An **Intent** is signed by the agent before it contacts anyone. It says who it is contacting, why, for whom, and on what basis (they asked, they consented, there is a contract). A **Grant** is signed by whoever gave permission and sets scopes and limits: purposes, channels, hours, countries, money, and how often one person may be contacted. An **Envelope** wraps each message or request. It binds the message to the exact bytes of its body and expires within minutes, so a replay is rejected. A **Receipt** records each action in a hash chain, so a missing or edited record shows.

Each object also carries a `display` sentence in plain language. The same facts can be read by a program, shown on a verify page or spoken on a call. We go through each pillar in detail in [the five questions every AI agent should answer](/blog/five-questions-every-ai-agent-should-answer/).

## On a phone call

Most people will meet Avow on a phone call or a message, not in an API. The flow is simple:

1. Before dialling, the agent registers its signed Intent with a registry and gets a random 6-digit code.
2. At the start of the call it says that it is an AI and who it works for, and gives the code. For example: *"You can check this call at avowprotocol.dev/v with code 482 913."*
3. You type the code at [avowprotocol.dev/v](/v/) and see who is calling, for whom, why, what it may do, and which numbers it may use. You don't need an account.
4. Anything the agent does during the call, such as sending a message or booking a callback, becomes a signed receipt.

If there is no code, or the result doesn't match the call, hang up and call the organisation on a number you already know. We wrote a full guide: [how to tell if an AI phone call is genuine](/blog/verify-ai-phone-call/).

## Boring cryptography on purpose

Avow has no blockchain, no token and no new cryptography. Every object is a JSON Web Signature ([RFC 7515](https://www.rfc-editor.org/rfc/rfc7515)) signed with Ed25519. Operators publish their public keys at `https://<their-domain>/.well-known/avow/jwks.json`, the same pattern OpenID Connect uses. A domain is the root of identity, so you can verify a signature without asking any registry.

Registries are optional and anyone can run one. They add what people need on top of signatures: lookup by phone number, verify codes, revocation lists, and assurance levels. The levels run from L0 (self-asserted) and L1 (domain checked) to L2 (organisation checked) and L3 (a regulated sector's licence checked). The registry software is open source, in the same repository as the spec.

## It binds to existing standards instead of replacing them

There are already good standards for parts of this problem. [MCP](https://modelcontextprotocol.io) connects agents to tools. A2A connects agents to each other. AP2 and similar protocols authorise payments. STIR/SHAKEN and newer verified-calling work check phone numbers at the network level. W3C Verifiable Credentials, OAuth and OpenID Connect cover credentials and access.

Avow carries its objects inside these protocols rather than competing with them. Envelopes travel in MCP's `_meta` and A2A's message metadata. Grants with payment scopes reference a payment mandate instead of copying it. Avow sits above network caller ID and adds what caller ID cannot say: which AI, for whom, why and with what permission. [Avow, MCP, A2A and AP2: how they fit together](/blog/avow-mcp-a2a-ap2/) has the details. Naming these standards does not mean their authors endorse Avow.

## What's in the release

- **[The specification](/spec/)**, Avow Core 0.2: identifiers and keys, the five objects, channel bindings for HTTP, voice, messaging, MCP and A2A, revocation, privacy, security considerations and conformance.
- **A TypeScript SDK** (`@avowprotocol/sdk`) that creates and verifies all five objects, walks delegated grant chains, rejects replays and duplicate intents, checks receipt chains and checks signed MCP tool descriptions. It runs on Node.js 20+, Deno, Bun, Workers and browsers. See [add Avow to your AI agent in 10 minutes](/blog/add-avow-to-your-ai-agent-typescript/).
- **A CLI** (`avow`) for keys, signing and verification from the terminal.
- **Conformance test vectors** that any implementation can run.
- **An open-source registry** and the public [verify page](/verify/).

Version 0.2 adds signed tool descriptions against tool poisoning, a per-person contact limit, a `political` purpose code, and a stricter rule for delegation. [What's new in Avow 0.2](/blog/whats-new-in-avow-0-2/) covers each change.

## What Avow is not

- **It is not a guarantee that a caller is honest.** A valid signature proves who signed a statement, not that the statement is wise. A scammer can still choose not to use Avow. What changes is the default: once your bank or clinic verifies its calls, a call claiming to be from them without a code stands out.
- **It is not compliance in a box.** Avow makes the facts regulators ask about explicit and checkable: AI disclosure, on whose behalf, legal basis, hours, frequency, and what happened. Whether that satisfies a given law is for you and your lawyers.
- **It is not finished.** 0.2 is a draft. Breaking changes are expected before 1.0, and nobody should read this site as saying that any company, government or standards body has adopted it.

## Who is behind it

Avow was created by SharyX and is developed in the open. Changes go through public [Avow Proposals](/community/#proposals) with at least 14 days of comment. Before 1.0, we aim to have maintainers from at least three organisations. The protocol never requires a particular registry, vendor or cloud.

## What we would like from you

- **Read the spec and tell us where it breaks.** Open an issue, or propose a change through the proposal process.
- **Share a use case** from your country or industry. Debt collection, elections, healthcare and cross-border messaging all raise different questions.
- **Try the SDK** in an agent or an API. You learn the most from the first real integration.
- **Report security issues privately**, following the [security policy](/community/#security).

Short answers to common questions are on the [FAQ](/faq/). The code is on [GitHub](https://github.com/avowprotocol/avow).
