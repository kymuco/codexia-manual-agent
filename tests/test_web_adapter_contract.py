from __future__ import annotations

import importlib.metadata
import importlib.util
import inspect
import json
import unittest


_EXPECTED_ADAPTER_VERSION = "0.4.2"
_EXPECTED_ADAPTER_COMMIT = "a99e6df6317651649e6b3cad601c6ea4ec8604f6"


@unittest.skipUnless(
    importlib.util.find_spec("chatgpt_web_adapter") is not None,
    "chatgpt-web-adapter optional dependency is not installed",
)
class WebAdapterContractTests(unittest.TestCase):
    def test_exact_source_revision_is_installed(self) -> None:
        distribution = importlib.metadata.distribution("chatgpt-web-adapter")
        self.assertEqual(distribution.version, _EXPECTED_ADAPTER_VERSION)

        direct_url_text = distribution.read_text("direct_url.json")
        self.assertIsNotNone(
            direct_url_text,
            "CWA must be installed from the exact VCS source dependency",
        )
        direct_url = json.loads(direct_url_text)
        vcs_info = direct_url.get("vcs_info") or {}
        self.assertEqual(vcs_info.get("vcs"), "git")
        self.assertEqual(vcs_info.get("commit_id"), _EXPECTED_ADAPTER_COMMIT)
        requested = vcs_info.get("requested_revision")
        if requested is not None:
            self.assertEqual(requested, _EXPECTED_ADAPTER_COMMIT)

    def test_product_runtime_primary_surface_is_available(self) -> None:
        from chatgpt_web_adapter import ChatGPTProductRuntime, assemble_product_runtime

        self.assertTrue(callable(assemble_product_runtime))
        assembly = inspect.signature(assemble_product_runtime).parameters
        self.assertIn("transport", assembly)
        self.assertIn("auth_file", assembly)
        self.assertIn("client_timeout", assembly)

        observed_send = inspect.signature(
            ChatGPTProductRuntime.send_text_observed
        ).parameters
        self.assertIn("text", observed_send)
        self.assertIn("conversation", observed_send)
        self.assertIn("timeout", observed_send)
        self.assertIn("model_profile", observed_send)

        self.assertTrue(callable(ChatGPTProductRuntime.get_messages))
        self.assertTrue(callable(ChatGPTProductRuntime.attach_conversation))
        self.assertTrue(callable(ChatGPTProductRuntime.health))

    def test_canonical_message_identity_surface_is_available(self) -> None:
        from chatgpt_web_adapter import ChatMessage

        message = ChatMessage(
            node_id="node",
            message_id="message",
            role="assistant",
            text="ok",
        )
        self.assertEqual(message.node_id, "node")
        self.assertEqual(message.message_id, "message")
        self.assertEqual(message.role, "assistant")
        self.assertEqual(message.text, "ok")

    def test_direct_http_surface_and_stalled_stream_recovery_are_available(self) -> None:
        from chatgpt_web_adapter import BrowserlessHTTPClient

        parameters = inspect.signature(BrowserlessHTTPClient.send).parameters
        for parameter in ("prompt", "conversation", "on_token", "on_event",
                          "on_dispatch_identity", "verify_final_text",
                          "reconcile_stalled_stream"):
            self.assertIn(parameter, parameters)
        self.assertTrue(callable(BrowserlessHTTPClient.get_status))
        self.assertTrue(callable(BrowserlessHTTPClient.get_messages))
        self.assertTrue(callable(BrowserlessHTTPClient._start_stalled_stream_reconciler))

    def test_legacy_product_assembly_default_remains_browser_owned(self) -> None:
        from chatgpt_web_adapter import assemble_product_runtime

        transport = inspect.signature(assemble_product_runtime).parameters["transport"]
        self.assertEqual(transport.default, "browser-owned")


if __name__ == "__main__":
    unittest.main()
