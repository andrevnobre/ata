"""The API providers, against a fake server on 127.0.0.1: request shape and answer parsing."""

import contextlib
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from helpers import ata  # noqa: F401  (sets up the sandboxed environment first)
import ata_llm as llm

ANSWERS = {
    "/v1/messages": {"content": [{"type": "text", "text": "from anthropic"}]},
    "/api/chat": {"message": {"content": "from ollama"}},
    "/chat/completions": {"choices": [{"message": {"content": "from openai"}}]},
}


class Fake(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.seen.append((self.path, self.headers, body))
        if body.get("model") == "broken":
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"boom")
            return
        data = json.dumps(ANSWERS[self.path]).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class Providers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Fake)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        Fake.seen.clear()

    @contextlib.contextmanager
    def using(self, provider, model="m", url=None):
        with mock.patch.multiple(llm, PROVIDER=provider, MODEL=model, BASE_URL=url or self.url), \
                mock.patch.dict("os.environ", {"ATA_LLM_API_KEY": "k"}):
            yield

    def test_anthropic(self):
        with self.using("anthropic"):
            self.assertEqual(llm.complete("hi", system="sys"), "from anthropic")
        path, headers, body = Fake.seen[0]
        self.assertEqual(path, "/v1/messages")
        self.assertEqual(headers["x-api-key"], "k")
        self.assertEqual(body["system"], "sys")
        self.assertEqual(body["messages"], [{"role": "user", "content": "hi"}])

    def test_openai_compatible(self):
        with self.using("openai"):
            self.assertEqual(llm.complete("hi", system="sys", json_mode=True), "from openai")
        path, headers, body = Fake.seen[0]
        self.assertEqual(path, "/chat/completions")
        self.assertEqual(headers["Authorization"], "Bearer k")
        self.assertEqual(body["messages"][0], {"role": "system", "content": "sys"})
        self.assertEqual(body["response_format"], {"type": "json_object"})

    def test_ollama(self):
        with self.using("ollama"):
            self.assertEqual(llm.chat([{"role": "user", "content": "hi"}], json_mode=True), "from ollama")
            self.assertTrue(llm.is_local())
        path, _, body = Fake.seen[0]
        self.assertEqual(path, "/api/chat")
        self.assertEqual(body["options"]["num_ctx"], llm.CONTEXT)
        self.assertEqual((body["format"], body["stream"]), ("json", False))

    def test_http_error(self):
        with self.using("openai", model="broken"), self.assertRaisesRegex(llm.LLMError, "HTTP 500 boom"):
            llm.complete("hi")

    def test_unreachable(self):
        with self.using("ollama", url="http://127.0.0.1:9"), self.assertRaises(llm.LLMError):
            llm.complete("hi")

    def test_problems(self):
        with mock.patch.multiple(llm, PROVIDER="nope"):
            self.assertIn("nope", llm.problem())
        with mock.patch.multiple(llm, PROVIDER="ollama", MODEL=""):
            self.assertIn("ATA_LLM_MODEL", llm.problem())
        with mock.patch.multiple(llm, PROVIDER="anthropic", MODEL="", BASE_URL=""), \
                mock.patch.object(llm, "api_key", return_value=""):
            self.assertIn("API key", llm.problem())
            self.assertRaises(llm.LLMError, llm.complete, "hi")

    def test_labels(self):
        with mock.patch.multiple(llm, PROVIDER="claude-code"):
            self.assertEqual(llm.label(), "Claude")
            self.assertTrue(llm.has_agent())
        with mock.patch.multiple(llm, PROVIDER="ollama", MODEL="qwen3", BASE_URL=""):
            self.assertEqual(llm.label(), "qwen3 (Ollama, local)")
            self.assertFalse(llm.has_agent())


if __name__ == "__main__":
    unittest.main()
