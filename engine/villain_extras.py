from enum import Enum

class VillainExtras(Enum):
    """Keys for villain-specific pieces stored in ``Villain.extras``.

    These are the *kinds* of extra, not the extras themselves. A villain only
    fills in the keys it uses, e.g. ``{VillainExtras.RESOURCES: poison}``.
    """

    DECK = 1
    # Facilier's Fortune Pile
    # Yzma's Fate Deck???
    # Madam Mim's Transformation Deck
    # Tamatoa's Maui Deck

    RESOURCES = 2
    # Evil Queen's Poison
    # Mother Gothel's Trust

    TOKENS = 3
    # Cruella's Puppy Tokens
    # Pete's Goal Tokens
    # Gaston's Obstacle Tokens
    # Horned King's Black Cauldron
    # King Candy's Racer Token
    # Shere Kahn's Fire Tokens
    # Davy Jones' Treasure Tokens
    # Ernesto de la Cruz's Picture Cards
    # Hans' Frozen Rings

    HERO = 4
    # Mother Gothel's Rapunzel
    # Lotso's Buzz Lightyear
    # Syndrome's Omnidroids
    # Oogie Boogie's Sandy Claws