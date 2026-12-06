from abc import ABC

# Abstract base class for all game objects that are shown in the UI
class GameObject(ABC):
    """Base for anything the UI draws: boards, cards and tokens.

    Holds presentation references only. Game rules never read these, and they are
    plain strings so the engine stays importable without pygame.
    """

    def __init__(self, front_image_path: str, back_image_path: str | None = None) -> None:
        self.front_image_path: str = front_image_path
        self.back_image_path: str | None = back_image_path