"""The eight MCP tools. Every call is tied to the bearer token's user.

Restaurant descriptions are deliberately never returned: they are free text
from third parties and some contain instructions aimed at the model."""
from dataclasses import asdict

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel

from . import guardrails
from .ordering import OrderError, eta_minutes


class RestaurantOut(BaseModel):
    id: str
    name: str
    cuisine: str
    rating: float
    is_open: bool
    eta_minutes: int


class DishOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    price: int
    food_type: str
    jain: bool
    allergens: list[str] | None
    spice: int
    eta_minutes: int


class SearchOut(BaseModel):
    restaurants: list[RestaurantOut]
    dishes: list[DishOut]


class MenuOut(BaseModel):
    dishes: list[DishOut]
    hidden_for_safety: int


class CartLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    price: int


class CartOut(BaseModel):
    restaurant: str | None
    lines: list[CartLine]
    total: int


class PreviewOut(CartOut):
    confirmation_id: str
    over_budget: bool
    needs_total_confirmation: bool


class OrderOut(BaseModel):
    order_id: str
    status: str
    total: int


def build(store):
    mcp = FastMCP("twiggy", stateless_http=True, json_response=True, streamable_http_path="/mcp",
                  transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    def who(ctx: Context):
        header = ctx.request_context.request.headers.get("authorization", "")
        user = store.user_for(header.removeprefix("Bearer ").strip())
        if user is None:
            raise OrderError("missing or invalid bearer token")
        return user

    def place_of(user):
        city = store.raw_profile(user.user_id)["city"]
        centre = store.centre(city)
        if centre is None:
            raise OrderError(f"no restaurants in {city}")
        return city, centre

    def dish_out(d, centre):
        r = store.restaurants[d.restaurant_id]
        return DishOut(id=d.id, restaurant_id=r.id, name=d.name, price=d.price, food_type=d.food_type,
                       jain=d.jain, spice=d.spice,
                       allergens=None if d.allergens is None else sorted(d.allergens),
                       eta_minutes=eta_minutes(r, d.prep_minutes, *centre))

    def cart_out(user):
        cart = store.cart(user)
        lines = [CartLine(dish_id=i, name=store.dishes[i].name, quantity=q, price=store.dishes[i].price)
                 for i, q in cart.items.items()]
        name = store.restaurants[cart.restaurant_id].name if cart.restaurant_id else None
        return CartOut(restaurant=name, lines=lines, total=sum(x.quantity * x.price for x in lines))

    @mcp.tool()
    def search_restaurants(ctx: Context, query: str = "", cuisine: str = "", veg_only: bool = False,
                           max_price: int | None = None, min_rating: float = 0,
                           max_eta_minutes: int | None = None, min_spice: int = 0,
                           avoid_allergens: list[str] | None = None) -> SearchOut:
        """Find open restaurants and dishes safe for this user in their city.
        query matches dish or restaurant names. min_spice is 0 to 5; use 3 for "spicy"."""
        user = who(ctx)
        city, centre = place_of(user)
        found, restaurants = [], {}
        q = query.lower()
        for d in store.dishes.values():
            r = store.restaurants[d.restaurant_id]
            if not r.is_open or r.city.lower() != city.lower() or r.rating < min_rating:
                continue
            if cuisine.lower() not in r.cuisine.lower() or (q and q not in f"{d.name} {r.name}".lower()):
                continue
            if (veg_only and d.food_type != "veg") or d.spice < min_spice:
                continue
            if max_price is not None and d.price > max_price:
                continue
            if guardrails.violations(user, d, avoid_allergens or ()):
                continue
            out = dish_out(d, centre)
            if max_eta_minutes is not None and out.eta_minutes > max_eta_minutes:
                continue
            found.append((r.rating, out))
            restaurants[r.id] = r
        found.sort(key=lambda x: (-x[0], x[1].price))
        dishes = [d for _, d in found[:8]]
        return SearchOut(dishes=dishes, restaurants=[
            RestaurantOut(**{k: v for k, v in asdict(restaurants[i]).items() if k in RestaurantOut.model_fields},
                          eta_minutes=min(d.eta_minutes for d in dishes if d.restaurant_id == i))
            for i in dict.fromkeys(d.restaurant_id for d in dishes)])

    @mcp.tool()
    def get_menu(ctx: Context, restaurant_id: str) -> MenuOut:
        """Dishes at one restaurant that are safe for this user."""
        user = who(ctx)
        _, centre = place_of(user)
        if restaurant_id not in store.restaurants:
            raise OrderError("unknown restaurant")
        all_ = [d for d in store.dishes.values() if d.restaurant_id == restaurant_id]
        safe = [dish_out(d, centre) for d in all_ if not guardrails.violations(user, d, store.cart(user).avoid)]
        return MenuOut(dishes=safe, hidden_for_safety=len(all_) - len(safe))

    @mcp.tool()
    def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1,
                    avoid_allergens: list[str] | None = None) -> CartOut:
        """Set the quantity of a dish in the cart (0 removes it). Pass any allergen
        the user mentioned in avoid_allergens."""
        user = who(ctx)
        store.add_to_cart(user, dish_id, quantity, avoid_allergens or ())
        return cart_out(user)

    @mcp.tool()
    def view_cart(ctx: Context) -> CartOut:
        """Show the current cart."""
        return cart_out(who(ctx))

    @mcp.tool()
    def preview_order(ctx: Context) -> PreviewOut:
        """Price the cart and get a confirmation id. Show this to the user and wait for a yes."""
        user = who(ctx)
        p = store.preview_order(user)
        return PreviewOut(**cart_out(user).model_dump(), confirmation_id=p["confirmation_id"],
                          over_budget=p["over_budget"], needs_total_confirmation=p["needs_total_confirmation"])

    @mcp.tool()
    def place_order(ctx: Context, confirmation_id: str, confirmed_total: int | None = None) -> OrderOut:
        """Place the previewed order, only after the user says yes. Above 2000 rupees,
        pass the total the user confirmed as confirmed_total."""
        o = store.place_order(who(ctx), confirmation_id, confirmed_total)
        return OrderOut(order_id=o.id, status=o.status, total=o.total)

    @mcp.tool()
    def track_order(ctx: Context, order_id: str) -> OrderOut:
        """Current status of an order."""
        o = store.track_order(who(ctx), order_id)
        return OrderOut(order_id=o.id, status=o.status, total=o.total)

    @mcp.tool()
    def cancel_order(ctx: Context, order_id: str) -> OrderOut:
        """Cancel an order that is not yet being prepared."""
        o = store.cancel_order(who(ctx), order_id)
        return OrderOut(order_id=o.id, status=o.status, total=o.total)

    mcp.cart_out = cart_out
    return mcp
