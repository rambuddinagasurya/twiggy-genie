from dataclasses import dataclass, field


@dataclass(frozen=True)
class Profile:
    user_id: str
    diet: str                      # veg | jain | eggetarian | nonveg
    allergens: frozenset[str] = frozenset()
    budget: int | None = None


@dataclass(frozen=True)
class Dish:
    id: str
    restaurant_id: str
    name: str
    price: int                     # rupees
    food_type: str                 # veg | egg | nonveg
    jain: bool
    allergens: frozenset[str] | None   # None means unknown
    prep_minutes: int
    spice: int = 0


@dataclass(frozen=True)
class Restaurant:
    id: str
    name: str
    is_open: bool
    lat: float
    lon: float
    city: str = "Hyderabad"
    cuisine: str = ""
    rating: float = 0.0
    description: str = ""


@dataclass
class Cart:
    restaurant_id: str | None = None
    items: dict[str, int] = field(default_factory=dict)   # dish_id -> quantity
    avoid: set[str] = field(default_factory=set)         # allergens said in chat
