"""agent_tray.py: the pill's shapes, its place on the taskbar, what the panel tells it, and when it goes. Nothing is shown."""
import json, os, sys, time, unittest
from pathlib import Path
from unittest import mock

BRAIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BRAIN))
import agent_tray as tray


class Pictures(unittest.TestCase):
    def test_the_time_is_short_enough_for_an_icon(self):
        self.assertEqual([tray.short(s) for s in (0, 24.9, 60, 3599, 7300)], ["0s", "24s", "1m", "59m", "2h"])
        self.assertEqual([tray.clock(s) for s in (7, 84, 3723)], ["0:07", "1:24", "1:02:03"])

    def test_the_characters_stand_apart_at_every_size(self):
        for n in (16, 20, 24, 32, 48):
            for text in ("8s", "48s", "8m", "48m", "88h"):
                p = tray.time_icon(text, n, False)
                cover = [q[3] for q in p.px]
                inked = [x for x in range(n) if any(cover[y * n + x] > .5 for y in range(n))]
                self.assertTrue(any(cover), text)
                gaps = sum(b - a > 1 for a, b in zip(inked, inked[1:]))
                self.assertGreaterEqual(gaps, len(text) - 1, f"{text} at {n}")

    def test_the_ends_differ_without_their_colours(self):
        for n in (16, 32):
            shapes = {bytes(round(q[3] * 255) for q in tray.end_icon(kind, n).px) for kind in tray.ENDS}
            self.assertEqual(len(shapes), 3)

    def test_the_time_shows_on_both_taskbars(self):
        dark, light = (max(tray.time_icon("24s", 16, l).px, key=lambda q: q[3]) for l in (False, True))
        self.assertGreater(sum(dark[:3]), sum(light[:3]) + 400)

    def test_windows_gets_a_whole_picture(self):
        for n in (16, 20, 32):
            b = tray.icon_bytes(tray.end_icon("done", n))
            self.assertEqual(len(b), 40 + n * n * 4 + (n + 31) // 32 * 4 * n)


def measure(name, size):
    """about as wide as Windows draws them"""
    return round(size * {"name": 5.2, "state": 5.4, "line": 8.4, "time": 2.7}[name])


class Pill(unittest.TestCase):
    def test_every_shape_holds_its_parts(self):
        for dpi in (96, 120, 144, 192):
            for thick in (30, 40, 48):
                t = round(thick * dpi / 96)
                full, small = tray.plans(t, dpi, False, measure)
                self.assertLess(small.w, full.w)
                self.assertTrue(90 <= full.w * 96 / dpi <= 160, full)
                for p in (full, small):
                    self.assertLess(p.h, t)
                    self.assertTrue(p.sign_at[1] >= 0 and p.sign_at[1] + p.sign <= p.h, p)
                    for name, size, left, middle in p.texts:
                        self.assertGreater(left, p.sign_at[0] + p.sign)
                        self.assertLess(left + measure(name, size), p.w)
                        self.assertTrue(size * .5 < middle < p.h - size * .5, p)

    def test_at_the_side_of_the_screen_the_time_is_under_the_sign(self):
        (p,) = tray.plans(62, 96, True, measure)
        self.assertLess(p.w, 62)
        (_, size, left, middle), = p.texts
        self.assertGreater(middle - size / 2, p.sign_at[1] + p.sign - 1)
        self.assertGreaterEqual(left, 0)

    def test_the_words_can_be_read_on_both_taskbars(self):
        def shine(c):
            return sum(k * ((v / 255 / 12.92) if v / 255 <= .04045 else ((v / 255 + .055) / 1.055) ** 2.4) for k, v in zip((.2126, .7152, .0722), c))
        for look in (tray.DARK, tray.LIGHT):
            for colour, least in ((look.name, 4.5), (look.text, 4.5), (look.busy, 3)):
                a, b = sorted((shine(colour), shine(look.back)))
                self.assertGreaterEqual((b + .05) / (a + .05), least)

    def test_the_corners_are_clear_and_the_middle_is_solid(self):
        for w, h in ((128, 40), (90, 22), (256, 80)):
            b = tray.pill_back(w, h, tray.DARK, tray.GREEN)
            self.assertEqual(len(b), w * h * 4)
            self.assertLess(b[3], 60)
            self.assertEqual(b[(h // 2 * w + w // 2) * 4 + 3], 255)
            self.assertTrue(all(max(b[k:k + 3]) <= b[k + 3] for k in range(0, len(b), 4)), "each colour times its cover")


class Place(unittest.TestCase):
    """a taskbar 2560 wide whose notification area starts at 2356; a pill of 128, or 74 when small"""
    def at(self, taken, edge=2356, bar=(0, 2560)): return tray.place(bar, edge, taken, (128, 74), 6)

    def test_it_is_right_before_the_notification_area(self):
        self.assertEqual(self.at([(882, 927), (1635, 1679)]), (0, 2356 - 6 - 128))

    def test_the_next_pill_goes_before_the_first(self):
        _, first = self.at([(1635, 1679)])
        _, second = self.at([(1635, 1679), (first, first + 128)])
        self.assertLess(second + 128, first)

    def test_it_follows_the_notification_area(self):
        self.assertEqual(self.at([], 2300)[1], self.at([], 2356)[1] - 56)

    def test_with_little_room_it_is_small_and_with_none_it_is_nowhere(self):
        self.assertEqual(self.at([(882, 2240)])[0], 1)
        self.assertIsNone(self.at([(882, 2300)]))

    def test_it_never_covers_a_button(self):
        for end in range(1300, 2356, 7):
            for widgets in ([], [(2200, 2350)]):
                taken = [(882, end), *widgets]
                at = self.at(taken)
                if at:
                    a, b = at[1], at[1] + (128, 74)[at[0]]
                    self.assertTrue(all(b <= x or a >= y for x, y in taken) and b <= 2356, (taken, at))

    def test_a_free_place_at_the_other_end_does_not_count(self):
        self.assertIsNone(self.at([(882, 2350)]))            # buttons in the middle: all of 0 to 882 is free


class Spot(unittest.TestCase):
    """what is read from the taskbar, and the place that makes"""
    def spot(self, whole=(0, 1392, 2560, 1440), notify=(2356, 1392, 2560, 1440), buttons=((1635, 1392, 1679, 1440),), icons=(), topmost=True, dpi=96, bar=7, read=7):
        t = object.__new__(tray.Taskbar)
        t.user = mock.Mock(); t.user.FindWindowW.return_value = bar; t.user.GetDpiForWindow.return_value = dpi
        t.user.GetWindowLongPtrW.return_value = 0x88 if topmost else 0x80
        t.box = lambda hwnd: whole if hwnd == bar and bar else notify if bar else None
        t.screen, t.others, t.widest = lambda hwnd: (0, 0, 2560, 1440), lambda: [], measure
        t.buttons = mock.Mock(found=(read, list(buttons), list(icons)))
        t.old, t.scanned, t.every, t.plans, t.longest = None, 0.0, 1, None, "00:00"
        self.bar = t
        return t.spot(100.0)

    def test_it_is_inside_the_taskbar_beside_the_arrow(self):
        plan, x, y = self.spot()
        self.assertTrue(2300 < x + plan.w < 2356 and 1392 < y and y + plan.h < 1440, (plan, x, y))

    def test_the_buttons_own_boxes_win_over_the_old_window(self):
        plan, x, _ = self.spot(icons=[(2300, 1392, 2332, 1440), (2420, 1392, 2444, 1440)])
        self.assertLess(x + plan.w, 2300)

    def test_it_is_away_while_something_fills_the_screen_or_the_taskbar_hides(self):
        self.assertEqual(self.spot(topmost=False), "away")
        self.assertEqual(self.spot(whole=(0, 1438, 2560, 1486)), "away")

    def test_no_place_while_explorer_starts_again(self):
        self.assertIsNone(self.spot(bar=None))
        self.assertIsNone(self.spot(bar=8, read=7), "the boxes of the taskbar before")
        self.assertTrue(self.bar.buttons.ask.called)

    def test_a_taskbar_at_the_side_and_one_at_the_top(self):
        plan, x, y = self.spot(whole=(0, 0, 62, 1440), notify=(0, 1250, 62, 1440), buttons=[(0, 48, 62, 300)])
        self.assertTrue(0 < x and x + plan.w < 62 and 1150 < y and y + plan.h < 1250, (plan, x, y))
        plan, x, y = self.spot(whole=(0, 0, 2560, 40), notify=(2356, 0, 2560, 40), buttons=[(48, 0, 300, 40)])
        self.assertTrue(0 < y and y + plan.h < 40 and x + plan.w < 2356, (plan, x, y))


class Told(unittest.TestCase):
    def test_the_end_comes_as_a_line_and_the_rest_is_left_out(self):
        read, write = os.pipe()
        told = tray.Told(read)
        for line in (b"nonsense", b"[1]", b'{"end": "stopped"}', b'{"end": 4}'): os.write(write, line + b"\n")
        os.write(write, json.dumps({"end": "done", "text": "Done in\n1:24"}).encode() + b"\n")
        until = time.monotonic() + 5
        while not told.end and time.monotonic() < until: time.sleep(.01)
        self.assertEqual((told.end, told.text, told.over), ("done", "Done in 1:24", False))
        os.close(write)
        while not told.over and time.monotonic() < until: time.sleep(.01)
        self.assertTrue(told.over); os.close(read)


class FakeBar:
    """a taskbar with nothing on it: `wait` moves the clock on, and does what the test planned for that moment"""
    closed = False

    def __init__(self, bench): self.bench, self.seen = bench, []
    def light(self): return False
    def draw(self, kind, secs, light, tip): self.seen.append((kind, round(secs), tip))
    def remove(self): self.bench.removed += 1
    def wait(self):
        self.bench.now += .2
        self.bench.step(self.bench)


class WhenItGoes(unittest.TestCase):
    def follow(self, step, front=False):
        self.now, self.removed, self.front, self.step = 100.0, 0, front, step
        self.told = mock.Mock(end=None, text="", over=False)
        def make(app, pid, on_click): self.click = on_click; self.bar = FakeBar(self); return self.bar
        app = mock.Mock(); app.in_front = lambda: self.front
        with mock.patch.object(tray, "Taskbar", make), mock.patch.object(tray.alert, "Windows", lambda pid: app), \
             mock.patch.object(tray.alert, "alive", lambda pid: self.now < 190), mock.patch.object(tray.time, "monotonic", lambda: self.now):
            tray.follow("WordAI", 1, 3.0, self.told)
        self.app = app
        self.assertEqual(self.removed, 1, "nothing is left behind")
        return self.now - 100

    def finish(self, at, then=lambda b: None):
        def step(b):
            if b.now - 100 >= at and not b.told.end: b.told.text, b.told.end = "Done in 0:13", "done"
            then(b)
        return step

    def test_the_end_stays_until_the_app_is_in_front(self):
        def back(b): b.front = b.now >= 140
        self.assertAlmostEqual(self.follow(self.finish(10, back)), 40, delta=1)
        self.assertEqual(self.bar.seen[0], (None, 3, "WordAI: working 0:03"))
        self.assertEqual(self.bar.seen[-1], ("done", 13, "WordAI: Done in 0:13"))

    def test_the_end_has_the_panels_own_time(self):
        self.assertEqual([tray.said_time(t, 9) for t in ("Done in 1:24", "Failed after 1:02:03", "")], [84, 3723, 9])

    def test_the_end_shows_a_moment_when_the_app_is_in_front(self):
        self.assertAlmostEqual(self.follow(self.finish(10), front=True), 10 + tray.SEEN, delta=1)

    def test_a_click_opens_the_app_and_only_the_end_goes_with_it(self):
        def clicks(b):
            if abs(b.now - 105) < .11 or abs(b.now - 130) < .11: b.click()
        self.assertAlmostEqual(self.follow(self.finish(10, clicks)), 30, delta=1)
        self.assertTrue(self.app.bring_front.called)

    def test_it_goes_with_its_input_and_with_the_app(self):
        def closes(b): b.told.over = b.now >= 110
        self.assertAlmostEqual(self.follow(closes), 10, delta=1)
        self.assertAlmostEqual(self.follow(lambda b: None), 90, delta=2)      # the app was killed


if __name__ == "__main__":
    unittest.main()
