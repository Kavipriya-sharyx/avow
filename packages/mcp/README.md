# Avow MCP server

Lets any MCP-capable AI assistant (Claude, Cursor, VS Code, Windsurf, Cline and others) check whether an AI agent, a call, a permission or a tool is genuine, using the open [Avow](https://avowprotocol.dev) trust protocol.

It is **read-only**: it holds no keys and cannot sign or send anything. It verifies signatures against each issuer's published keys (`https://<domain>/.well-known/avow/jwks.json`) and asks the public Avow registry about verify codes.

## Tools

| Tool | What it answers |
|---|---|
| `avow_lookup_code` | "An AI called me and gave me code 633 920. Is it real? Who is behind it?" |
| `avow_find_agent` | Which agents has a domain registered? Does this phone number belong to a registered agent? |
| `avow_verify` | Is this Avow object (Card, Intent, Grant, Envelope, Receipt) validly signed, unexpired and not revoked? |
| `avow_check_action` | Full receiver check of an agent request: identity, on whose behalf, permission, limits, untampered body |
| `avow_verify_grant_chain` | What is this agent really allowed to do, after every delegation step? |
| `avow_verify_receipts` | Is this audit trail complete and unaltered? |
| `avow_check_tool` | Is this MCP tool exactly what the operator signed? (stops tool poisoning) |
| `avow_tool_hash` | Hash a tool description for an operator's Agent Card |
| `avow_decode` | Show an object's contents without trusting it |

## Install

Needs Node.js 20 or newer.

**Claude Code**

```sh
claude mcp add avow -- npx -y @avowprotocol/mcp
```

**Claude Desktop, Cursor, Windsurf, Cline** (add to the MCP config file)

```json
{
  "mcpServers": {
    "avow": {
      "command": "npx",
      "args": ["-y", "@avowprotocol/mcp"]
    }
  }
}
```

**VS Code** (`.vscode/mcp.json`)

```json
{
  "servers": {
    "avow": { "type": "stdio", "command": "npx", "args": ["-y", "@avowprotocol/mcp"] }
  }
}
```

## Try it

Ask your assistant:

> An AI agent called me and gave me the code 000000. Is it genuine?

000000 is the public registry's permanent demo code: it always answers with the fictional "Mira (demo)" agent of "Northwind Clinic (demo)", marked `"demo": true`. Real codes are random and expire with their intent (usually within an hour).

## Settings

| Environment variable | Default | Meaning |
|---|---|---|
| `AVOW_REGISTRY_URL` | `https://avowprotocol.dev` | Registry used for verify codes and agent search |

## Use as a library

```ts
import { createAvowMcpServer } from '@avowprotocol/mcp';
const server = createAvowMcpServer({ registryUrl: 'https://registry.example' });
```

## License

Apache-2.0. Part of the [Avow protocol](https://github.com/avowprotocol/avow).
