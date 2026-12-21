---
title: How to tell if an AI phone call is genuine (the 6-digit verify code)
seo_title: "Is an AI phone call genuine? Check the 6-digit code"
description: An AI agent using Avow says it is an AI, names who it works for and gives a 6-digit code you can check at avowprotocol.dev/v. Here is how to use it.
date: 2026-12-02
tags: verify codes, phone calls, safety, privacy
---
To check whether an AI phone call is genuine, listen for the agent to say it is an AI and who it works for, then type the 6-digit verify code it gives you at [avowprotocol.dev/v](/v/). The page shows who is calling, for whom, why, what the agent may do and which numbers it may call from. If there is no code, or the result does not match the call, hang up and call the organisation back on a number you already know.

This post explains what to listen for, what the result means, what a real result will never ask you, and where the limits are. The second half is for businesses that want to give their callers a code.

## What a verified AI call sounds like

Under Avow, an AI agent on a voice call MUST say at the start that it is an AI and who it works for ([§9.2 of the spec](/spec/#9-2-voice-calls-agent-human)). A typical opening sounds like this:

> "Hello, I'm Mira, an AI assistant calling for Northwind Clinic about the appointment you asked for. You can check this call at avowprotocol.dev/v with code 482 913."

Three things matter in that sentence:

1. **It says it is an AI.** In Avow this is not optional. Every Agent Card has an `ai` field, and it must be `true` for any agent that generates language.
2. **It names who it works for.** That is the *principal*: the clinic, bank or shop that the agent is acting for. The company that runs the AI software (the *operator*) may be a different organisation, and the result page shows both.
3. **It gives a short code.** Six digits, spoken slowly or sent in a follow-up message.

No code is not proof of a scam, since many organisations do not use Avow yet. It does mean you have nothing to check, so take the usual care.

## How to check the code

1. On your phone or computer, open [avowprotocol.dev/v](/v/). No app or account is needed.
2. Type the 6 digits. Spaces don't matter.
3. Read the result while you are still on the call, or after you hang up.

A verified result shows, in plain language:

| What you see | What it means |
|---|---|
| **Who** | The agent's name, that it is an AI, and the operator that runs it |
| **For** | The organisation the agent is acting for |
| **Why** | The declared purpose, such as an appointment you asked for or a delivery |
| **May** | What the agent is allowed to do on this contact, for example "request a booking, send a confirmation, no payments" |
| **Numbers** | The phone and WhatsApp numbers the agent is allowed to use |
| **Level** | How much the registry checked, from L0 to L3 |

The assurance levels are defined in [§4 of the spec](/spec/#4-identity-the-agent-card):

- **L0, self-asserted.** The signature is valid, but nobody checked the domain. Treat it as "someone made this claim".
- **L1, domain verified.** The signing key is published on the operator's own website domain.
- **L2, organisation verified.** The registry checked the organisation's legal identity documents.
- **L3, regulated.** The registry also checked a sector licence, for example for a bank, telecom or healthcare provider.

## Check the number, too

The result lists the numbers the agent may call from. If the call came from a number that is not on that list, the spec says to treat it as unverified ([§4](/spec/#4-identity-the-agent-card)). A scammer who overheard or invented a code cannot make their own number appear on someone else's signed card.

## What a real result never asks for

A genuine verify page only shows you information. It will never ask you for:

- a password, PIN or one-time passcode;
- card details or a payment;
- remote access to your phone or computer.

If a page that claims to be a verify page asks for any of these, close it. The same goes for a caller who asks you to "confirm" a code by reading one back from a text message: that is a common trick to take over accounts. The US Federal Trade Commission's [advice on phone scams](https://consumer.ftc.gov/articles/phone-scams) is a good general reference.

## No code, or the result doesn't match

If any of these happen, hang up and call the organisation on a number you already trust (from your card, a bill or their official website):

- the caller has no code, or refuses to give one;
- the code says "not found", "expired" or "revoked";
- the organisation, purpose or numbers on the result differ from what the caller said;
- the caller pressures you to act before you can check.

## Saying STOP

You can end the contact at any time. Say "STOP" on the call, or reply STOP to a WhatsApp or SMS message. Avow requires opt-out words to be honoured at once, and the agent records it as a signed receipt with the action `optout.record` ([§9.3](/spec/#9-3-messaging-whatsapp-sms-rcs-agent-human)). That receipt is evidence you asked, if the calls continue.

## What the code cannot do

It helps to be clear about the limits.

- **A scammer can simply not use Avow.** The protocol cannot force anyone to sign their calls. What it changes is the default. Once your bank or clinic verifies its calls, a call that claims to be from them *without* a code stands out. The spec says that a party which has seen Avow from an operator SHOULD treat later contact without it as unverified ([§13](/spec/#13-security-considerations)).
- **It does not replace network caller ID.** Phone networks have their own systems against number spoofing, such as STIR/SHAKEN in the US and Canada. Avow works at the application level above them: it says who the AI is, why it calls and what it may do. The two work best together.
- **A valid result describes a declaration.** It tells you what the operator signed and what the registry checked. It does not judge whether the offer on the call is a good deal.

Regulators are watching AI voices too: in 2024 the US FCC [ruled that AI-generated voices in robocalls](https://www.fcc.gov/document/fcc-makes-ai-generated-voices-robocalls-illegal) fall under existing robocall rules.

## Privacy: what the registry keeps

Checking a code does not require you to give your number, name or email. On the operator's side, Avow is designed to keep as little personal data as possible ([§12](/spec/#12-privacy)):

- the registry stores the called person's number only as a **salted hash**, never the raw number, and a verify page never shows your full number;
- intents are kept only as long as needed for verification, with 90 days as the recommended maximum;
- recordings and transcripts never go into Avow objects; receipts reference them by hash only.

## For businesses: how a code is issued

If you run AI agents that call or message people, the flow looks like this:

1. Your operator signs an **Agent Card** for the agent, listing every number it uses, and registers it with a registry.
2. Before each call, the agent signs an **Intent**: who it is calling, for whom, why and on what legal basis. See [how intents work](/how-it-works/#intent).
3. The agent sends the intent to the registry with `POST /api/v1/intents`. The registry checks the signature against the agent's registered card and returns a `code`, a `verify_url` and an `expires_at` time.
4. The code is valid while the intent is valid. Codes are random 6-digit numbers, unique while they are valid, and the registry rate-limits lookups so they cannot be guessed at scale.
5. The agent says the code at the start of the call, or includes the `verify_url` in the first message on WhatsApp or SMS.
6. Every action during the call (a confirmation sent, a callback booked, an opt-out recorded) becomes a signed **Receipt**.

The registry is open source and anyone can run one. You never need a registry to verify a signature, because keys live on the operator's own domain, but you need one to issue short codes that people can type. The [developer guide](/developers/) shows the code, and [the five questions every AI agent should answer](/blog/five-questions-every-ai-agent-should-answer/) explains each object in more depth.

## The short version

Listen for "I'm an AI" and who it is calling for. Type the code at [avowprotocol.dev/v](/v/). Check that the organisation, purpose and number match. Never hand over passwords, codes or payments because of a call. If anything is off, hang up and call back on a number you already know.
