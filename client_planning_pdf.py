"""Planning client vectoriel : tâches, mois/semaines, légende et repères d'export.

Les responsabilités, documents, commentaires et indicateurs internes ne sont
jamais dessinés. Les options ne modifient aucune tâche du planning de travail.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QByteArray, QIODevice, QMarginsF, QPointF, QRectF, QSaveFile, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen

from branding import decode_logo
from core import Error
from planning_pdf import snapshot as planning_snapshot, font, wrapped, PAGE_W, PAGE_H, MAX_PAGES

MARGIN, NAME_W, TABLE_Y = 28, 242, 30
CLIENT_COLUMNS = (("Équipements concernés", "equipment", 106), ("Acteurs", "actors", 83))
BASELINE = "#a9b5c5"
CHART_W = PAGE_W - 2 * MARGIN - NAME_W
LEGEND_Y, WEEKS_PER_PAGE = 483, 26
COLORS = {'done': '#548235', 'current': '#ffc000', 'future': '#0070c0', 'delivery': '#ff0000'}
MONTHS = ('Janvier','Février','Mars','Avril','Mai','Juin','Juillet','Août','Septembre','Octobre','Novembre','Décembre')


@dataclass(frozen=True)
class ExportOptions:
    delivery: date | None = None
    vacations: tuple = ()
    author: str = ''
    revision: str = ''
    remark: str = ''


@dataclass(frozen=True)
class ClientSnapshot:
    process: dict
    tasks: tuple
    start: date
    end: date
    today: date
    exported_at: datetime
    options: ExportOptions
    client: bool


def parse_date(value):
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(value.strip(), '%d/%m/%Y').date() if '/' in value else date.fromisoformat(value.strip())
    except (ValueError, TypeError, AttributeError):
        raise Error('Saisissez une date valide au format jj/mm/aaaa.') from None


def parse_options(delivery='', vacations=''):
    ranges = []
    for line in vacations.splitlines():
        if not line.strip():
            continue
        parts = line.split(' - ')
        if len(parts) != 2:
            raise Error('Vacances : une période par ligne, par exemple 21/12/2026 - 03/01/2027.')
        first, last = map(parse_date, parts)
        if last < first:
            raise Error('La fin des vacances doit suivre leur début.')
        ranges.append((first, last))
    if len(ranges) > 100:
        raise Error('Cent périodes de vacances maximum par export.')
    return ExportOptions(parse_date(delivery) if delivery.strip() else None, tuple(ranges))


def snapshot(process, tasks, start, end, mode='Semaine', today=None, exported_at=None, options=None, *,
             client=False, baseline=None):
    base = planning_snapshot(process, tasks, start, end, mode, today, exported_at)
    options = options or ExportOptions()
    if options.delivery and not base.start <= options.delivery <= base.end:
        raise Error('La date de livraison doit appartenir à la période exportée.')
    baseline = baseline or {}
    active = []
    for task in tasks:
        if task.get('archived') or task.get('status') == 'Annulée':
            continue
        initial = baseline.get(str(task['id'])) if client else None
        dates = [initial, (task['start'], task['end'])] if initial else [(task['start'], task['end'])]
        if any(parse_date(first) <= base.end and parse_date(last) >= base.start for first, last in dates):
            active.append(dict(task, initial_dates=initial))
    return ClientSnapshot(base.process, tuple(active), base.start, base.end, base.today, base.exported_at, options, client)


def week_start(value):
    return value - timedelta(days=value.weekday())


def row_layout(task, client):
    names = wrapped(task['title'], QFontMetricsF(font(9, True)), NAME_W - 16)
    columns = [names]
    if client:
        for _, field, width in CLIENT_COLUMNS:
            columns.append(wrapped(task.get(field, ''), QFontMetricsF(font(8)), width - 10))
    return columns, max(25, max(map(len, columns)) * 12 + 10)


def header_layout(data):
    lines=wrapped('PLANNING '+data.process['title'],QFontMetricsF(font(9,True)),NAME_W-12)
    return lines,max(24,len(lines)*11+6)+22


def page_plan(data):
    first = week_start(data.start)
    weeks = ((data.end - first).days // 7) + 1
    periods = [(first + timedelta(weeks=i), min(WEEKS_PER_PAGE, weeks-i))
               for i in range(0, weeks, WEEKS_PER_PAGE)]
    groups, group, height = [], [], 0
    available=LEGEND_Y-18-TABLE_Y-header_layout(data)[1]
    for task in data.tasks:
        lines, size = row_layout(task, data.client)
        if size > available:
            raise Error('Un nom de tâche est trop long pour le PDF client.')
        if group and height + size > available:
            groups.append(group); group, height = [], 0
        group.append((task, lines, size)); height += size
    groups.append(group)
    if len(periods) * len(groups) > MAX_PAGES:
        raise Error('Cet export dépasserait 500 pages. Réduisez la période sélectionnée.')
    return periods, groups, None


def text(painter, rectangle, value, size=9, bold=False, color='#171717', align=Qt.AlignCenter):
    painter.save(); rect=QRectF(*rectangle); painter.setClipRect(rect, Qt.IntersectClip)
    painter.setFont(font(size, bold)); painter.setPen(QColor(color))
    painter.drawText(rect, align, str(value)); painter.restore()


def line(painter, x1, y1, x2, y2):
    painter.setPen(QPen(QColor('#171717'), .7))
    painter.drawLine(QPointF(x1,y1), QPointF(x2,y2))


def hatch(painter, rect):
    painter.save(); painter.setClipRect(rect, Qt.IntersectClip)
    painter.fillRect(rect, QColor('white')); painter.setPen(QPen(QColor('#333333'), 1.6))
    offset = -rect.height()
    while offset <= rect.width():
        painter.drawLine(QPointF(rect.left()+offset, rect.bottom()), QPointF(rect.left()+offset+rect.height(), rect.top()))
        offset += 6
    painter.restore()


def _table(painter, data, first, count, rows):
    extra_width = sum(width for _, _, width in CLIENT_COLUMNS) if data.client else 0
    chart_width = CHART_W - extra_width
    day_w = chart_width / (count * 7)
    cell_w = day_w * 7
    heading,head_h=header_layout(data)
    month_h=head_h-22
    x0, y0 = MARGIN + NAME_W + extra_width, TABLE_Y + head_h
    height = sum(size for _,_,size in rows) or 30
    # Les mois sont rattachés au lundi de chaque semaine, les semaines sont ISO.
    start_month = 0
    for i in range(count):
        current = first + timedelta(weeks=i)
        month_date=max(data.start,current)
        boundary = i == count-1 or (first + timedelta(weeks=i+1)).month != month_date.month
        if boundary:
            x = x0 + start_month*cell_w; width=(i-start_month+1)*cell_w
            label=MONTHS[month_date.month-1].capitalize()+' '+str(month_date.year)
            metrics=QFontMetricsF(font(8))
            if metrics.horizontalAdvance(label) > width-6:
                label=month_date.strftime('%m/%Y')
            if metrics.horizontalAdvance(label)>width-4:label=month_date.strftime('%m')
            text(painter,(x+2,TABLE_Y+1,width-4,month_h-1),label,8)
            line(painter,x,TABLE_Y,x,TABLE_Y+month_h)
            start_month=i+1
        text(painter,(x0+i*cell_w,TABLE_Y+month_h,cell_w,22),f'S{current.isocalendar().week:02d}',8)
    for i, part in enumerate(heading):
        text(painter,(MARGIN+5,TABLE_Y+(month_h-len(heading)*11)/2+i*11,NAME_W-10,11),part,9,True)
    text(painter,(MARGIN,TABLE_Y+month_h,NAME_W,22),'Tâches',9,True)
    if data.client:
        offset = MARGIN + NAME_W
        for caption, _, width in CLIENT_COLUMNS:
            text(painter, (offset, TABLE_Y + month_h, width, 22), caption, 8, True)
            line(painter, offset, TABLE_Y, offset, y0 + height)
            offset += width
        project_meta = '  |  '.join(value for value in (
            'Rédacteur : ' + data.options.author if data.options.author else '',
            'Indice : ' + data.options.revision if data.options.revision else ''
        ) if value)
        text(painter, (MARGIN, 8, PAGE_W - 2 * MARGIN, 18), project_meta, 9,
             align=Qt.AlignLeft | Qt.AlignVCenter)
    y=y0
    for task, columns, size in rows:
        left, right = max(date.fromisoformat(task['start']),data.start), min(date.fromisoformat(task['end']),data.end)
        total_days=(date.fromisoformat(task['end'])-date.fromisoformat(task['start'])).days+1
        progress=max(0,min(100,task.get('progress',0)))
        done=task.get('status')=='Terminée' or progress==100
        running=task.get('status') in ('En cours','Bloquée') or progress>0
        color=COLORS['done'] if done else COLORS['current'] if running else COLORS['future']
        start_x=x0+max(0,(left-first).days)*day_w
        end_x=x0+min(count*7,(right-first).days+1)*day_w
        initial = task.get('initial_dates')
        bar_height = size - 6 if initial else size
        if initial:
            initial_left = max(first, data.start, parse_date(initial[0]))
            initial_right = min(data.end, parse_date(initial[1]))
            initial_start_x = x0 + (initial_left - first).days * day_w
            initial_end_x = x0 + min(count * 7, (initial_right - first).days + 1) * day_w
            if initial_end_x > initial_start_x:
                painter.fillRect(QRectF(initial_start_x, y + bar_height, initial_end_x - initial_start_x, 6),
                                 QColor(BASELINE))
        if end_x>start_x:
            painter.fillRect(QRectF(start_x,y,end_x-start_x,bar_height),QColor(color))
            if running and not done and progress:
                done_days=total_days*progress/100
                done_x=x0+((date.fromisoformat(task['start'])-first).days+done_days)*day_w
                if done_x>start_x:
                    painter.fillRect(QRectF(start_x,y,min(end_x,done_x)-start_x,bar_height),QColor(COLORS['done']))
        names = columns[0]
        for i,name in enumerate(names):
            text(painter,(MARGIN+7,y+(size-len(names)*12)/2+i*12,NAME_W-14,12),name,9,True)
        offset = MARGIN + NAME_W
        for parts, (_, _, width) in zip(columns[1:], CLIENT_COLUMNS):
            for i, part in enumerate(parts):
                text(painter, (offset + 4, y + (size - len(parts) * 12) / 2 + i * 12, width - 8, 12), part, 8)
            offset += width
        y+=size
        line(painter,MARGIN,y,x0+chart_width,y)
    if not rows:
        text(painter,(MARGIN,y0,PAGE_W-2*MARGIN,30),'Aucune tâche sur cette période.',9)
    # Les repères occupent la colonne de semaine comme sur le modèle transmis.
    for i in range(count):
        current=first+timedelta(weeks=i)
        last_ordinal=min(date.max.toordinal(),current.toordinal()+6)
        last=date.fromordinal(last_ordinal)
        rectangle=QRectF(x0+i*cell_w,y0,cell_w,height)
        if any(a<=last and b>=current for a,b in data.options.vacations):
            hatch(painter,rectangle)
        if data.options.delivery and current<=data.options.delivery<=last:
            painter.fillRect(rectangle,QColor(COLORS['delivery']))
        line(painter,x0+i*cell_w,TABLE_Y+month_h,x0+i*cell_w,y0+height)
    if data.client:
        y = y0
        for task, _, size in rows:
            marker = task.get('planning_marker')
            if marker:
                when = parse_date(task['end'])
                index = (when - first).days // 7
                if data.start <= when <= data.end and 0 <= index < count:
                    rectangle = (x0 + index * cell_w + 1, y + (size - 13) / 2, cell_w - 2, 13)
                    painter.fillRect(QRectF(*rectangle), QColor('#fff2be'))
                    text(painter, rectangle, marker, 7, True)
            y += size
    for yline in (TABLE_Y,TABLE_Y+month_h,y0,y0+height):
        line(painter,MARGIN,yline,x0+chart_width,yline)
    line(painter,MARGIN,TABLE_Y,MARGIN,y0+height)
    line(painter,x0,TABLE_Y,x0,y0+height)
    line(painter,x0+chart_width,TABLE_Y,x0+chart_width,y0+height)
    # Redessiner les séparations après les aplats de vacances/livraison.
    y=y0
    for _,_,size in rows:
        y+=size;line(painter,MARGIN,y,x0+chart_width,y)


def _footer(painter,data,image,first,count,page,total):
    entries=[('delivery','Rouge : livraison'),('vacations','Périodes de vacances'),
             ('done','Opérations déjà réalisées'),('current','Opérations en cours'),('future','Opérations à venir')]
    if data.client:
        if any(task.get('initial_dates') for task in data.tasks):
            entries.append(('initial', 'Planning initial validé'))
        entries.append(('marker', 'LDP : levée de préalable · PA : point d’arrêt'))
    legend_height = 11 if data.client else 14
    for i,(kind,caption) in enumerate(entries):
        y=LEGEND_Y+i*legend_height
        cell=QRectF(MARGIN,y,34,legend_height)
        colors = {**COLORS, 'initial': BASELINE, 'marker': '#fff2be'}
        hatch(painter,cell) if kind=='vacations' else painter.fillRect(cell,QColor(colors[kind]))
        text(painter,(MARGIN+38,y,227,legend_height),caption,8,True,align=Qt.AlignLeft|Qt.AlignVCenter)
        line(painter,MARGIN,y,MARGIN+270,y)
        line(painter,MARGIN,y,MARGIN,y+legend_height)
        line(painter,MARGIN+34,y,MARGIN+34,y+legend_height)
        line(painter,MARGIN+270,y,MARGIN+270,y+legend_height)
    line(painter,MARGIN,LEGEND_Y+len(entries)*legend_height,MARGIN+270,LEGEND_Y+len(entries)*legend_height)
    if not image.isNull():
        size=image.size().scaled(125,64,Qt.KeepAspectRatio)
        painter.drawImage(QRectF(PAGE_W-MARGIN-size.width(),LEGEND_Y,size.width(),size.height()),image)
    else:
        text(painter,(PAGE_W-MARGIN-160,LEGEND_Y,160,40),'TECH SYSTÈMES',14,True,'#006a7b',Qt.AlignRight|Qt.AlignVCenter)
    end=date.fromordinal(min(data.end.toordinal(),first.toordinal()+count*7-1))
    start=max(data.start,first)
    detail=f'Période : {start:%d/%m/%Y} - {end:%d/%m/%Y}'
    if data.process.get('case_number'):
        detail+='  |  Affaire : '+data.process['case_number']
    if data.options.delivery:
        text(painter,(MARGIN+286,LEGEND_Y,210,24),f'Livraison : {data.options.delivery:%d/%m/%Y}',8,align=Qt.AlignLeft|Qt.AlignVCenter)
    if data.client and data.options.remark:
        lines = wrapped('Remarque : ' + data.options.remark, QFontMetricsF(font(8)), 330)
        for i, value in enumerate(lines):
            text(painter,(MARGIN+286,LEGEND_Y+25+i*9,330,9),value,8,align=Qt.AlignLeft | Qt.AlignVCenter)
    text(painter,(MARGIN,566,PAGE_W-2*MARGIN,12),detail,8,align=Qt.AlignLeft|Qt.AlignVCenter)
    text(painter,(MARGIN,581,550,10),f'Planning - {data.process["title"]}',7,align=Qt.AlignLeft|Qt.AlignVCenter)
    text(painter,(PAGE_W-MARGIN-180,581,180,10),f'{data.exported_at:%d/%m/%Y}  |  Page {page}/{total}',7,align=Qt.AlignRight|Qt.AlignVCenter)


def export_pdf(output,data,branding=None):
    periods,groups,_=page_plan(data)
    image=QImage()
    if branding and branding.get('content'):
        image=QImage.fromData(QByteArray(decode_logo(branding['content'])),'PNG')
        if image.isNull():raise Error('Le logo est illisible. Réimportez-le dans l’administration.')
    target=QSaveFile(str(Path(output)))
    if not target.open(QIODevice.WriteOnly):
        raise Error('Impossible de créer le PDF. Choisissez un dossier accessible et fermez le PDF déjà ouvert.')
    painter=QPainter()
    try:
        writer=QPdfWriter(target);writer.setResolution(72)
        writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4),QPageLayout.Landscape,QMarginsF(0,0,0,0)))
        writer.setTitle('Planning - '+data.process['title']);writer.setCreator('Tech Process - Tech Systèmes')
        if not painter.begin(writer):raise Error('Impossible de démarrer l’export PDF.')
        painter.setRenderHint(QPainter.Antialiasing)
        total=len(periods)*len(groups);page=0
        for first,count in periods:
            for rows in groups:
                if page and not writer.newPage():raise Error('Impossible d’ajouter une page au PDF.')
                page+=1;painter.fillRect(QRectF(0,0,PAGE_W,PAGE_H),QColor('white'))
                _table(painter,data,first,count,rows)
                _footer(painter,data,image,first,count,page,total)
        painter.end();del writer
        if not target.commit():raise Error('L’enregistrement du PDF a échoué.')
        return total
    except Exception:
        if painter.isActive():painter.end()
        target.cancelWriting();raise
