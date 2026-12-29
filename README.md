# Avow

**Every AI agent should declare who it is, why it is contacting you and what it may do, and leave a receipt.**

Avow is an open, practical trust layer for AI agents, machines and the people they talk to. On every call, message and API request, the other side can check:

| | Pillar | Avow object |
|---|---|---|
| 🪪 | **Identity**: who is acting, and who stands behind it | Agent Card |
| 🎯 | **Intent**: why this contact happens, for whom, on what basis | Intent |
| 🔑 | **Permission**: what it may do, and within which limits | Grant |
| 🛡️ | **Security**: no forgery, tampering or replay | Envelope |
| 🧾 | **Accountability**: what actually happened, provably | Receipt |

It works in four directions: **agent ↔ agent**, **machine → agent**, **human ↔ agent** and **machine ↔ machine**. It works on the channels people really use (phone calls, WhatsApp, SMS, web chat) as well as APIs.

Avow is **not another walled standard**. It binds to what exists: MCP and A2A, the AP2 and FIDO agentic mandates, the IETF agent-identity drafts, HTTP Message Signatures, and verified calling (GSMA OVC, VVP, STIR/SHAKEN).

> **Status: draft 0.2.** The spec and code may change before 1.0. Feedback is very welcome. See [what changed from 0.1](spec/avow-core-0.2.md#changes-from-01).

## What's here

| Path | What |
|---|---|
| [`spec/avow-core-0.2.md`](spec/avow-core-0.2.md) | The specification (draft 0.2; [0.1](spec/avow-core-0.1.md) is kept for reference) |
| [`packages/sdk`](packages/sdk) | `@avowprotocol/sdk`: TypeScript SDK (Node and browsers) |
| [`packages/cli`](packages/cli) | `avow` command-line tool |
| [`packages/mcp`](packages/mcp) | `@avowprotocol/mcp`: MCP server so any AI assistant can verify agents, calls, permissions and tools |
| [`packages/python`](packages/python) | `avowprotocol` on PyPI: Python SDK, the action guard for agents that use browsers, apps and files, LangChain and browser-use connectors, and **Avow Monitor** |
| [`skills/avow-verify`](skills/avow-verify) | Agent Skill: how an assistant should check an AI caller or agent with Avow |
| [`conformance/`](conformance) | Test vectors any implementation can run |
| [`apps/registry`](apps/registry) | Open-source registry and verify service: agent lookup, verify codes, revocations |
| [`apps/website`](apps/website) | avowprotocol.dev: docs, use cases and the public verify page |

## Quick look

```ts
import { generateKeyPair, createIntent, createEnvelope, checkAction } from '@avowprotocol/sdk';

const { privateJwk, kid } = await generateKeyPair();
const signer = { privateJwk, kid, iss: 'avow:example.com:agent:frontdesk' };

const intent = await createIntent({
  to: { type: 'tel', value: '+447700900123' },
  purpose: 'appointment',
  purpose_text: 'Confirming your dental appointment on Friday.',
  on_behalf_of: 'avow:example-clinic.com:org:clinic',
  basis: 'contract',
  ref: 'appt-4411',
  exp: Math.floor(Date.now() / 1000) + 3600,
}, signer);
```

See the [developer guide](https://avowprotocol.dev/developers) for the full flow.

### Python: guard an agent and watch it in Avow Monitor

```sh
pip install avowprotocol                  # import name: avow
pip install "avowprotocol[langchain]"     # or [browser-use], [playwright]
```

The action guard checks every action against the agent's grant (scopes, limits, hours, amounts),
asks a person when the grant says so, and writes a signed receipt for each action.
**Avow Monitor** is a self-hosted dashboard for all your guarded agents: activity, alerts by email,
and a **Stop** button per agent. Stop always wins, even over an approval given later.

```sh
avow-monitor --trust trust.json           # dashboard on http://127.0.0.1:8790
```

Details and examples: [packages/python/README.md](packages/python/README.md).

Building or testing on your own machine (macOS, Linux or Windows): [docs/development.md](docs/development.md).

## Get involved
- Read the [spec](spec/avow-core-0.2.md) and open issues.
- Share a **use case** from your country or industry (label `use-case`).
- Propose changes through [Avow Proposals](GOVERNANCE.md).
- Report security issues privately: see [SECURITY.md](SECURITY.md).

## License
Apache-2.0. Created by [SharyX](https://sharyx.com), developed in the open with the community.
