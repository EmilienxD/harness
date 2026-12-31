"""Restricted ACP client: no client-side files, terminals, auth or permission grants."""

from .worker_providers import ID, Refused


class Acp:
    """Track only correlated text from the active session/prompt; ignore progress for results."""

    def __init__(self, config, native, body, send):
        self.config, self.native, self.body, self.send = config, native, body, send
        self.pending, self.method = 0, None
        self.events, self.parts, self.done = 0, [], False
        self.loading = native is not None
        self.selections = [
            (category, config[key])
            for category, key in (("model", "model"), ("thought_level", "effort"))
            if config.get(key)
        ]
        self.applied = None

    def request(self, method, params):
        self.pending += 1
        self.method = method
        self.send(
            {"jsonrpc": "2.0", "id": self.pending, "method": method, "params": params}
        )

    def start(self):
        self.request("initialize", {"protocolVersion": 1, "clientCapabilities": {}})

    def select(self, opts):
        while self.selections:
            category, value = self.selections.pop(0)
            choices = [
                o
                for o in opts
                if o.get("type") == "select" and o.get("category") == category
            ]
            if len(choices) != 1 or not isinstance(choices[0].get("id"), str):
                raise Refused("agy_selection_unavailable")
            opt = choices[0]
            if opt.get("currentValue") == value:
                continue
            # Only model/reasoning selectors, never mode or permission controls.
            if not any(o.get("value") == value for o in opt.get("options", [])):
                raise Refused("agy_selection_unavailable")
            self.applied = (opt["id"], category, value)
            self.request(
                "session/set_config_option",
                {"sessionId": self.native, "configId": opt["id"], "value": value},
            )
            return
        self.request(
            "session/prompt",
            {"sessionId": self.native, "prompt": [{"type": "text", "text": self.body}]},
        )

    def observe(self, e):
        self.events += 1
        if not isinstance(e, dict) or e.get("jsonrpc") != "2.0":
            raise Refused("invalid_acp_stream")
        if "method" in e:
            if "id" in e:
                # The CLI must never turn a provider callback into a local tool,
                # permissions grant, login, file read/write, or terminal.
                raise Refused("acp_client_capability_denied")
            if e["method"] == "session/update" and self.method == "session/prompt":
                p = e.get("params", {})
                if p.get("sessionId") != self.native:
                    raise Refused("native_identity_mismatch")
                update = p.get("update", {})
                if update.get("sessionUpdate") == "agent_message_chunk":
                    c = update.get("content", {})
                    if c.get("type") != "text" or not isinstance(c.get("text"), str):
                        raise Refused("unsupported_acp_output")
                    self.parts.append(c["text"])
            return
        if e.get("id") != self.pending or self.done:
            raise Refused("invalid_acp_correlation")
        if "error" in e:
            raise Refused(
                "agy_resume_rejected" if self.loading else "agy_session_rejected"
            )
        r = e.get("result")
        if not isinstance(r, dict):
            raise Refused("invalid_acp_response")
        if self.method == "initialize":
            if r.get("protocolVersion") != 1 or not r.get("agentCapabilities", {}).get(
                "loadSession"
            ):
                raise Refused("agy_resume_capability_unavailable")
            p = {"cwd": self.config["root"], "mcpServers": []}
            if self.loading:
                p["sessionId"] = self.native
            self.request("session/load" if self.loading else "session/new", p)
        elif self.method in ("session/new", "session/load"):
            sid = r.get("sessionId", self.native if self.loading else None)
            if (
                not isinstance(sid, str)
                or not ID.fullmatch(sid)
                or (self.loading and sid != self.native)
            ):
                raise Refused("native_identity_mismatch")
            self.native = sid
            self.select(r.get("configOptions", []))
        elif self.method == "session/set_config_option":
            opts = r.get("configOptions", [])
            if not any(
                (o.get("id"), o.get("category"), o.get("currentValue")) == self.applied
                for o in opts
            ):
                raise Refused("agy_selection_not_confirmed")
            self.select(opts)
        elif self.method == "session/prompt":
            if r.get("stopReason") != "end_turn" or not "".join(self.parts).strip():
                raise Refused("agy_incomplete_turn")
            self.done = True
        else:
            raise Refused("invalid_acp_response")

    def finish(self, code, resume=False):
        if code != 0 or not self.done:
            raise Refused("agy_incomplete_turn")
        return self.native, "".join(self.parts)
