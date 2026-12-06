from .game_object import GameObject


class Token(GameObject):
    """A non-card marker (puppies, poison, trust, fire...). Art is optional."""

    def __init__(self, name: str, front_image_path: str = "", back_image_path: str | None = None) -> None:
        super().__init__(front_image_path, back_image_path)
        self.name: str = name

    def __repr__(self) -> str:
        return f"Token({self.name!r})"