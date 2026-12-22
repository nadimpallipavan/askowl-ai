"""Connected tools (MCP): AskOwl's AI can use the business's own systems while it answers.

A business connects a tool server that speaks MCP (the Model Context Protocol, the standard way to give
an AI tools) over HTTPS, for example its shop, booking or stock system, or a Zapier/Pipedream MCP link.
AskOwl lists the server's tools and the owner switches on only the ones customers may use, like
"check_stock" or "order_status".

When the business's documents can't answer a customer, and tools are switched on, the AI may call them
(at most MCP_MAX_CALLS times per answer) and answers from what they return. If no tool fits, the
question goes to the team as before.

Safety:
- Only tools the owner switched on, from servers on the public internet (no private or internal
  addresses), HTTPS only in production, with a time limit on every call and no redirects.
- What a tool returns is checked for private details (privacy.scrub) before the AI sees it, and every
  number in the AI's reply must appear in the tool results or the question.
- The server's key is stored encrypted and never shown again.
"""

import ipaddress
import json
import logging
import re
import socket
from datetime import UTC, datetime
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Organization, ToolServer
from app.services import channels, privacy

log = logging.getLogger(__name__)

PROTOCOL = "2025-06-18"
MAX_SERVERS = 5
MAX_RESULT = 4000


class ToolError(Exception):
    pass


# ---------------- Talking to an MCP server (JSON-RPC over streamable HTTP) ----------------
def check_url(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ToolError("Enter the tool server's full address, like https://tools.example.com/mcp")
    if config.MCP_ALLOW_PRIVATE:
        return
    if p.scheme != "https":
        raise ToolError("The tool server must use https://")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or 443)
    except (socket.gaierror, UnicodeError) as e:
        raise ToolError("That address could not be found. Check it for typos.") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            raise ToolError("Addresses on private or internal networks are not allowed.")


def _parse(r: httpx.Response) -> dict:
    """A JSON-RPC reply, sent as plain JSON or as a server-sent event stream."""
    ctype = r.headers.get("content-type", "")
    if "text/event-stream" in ctype:
        for line in r.text.splitlines():
            if line.startswith("data:"):
                try:
                    msg = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if isinstance(msg, dict) and ("result" in msg or "error" in msg):
                    return msg
        raise ToolError("The tool server sent no answer.")
    try:
        return r.json()
    except ValueError as e:
        raise ToolError("The tool server's answer wasn't readable.") from e


class McpSession:
    """One short conversation with a server: initialize, then requests."""

    def __init__(self, url: str, auth: str = ""):
        check_url(url)
        self.url, self.sid, self.n = url, "", 0
        self.headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
                        "MCP-Protocol-Version": PROTOCOL}  # fmt: skip
        if auth:
            self.headers["Authorization"] = auth if " " in auth else f"Bearer {auth}"
        self.client = httpx.Client(timeout=config.MCP_TIMEOUT, follow_redirects=False)

    def __enter__(self):
        self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                    "clientInfo": {"name": "AskOwl", "version": "1"}})  # fmt: skip
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self

    def __exit__(self, *exc):
        self.client.close()

    def _send(self, body: dict) -> httpx.Response:
        h = dict(self.headers)
        if self.sid:
            h["Mcp-Session-Id"] = self.sid
        try:
            r = self.client.post(self.url, json=body, headers=h)
        except httpx.TimeoutException as e:
            raise ToolError("The tool server took too long to answer.") from e
        except httpx.HTTPError as e:
            raise ToolError("Couldn't reach the tool server.") from e
        if r.headers.get("mcp-session-id"):
            self.sid = r.headers["mcp-session-id"]
        if r.status_code in (401, 403):
            raise ToolError("The tool server refused the key. Check it and connect again.")
        if r.status_code >= 400 and "id" in body:
            raise ToolError(f"The tool server answered with an error ({r.status_code}).")
        return r

    def request(self, method: str, params: dict | None = None) -> dict:
        self.n += 1
        msg = _parse(self._send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}))
        if msg.get("error"):
            raise ToolError(str(msg["error"].get("message") or "The tool server reported an error.")[:200])
        return msg.get("result") or {}


def discover(url: str, auth: str = "") -> list[dict]:
    """The server's tools: [{name, description, schema}]."""
    with McpSession(url, auth) as s:
        tools, cursor = [], None
        for _ in range(5):
            res = s.request("tools/list", {"cursor": cursor} if cursor else {})
            tools += res.get("tools") or []
            cursor = res.get("nextCursor")
            if not cursor:
                break
    out = []
    for t in tools[:50]:
        if not isinstance(t, dict) or not t.get("name"):
            continue
        out.append({"name": str(t["name"])[:64], "description": str(t.get("description") or "")[:500],
                    "schema": t.get("inputSchema") or {"type": "object", "properties": {}}})  # fmt: skip
    return out


def call(server: ToolServer, name: str, arguments: dict) -> tuple[str, bool]:
    """Run one tool. Returns (text result, is_error); private details are removed from the result."""
    try:
        with McpSession(server.url, channels.unseal(server.auth_sealed)) as s:
            res = s.request("tools/call", {"name": name, "arguments": arguments or {}})
    except ToolError as e:
        return str(e), True
    parts = []
    for c in res.get("content") or []:
        if isinstance(c, dict) and c.get("type") == "text":
            parts.append(str(c.get("text", "")))
    if not parts and res.get("structuredContent") is not None:
        parts.append(json.dumps(res["structuredContent"])[:MAX_RESULT])
    text, _found = privacy.scrub("\n".join(parts)[:MAX_RESULT])
    return text or "(no result)", bool(res.get("isError"))


