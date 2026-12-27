import pytest

from twiggy.models import Dish, Profile, Restaurant
from twiggy.ordering import OrderError, Ordering, TTL_SECONDS

R = [Restaurant("r1", "Open", True, 17.44, 78.38),
     Restaurant("r2", "Shut", False, 17.44, 78.38)]


def dish(i, price=200, food="veg", jain=False, allergens=frozenset(), r="r1"):
    return Dish(i, r, i, price, food, jain, allergens, 15)


D = [dish("paneer", allergens=frozenset({"dairy"})),
     dish("satay", allergens=frozenset({"Peanuts"})),
     dish("mystery", allergens=None), dish("omelette", food="egg"),
     dish("feast", price=1100), dish("closed", r="r2")]
U = Profile("u1", "veg", frozenset({"peanut"}), 500)
V = Profile("u2", "veg")


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def shop():
    return Ordering(R, D, Clock())


@pytest.mark.parametrize("dish_id", ["satay", "mystery", "omelette", "closed", "nope"])
def test_unsafe_dishes_are_refused(shop, dish_id):
    with pytest.raises(OrderError):
        shop.add_to_cart(U, dish_id)


def test_allergen_said_in_chat_is_enforced(shop):
    with pytest.raises(OrderError):
        shop.add_to_cart(U, "paneer", extra_allergens=["milk"])


def test_order_needs_a_valid_single_use_confirmation(shop):
    shop.add_to_cart(U, "paneer")
    with pytest.raises(OrderError):
        shop.place_order(U, "made-up")
    cid = shop.preview_order(U)["confirmation_id"]
    with pytest.raises(OrderError):
        shop.place_order(V, cid)
    order = shop.place_order(U, cid)
    with pytest.raises(OrderError):
        shop.place_order(U, cid)
    with pytest.raises(OrderError):
        shop.track_order(V, order.id)


def test_expired_and_stale_confirmations_fail(shop):
    shop.add_to_cart(U, "paneer")
    cid = shop.preview_order(U)["confirmation_id"]
    shop.add_to_cart(U, "paneer", 2)
    with pytest.raises(OrderError, match="changed"):
        shop.place_order(U, cid)
    cid = shop.preview_order(U)["confirmation_id"]
    shop.clock.now += TTL_SECONDS
    with pytest.raises(OrderError, match="expired"):
        shop.place_order(U, cid)


def test_high_value_needs_the_total_repeated(shop):
    shop.add_to_cart(U, "feast", 2)
    p = shop.preview_order(U)
    assert p["needs_total_confirmation"] and p["over_budget"]
    with pytest.raises(OrderError):
        shop.place_order(U, p["confirmation_id"])
    assert shop.place_order(U, p["confirmation_id"], 2200).total == 2200


def test_lifecycle_and_cancel(shop):
    shop.add_to_cart(U, "paneer")
    order = shop.place_order(U, shop.preview_order(U)["confirmation_id"])
    shop.advance(order.id)
    shop.advance(order.id)
    assert order.status == "PREPARING"
    with pytest.raises(OrderError):
        shop.cancel_order(U, order.id)
