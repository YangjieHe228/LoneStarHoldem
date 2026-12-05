class PokerError(Exception):
    """Base error for the poker core."""


class IllegalActionError(PokerError):
    """Raised when an action violates the frozen betting rules."""


class GameStateError(PokerError):
    """Raised when an operation is not valid for the current state."""
