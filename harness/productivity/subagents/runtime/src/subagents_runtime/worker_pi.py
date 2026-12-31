"""Verify native resource discovery and selection in the very Pi process receiving the turn."""

from .worker_providers import Refused, Stream


class PiRpc(Stream):
    def __init__(self, config, expected, native, body, send):
        super().__init__("pi", expected)
        self.config, self.resume, self.body, self.send = (
            config,
            bool(native),
            body,
            send,
        )
        self.pending = None
        self.accepted = False
        self.prompt_sent = False

    def request(self, name, **params):
        self.pending = name
        self.send({"type": name, "id": "worker-" + name, **params})

    def start(self):
        self.request("get_state")

    def prompt(self):
        self.prompt_sent = True
        prefix = (
            "/skill:" + self.config["skill"] + " "
            if self.config.get("skill") and not self.resume
            else "Delegated input:\n"
        )
        self.request("prompt", message=prefix + self.body)

    def observe(self, e):
        if not isinstance(e, dict):
            raise Refused("invalid_stream")
        if e.get("type") == "response":
            self.events += 1
            if (
                not self.pending
                or e.get("id") != "worker-" + self.pending
                or e.get("command") != self.pending
                or e.get("success") is not True
            ):
                raise Refused("pi_command_rejected")
            name, self.pending = self.pending, None
            data = e.get("data") or {}
            if name == "get_state":
                self.identify(data.get("sessionId"))
                model = data.get("model") or {}
                actual = model.get("id")
                if not actual or (
                    self.config["model"]
                    and self.config["model"]
                    not in (actual, str(model.get("provider")) + "/" + actual)
                ):
                    raise Refused("model_selection_not_confirmed")
                self.selected = (model.get("provider"), actual)
                if self.config["model"]:
                    self.request("get_available_models")
                else:
                    self.select_skill()
            elif name == "get_available_models":
                if not any(
                    (m.get("provider"), m.get("id")) == self.selected
                    for m in data.get("models", [])
                ):
                    raise Refused("model_not_available")
                self.select_skill()
            elif name == "get_commands":
                selected = [
                    c
                    for c in data.get("commands", [])
                    if c.get("name") == "skill:" + self.config["skill"]
                    and c.get("source") == "skill"
                ]
                if len(selected) != 1:
                    raise Refused("requested_skill_unavailable")
                self.prompt()
            elif name == "prompt":
                if data.get("disposition") not in ("started", "queued"):
                    raise Refused("pi_command_not_started")
                self.accepted = True
        elif e.get("type") == "extension_ui_request":
            raise Refused("provider_requires_interaction")
        elif self.prompt_sent:
            super().observe(e)

    def select_skill(self):
        if self.config.get("skill"):
            self.request("get_commands")
        else:
            self.prompt()

    def finish(self, code, resume=False):
        if not self.accepted:
            raise Refused("pi_prompt_not_accepted")
        return super().finish(code, resume)
