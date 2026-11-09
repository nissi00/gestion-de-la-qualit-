"""Export vectoriel A4 paysage : périodes et lignes paginées, sans capture d'écran."""
from __future__ import annotations
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import floor
from pathlib import Path

from PySide6.QtCore import QByteArray, QIODevice, QMarginsF, QPointF, QRectF, QSaveFile, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath,
    QPageLayout, QPageSize, QPdfWriter, QPen, QPolygonF)
from branding import decode_logo
from calendar_view import MONTHS, SCALES, as_date, validate_range
from core import Error
from space_fields import space_caption

PAGE_W, PAGE_H = 841.8898, 595.2756
MARGIN, NAME_W = 28, 248
TABLE_Y, HEADER_H, FOOTER_Y = 147, 41, 560
BODY_H = FOOTER_Y - 14 - TABLE_Y - HEADER_H
CHART_W = PAGE_W - 2 * MARGIN - NAME_W
PDF_SCALES = {mode: value * .65 for mode, value in SCALES.items()}
MAX_PAGES = 500
COLORS = {'En cours': '#006a7b', 'À faire': '#426d95', 'Terminée': '#20948b',
          'Bloquée': '#c76d13', 'Annulée': '#94a3b8', 'Retard': '#ce5860'}


@dataclass(frozen=True)
class PlanningSnapshot:
    process: dict
    tasks: tuple
    start: date
    end: date
    mode: str
    today: date
    exported_at: datetime


def snapshot(process, tasks, start, end, mode, today=None, exported_at=None):
    start, end = validate_range(start, end)
    if mode not in SCALES:
        raise Error('Choisissez une vue Jour, Semaine ou Mois.')
    visible = tuple(deepcopy(t) for t in tasks if as_date(t['start']) <= end and as_date(t['end']) >= start)
    return PlanningSnapshot(deepcopy(process), visible, start, end, mode, today or date.today(),
                            exported_at or datetime.now().astimezone())


def font(size=9, bold=False):
    # Pixels logiques à 72 dpi : mêmes mesures à l'écran, dans les tests et dans le PDF.
    result = QFont(); result.setFamilies(['Segoe UI', 'DejaVu Sans', 'Arial']); result.setPixelSize(round(size))
    result.setBold(bold)
    return result


def wrapped(value, metrics, width):
    """Retours à la ligne mesurés, y compris les références sans espace."""
    lines = []
    for paragraph in str(value or '').splitlines() or ['']:
        line = ''
        for word in paragraph.split():
            candidate = (line + ' ' + word).strip()
            if metrics.horizontalAdvance(candidate) <= width:
                line = candidate; continue
            if line: lines.append(line); line = ''
            for character in word:
                if line and metrics.horizontalAdvance(line + character) > width:
                    lines.append(line); line = ''
                line += character
        lines.append(line)
    return lines or ['']


def row_layout(task):
    titles = wrapped(task['title'], QFontMetricsF(font(9, True)), NAME_W - 24)
    people = wrapped(task.get('assignee_name', ''), QFontMetricsF(font(8)), NAME_W - 24)
    document_line = 10 if task.get('doc_count') or task.get('required_doc') else 0
    return titles, people, max(54, 9 + len(titles) * 11 + len(people) * 10 + 23 + document_line)


def page_plan(data):
    day_width = PDF_SCALES[data.mode]
    days_per_page = max(1, floor(CHART_W / day_width))
    total_days = (data.end - data.start).days + 1
    periods = [(data.start + timedelta(days=i), min(days_per_page, total_days - i))
               for i in range(0, total_days, days_per_page)]
    groups, group, used = [], [], 0
    for task in data.tasks:
        titles, people, height = row_layout(task)
        if height > BODY_H:
            raise Error('Un intitulé est trop long pour le PDF. Raccourcissez-le avant l’export.')
        if group and used + height > BODY_H:
            groups.append(group); group, used = [], 0
        group.append((task, titles, people, height)); used += height
    groups.append(group)
    if len(periods) * len(groups) > MAX_PAGES:
        raise Error('Cet export dépasserait 500 pages. Réduisez la période ou choisissez la vue Semaine ou Mois.')
    return periods, groups, day_width


def _text(painter, rect, value, size=9, bold=False, color='#163a50', alignment=Qt.AlignLeft | Qt.AlignVCenter):
    painter.save(); painter.setClipRect(QRectF(*rect),Qt.IntersectClip)
    painter.setFont(font(size, bold)); painter.setPen(QColor(color))
    painter.drawText(QRectF(*rect), alignment, str(value))
    painter.restore()


