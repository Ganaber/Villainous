from engine.location import Location
from engine.game_object import GameObject

# Board layout and art only. The mover's position is part of the current player state, so it lives in Player object
class Board(GameObject):
    """Layout and art for one realm. Locations are fixed; card state lives on them."""

    def __init__(self, locations: list[Location], front_image_path: str,
                 back_image_path: str | None = None, mover_image_path: str = "") -> None:
        super().__init__(front_image_path, back_image_path)
        self.locations: list[Location] = list(locations)
        self.mover_image_path: str = mover_image_path

    def get_location(self, location: str | Location | int) -> Location:
        """Look up a location by name, object, or index."""
        if isinstance(location, Location):
            if location in self.locations:
                return location
            raise ValueError(f"Location not on this board: {location.name}")
        if isinstance(location, int):
            return self.location_at(location)
        for board_location in self.locations:
            if board_location.name == location:
                return board_location
        raise ValueError(f"Location not found: {location}")

    def location_at(self, index: int) -> Location:
        if not 0 <= index < len(self.locations):
            raise IndexError(f"location index {index} is outside 0..{len(self.locations) - 1}")
        return self.locations[index]

    def index_of(self, location: str | Location) -> int:
        if isinstance(location, Location):
            return self.locations.index(location)
        for i, board_location in enumerate(self.locations):
            if board_location.name == location:
                return i
        raise ValueError(f"Location not found: {location}")

    def contains(self, name: str) -> bool:
        return any(location.contains(name) for location in self.locations)

    # Linear adjacency: the neighbours on either side of the row. Raises on unknown names.
    def get_adjacent_locations(self, location: str | Location) -> list[Location]:
        i = self.index_of(location)
        adjacent: list[Location] = []
        if i > 0:
            adjacent.append(self.locations[i - 1])
        if i + 1 < len(self.locations):
            adjacent.append(self.locations[i + 1])
        return adjacent

    def __len__(self) -> int:
        return len(self.locations)

    def __iter__(self):
        return iter(self.locations)
