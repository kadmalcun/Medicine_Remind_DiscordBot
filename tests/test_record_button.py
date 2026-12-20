"""「家に帰って飲む」の待ち中と、持ち越しの1行の「飲んだ」ボタンのテスト"""
import os
import sys
import unittest
from types import SimpleNamespace

os.environ.setdefault("DISCORD_TOKEN", "dummy")
os.environ.setdefault("CHANNEL_ID", "1")
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import medicine_bot as mb  # noqa: E402
from test_restore import REMIND, at, ev  # noqa: E402

USER = SimpleNamespace(id=1, display_name="kaede")


class RestoreLateDoseTest(unittest.TestCase):
    """締めで持ち越したあと、定刻前に遅れて飲んだ分の記録"""
    carried = [ev(at(30, "03:00"), "missed", missed_doses=2, cycle="2026-10-29")]

    def restore(self, events, now):
        return mb.restore_state(self.carried + events, now, REMIND)

    def test_late_dose_reduces_carry(self):
        events = [ev(at(30, "10:00"), "late_taken", missed_doses=1, prev_missed_doses=2, count=1)]
        self.assertEqual(self.restore(events, at(30, "11:00"))["missed_doses"], 1)

    def test_undo_late_dose(self):
        events = [
            ev(at(30, "10:00"), "late_taken", missed_doses=1, prev_missed_doses=2, count=1),
            ev(at(30, "10:01"), "undo_late", missed_doses=2),
        ]
        self.assertEqual(self.restore(events, at(30, "11:00"))["missed_doses"], 2)

    def test_today_total_counts_late_dose(self):
        # 持ち越し2錠のうち1錠を朝に飲んだので、今日は 1 + 1 = 2錠。2錠記録すれば終わる
        events = [
            ev(at(30, "10:00"), "late_taken", missed_doses=1, prev_missed_doses=2, count=1),
            ev(at(30, "13:00"), "reminder_sent", kind="scheduled"),
            ev(at(30, "13:05"), "taken", missed_doses=0, prev_missed_doses=1),
        ]
        r = self.restore(events, at(30, "14:00"))
        self.assertTrue(r["is_taken"])
        self.assertEqual([d[2] for d in r["doses"]], [2])  # count のない taken は残りすべて


class RestoreHomeThenTakenTest(unittest.TestCase):
    def test_taken_while_home_waiting(self):
        events = [
            ev(at(30, "13:00"), "reminder_sent", kind="scheduled"),
            ev(at(30, "13:10"), "home"),
            ev(at(30, "18:00"), "taken", missed_doses=0, prev_missed_doses=0, count=1),
        ]
        r = mb.restore_state(events, at(30, "19:00"), REMIND)
        self.assertTrue(r["is_taken"])
        self.assertIsNone(r["home_until"])


class BotRecordTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = mb.MedicineBot()
        self.events = []

        async def record_event(event_type, user=None, detail=None):
            self.events.append((event_type, detail or {}))
        self.bot.record_event = record_event

    async def asyncTearDown(self):
        self.bot._cancel_dose()
        self.bot._cancel_home()
        await self.bot.close()

    async def test_record_while_home_waiting(self):
        self.bot.is_home_waiting = True
        text, view = await self.bot.record_doses(USER, 1)
        self.assertTrue(self.bot.is_taken)
        self.assertFalse(self.bot.is_home_waiting)
        self.assertEqual(view.action_type, "taken")
        self.assertEqual(self.events[-1][0], "taken")

    async def test_no_record_while_waiting_for_next_dose(self):
        self.bot.is_dose_waiting = True
        self.assertIsNone(await self.bot.record_doses(USER, 1))

    async def test_no_record_before_remind_time_reset(self):
        # 締めのあと、定刻の処理より前は今日の分として記録しない
        self.bot.cycle_closed = True
        self.assertIsNone(await self.bot.record_doses(USER, 1))

    async def test_late_dose(self):
        self.bot.cycle_closed = True
        self.bot.missed_doses = 2
        note = await self.bot.record_late_dose(USER)
        self.assertEqual(self.bot.missed_doses, 1)
        self.assertIn("持ち越しは残り1錠", note)
        self.assertEqual(self.events[-1], ("late_taken", {"missed_doses": 1, "prev_missed_doses": 2, "count": 1}))
        self.assertIn("なくなりました", await self.bot.record_late_dose(USER))

    async def test_undo_late_dose(self):
        self.bot.cycle_closed = True
        self.bot.missed_doses = 2
        await self.bot.record_late_dose(USER)
        self.assertTrue(await self.bot.undo_late_dose(USER, 2))
        self.assertEqual(self.bot.missed_doses, 2)
        self.assertEqual(self.events[-1], ("undo_late", {"missed_doses": 2}))

    async def test_no_undo_after_another_record_or_remind_time(self):
        self.bot.cycle_closed = True
        self.bot.missed_doses = 3
        await self.bot.record_late_dose(USER)
        await self.bot.record_late_dose(USER)
        self.assertFalse(await self.bot.undo_late_dose(USER, 3))  # 1回目の取り消しは、2回目のあとではしない
        self.bot.cycle_closed = False
        self.assertFalse(await self.bot.undo_late_dose(USER, 2))
        self.assertEqual(self.bot.missed_doses, 1)

    async def test_no_late_dose_without_carry_or_before_close(self):
        self.bot.cycle_closed = True
        self.assertIsNone(await self.bot.record_late_dose(USER))
        self.bot.cycle_closed = False
        self.bot.missed_doses = 1
        self.assertIsNone(await self.bot.record_late_dose(USER))
        self.assertEqual(self.events, [])


if __name__ == "__main__":
    unittest.main()
