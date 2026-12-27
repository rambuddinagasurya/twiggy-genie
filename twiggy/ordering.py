"""Cart, preview and order. The confirmation id is enforced here, in code."""
import hashlib
import json
import math
import secrets
import time
from dataclasses import dataclass

from . import guardrails
from .models import Cart, Dish, Profile, Restaurant

HIGH_VALUE = 2000
TTL_SECONDS = 300
MINUTES_PER_KM = 4          # assumption: about 15 km/h in city traffic
STATES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
CANCELLABLE = {"PLACED", "ACCEPTED"}


class OrderError(Exception):
    pass


def eta_minutes(r: Restaurant, prep: int, lat: float, lon: float) -> int:
    p1, p2 = math.radians(r.lat), math.radians(lat)
    a = (math.sin((p2 - p1) / 2) ** 2 +
         math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon - r.lon) / 2) ** 2)
    km = 12742 * math.asin(math.sqrt(a))
    return prep + math.ceil(km * MINUTES_PER_KM)


@dataclass
class Order:
    id: str
    user_id: str
    items: dict[str, int]
    total: int
    status: str = "PLACED"


class Ordering:
    """In-memory store; a database version must keep confirmation use atomic."""

    def __init__(self, restaurants, dishes, clock=time.time):
        self.restaurants: dict[str, Restaurant] = {r.id: r for r in restaurants}
        self.dishes: dict[str, Dish] = {d.id: d for d in dishes}
        self.clock = clock
        self.carts: dict[str, Cart] = {}
        self.confirmations: dict[str, tuple[str, str, float]] = {}
        self.orders: dict[str, Order] = {}

    def cart(self, user: Profile) -> Cart:
        return self.carts.setdefault(user.user_id, Cart())

    def _check(self, user: Profile, dish_id: str, extra=()) -> Dish:
        dish = self.dishes.get(dish_id)
        if dish is None:
            raise OrderError("unknown dish")
        if not self.restaurants[dish.restaurant_id].is_open:
            raise OrderError("restaurant is closed")
        problems = guardrails.violations(user, dish, extra)
        if problems:
            raise OrderError(f"blocked: {'; '.join(problems)}")
        return dish

    def add_to_cart(self, user, dish_id, quantity=1, extra_allergens=()):
        """Sets the quantity for a dish; 0 removes it."""
        cart = self.cart(user)
        if quantity == 0:
            cart.items.pop(dish_id, None)
            if not cart.items:
                cart.restaurant_id = None
            return cart
        if not 1 <= quantity <= 50:
            raise OrderError("quantity must be between 0 and 50")
        avoid = cart.avoid | {guardrails.normalise(a) for a in extra_allergens}
        dish = self._check(user, dish_id, avoid)
        cart.avoid = avoid
        for other in cart.items:
            self._check(user, other, avoid)
        if cart.restaurant_id not in (None, dish.restaurant_id):
            raise OrderError("cart has items from another restaurant")
        cart.restaurant_id = dish.restaurant_id
        cart.items[dish_id] = quantity
        return cart

    def _priced(self, user):
        cart = self.cart(user)
        if not cart.items:
            raise OrderError("cart is empty")
        lines = sorted((i, q, self._check(user, i, cart.avoid).price) for i, q in cart.items.items())
        total = sum(q * p for _, q, p in lines)
        digest = hashlib.sha256(json.dumps(lines).encode()).hexdigest()
        return lines, total, digest

    def preview_order(self, user):
        lines, total, digest = self._priced(user)
        cid = secrets.token_urlsafe(16)
        self.confirmations[cid] = (user.user_id, digest, self.clock() + TTL_SECONDS)
        return {"confirmation_id": cid, "total": total,
                "lines": [{"dish_id": i, "quantity": q, "price": p} for i, q, p in lines],
                "over_budget": user.budget is not None and total > user.budget,
                "needs_total_confirmation": total > HIGH_VALUE}

    def place_order(self, user, confirmation_id, confirmed_total=None):
        entry = self.confirmations.get(confirmation_id)
        if entry is None or entry[0] != user.user_id:
            raise OrderError("invalid confirmation id")
        _, digest, expires = entry
        if self.clock() >= expires:
            del self.confirmations[confirmation_id]
            raise OrderError("confirmation expired, preview again")
        lines, total, now = self._priced(user)      # re-runs every guardrail
        if now != digest:
            del self.confirmations[confirmation_id]
            raise OrderError("cart or price changed, preview again")
        if total > HIGH_VALUE and confirmed_total != total:
            raise OrderError(f"total is above {HIGH_VALUE}; ask the user to confirm {total}")
        del self.confirmations[confirmation_id]     # single use
        order = Order(secrets.token_hex(8), user.user_id,
                      {i: q for i, q, _ in lines}, total)
        self.orders[order.id] = order
        self.carts[user.user_id] = Cart()
        return order

    def track_order(self, user, order_id):
        order = self.orders.get(order_id)
        if order is None or order.user_id != user.user_id:
            raise OrderError("order not found")
        return order

    def cancel_order(self, user, order_id):
        order = self.track_order(user, order_id)
        if order.status not in CANCELLABLE:
            raise OrderError(f"cannot cancel once {order.status}")
        order.status = "CANCELLED"
        return order

    def advance(self, order_id):
        """One simulator tick."""
        order = self.orders[order_id]
        if order.status in STATES[:-1]:
            order.status = STATES[STATES.index(order.status) + 1]
        return order