def _line(painter, x1, y1, x2, y2, color='#e0e8ee', width=.5):
    painter.setPen(QPen(QColor(color), width)); painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _header(painter, data, image, start, end, period_index, period_count, first_row, count, page, total):
    painter.fillRect(QRectF(MARGIN, 19, PAGE_W - MARGIN * 2, 3), QColor('#006a7b'))
    _text(painter, (MARGIN, 29, 470, 17), 'PLANNING DU PROJET' if data.process['kind'] == 'Projet' else 'PLANNING DU PROCESSUS',
          9, True, '#006a7b')
    title_size = 15
    title_lines = wrapped(data.process['title'], QFontMetricsF(font(title_size, True)), 565)
    while len(title_lines) * (title_size + 2) > 38 and title_size > 8:
        title_size -= 1
        title_lines = wrapped(data.process['title'], QFontMetricsF(font(title_size, True)), 565)
    for i, line in enumerate(title_lines):
        _text(painter, (MARGIN, 48 + i * (title_size + 2), 565, title_size + 2), line, title_size, True)
    if image and not image.isNull():
        box = QRectF(PAGE_W - MARGIN - 155, 31, 155, 52)
        size = image.size().scaled(round(box.width()), round(box.height()), Qt.KeepAspectRatio)
        target = QRectF(box.right() - size.width(), box.y() + (box.height() - size.height()) / 2, size.width(), size.height())
        painter.drawImage(target, image)
    else:
        _text(painter, (PAGE_W - MARGIN - 150, 35, 150, 30), 'TECH SYSTÈMES', 12, True, '#004d79', Qt.AlignRight | Qt.AlignVCenter)
    caption = space_caption(data.process)
    if data.process.get('archived'): caption += ' · ESPACE ARCHIVÉ'
    _text(painter, (MARGIN, 87, PAGE_W - 2 * MARGIN, 23), caption, 8, alignment=Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap)
    _text(painter, (MARGIN, 111, PAGE_W - 2 * MARGIN, 14),
        f'Période sélectionnée : {data.start:%d/%m/%Y} - {data.end:%d/%m/%Y}    |    Vue : {data.mode}    |    {len(data.tasks)} tâche(s)', 9)
    end_row = min(first_row + count, len(data.tasks))
    _text(painter, (MARGIN, 129, PAGE_W - 2 * MARGIN, 14),
        f'Période {period_index}/{period_count} : {start:%d/%m/%Y} - {end:%d/%m/%Y}    |    '
        + (f'Tâches {first_row + 1} à {end_row} / {len(data.tasks)}' if data.tasks else 'Aucune tâche sur cette période'),
        8, False, '#617688')
    labels = [('En cours', '#006a7b'), ('À faire', '#426d95'), ('Terminée', '#20948b'),
              ('Bloquée', '#c76d13'), ('Retard', '#ce5860'), ('Annulée', '#94a3b8')]
    x = MARGIN
    for text, color in labels:
        painter.fillRect(QRectF(x, FOOTER_Y, 7, 7), QColor(color))
        _text(painter, (x + 11, FOOTER_Y - 3, 64, 13), text, 7.5); x += 78
    _text(painter, (x, FOOTER_Y - 3, PAGE_W - MARGIN - x, 13), 'Trait orange : aujourd’hui · Flèche : tâche prolongée', 7.5)
    _line(painter, MARGIN, 577, PAGE_W - MARGIN, 577)
    _text(painter, (MARGIN, 581, 650, 10), f'Tech Systèmes · Export du {data.exported_at:%d/%m/%Y à %H:%M %Z}', 7, False, '#617688')
    _text(painter, (PAGE_W - MARGIN - 90, 581, 90, 10), f'Page {page}/{total}', 7, False, '#617688', Qt.AlignRight | Qt.AlignVCenter)


