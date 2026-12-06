

class Resource:
    """A named counter that never drops below zero (Power, Poison, Trust...)."""

    def __init__(self, starting_amount: int, name: str = "Resource") -> None:
        self.name: str = name
        self.amount: int = max(0, starting_amount)

    def gain_resource(self, amount: int) -> int:
        if amount < 0:
            raise ValueError(f"Cannot gain a negative amount of {self.name}: {amount}")
        self.amount += amount
        return self.amount

    # Overspending clamps to zero, so "lose N" effects are safe when you have less.
    def spend_resource(self, amount: int) -> int:
        if amount < 0:
            raise ValueError(f"Cannot spend a negative amount of {self.name}: {amount}")
        self.amount = max(0, self.amount - amount)
        return self.amount

    def can_afford(self, amount: int) -> bool:
        return self.amount >= amount

    def set_resource(self, amount: int) -> int:
        self.amount = max(0, amount)
        return self.amount

    def __repr__(self) -> str:
        return f"Resource({self.name!r}, {self.amount})"