"""Bornes calendaires, géométrie et interactions du planning sans écran réel."""
import json
import os
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from PySide6.QtCore import QDate, QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel
    from calendar_view import CalendarPlanner, MAX_DAYS, SCALES, add_months, validate_range
    QT_AVAILABLE = True
except ModuleNotFoundError as exc:
    if not (exc.name or '').startswith(('PySide6', 'shiboken6')):
        raise
    QT_AVAILABLE = False


def task(tid, start='2026-01-01', end='2027-12-31', predecessor=None, **changes):
    value = dict(id=tid, title=f'Tâche {tid}', assignee_name='Alice Martin', start=start, end=end,
                 status='En cours', progress=35, doc_count=2, required_doc=True, predecessor=predecessor)
    value.update(changes)
    return value


@unittest.skipUnless(QT_AVAILABLE, 'PySide6 nécessaire pour les tests du planning')
class CalendarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window.close()
            window.deleteLater()
        self.app.processEvents()

    def planner(self, tasks=(), today=date(2026, 11, 20), show=True, weekly_only=False):
        planner = CalendarPlanner(tasks, today=today, weekly_only=weekly_only)
        self.windows.append(planner)
        planner.resize(980, 630)
        if show:
            planner.show()
            self.app.processEvents()
        return planner

    def test_initial_month_and_today_visible(self):
        planner = self.planner([task(1)])
        self.assertEqual((planner.start, planner.end), (date(2026, 11, 1), date(2026, 11, 30)))
        x = planner.view.date_x(date(2026, 11, 20)) + planner.view.DAY / 2
        self.assertGreaterEqual(x, planner.view.LEFT)
        self.assertLess(x, planner.view.viewport().width())
        self.assertEqual(planner.mode_box.currentText(), 'Jour')

    def test_weekly_only_hides_view_label_and_selector(self):
        weekly = self.planner(weekly_only=True)
        standard = self.planner()
        self.assertEqual(weekly.mode_box.currentText(), 'Semaine')
        self.assertTrue(weekly.mode_box.isHidden())
        self.assertNotIn('Vue', [label.text() for label in weekly.filters_bar.findChildren(QLabel)])
        self.assertTrue(standard.mode_box.isVisible())
        self.assertIn('Vue', [label.text() for label in standard.filters_bar.findChildren(QLabel)])

    def test_today_button_uses_current_day_but_preserves_injected_date(self):
        class MovingDate(date):
            current = date(2026, 1, 31)

            @classmethod
            def today(cls):
                value = cls.current
                return cls(value.year, value.month, value.day)

        with patch('calendar_view.date', MovingDate):
            current = CalendarPlanner([])
            injected = CalendarPlanner([], today=MovingDate(2024, 2, 12))
            self.windows.extend([current, injected])
            MovingDate.current = date(2026, 2, 1)
            current.go_today()
            self.assertEqual((current.start, current.end), (date(2026, 2, 1), date(2026, 2, 28)))
            self.assertEqual(current.view.today, date(2026, 2, 1))
            self.assertIn('01/02/2026', current.summary.text())
            injected.go_today()
            self.assertEqual((injected.start, injected.end), (date(2024, 2, 1), date(2024, 2, 29)))
            self.assertEqual(injected.view.today, date(2024, 2, 12))

    def test_year_transition_leap_year_and_presets(self):
        planner = self.planner(today=date(2024, 1, 31))
        planner.move_month(-1)
        self.assertEqual((planner.start, planner.end), (date(2023, 12, 1), date(2023, 12, 31)))
        planner.move_month(2)
        self.assertEqual((planner.start, planner.end), (date(2024, 2, 1), date(2024, 2, 29)))
        self.assertEqual(add_months(date(2024, 1, 31), 1), date(2024, 2, 29))
        planner.three_months()
        self.assertEqual((planner.start, planner.end), (date(2024, 1, 1), date(2024, 3, 31)))
        self.assertEqual(planner.mode_box.currentText(), 'Semaine')
        planner.go_today()
        self.assertEqual((planner.start, planner.end), (date(2024, 1, 1), date(2024, 1, 31)))

    def test_invalid_range_keeps_display_and_gives_message(self):
        planner = self.planner()
        original = planner.get_state()
        planner.start_edit.setDate(QDate(2026, 12, 10))
        planner.end_edit.setDate(QDate(2026, 12, 1))
        self.assertFalse(planner.apply_range())
        self.assertIn('fin', planner.range_error.text())
        self.assertEqual(planner.get_state(), original)
        start = date(2026, 1, 1)
        self.assertEqual(validate_range(start, start + timedelta(days=MAX_DAYS - 1))[0], start)
        with self.assertRaisesRegex(ValueError, '36 525'):
            planner.set_range(start, start + timedelta(days=MAX_DAYS))

    def test_century_range_keeps_fixed_scale_in_each_mode(self):
        planner = self.planner([task(1)])
        start, end = date(2026, 1, 1), date(2125, 12, 31)
        for mode, scale in SCALES.items():
            with self.subTest(mode=mode):
                planner.set_range(start, end, mode)
                self.app.processEvents()
                self.assertEqual(planner.view.DAY, scale)
                self.assertEqual(planner.view.content_width, ((end - start).days + 1) * scale)
                self.assertGreater(planner.view.horizontalScrollBar().maximum(), 10000)
                self.assertFalse(planner.grab().isNull())

    def test_overlap_is_inclusive_and_bars_clipped_with_dependencies(self):
        tasks = [task(1, '2026-10-01', '2026-11-01'),
                 task(2, '2026-11-30', '2026-12-31', predecessor=1),
                 task(3, '2026-01-01', '2027-01-01', predecessor=2),
                 task(4, '2026-01-01', '2026-10-31'),
                 task(5, '2026-12-01', '2026-12-31')]
        planner = self.planner(tasks)
        view = planner.view
        self.assertEqual([t['id'] for t in planner.visible_tasks], [1, 2, 3])
        self.assertEqual(len(planner.tasks), 5)
        self.assertEqual(view.dependency_links(), [(1, 2), (2, 3)])
        self.assertEqual(view.overflow_flags(tasks[0]), (True, False))
        self.assertEqual(view.overflow_flags(tasks[1]), (False, True))
        self.assertEqual(view.overflow_flags(tasks[2]), (True, True))
        self.assertEqual(view._bar_geometry(tasks[2]).left(), 0)
        self.assertEqual(view._bar_geometry(tasks[2]).right(), view.content_width)
        self.assertGreater(view._bar_geometry(tasks[0]).width(), 0)
        for mode in SCALES:
            planner.set_range('2026-11-01', '2026-11-30', mode)
            self.assertFalse(planner.grab().isNull())

    def test_calendar_extremes_and_missing_dependency_do_not_overflow(self):
        planner = self.planner([task(1, '0001-01-01', '0001-01-31', predecessor=99)], today=date(1, 1, 1))
        self.assertEqual(planner.view.dependency_links(), [])
        for mode in SCALES:
            planner.set_range('0001-01-01', '0001-01-31', mode)
            self.assertFalse(planner.grab().isNull())
            planner.set_range('9999-12-01', '9999-12-31', mode)
            self.assertFalse(planner.grab().isNull())
        planner.move_month(1)
        self.assertIn('années', planner.range_error.text())

    def test_names_and_date_header_stay_fixed_while_scrolling(self):
        planner = self.planner([task(i) for i in range(20)])
        planner.set_range('2026-01-01', '2027-12-31', 'Jour')
        view = planner.view
        view.horizontalScrollBar().setValue(300)
        self.app.processEvents()
        header = view.viewport().grab().toImage().copy(0, 0, view.viewport().width(), view.HEADER)
        view.verticalScrollBar().setValue(140)
        self.app.processEvents()
        self.assertEqual(header, view.viewport().grab().toImage().copy(0, 0, view.viewport().width(), view.HEADER))
        names = view.viewport().grab().toImage().copy(0, view.HEADER, view.LEFT, 180)
        view.horizontalScrollBar().setValue(1400)
        self.app.processEvents()
        self.assertEqual(names, view.viewport().grab().toImage().copy(0, view.HEADER, view.LEFT, 180))

    def test_coordinates_selection_and_double_click_after_both_scrolls(self):
        planner = self.planner([task(i) for i in range(25)])
        view = planner.view
        view.verticalScrollBar().setValue(8 * view.ROW)
        view.horizontalScrollBar().setValue(200)
        self.app.processEvents()
        selected, edited = [], []
        planner.selected.connect(selected.append)
        planner.edit.connect(edited.append)
        point = QPoint(45, view.HEADER + view.ROW // 2)
        self.assertEqual(view.task_at(point)['id'], 8)
        self.assertIsNone(view.task_at(QPoint(45, 20)))
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=point)
        self.assertEqual(selected, [8])
        self.assertEqual(planner.active, 8)
        QTest.mouseDClick(view.viewport(), Qt.LeftButton, pos=point)
        self.assertEqual(edited, [8])
        planner.select_task(23)
        self.assertEqual(planner.active, 23)
        rect = view.bar_rect(23)
        self.assertGreaterEqual(rect.top(), view.HEADER)
        self.assertLessEqual(rect.bottom(), view.viewport().height())

    def test_json_state_restores_range_zoom_scroll_and_selection_after_layout(self):
        tasks = [task(i) for i in range(30)]
        first = self.planner(tasks)
        first.set_range('2026-01-01', '2027-12-31', 'Semaine')
        first.view.horizontalScrollBar().setValue(900)
        first.view.verticalScrollBar().setValue(450)
        first.active = 12
        state = json.loads(json.dumps(first.get_state()))
        restored = self.planner(tasks, show=False)
        self.assertTrue(restored.restore_state(state))
        restored.show()
        self.app.processEvents()
        self.assertEqual(restored.get_state(), state)
        before = restored.get_state()
        self.assertFalse(restored.restore_state({'start': 'bad', 'end': '2026-02-01', 'mode': 'Jour'}))
        self.assertEqual(restored.get_state(), before)
        state['selected_task'] = 99999
        self.assertTrue(restored.restore_state(state))
        self.assertIsNone(restored.active)


if __name__ == '__main__':
    unittest.main()
