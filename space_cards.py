"""Cartes compactes : titres lisibles, quatre colonnes, détails publics en infobulle."""
import html
from PySide6.QtCore import Qt,QEvent
from PySide6.QtWidgets import QLabel,QVBoxLayout,QSizePolicy
from widgets import Card,label,button
from space_fields import space_kind_label


class CardText(QLabel):
    def __init__(self,text,lines=1,name='',parent=None):
        super().__init__(parent);self.full_text=' '.join(str(text).split());self.lines=lines
        self.setObjectName(name);self.setTextFormat(Qt.PlainText)
        self.setAlignment(Qt.AlignLeft|Qt.AlignTop);self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.setAccessibleName(self.full_text)
        self.setToolTip('<qt>'+html.escape(str(text))+'</qt>');self.fit_text()
    def fit_text(self):
        metrics=self.fontMetrics();width=max(1,self.contentsRect().width());rest=self.full_text;rows=[]
        for _ in range(self.lines-1):
            if metrics.horizontalAdvance(rest)<=width:break
            end=1
            while end<len(rest) and metrics.horizontalAdvance(rest[:end+1])<=width:end+=1
            cut=rest.rfind(' ',0,end+1)
            if cut<=0:cut=end
            rows.append(rest[:cut].rstrip());rest=rest[cut:].lstrip()
        rows.append(metrics.elidedText(rest,Qt.ElideRight,width))
        self.setText('\n'.join(rows));self.setFixedHeight(metrics.lineSpacing()*self.lines+2)
    def resizeEvent(self,event):
        super().resizeEvent(event);self.fit_text()
    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type() in (QEvent.FontChange,QEvent.StyleChange) and hasattr(self,'full_text'):self.fit_text()


class SpaceCard(Card):
    def __init__(self,space,open_space,parent=None):
        super().__init__(parent);self.setObjectName('homeSpaceCard')
        self.setMinimumWidth(0);self.setFixedHeight(212)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);self.setCursor(Qt.PointingHandCursor)
        self.activated.connect(open_space)
        self.setToolTip('<qt><b>'+html.escape(space['title'])+'</b><br>'+html.escape(space['description'])+'</qt>')
        layout=QVBoxLayout(self);layout.setContentsMargins(12,12,12,12);layout.setSpacing(6)
        chip=label(space_kind_label(space['kind']).upper(),'chip');chip.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Fixed)
        if space['kind']=='Projet':chip.setStyleSheet('background:#fff1df;color:#a85d11;padding:3px 6px;border-radius:5px;font-size:9px;font-weight:700;')
        else:chip.setStyleSheet('padding:3px 6px;font-size:9px;')
        layout.addWidget(chip)
        self.title_label=CardText(space['title'],2,'homeCardTitle',self);layout.addWidget(self.title_label)
        if space['kind']!='Projet':
            self.family_label=CardText(space.get('process_family') or 'Famille non renseignée',1,'homeCardFamily',self)
            layout.addWidget(self.family_label)
        layout.addStretch(1)
        self.owner_label=CardText('Coordinateur · '+space['owner_name'],2,'subtitle',self);layout.addWidget(self.owner_label)
        self.open_button=button('Ouvrir l’espace  →',open_space);self.open_button.setObjectName('cardOpen')
        self.open_button.setStyleSheet('padding:7px 8px;font-size:12px;');layout.addWidget(self.open_button)
