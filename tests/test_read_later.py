import shlex
import sys
import unittest
from unittest import mock

from test_webui import load


class ReadLaterActionsTest(unittest.TestCase):
    def test_webui_action_opens_web_ui_and_list_action_only_reports_items(self):
        module = load("read_later")
        self.assertIn(
            'config.bind(",rw", "spawn --userscript read_later webui")',
            module.__doc__,
        )
        self.assertIn(
            'config.bind(",rl", "spawn --userscript read_later list")',
            module.__doc__,
        )

        items = [
            {"url": "https://one.example", "title": "First"},
            {"url": "https://two.example", "title": ""},
        ]
        with (
            mock.patch.object(sys, "argv", ["read_later", "list"]),
            mock.patch.object(module, "load", return_value=items),
            mock.patch.object(module, "send") as send,
        ):
            module.main()
        sent = [call.args[0] for call in send.call_args_list]
        self.assertEqual(2, len(sent))
        self.assertTrue(all(cmd.startswith("message-info ") for cmd in sent))
        self.assertFalse(any(cmd.startswith("open ") for cmd in sent))

        with (
            mock.patch.object(sys, "argv", ["read_later", "webui", "--port", "18765"]),
            mock.patch.object(module, "port_open", return_value=True),
            mock.patch.object(module, "server_fresh", return_value=True),
            mock.patch.object(module, "send") as send,
        ):
            module.main()
        send.assert_called_once_with("open -t " + shlex.quote(module.base_url(18765)))

    def test_list_action_reports_empty_queue(self):
        module = load("read_later")
        with (
            mock.patch.object(sys, "argv", ["read_later", "list"]),
            mock.patch.object(module, "load", return_value=[]),
            mock.patch.object(module, "send") as send,
        ):
            module.main()
        send.assert_called_once()
        self.assertIn("message-info", send.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
