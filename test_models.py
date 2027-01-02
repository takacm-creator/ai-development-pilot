"""Exercise models.ask against a stand-in Hermes command. Nothing is paid."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import models

FAKE = """import json, sys, time
from pathlib import Path
here = Path(__file__).parent
args = sys.argv[1:]
with open(here / "calls", "a") as calls:
    calls.write(json.dumps(args) + "\\n")
plan = json.loads((here / "plan").read_text())
step = plan.pop(0) if len(plan) > 1 else plan[0]
(here / "plan").write_text(json.dumps(plan))
time.sleep(step.get("sleep", 0))
report = {
    "completed": True, "failed": False, "provider": "openrouter",
    "model": args[args.index("-m") + 1],
    "total_including_auxiliary": {"estimated_cost_usd": 0.0012341},
} | step.get("report", {})
if not step.get("silent"):
    Path(args[args.index("--usage-file") + 1]).write_text(json.dumps(report))
print(step.get("text", '{"ok": true}'))
sys.exit(step.get("exit", 0))
"""

# What Hermes reports when the provider refuses the first call of a question.
BUSY = {
    "completed": False,
    "failed": True,
    "failure": "HTTP 429: Provider returned error",
    "input_tokens": 0,
    "output_tokens": 0,
    "total_including_auxiliary": {"estimated_cost_usd": None},
}


class AskTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "hermes.py").write_text(FAKE, encoding="utf-8")
        fake = patch.object(
            models, "HERMES", [sys.executable, str(self.dir / "hermes.py")]
        )
        fake.start()
        self.addCleanup(fake.stop)
        self.purse = models.Purse(self.dir / "purse", 4 * models.RESERVE)

    def ask(self, *plan):
        (self.dir / "plan").write_text(json.dumps(plan))
        return models.ask("lab/model", "question", self.purse, "10:qa")

    def waits(self, sleep):
        """Only our own waits. Python itself sleeps for moments while a program ends."""
        return [c.args[0] for c in sleep.call_args_list if c.args[0] >= 1]

    def fails(self, cost, spent, *plan):
        with self.assertRaises(models.ModelError) as caught:
            self.ask(*plan)
        self.assertEqual(caught.exception.cost, cost)
        self.assertEqual(self.purse.spent(), spent)

    def test_reply_and_rounded_up_cost(self):
        for text in ('{"a": 1}', '```json\n{"a": 1}\n```', '```\n{"a": 1}\n```'):
            self.assertEqual(self.ask({"text": text}).data, {"a": 1})
        self.assertEqual(self.purse.spent(), 3 * 1235)

    def test_command_has_no_useful_tools(self):
        self.ask({})
        args = json.loads((self.dir / "calls").read_text())
        self.assertEqual(
            args[:-1],
            ["-z", "question", "--provider", "openrouter", "-m", "lab/model"]
            + ["-t", "todo", "--ignore-rules", "--usage-file"],
        )

    def test_picture_must_be_seen_by_the_model_itself(self):
        def look(*plan):
            (self.dir / "plan").write_text(json.dumps(plan))
            picture = self.dir / "look.jpg"
            return models.ask("lab/model", "question", self.purse, "5:look", picture)

        seen = {"report": {"api_calls": 2, "auxiliary": {"by_task": {"title": {}}}}}
        self.assertEqual(look(seen).data, {"ok": True})
        args = json.loads((self.dir / "calls").read_text())
        self.assertEqual(args[args.index("-t") + 1], "vision")
        blind = {"report": {"api_calls": 1}}
        helped = {"report": {"api_calls": 3, "auxiliary": {"by_task": {"vision": {}}}}}
        reply = look(blind, seen)
        self.assertEqual((reply.data, reply.cost), ({"ok": True}, 2470))
        for step in (blind, helped, {}):
            with self.subTest(step), self.assertRaises(models.ModelError) as caught:
                look(step)
            self.assertEqual(caught.exception.cost, 2470)

    def test_one_retry_for_text_and_both_are_charged(self):
        reply = self.ask({"text": "Sure!"}, {})
        self.assertEqual((reply.data, reply.cost), ({"ok": True}, 2470))
        self.fails(2470, 4940, {"text": "[1]"})
        self.assertEqual(len((self.dir / "calls").read_text().splitlines()), 4)

    def test_no_retry_for_text_after_the_deadline(self):
        (self.dir / "plan").write_text(json.dumps([{"text": "Sure!"}, {}]))
        with self.assertRaises(models.ModelError) as caught:
            until = models.time.time()
            models.ask("lab/model", "question", self.purse, "10:qa", until=until)
        self.assertEqual(caught.exception.cost, 1235)
        self.assertEqual(self.purse.spent(), 1235)

    def test_retry_only_if_it_still_fits(self):
        room = []

        def fits(cost):
            room.append(cost)
            return False

        (self.dir / "plan").write_text(json.dumps([{"text": "Sure!"}, {}]))
        with self.assertRaises(models.ModelError) as caught:
            models.ask("lab/model", "question", self.purse, "10:qa", fits=fits)
        self.assertEqual((caught.exception.cost, room), (1235, [1235]))
        self.assertEqual(self.purse.spent(), 1235)

    def test_expensive_model_reserves_more(self):
        (self.dir / "plan").write_text(json.dumps([{"silent": True}]))
        with self.assertRaises(models.ModelError):
            models.ask("lab/model", "question", self.purse, "10:qa", reserve=250_000)
        self.assertEqual(self.purse.spent(), 250_000)

    def test_untrusted_report_keeps_the_reservation(self):
        bad = [{"silent": True}]
        for value in (None, 0, -1, "1", True):
            total = {"estimated_cost_usd": value}
            bad.append({"report": {"total_including_auxiliary": total}})
        for count, step in enumerate(bad[:4], 1):
            self.fails(None, count * models.RESERVE, step)

    def test_boolean_and_text_costs_are_rejected(self):
        for count, value in enumerate(("1", True), 1):
            total = {"estimated_cost_usd": value}
            step = {"report": {"total_including_auxiliary": total}}
            self.fails(None, count * models.RESERVE, step)

    def test_another_model_or_failed_run_is_charged_but_unusable(self):
        for count, step in enumerate(
            (
                {"report": {"model": "other"}},
                {"report": {"provider": "other"}},
                {"report": {"completed": False}},
                {"report": {"failed": True}},
                {"exit": 3},
            ),
            1,
        ):
            self.fails(1235, count * 1235, step)

    def test_busy_provider_is_asked_again_later_and_costs_nothing(self):
        busy = {"report": BUSY, "exit": 2}
        with patch.object(models.time, "sleep") as sleep:
            reply = self.ask(busy, busy, {})
        self.assertEqual((reply.data, reply.cost), ({"ok": True}, 1235))
        self.assertEqual(self.purse.spent(), 1235)
        self.assertEqual(self.waits(sleep), [30, 60])

    def test_provider_that_stays_busy_ends_the_question_for_free(self):
        with patch.object(models.time, "sleep"):
            self.fails(0, 0, {"report": BUSY, "exit": 2})
        calls = (self.dir / "calls").read_text().splitlines()
        self.assertEqual(len(calls), len(models.WAITS) + 1)

    def test_busy_provider_is_not_awaited_beyond_the_deadline(self):
        (self.dir / "plan").write_text(json.dumps([{"report": BUSY, "exit": 2}]))
        with (
            patch.object(models.time, "sleep") as sleep,
            self.assertRaises(models.Busy),
        ):
            until = models.time.time() + 50
            models.ask("lab/model", "question", self.purse, "10:qa", until=until)
        self.assertEqual(self.waits(sleep), [30])
        self.assertEqual(self.purse.spent(), 0)

    def test_only_a_proven_refusal_is_free(self):
        doubtful = (
            {"input_tokens": 4499},
            {"output_tokens": 7},
            {"input_tokens": None},
            {"failure": "HTTP 500: Provider returned error"},
            {"failure": None},
            {"failed": False},
        )
        self.purse = models.Purse(self.dir / "large", 9 * models.RESERVE)
        with patch.object(models.time, "sleep") as sleep:
            for count, change in enumerate(doubtful, 1):
                with self.subTest(change):
                    self.fails(None, count * models.RESERVE, {"report": BUSY | change})
        self.assertEqual(self.waits(sleep), [])

    def test_timeout_keeps_the_reservation(self):
        with patch.object(models, "SECONDS", 1):
            self.fails(None, models.RESERVE, {"sleep": 5})

    def test_replies_that_cannot_be_stored_are_refused(self):
        for reply in (
            "[" * 200_000,
            '{"a": ' * 200_000,
            '{"a": NaN}',
            '{"a": [1e999]}',
            '{"a": {"b": "\\u0000"}}',
            '{"\\ud800": 1}',
        ):
            self.assertIsNone(models.parse(reply), reply[:20])
        text = '{"a": "\\\\u0000 \\\\x00 é", "b": 1.5}'
        self.assertEqual(models.parse(text), {"a": "\\u0000 \\x00 é", "b": 1.5})

    def test_small_slips_in_the_wrapping_are_accepted(self):
        whole = {"a": {"b": "x"}, "c": "```"}
        text = json.dumps(whole)
        for reply in (text, f"```json\n{text}", f"{text}\n```", f"```\n{text}\n```"):
            with self.subTest(reply):
                self.assertEqual(models.parse(reply), whole)
        for reply in (text[:-1], f"```json\n{text[:-1]}"):
            with self.subTest(reply):
                self.assertEqual(models.parse(reply), whole)
        for reply in ('{"a": {"b": {"c": 1', '{"a": "cut o', '{"a": 1,', "{", "}", ""):
            with self.subTest(reply):
                self.assertEqual(models.parse(reply), {} if reply == "{" else None)

    def test_a_call_that_never_started_is_free(self):
        with (
            patch.object(models, "HERMES", [str(self.dir / "missing")]),
            self.assertRaises(models.NotStarted) as caught,
        ):
            self.ask({})
        self.assertEqual(caught.exception.cost, 0)
        with self.assertRaises(models.NotStarted):
            models.ask("lab/model", "a\0b", self.purse, "10:qa")
        self.assertEqual(self.purse.spent(), 0)

    def test_ceiling_is_shared_and_refuses_before_calling(self):
        for _ in range(3):
            self.purse.reserve("other", models.RESERVE)
        again = models.Purse(self.dir / "purse", 4 * models.RESERVE)
        ticket = again.reserve("other", models.RESERVE)
        with self.assertRaises(models.OverBudget) as caught:
            self.ask({})
        self.assertEqual(caught.exception.cost, 0)
        self.assertFalse((self.dir / "calls").exists())
        again.settle(ticket, 100)
        self.assertEqual(self.purse.spent(), 3 * models.RESERVE + 100)
        with self.assertRaises(ValueError):
            models.Purse(self.dir / "purse", 900_000)
