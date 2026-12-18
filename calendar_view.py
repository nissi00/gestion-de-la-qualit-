"""Planning à échelle fixe, avec noms et en-têtes indépendants du défilement.

CalendarPlanner remplace directement le conteneur du Gantt, sans QScrollArea externe.
Les dates de get_state() sont ISO ; les positions de défilement sont en pixels.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

from PySide6.QtCore import QDate, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractScrollArea, QComboBox, QDateEdit, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)


MAX_DAYS = 36525
SCALES = {'Jour': 34, 'Semaine': 14, 'Mois': 4}
MONTHS = ('JANV.', 'FÉVR.', 'MARS', 'AVR.', 'MAI', 'JUIN',
          'JUIL.', 'AOÛT', 'SEPT.', 'OCT.', 'NOV.', 'DÉC.')
WEEKDAYS = ('lun.', 'mar.', 'mer.', 'jeu.', 'ven.', 'sam.', 'dim.')


def as_date(value):
    return date.fromisoformat(value) if isinstance(value, str) else value


def month_bounds(value):
    return value.replace(day=1), value.replace(day=calendar.monthrange(value.year, value.month)[1])


def add_months(value, count):
    year, month = divmod(value.year * 12 + value.month - 1 + count, 12)
    if not 1 <= year <= 9999:
        raise ValueError('La date demandée dépasse les années disponibles.')
    return date(year, month + 1, min(value.day, calendar.monthrange(year, month + 1)[1]))


def validate_range(start, end):
    start, end = as_date(start), as_date(end)
    if not isinstance(start, date) or not isinstance(end, date):
        raise ValueError('Sélectionnez deux dates valides.')
    if end < start:
        raise ValueError('La date de fin doit être égale ou postérieure à la date de début.')
    if (end - start).days + 1 > MAX_DAYS:
        raise ValueError('La période est limitée à 36 525 jours, soit environ 100 ans. Réduisez la plage.')
    return start, end


class _CalendarCanvas(QAbstractScrollArea):
    selected = Signal(int)
    edit = Signal(int)
    LEFT, HEADER, ROW = 260, 76, 66

    def __init__(self, tasks, today, parent=None):
        super().__init__(parent)
        self.tasks = list(tasks)
        self.today = today
        self.start, self.end = month_bounds(today)
        self.mode = 'Jour'
        self.active = None
        self.visible_tasks = []
        self.rows = {}
        self.setMinimumSize(430, 200)
        self.setFrameShape(QAbstractScrollArea.NoFrame)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.horizontalScrollBar().valueChanged.connect(lambda _value: self.viewport().update())
        self.verticalScrollBar().valueChanged.connect(lambda _value: self.viewport().update())
        self.set_range(self.start, self.end, self.mode)

    @property
    def DAY(self):
        return SCALES[self.mode]

    @property
    def days(self):
        return (self.end - self.start).days + 1

    @property
    def content_width(self):
        return self.days * self.DAY

    def set_range(self, start, end, mode):
        self.start, self.end = validate_range(start, end)
        self.mode = mode
        self.visible_tasks = [t for t in self.tasks
                              if as_date(t['start']) <= self.end and as_date(t['end']) >= self.start]
        self.rows = {t['id']: i for i, t in enumerate(self.visible_tasks)}
        self._update_scrollbars()
        self.viewport().update()

    def _update_scrollbars(self):
        width = max(1, self.viewport().width() - self.LEFT)
        height = max(1, self.viewport().height() - self.HEADER)
        horizontal, vertical = self.horizontalScrollBar(), self.verticalScrollBar()
        horizontal.setPageStep(width)
        horizontal.setSingleStep(self.DAY * (1 if self.mode == 'Jour' else 7 if self.mode == 'Semaine' else 30))
        horizontal.setRange(0, max(0, self.content_width - width))
        vertical.setPageStep(height)
        vertical.setSingleStep(self.ROW)
        vertical.setRange(0, max(0, len(self.visible_tasks) * self.ROW - height))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_scrollbars()

    def scrollContentsBy(self, _dx, _dy):
        # Ne jamais déplacer les pixels des noms ou de l'en-tête avec le corps.
        self.viewport().update()

    def date_x(self, value):
        return self.LEFT + (as_date(value) - self.start).days * self.DAY - self.horizontalScrollBar().value()

    def center_date(self, value):
        offset = (as_date(value) - self.start).days * self.DAY + self.DAY / 2
        self.horizontalScrollBar().setValue(round(offset - max(1, self.viewport().width() - self.LEFT) / 2))

    def overflow_flags(self, task):
        return as_date(task['start']) < self.start, as_date(task['end']) > self.end

    def _bar_geometry(self, task):
        row = self.rows.get(task['id'])
        if row is None:
            return QRectF()
        left, right = self.overflow_flags(task)
        pad = min(3.0, self.DAY / 6)
        x = (max(as_date(task['start']), self.start) - self.start).days * self.DAY + (0 if left else pad)
        end = (min(as_date(task['end']), self.end) - self.start).days + 1
        right_x = end * self.DAY - (0 if right else pad)
        return QRectF(x, row * self.ROW + 21, max(1.0, right_x - x), 27)

    def bar_rect(self, task_or_id):
        task = task_or_id if isinstance(task_or_id, dict) else next((t for t in self.visible_tasks if t['id'] == task_or_id), None)
        if task is None:
            return QRectF()
        rect = self._bar_geometry(task)
        return rect.translated(self.LEFT - self.horizontalScrollBar().value(), self.HEADER - self.verticalScrollBar().value())

    def dependency_links(self):
        return [(t.get('predecessor'), t['id']) for t in self.visible_tasks if t.get('predecessor') in self.rows]

    def task_at(self, point):
        if point.y() < self.HEADER or not self.viewport().rect().contains(point.toPoint() if hasattr(point, 'toPoint') else point):
            return None
        row = int((point.y() - self.HEADER + self.verticalScrollBar().value()) // self.ROW)
        return self.visible_tasks[row] if 0 <= row < len(self.visible_tasks) else None

    def mousePressEvent(self, event):
        task = self.task_at(event.position())
        if event.button() == Qt.LeftButton and task:
            self.active = task['id']
            self.viewport().update()
            self.selected.emit(task['id'])
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        task = self.task_at(event.position())
        if event.button() == Qt.LeftButton and task:
            self.edit.emit(task['id'])
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        task = self.task_at(event.position())
        self.viewport().setCursor(Qt.PointingHandCursor if task else Qt.ArrowCursor)
        self.viewport().setToolTip('' if task is None else
            f"{task['title']}\n{task['start']} → {task['end']}\n{task.get('assignee_name', '')}\n"
            f"{task.get('status', '')} · {task.get('progress', 0)} %\n{task.get('doc_count', 0)} document(s)\nDouble-cliquez pour la fiche.")
        super().mouseMoveEvent(event)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ShiftModifier:
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - round(event.angleDelta().y() / 120 * bar.singleStep() * 3))
            event.accept()
        else:
            super().wheelEvent(event)

    def _month_spans(self):
        first, last = self.start.year * 12 + self.start.month - 1, self.end.year * 12 + self.end.month - 1
        for index in range(first, last + 1):
            year, month = divmod(index, 12)
            low, high = month_bounds(date(year, month + 1, 1))
            yield max(low, self.start), min(high, self.end), month, year

    def _band(self, painter, low, high, y, height, text):
        left = (low - self.start).days * self.DAY
        right = ((high - self.start).days + 1) * self.DAY
        scroll = self.horizontalScrollBar().value()
        visible_left = max(left, scroll)
        visible_right = min(right, scroll + self.viewport().width() - self.LEFT)
        if visible_right <= visible_left:
            return
        painter.setPen(QColor('#dbe5eb'))
        painter.drawLine(QPointF(left, y), QPointF(left, y + height))
        painter.setPen(QColor('#526d80'))
        width = max(0, visible_right - visible_left - 8)
        text = painter.fontMetrics().elidedText(text, Qt.ElideRight, int(width))
        painter.drawText(QRectF(visible_left + 4, y, width, height), Qt.AlignCenter, text)

    def _paint_header(self, painter):
        painter.save()
        painter.setClipRect(QRectF(self.LEFT, 0, self.viewport().width() - self.LEFT, self.HEADER))
        painter.translate(self.LEFT - self.horizontalScrollBar().value(), 0)
        painter.setFont(QFont('Segoe UI', 8, QFont.DemiBold))
        if self.mode == 'Mois':
            for year in range(self.start.year, self.end.year + 1):
                self._band(painter, max(self.start, date(year, 1, 1)), min(self.end, date(year, 12, 31)), 0, 32, str(year))
            for low, high, month, _year in self._month_spans():
                self._band(painter, low, high, 32, self.HEADER - 32, MONTHS[month])
        else:
            for low, high, month, year in self._month_spans():
                self._band(painter, low, high, 0, 32, f'{MONTHS[month]} {year}')
            first = max(0, self.horizontalScrollBar().value() // self.DAY)
            last = min(self.days - 1, (self.horizontalScrollBar().value() + self.viewport().width() - self.LEFT) // self.DAY + 1)
            if self.mode == 'Jour':
                painter.setFont(QFont('Segoe UI', 8))
                for index in range(first, last + 1):
                    current = self.start + timedelta(days=index)
                    x = index * self.DAY
                    if current == self.today:
                        painter.fillRect(QRectF(x, 32, self.DAY, self.HEADER - 32), QColor('#fff0d9'))
                    painter.setPen(QColor('#c76d13' if current == self.today else '#617688'))
                    painter.drawText(QRectF(x, 32, self.DAY, self.HEADER - 32), Qt.AlignCenter,
                                     f'{WEEKDAYS[current.weekday()]}\n{current.day:02d}')
            else:
                first_week = first - (self.start.weekday() + first) % 7
                for index in range(first_week, last + 1, 7):
                    monday = self.start + timedelta(days=index)
                    low = max(self.start, monday)
                    high = self.start + timedelta(days=min(self.days - 1, index + 6))
                    self._band(painter, low, high, 32, self.HEADER - 32,
                               f'S{monday.isocalendar().week:02d} · {monday:%d/%m}')
        painter.restore()

    def _paint_rows(self, painter, left_panel=False):
        scroll = self.verticalScrollBar().value()
        first = max(0, scroll // self.ROW)
        last = min(len(self.visible_tasks), (scroll + self.viewport().height() - self.HEADER) // self.ROW + 2)
        width = self.LEFT if left_panel else self.content_width
        for index in range(first, last):
            task = self.visible_tasks[index]
            y = index * self.ROW
            if task['id'] == self.active:
                painter.fillRect(QRectF(0, y, width, self.ROW), QColor(0, 106, 123, 17))
                if left_panel:
                    painter.fillRect(QRectF(0, y, 4, self.ROW), QColor('#006a7b'))
            painter.setPen(QColor('#e7eef3'))
            painter.drawLine(QPointF(0, y + self.ROW), QPointF(width, y + self.ROW))
            if not left_panel:
                continue
            painter.setFont(QFont('Segoe UI', 9, QFont.DemiBold))
            painter.setPen(QColor('#263d50'))
            title = painter.fontMetrics().elidedText(task['title'], Qt.ElideRight, self.LEFT - 62)
            painter.drawText(QRectF(16, y + 10, self.LEFT - 62, 24), Qt.AlignVCenter, title)
            painter.setFont(QFont('Segoe UI', 8))
            painter.setPen(QColor('#718293'))
            name = painter.fontMetrics().elidedText(task.get('assignee_name', ''), Qt.ElideRight, self.LEFT - 62)
            painter.drawText(QRectF(16, y + 34, self.LEFT - 62, 22), Qt.AlignVCenter, name)
            count = task.get('doc_count', 0)
            if count or task.get('required_doc'):
                missing=task.get('required_doc') and not task.get('available_doc_count',count)
                painter.setPen(QPen(QColor('#c76d13' if missing else '#006a7b'), 1.4))
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(QRectF(self.LEFT - 34, y + 13, 13, 17), 2, 2)
                painter.drawLine(self.LEFT - 31, y + 19, self.LEFT - 24, y + 19)
                painter.drawLine(self.LEFT - 31, y + 23, self.LEFT - 24, y + 23)
                painter.drawText(QRectF(self.LEFT - 40, y + 33, 27, 20), Qt.AlignCenter, '!' if missing else str(count))

    def _paint_body(self, painter):
        painter.save()
        painter.setClipRect(QRectF(self.LEFT, self.HEADER, self.viewport().width() - self.LEFT,
                                  self.viewport().height() - self.HEADER))
        painter.translate(self.LEFT - self.horizontalScrollBar().value(), self.HEADER - self.verticalScrollBar().value())
        first = max(0, self.horizontalScrollBar().value() // self.DAY)
        last = min(self.days - 1, (self.horizontalScrollBar().value() + self.viewport().width() - self.LEFT) // self.DAY + 1)
        height = max(len(self.visible_tasks) * self.ROW, self.viewport().height())
        for index in range(first, last + 1):
            current = self.start + timedelta(days=index)
            x = index * self.DAY
            if current.weekday() >= 5 and self.mode != 'Mois':
                painter.fillRect(QRectF(x, 0, self.DAY, height), QColor('#f5f8fa'))
            if self.mode == 'Jour' or self.mode == 'Semaine' and current.weekday() == 0 or current.day == 1:
                painter.setPen(QColor('#d9e4ec' if current.day == 1 else '#edf1f4'))
                painter.drawLine(QPointF(x, 0), QPointF(x, height))
        self._paint_rows(painter)
        positions = {t['id']: self._bar_geometry(t) for t in self.visible_tasks}
        painter.setPen(QPen(QColor('#8c9eac'), 1.3))
        painter.setBrush(Qt.NoBrush)
        for source, target in self.dependency_links():
            a, b = positions[source], positions[target]
            start, end = QPointF(a.right(), a.center().y()), QPointF(b.left(), b.center().y())
            elbow = max(start.x() + 9, end.x() - 10)
            path = QPainterPath(start)
            path.lineTo(elbow, start.y())
            path.lineTo(elbow, end.y())
            path.lineTo(end)
            painter.drawPath(path)
            painter.drawLine(end, end + QPointF(-5, -4))
            painter.drawLine(end, end + QPointF(-5, 4))
        top = self.verticalScrollBar().value()
        bottom = top + self.viewport().height() - self.HEADER
        for task in self.visible_tasks:
            rect = positions[task['id']]
            if rect.bottom() < top or rect.top() > bottom:
                continue
            color = QColor('#94a3b8' if task.get('status') == 'Annulée' else '#20948b' if task.get('status') == 'Terminée'
                           else '#c76d13' if task.get('status') == 'Bloquée' else '#ce5860' if as_date(task['end']) < self.today
                           else '#006a7b' if task.get('status') == 'En cours' else '#426d95')
            pale = QColor(color)
            pale.setAlpha(65)
            painter.setPen(Qt.NoPen)
            painter.setBrush(pale)
            painter.drawRoundedRect(rect, 4, 4)
            progress = max(0, min(100, task.get('progress', 0)))
            full_left = (as_date(task['start']) - self.start).days * self.DAY
            full_width = ((as_date(task['end']) - as_date(task['start'])).days + 1) * self.DAY
            progress_width = max(0, min(rect.width(), full_left + full_width * progress / 100 - rect.left()))
            if progress_width:
                painter.setBrush(color)
                painter.drawRoundedRect(QRectF(rect.x(), rect.y(), progress_width, rect.height()), 4, 4)
            if rect.width() > 46:
                painter.setPen(QColor('#203e52'))
                painter.setFont(QFont('Segoe UI', 8, QFont.DemiBold))
                painter.drawText(rect, Qt.AlignCenter, f'{progress} %')
            painter.setBrush(QColor('#203e52'))
            painter.setPen(Qt.NoPen)
            overflow_left, overflow_right = self.overflow_flags(task)
            size = min(5, rect.width() / 3)
            if overflow_left:
                x, y = rect.left() + 1, rect.center().y()
                painter.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x + size, y - 5), QPointF(x + size, y + 5)]))
            if overflow_right:
                x, y = rect.right() - 1, rect.center().y()
                painter.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x - size, y - 5), QPointF(x - size, y + 5)]))
        if self.start <= self.today <= self.end:
            x = (self.today - self.start).days * self.DAY + self.DAY / 2
            painter.setPen(QPen(QColor('#c76d13'), 1.8, Qt.DashLine))
            painter.drawLine(QPointF(x, top), QPointF(x, top + self.viewport().height()))
        if not self.visible_tasks:
            painter.setPen(QColor('#718293'))
            painter.drawText(QRectF(self.horizontalScrollBar().value() + 18, 25, 430, 65),
                             Qt.TextWordWrap, 'Aucune tâche sur cette période. Choisissez une autre plage ou « Tout le projet ».')
        painter.restore()

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.viewport().rect(), QColor('white'))
        self._paint_body(painter)
        painter.fillRect(QRectF(0, self.HEADER, self.LEFT, self.viewport().height()), QColor('white'))
        painter.save()
        painter.setClipRect(QRectF(0, self.HEADER, self.LEFT, self.viewport().height() - self.HEADER))
        painter.translate(0, self.HEADER - self.verticalScrollBar().value())
        self._paint_rows(painter, left_panel=True)
        painter.restore()
        painter.fillRect(QRectF(0, 0, self.viewport().width(), self.HEADER), QColor('#f4f7fa'))
        self._paint_header(painter)
        painter.fillRect(QRectF(0, 0, self.LEFT, self.HEADER), QColor('#f4f7fa'))
        painter.setPen(QColor('#617688'))
        painter.setFont(QFont('Segoe UI', 9, QFont.DemiBold))
        painter.drawText(QRectF(16, 0, self.LEFT - 25, self.HEADER), Qt.AlignVCenter, 'TÂCHE / RESPONSABLE')
        painter.setPen(QColor('#dbe5eb'))
        painter.drawLine(self.LEFT, 0, self.LEFT, self.viewport().height())
        painter.drawLine(0, self.HEADER, self.viewport().width(), self.HEADER)


class CalendarPlanner(QWidget):
    selected = Signal(int)
    edit = Signal(int)
    range_changed = Signal()

    def __init__(self, tasks, parent=None, today=None, weekly_only=False):
        super().__init__(parent)
        self.tasks = list(tasks)
        self.weekly_only = weekly_only
        self._today_injected = today is not None
        self._today = today or date.today()
        self._revision = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        # Garder les raccourcis et leurs connexions dans un conteneur masqué,
        # sans réserver de hauteur dans le planning.
        self.secondary_filters = QWidget(self)
        secondary_layout = QVBoxLayout(self.secondary_filters)
        secondary_layout.setContentsMargins(0, 0, 0, 0)
        navigation = QHBoxLayout()
        for text, callback in [('‹ Mois précédent', lambda: self.move_month(-1)),
                               ('Aujourd’hui', self.go_today), ('Mois suivant ›', lambda: self.move_month(1))]:
            button = QPushButton(text)
            button.clicked.connect(callback)
            navigation.addWidget(button)
        navigation.addStretch()
        secondary_layout.addLayout(navigation)
        self.filters_bar = QWidget(self)
        dates = QHBoxLayout(self.filters_bar)
        dates.setContentsMargins(0, 0, 0, 0)
        self.start_edit, self.end_edit = QDateEdit(), QDateEdit()
        for title, editor in [('Début', self.start_edit), ('Fin', self.end_edit)]:
            editor.setDisplayFormat('dd/MM/yyyy')
            editor.setCalendarPopup(True)
            editor.setDateRange(QDate(1, 1, 1), QDate(9999, 12, 31))
            editor.setMinimumWidth(118)
            dates.addWidget(QLabel(title))
            dates.addWidget(editor)
        apply_button = QPushButton('Appliquer')
        apply_button.clicked.connect(lambda: self.apply_range())
        dates.addWidget(apply_button)
        if not weekly_only:
            dates.addWidget(QLabel('Vue'))
        self.mode_box = QComboBox()
        self.mode_box.addItems(('Semaine',) if weekly_only else SCALES)
        self.mode_box.setVisible(not weekly_only)
        dates.addWidget(self.mode_box)
        dates.addStretch()
        layout.addWidget(self.filters_bar)
        presets = QHBoxLayout()
        for text, callback in [('Ce mois', self.go_today), ('3 prochains mois', self.three_months), ('Tout le projet', self.whole_project)]:
            button = QPushButton(text)
            button.clicked.connect(callback)
            if text == '3 prochains mois':
                button.setToolTip('Le mois courant et les deux mois suivants.')
            presets.addWidget(button)
        presets.addStretch()
        secondary_layout.addLayout(presets)
        layout.addWidget(self.secondary_filters)
        self.secondary_filters.hide()
        self.range_error = QLabel()
        self.range_error.setObjectName('error')
        self.range_error.setWordWrap(True)
        self.range_error.hide()
        layout.addWidget(self.range_error)
        self.view = _CalendarCanvas(self.tasks, self._today, self)
        self.view.selected.connect(self.selected.emit)
        self.view.edit.connect(self.edit.emit)
        layout.addWidget(self.view, 1)
        self.summary = QLabel()
        self.summary.setObjectName('subtitle')
        self.summary.setStyleSheet('font-size:11px;')
        self.summary.setWordWrap(False)
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.summary)
        self.mode_box.currentTextChanged.connect(self._change_mode)
        self.set_range(*month_bounds(self._today), mode='Jour')
        revision = self._revision
        QTimer.singleShot(0, lambda: self.view.center_date(self._today) if self._revision == revision else None)

    @property
    def start(self):
        return self.view.start

    @property
    def end(self):
        return self.view.end

    @property
    def visible_tasks(self):
        return self.view.visible_tasks

    @property
    def active(self):
        return self.view.active

    @active.setter
    def active(self, tid):
        self.view.active = tid if any(t['id'] == tid for t in self.tasks) else None
        self.view.viewport().update()

    def select_task(self, tid):
        self.active = tid
        if tid in self.view.rows:
            top = self.view.rows[tid] * self.view.ROW
            bar = self.view.verticalScrollBar()
            if top < bar.value():
                bar.setValue(top)
            elif top + self.view.ROW > bar.value() + bar.pageStep():
                bar.setValue(top + self.view.ROW - bar.pageStep())

    def set_range(self, start, end, mode=None, center=None):
        start, end = validate_range(start, end)
        mode = 'Semaine' if self.weekly_only else mode or self.mode_box.currentText()
        if mode not in SCALES:
            raise ValueError('Choisissez la vue Jour, Semaine ou Mois.')
        self._revision += 1
        self.mode_box.blockSignals(True)
        self.mode_box.setCurrentText(mode)
        self.mode_box.blockSignals(False)
        self.start_edit.setDate(QDate(start.year, start.month, start.day))
        self.end_edit.setDate(QDate(end.year, end.month, end.day))
        self.view.set_range(start, end, mode)
        self.range_error.clear()
        self.range_error.hide()
        self.summary.setText(
            f'{len(self.visible_tasks)} tâche(s) sur la période · {self.view.days} jours · '
            f'Aujourd’hui (trait orange) : {self._today:%d/%m/%Y} · '
            'Clic : documents · Double-clic : fiche · Maj + molette : défilement horizontal'
        )
        self.summary.setToolTip(self.summary.text())
        if center is not None:
            self.view.center_date(center)
        self.range_changed.emit()

    def apply_range(self):
        try:
            self.set_range(self.start_edit.date().toPython(), self.end_edit.date().toPython())
            self.view.horizontalScrollBar().setValue(0)
            return True
        except ValueError as exc:
            self.range_error.setText(str(exc))
            self.range_error.show()
            return False

    def _change_mode(self, mode):
        offset = (self.view.horizontalScrollBar().value() + self.view.horizontalScrollBar().pageStep() / 2) / self.view.DAY
        anchor = self.start + timedelta(days=min(self.view.days - 1, max(0, int(offset))))
        self.set_range(self.start, self.end, mode, center=anchor)

    def go_today(self):
        if not self._today_injected:
            self._today = date.today()
        self.view.today = self._today
        self.set_range(*month_bounds(self._today), mode='Jour', center=self._today)

    def move_month(self, count):
        try:
            self.set_range(*month_bounds(add_months(self.start.replace(day=1), count)))
            self.view.horizontalScrollBar().setValue(0)
        except ValueError as exc:
            self.range_error.setText(str(exc))
            self.range_error.show()

    def three_months(self):
        try:
            start = self._today.replace(day=1)
            end = month_bounds(add_months(start, 2))[1]
            self.set_range(start, end, mode='Semaine', center=self._today)
        except ValueError as exc:
            self.range_error.setText(str(exc))
            self.range_error.show()

    def whole_project(self):
        start = min((as_date(t['start']) for t in self.tasks), default=self._today)
        end = max((as_date(t['end']) for t in self.tasks), default=self._today)
        days = (end - start).days + 1
        try:
            self.set_range(start, end, mode='Mois' if days > 180 else 'Semaine' if days > 45 else 'Jour')
            self.view.horizontalScrollBar().setValue(0)
        except ValueError as exc:
            self.range_error.setText(str(exc))
            self.range_error.show()

    def get_state(self):
        return {'start': self.start.isoformat(), 'end': self.end.isoformat(), 'mode': self.mode_box.currentText(),
                'horizontal_scroll': self.view.horizontalScrollBar().value(),
                'vertical_scroll': self.view.verticalScrollBar().value(), 'selected_task': self.active}

    def restore_state(self, state):
        try:
            if not isinstance(state, dict):
                return False
            start, end = validate_range(state['start'], state['end'])
            mode = state['mode']
            if mode not in SCALES:
                return False
            horizontal, vertical = max(0, int(state.get('horizontal_scroll', 0))), max(0, int(state.get('vertical_scroll', 0)))
            self.set_range(start, end, mode)
        except (ValueError, TypeError, KeyError, OverflowError):
            return False
        self.active = state.get('selected_task')
        revision = self._revision
        def restore_scroll():
            if self._revision == revision:
                self.view.horizontalScrollBar().setValue(horizontal)
                self.view.verticalScrollBar().setValue(vertical)
        restore_scroll()
        QTimer.singleShot(0, restore_scroll)
        return True
