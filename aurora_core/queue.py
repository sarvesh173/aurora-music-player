from __future__ import annotations
import random
from dataclasses import dataclass, field

@dataclass
class PlayQueue:
    items: list[str] = field(default_factory=list)
    index: int = -1
    shuffle: bool = False
    repeat: str = "off"  # off | all | one
    _rng: random.Random = field(default_factory=random.Random, repr=False)

    @property
    def current(self):
        return self.items[self.index] if 0 <= self.index < len(self.items) else None
    def add(self, path, *, next_up=False):
        if next_up and self.items:
            self.items.insert(self.index + 1, path)
        else:
            self.items.append(path)
            if self.index < 0:
                self.index = 0
        return len(self.items)
    def clear(self):
        self.items.clear(); self.index = -1
    def remove(self, pos1: int):
        i = pos1 - 1
        if not 0 <= i < len(self.items):
            raise IndexError("queue position out of range")
        removed = self.items.pop(i)
        if i < self.index:
            self.index -= 1
        elif i == self.index and self.index >= len(self.items):
            self.index = len(self.items) - 1
        return removed
    def next(self):
        if not self.items:
            return None
        if self.repeat == "one":
            return self.current
        if self.shuffle and len(self.items) > 1:
            choices = [i for i in range(len(self.items)) if i != self.index]
            self.index = self._rng.choice(choices)
        elif self.index + 1 < len(self.items):
            self.index += 1
        elif self.repeat == "all":
            self.index = 0
        else:
            return None
        return self.current
    def previous(self):
        if not self.items:
            return None
        self.index = max(0, self.index - 1)
        return self.current
    def to_dict(self):
        return {"items": list(self.items), "index": self.index,
                "current": self.current, "shuffle": self.shuffle,
                "repeat": self.repeat, "length": len(self.items)}
