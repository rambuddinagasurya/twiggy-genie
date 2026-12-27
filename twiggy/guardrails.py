"""Safety rules. Pure functions over structured fields only.

Restaurant and dish descriptions are never read here, so text injected into
them cannot change a decision. Anything unknown is refused (fail closed).
"""
from .models import Dish, Profile

ALIASES = {"peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
           "milk": "dairy", "lactose": "dairy", "eggs": "egg", "wheat": "gluten",
           "soya": "soy", "tree nuts": "tree_nut", "nuts": "tree_nut",
           "cashew": "tree_nut", "almond": "tree_nut"}
ALLOWED_FOOD = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"},
                "nonveg": {"veg", "egg", "nonveg"}}


def normalise(allergen: str) -> str:
    a = allergen.strip().lower()
    return ALIASES.get(a, a)


def violations(profile: Profile, dish: Dish, extra_allergens=()) -> list[str]:
    """Why this dish must not be added. extra_allergens are ones said in chat;
    they can only tighten the profile, never loosen it."""
    out = []
    if profile.diet not in ALLOWED_FOOD:
        return [f"unknown diet '{profile.diet}'"]
    if dish.food_type not in ALLOWED_FOOD[profile.diet]:
        out.append(f"{dish.food_type} dish breaks {profile.diet} diet")
    if profile.diet == "jain" and not dish.jain:
        out.append("not Jain-friendly")
    avoid = {normalise(a) for a in (*profile.allergens, *extra_allergens)}
    if avoid:
        if dish.allergens is None:
            out.append("allergen information missing")
        else:
            hit = avoid & {normalise(a) for a in dish.allergens}
            if hit:
                out.append("contains " + ", ".join(sorted(hit)))
    return out
