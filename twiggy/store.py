"""SQLite persistence and accounts around the in-memory Ordering rules."""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3

from .data import load
from .models import Cart, Profile
from .ordering import Order, OrderError, Ordering

DIETS = {"veg", "jain", "eggetarian", "nonveg"}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class Store(Ordering):
    def __init__(self, path=None):
        restaurants, dishes, self.source = load()
        super().__init__(restaurants, dishes)
        self.db = sqlite3.connect(path or os.environ.get("DB_PATH", "twiggy.db"), check_same_thread=False)
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, email TEXT UNIQUE, password TEXT, profile TEXT);
          CREATE TABLE IF NOT EXISTS tokens(hash TEXT PRIMARY KEY, user_id TEXT);
          CREATE TABLE IF NOT EXISTS carts(user_id TEXT PRIMARY KEY, body TEXT);
          CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, user_id TEXT, items TEXT, total INT, status TEXT);""")
        for uid, body in self.db.execute("SELECT * FROM carts"):
            b = json.loads(body)
            self.carts[uid] = Cart(b["restaurant_id"], b["items"], set(b["avoid"]))
        for oid, uid, items, total, status in self.db.execute("SELECT * FROM orders"):
            self.orders[oid] = Order(oid, uid, json.loads(items), total, status)

    def _write(self, sql, *args):
        with self.db:
            self.db.execute(sql, args)

    def save_cart(self, uid):
        c = self.carts.get(uid, Cart())
        self._write("REPLACE INTO carts VALUES(?,?)", uid, json.dumps(
            {"restaurant_id": c.restaurant_id, "items": c.items, "avoid": sorted(c.avoid)}))

    def save_order(self, o):
        self._write("REPLACE INTO orders VALUES(?,?,?,?,?)", o.id, o.user_id,
                    json.dumps(o.items), o.total, o.status)

    # accounts
    @staticmethod
    def clean_profile(p):
        diet = str(p.get("diet", "")).lower().replace("-", "")
        if diet not in DIETS:
            raise OrderError("diet must be veg, jain, eggetarian or nonveg")
        return {"diet": diet, "allergens": [str(a) for a in p.get("allergens") or []],
                "city": str(p.get("city") or "Hyderabad"), "address": str(p.get("address") or ""),
                "budget": int(p["budget"]) if p.get("budget") else None}

    def create_user(self, profile, email=None, password=None):
        uid, salt = secrets.token_hex(8), secrets.token_bytes(16)
        stored = None
        if password is not None:
            stored = salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()
        try:
            self._write("INSERT INTO users VALUES(?,?,?,?)", uid, email, stored,
                        json.dumps(self.clean_profile(profile)))
        except sqlite3.IntegrityError:
            raise OrderError("email already registered")
        return uid

    def login(self, email, password):
        row = self.db.execute("SELECT id, password FROM users WHERE email=?", (email,)).fetchone()
        if row and row[1]:
            salt, digest = row[1].split(":")
            got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()
            if hmac.compare_digest(got, digest):
                return row[0]
        raise OrderError("wrong email or password")

    def new_token(self, uid):
        token = secrets.token_urlsafe(32)
        self._write("INSERT INTO tokens VALUES(?,?)", sha(token), uid)
        return token

    def raw_profile(self, uid):
        return json.loads(self.db.execute("SELECT profile FROM users WHERE id=?", (uid,)).fetchone()[0])

    def update_profile(self, uid, p):
        self._write("UPDATE users SET profile=? WHERE id=?", json.dumps(self.clean_profile(p)), uid)

    def user_for(self, token):
        row = self.db.execute("SELECT user_id FROM tokens WHERE hash=?", (sha(token),)).fetchone()
        if not row:
            return None
        p = self.raw_profile(row[0])
        return Profile(row[0], p["diet"], frozenset(p["allergens"]), p["budget"])

    # persisted versions of the mutations
    def add_to_cart(self, user, dish_id, quantity=1, extra_allergens=()):
        cart = super().add_to_cart(user, dish_id, quantity, extra_allergens)
        self.save_cart(user.user_id)
        return cart

    def place_order(self, user, confirmation_id, confirmed_total=None):
        order = super().place_order(user, confirmation_id, confirmed_total)
        self.save_order(order)
        self.save_cart(user.user_id)
        return order

    def cancel_order(self, user, order_id):
        order = super().cancel_order(user, order_id)
        self.save_order(order)
        return order

    def advance(self, order_id):
        order = super().advance(order_id)
        self.save_order(order)
        return order

    # search
    def centre(self, city):
        rs = [r for r in self.restaurants.values() if r.city.lower() == city.lower()]
        if not rs:
            return None
        return sum(r.lat for r in rs) / len(rs), sum(r.lon for r in rs) / len(rs)
