from app.modules.ai import service


class FakeAIService:
    def __init__(self, respond):
        self.respond = respond

    def complete(self, messages, output, *, schema=None):
        raw = self.respond(messages, output.model_json_schema() if schema is None else schema)
        return service.parse_output(raw, output)


def use_fake_ai(monkeypatch, respond):
    monkeypatch.setattr(service, "ai", FakeAIService(respond))