def _calendar(painter, start, days, mode, day_width, rows):
    x0, y0 = MARGIN + NAME_W, TABLE_Y
    width, height = days * day_width, sum(row[3] for row in rows)
    painter.fillRect(QRectF(MARGIN, y0, NAME_W + width, HEADER_H), QColor('#edf4f7'))
    _text(painter, (MARGIN + 10, y0, NAME_W - 20, HEADER_H), 'TÂCHE / RESPONSABLE', 9, True)
    month_start = 0
    for i in range(days):
        current = start + timedelta(days=i)
        x = x0 + i * day_width
        if current.weekday() >= 5 and mode != 'Mois':
            painter.fillRect(QRectF(x, y0 + HEADER_H, day_width, height), QColor('#f6f8fa'))
        if i == 0 or current.day == 1 or mode == 'Jour' or mode == 'Semaine' and current.weekday() == 0:
            _line(painter, x, y0 + 21, x, y0 + HEADER_H + height)
        end_of_month = i == days - 1 or (start + timedelta(days=i + 1)).month != current.month
        if end_of_month:
            rect = (x0 + month_start * day_width + 3, y0 + 2, (i - month_start + 1) * day_width - 6, 18)
            month_text = MONTHS[current.month - 1] + ' ' + str(current.year)
            if rect[2] > 20:
                compact = QFontMetricsF(font(8, True)).horizontalAdvance(month_text) > rect[2]
                if compact:
                    rect = (rect[0]-2,rect[1],rect[2]+4,rect[3])
                fitted = current.strftime('%m/%y') if compact else month_text
                fitted = QFontMetricsF(font(7 if compact else 8, True)).elidedText(fitted, Qt.ElideRight, rect[2])
                _text(painter, rect, fitted, 7 if compact else 8, True)
            month_start = i + 1
        short_week = mode == 'Semaine' and days < 7
        if short_week:
            _line(painter,x,y0+21,x,y0+HEADER_H+height)
        tick = str(current.day) if mode == 'Jour' or short_week else current.strftime('%d/%m') if mode == 'Semaine' else str(current.day)
        show = mode == 'Jour' or short_week or mode == 'Semaine' and current.weekday() == 0 or mode == 'Mois' and current.day in (1, 15)
        if show:
            tick_width = day_width if mode == 'Jour' or short_week else min(43, width - i * day_width)
            if tick_width >= (8 if short_week else 12):
                _text(painter, (x, y0 + 22, tick_width, 17), tick, 7, alignment=Qt.AlignCenter)
    _line(painter, MARGIN, y0 + HEADER_H, x0 + width, y0 + HEADER_H)
    _line(painter, x0, y0, x0, y0 + HEADER_H + height)
    _line(painter, x0 + width, y0, x0 + width, y0 + HEADER_H + height)


