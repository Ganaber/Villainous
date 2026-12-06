from enum import Enum

class TurnState(Enum):
    """The stage of the current player's turn.

    A normal turn moves through these stages in order::

        BEFORE_GAME
            -> START_OF_TURN    # conditions and pre-move actions (e.g. Prince John moves the Sheriff)
            -> MOVING           # the mover picks a new location
            -> ACTIONS          # actions printed on the current location
            -> DRAWING_CARDS    # refill the hand to HAND_SIZE, which closes the action phase
            -> END_OF_TURN      # last window for other players to resolve conditions

    ``DURING_CONDITION`` and ``PAUSED`` are interrupts, not steps in that chain.
    They freeze the current player's turn and resume the stage that was active.
    """

    BEFORE_GAME = -1        # Setup has not finished; no turn is running yet

    START_OF_TURN = 1       # Checking conditions and pre-move actions
    MOVING = 2              # Changing locations
    ACTIONS = 3             # Taking actions at current location
    DRAWING_CARDS = 4       # Drawing up to 4 to end turn
    END_OF_TURN = 5         # Turn has ended

    # During another player's condition. Freezes current player's turn
    DURING_CONDITION = 10
    PAUSED = 11

    @property
    def is_interrupt(self) -> bool:
        """True when the turn is frozen instead of advancing."""
        return self in (TurnState.DURING_CONDITION, TurnState.PAUSED)

    def next_stage(self) -> "TurnState | None":
        """The next stage of a normal turn, or None once the turn is over.

        Interrupts have no fixed successor; ``GameState`` restores the stage that
        was active when the interrupt began.
        """
        return _NEXT_STAGE.get(self)


# Linear progression of one player's turn. END_OF_TURN deliberately has no next
# stage: the turn ends and GameState starts the next player at START_OF_TURN.
_NEXT_STAGE: dict[TurnState, TurnState] = {
    TurnState.BEFORE_GAME: TurnState.START_OF_TURN,
    TurnState.START_OF_TURN: TurnState.MOVING,
    TurnState.MOVING: TurnState.ACTIONS,
    TurnState.ACTIONS: TurnState.DRAWING_CARDS,
    TurnState.DRAWING_CARDS: TurnState.END_OF_TURN,
}