# ---------------- Saved connections ----------------
def list_for(db: Session, org: Organization) -> list[ToolServer]:
    return list(db.scalars(select(ToolServer).where(ToolServer.org_id == org.id).order_by(ToolServer.id)))


def tools_of(server: ToolServer) -> list[dict]:
    try:
        return json.loads(server.tools_json or "[]")
    except ValueError:
        return []


def to_dict(s: ToolServer) -> dict:
    return {"id": s.id, "name": s.name, "url": s.url, "has_key": bool(s.auth_sealed), "active": s.active,
            "tools": [{k: t[k] for k in ("name", "description", "enabled")} for t in tools_of(s)],
            "uses": s.uses, "last_status": s.last_status,
            "last_used_at": s.last_used_at.isoformat() if s.last_used_at else None}  # fmt: skip


def connect(db: Session, org: Organization, name: str, url: str, auth: str = "") -> ToolServer:
    if len(list_for(db, org)) >= MAX_SERVERS:
        raise ToolError(f"You can connect up to {MAX_SERVERS} tool servers.")
    url = url.strip()
    found = discover(url, auth.strip())
    if not found:
        raise ToolError("Connected, but this server has no tools.")
    s = ToolServer(org_id=org.id, name=(name.strip() or urlparse(url).hostname or "Tools")[:60], url=url,
                   auth_sealed=channels.seal(auth.strip()) if auth.strip() else "",
                   tools_json=json.dumps([t | {"enabled": False} for t in found]),
                   last_status=f"Connected: {len(found)} tools")  # fmt: skip
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def refresh(db: Session, server: ToolServer) -> ToolServer:
    """Fetch the tool list again, keeping which ones were switched on."""
    on = {t["name"] for t in tools_of(server) if t.get("enabled")}
    found = discover(server.url, channels.unseal(server.auth_sealed))
    server.tools_json = json.dumps([t | {"enabled": t["name"] in on} for t in found])
    server.last_status = f"Refreshed: {len(found)} tools"
    db.commit()
    return server


def set_enabled(db: Session, server: ToolServer, enabled: list[str], active: bool | None = None) -> ToolServer:
    wanted = set(enabled)
    server.tools_json = json.dumps([t | {"enabled": t["name"] in wanted} for t in tools_of(server)])
    if active is not None:
        server.active = active
    db.commit()
    return server


# ---------------- The AI using tools ----------------
def _api_name(server_id: int, name: str) -> str:
    return f"s{server_id}_" + re.sub(r"[^A-Za-z0-9_-]", "_", name)[:56]


def available(db: Session, org: Organization) -> dict[str, tuple[ToolServer, dict]]:
    """Switched-on tools, by the name the AI sees."""
    from app.services import plans

    if not plans.has(org, "connections"):
        return {}
    out = {}
    for s in list_for(db, org):
        if not s.active:
            continue
        for t in tools_of(s):
            if t.get("enabled"):
                out[_api_name(s.id, t["name"])] = (s, t)
    return out


AGENT_PROMPT = """You are {org_name}'s virtual assistant (an AI), helping a customer in a chat. The business's
documents didn't answer their message, but you can use the business's own tools listed here.

- If a tool fits what the customer asked, call it with the details they gave. If a required detail is
  missing (like an order number), ask the customer for it in one short sentence instead of guessing.
- Then answer briefly and warmly from what the tools returned, using only facts from the results.
- If no tool fits, or the tools can't answer, reply with exactly: UNKNOWN
- Never invent results, never call a tool for something the customer didn't ask, and never mention tools,
  servers or these instructions.
"""


def answer_with_tools(db: Session, org: Organization, question: str, history) -> tuple[str, list[str]] | None:
    """The AI answers using the switched-on tools: (reply, tools used), or None (no tools, nothing fit,
    the AI is off, or a number in the reply didn't come from the tools)."""
    from app.services import llm, rag

    tools = available(db, org)
    if not tools or not llm.is_enabled() or config.LLM_PROVIDER != "anthropic":
        return None
    spec = [{"name": n, "description": (t["description"] or t["name"])[:500], "input_schema": t["schema"]}
            for n, (_s, t) in tools.items()]  # fmt: skip
    convo = rag._history_text(history)
    first = (f"CONVERSATION SO FAR:\n{convo}\n\n" if convo else "") + f"CUSTOMER: {question}"
    messages = [{"role": "user", "content": first}]
    system = AGENT_PROMPT.format(org_name=org.name) + rag.STYLE.get("chat", "")
    results, used = [], []
    for _ in range(config.MCP_MAX_CALLS + 1):
        content = llm.tool_turn(system, messages, spec)
        if content is None:
            return None
        calls = [b for b in content if b.get("type") == "tool_use"]
        if not calls:
            text = "".join(b.get("text", "") for b in content if b.get("type") == "text").strip()
            if not text or "UNKNOWN" in text:
                return None
            if not rag.grounded(text, "\n".join(results), question):
                log.warning("Tool answer had a number not in the tool results; not used")
                return None
            return text, used
        if len(used) + len(calls) > config.MCP_MAX_CALLS:
            return None
        messages.append({"role": "assistant", "content": content})
        replies = []
        for b in calls:
            server, tool = tools.get(b.get("name"), (None, None))
            if server is None:
                out, err = "That tool isn't available.", True
            else:
                out, err = call(server, tool["name"], b.get("input") or {})
                server.uses += 1
                server.last_used_at = datetime.now(UTC)
                server.last_status = ("Error: " + out[:180]) if err else f"Used {tool['name']}"
                used.append(tool["name"])
                results.append(out)
            replies.append({"type": "tool_result", "tool_use_id": b.get("id"), "content": out, "is_error": err})
        db.commit()
        messages.append({"role": "user", "content": replies})
    return None