def _rows(painter, data, start, days, day_width, rows):
    x0, y = MARGIN + NAME_W, TABLE_Y + HEADER_H
    end = start + timedelta(days=days - 1)
    bars, bar_plans = {}, []
    for index, (task, titles, people, height) in enumerate(rows):
        if index % 2:
            painter.fillRect(QRectF(MARGIN, y, NAME_W + days * day_width, height), QColor(245, 248, 250, 150))
        line_y = y + 5
        for line in titles:
            _text(painter, (MARGIN + 10, line_y, NAME_W - 22, 11), line, 9, True); line_y += 11
        for line in people:
            _text(painter, (MARGIN + 10, line_y, NAME_W - 22, 10), line, 8, color='#617688'); line_y += 10
        _text(painter, (MARGIN + 10, line_y + 1, NAME_W - 22, 10),
              f'{as_date(task["start"]):%d/%m/%Y} - {as_date(task["end"]):%d/%m/%Y}', 7.5, color='#617688')
        progress = max(0, min(100, task.get('progress', 0)))
        state = task['status'] + (' · Archivée' if task.get('archived') else '')
        _text(painter, (MARGIN + 10, line_y + 12, NAME_W - 22, 10), f'{state} · {progress} %', 7.5)
        document_note = f'Documents associés : {task.get("doc_count",0)}' if task.get('doc_count') else (
            'Document attendu' if task.get('required_doc') else '')
        if document_note:
            _text(painter, (MARGIN + 10, line_y + 22, NAME_W - 22, 10), document_note, 7.5, color='#617688')
        first, last = as_date(task['start']), as_date(task['end'])
        if first <= end and last >= start:
            left = x0 + (max(first, start) - start).days * day_width + 1
            right = x0 + ((min(last, end) - start).days + 1) * day_width - 1
            rect = QRectF(left, y + height / 2 - 8, max(1, right - left), 16)
            bars[task['id']] = rect
            bar_plans.append((task,rect,first,last,progress))
        y += height
        _line(painter, MARGIN, y, x0 + days * day_width, y)
    painter.save(); painter.setClipRect(QRectF(x0, TABLE_Y + HEADER_H, days * day_width, y - TABLE_Y - HEADER_H))
    for task, *_ in rows:
        if task.get('predecessor') in bars and task['id'] in bars:
            source, target = bars[task['predecessor']], bars[task['id']]
            painter.setPen(QPen(QColor('#8799a6'), .7)); painter.setBrush(Qt.NoBrush)
            path = QPainterPath(QPointF(source.right(), source.center().y()))
            elbow = max(source.right() + 5, target.left() - 5)
            path.lineTo(elbow, source.center().y()); path.lineTo(elbow, target.center().y()); path.lineTo(target.left(), target.center().y())
            painter.drawPath(path)
            _line(painter, target.left(), target.center().y(), target.left() - 3, target.center().y() - 2, '#8799a6', .7)
            _line(painter, target.left(), target.center().y(), target.left() - 3, target.center().y() + 2, '#8799a6', .7)
    if start <= data.today <= end:
        x = x0 + ((data.today - start).days + .5) * day_width
        painter.setPen(QPen(QColor('#c76d13'), 1, Qt.DashLine))
        painter.drawLine(QPointF(x, TABLE_Y + HEADER_H), QPointF(x, y))
    # Dessiner les barres après les dépendances pour laisser les pourcentages lisibles.
    for task, rect, first, last, progress in bar_plans:
        color = COLORS.get(task['status'], '#426d95')
        if task['status'] not in ('Terminée', 'Annulée', 'Bloquée') and last < data.today: color = COLORS['Retard']
        pale = QColor(color); pale.setAlpha(65)
        painter.setPen(Qt.NoPen); painter.setBrush(pale); painter.drawRoundedRect(rect, 3, 3)
        full_left = x0 + (first - start).days * day_width
        full_width = ((last - first).days + 1) * day_width
        done = max(0, min(rect.width(), full_left + full_width * progress / 100 - rect.left()))
        if done:
            painter.setBrush(QColor(color)); painter.drawRoundedRect(QRectF(rect.x(), rect.y(), done, rect.height()), 3, 3)
        if rect.width() >= 32:
            caption = QRectF(rect.center().x() - 14, rect.center().y() - 6, 28, 12)
            painter.setBrush(QColor(255,255,255,235)); painter.drawRoundedRect(caption,2,2)
            _text(painter, (caption.x(),caption.y(),caption.width(),caption.height()), f'{progress} %', 7.5, alignment=Qt.AlignCenter)
        painter.setBrush(QColor('#163a50')); painter.setPen(Qt.NoPen)
        size = min(4, rect.width() / 3)
        for overflow, edge, direction in [(first < start, rect.left() + 1, 1), (last > end, rect.right() - 1, -1)]:
            if overflow:
                painter.drawPolygon(QPolygonF([QPointF(edge, rect.center().y()),
                    QPointF(edge + direction * size, rect.center().y() - 4), QPointF(edge + direction * size, rect.center().y() + 4)]))
    painter.restore()
    if not rows:
        _text(painter, (MARGIN + 12, TABLE_Y + HEADER_H + 18, PAGE_W - 2 * MARGIN - 24, 24),
              'Aucune tâche ne correspond à la période sélectionnée.', 10, color='#617688')


def export_pdf(output, data, branding=None):
    periods, groups, day_width = page_plan(data)
    image = QImage()
    if branding and branding.get('content'):
        image = QImage.fromData(QByteArray(decode_logo(branding['content'])), 'PNG')
        if image.isNull(): raise Error('Le logo est illisible. Réimportez-le dans l’administration.')
    target = QSaveFile(str(Path(output)))
    if not target.open(QIODevice.WriteOnly):
        raise Error('Impossible de créer le PDF. Choisissez un dossier accessible et fermez le fichier s’il est déjà ouvert.')
    painter = QPainter()
    try:
        writer = QPdfWriter(target)
        writer.setResolution(72)
        writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Landscape, QMarginsF(0, 0, 0, 0)))
        writer.setTitle('Planning - ' + data.process['title']); writer.setCreator('Tech Process - Tech Systèmes')
        if not painter.begin(writer): raise Error('Impossible de démarrer l’export PDF.')
        painter.setRenderHint(QPainter.Antialiasing)
        total, page = len(periods) * len(groups), 0
        for period_index, (start, days) in enumerate(periods, 1):
            first_row = 0
            for rows in groups:
                if page and not writer.newPage(): raise Error('Impossible d’ajouter une page au PDF.')
                page += 1
                painter.fillRect(QRectF(0,0,PAGE_W,PAGE_H),QColor('white'))
                _header(painter, data, image, start, start + timedelta(days=days - 1), period_index,
                        len(periods), first_row, len(rows), page, total)
                _calendar(painter, start, days, data.mode, day_width, rows)
                _rows(painter, data, start, days, day_width, rows)
                first_row += len(rows)
        painter.end()
        del writer  # Terminer le catalogue PDF avant la validation du fichier atomique.
        if not target.commit(): raise Error('L’enregistrement du PDF a échoué.')
        return total
    except Exception:
        if painter.isActive(): painter.end()
        target.cancelWriting()
        raise
