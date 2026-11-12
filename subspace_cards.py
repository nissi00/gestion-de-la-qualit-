"""Cartes des enfants directs ; la grille s'adapte à sa seule largeur disponible."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QGridLayout, QLayout, QSizePolicy
from space_cards import SpaceCard


class SubspaceCards(QWidget):
    MAX_COLUMNS = 5
    MIN_CARD_WIDTH = 190

    def __init__(self, spaces, open_space, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Minimum)
        self.grid = QGridLayout(self)
        self.grid.setSizeConstraint(QLayout.SetNoConstraint)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(12)
        self.grid.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.cards = []
        self.columns = 0
        for space in spaces:
            card = SpaceCard(space, lambda *_,pid=space['id']: open_space(pid), self)
            card.setProperty('space_id',space['id'])
            self.cards.append(card)
        self.reflow()

    def reflow(self):
        available = max(1, self.contentsRect().width())
        spacing = self.grid.horizontalSpacing()
        columns = min(self.MAX_COLUMNS, max(1, (available + spacing) // (self.MIN_CARD_WIDTH + spacing)))
        if columns == self.columns:
            return
        self.columns = columns
        while self.grid.count():
            self.grid.takeAt(0)
        for i in range(self.MAX_COLUMNS + 1):
            self.grid.setColumnStretch(i, 0)
            self.grid.setColumnMinimumWidth(i, 0)
        for i, card in enumerate(self.cards):
            card.setMinimumWidth(self.MIN_CARD_WIDTH)
            card.setMaximumWidth(290)
            self.grid.addWidget(card, i // columns, i % columns)
        for i in range(min(columns, len(self.cards))):
            self.grid.setColumnStretch(i, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()
