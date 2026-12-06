from enum import Enum

class TriggerType(Enum):
    """When a card's effect fires.

    ON_DISCARD is only for a card discarded *from the board*, not from hand.
    """

    ON_PLAY = 1
    ON_DISCARD = 2
    ON_BOARD = 3
    ON_MOVE = 4
    ON_ACTIVATE = 5