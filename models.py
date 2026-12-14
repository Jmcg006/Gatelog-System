"""Model classes: Visitor (abstract), Guest, ParentVisitor, Delivery, VisitorPass, Staff."""
import hashlib
import hmac
import secrets
from abc import ABC, abstractmethod
from datetime import datetime

TIME_FMT = "%Y-%m-%d %H:%M:%S"


def now_str():
    return datetime.now().strftime(TIME_FMT)


def parse_time(text):
    return datetime.strptime(text, TIME_FMT)


# ----------------------------------------------------------------------------
# Visitor hierarchy  (Abstraction + Inheritance + Polymorphism + Encapsulation)
# ----------------------------------------------------------------------------
class Visitor(ABC):
    """Abstract base class: what every kind of visitor must provide."""

    TYPE = ""        # overridden by each subclass
    FIELDS = ()      # ((key, label), ...) extra questions for this visitor type

    def __init__(self, name, **info):
        self._name = (name or "").strip()                       # private data
        self._info = {k: (info.get(k) or "").strip() for k, _ in self.FIELDS}
        self.validate()

    # --- encapsulation: read-only access through properties ---
    @property
    def name(self):
        return self._name

    @property
    def visitor_type(self):
        return self.TYPE

    @property
    def info(self):
        return dict(self._info)

    def validate(self):
        if not self._name:
            raise ValueError("Name is required.")
        for key, label in self.FIELDS:
            if not self._info[key]:
                raise ValueError(f"{label} is required.")

    # --- abstraction: every subclass MUST implement these ---
    @abstractmethod
    def purpose(self):
        """Short purpose of the visit (saved in the log)."""

    @abstractmethod
    def describe(self):
        """Details of the visit (saved in the log)."""

    @staticmethod
    def create(visitor_type, name, **info):
        """Factory: build the right subclass from a type name."""
        for cls in Visitor.__subclasses__():
            if cls.TYPE == visitor_type:
                return cls(name, **info)
        raise ValueError(f"Unknown visitor type: {visitor_type}")

    @staticmethod
    def types():
        return [cls.TYPE for cls in Visitor.__subclasses__()]

    @staticmethod
    def fields_for(visitor_type):
        for cls in Visitor.__subclasses__():
            if cls.TYPE == visitor_type:
                return cls.FIELDS
        return ()


class Guest(Visitor):
    TYPE = "Guest"
    FIELDS = (("person", "Person / office to visit"), ("reason", "Reason for visit"))

    def purpose(self):
        return self._info["reason"]

    def describe(self):
        return f"Visiting {self._info['person']}"


class ParentVisitor(Visitor):
    TYPE = "Parent"
    FIELDS = (("student", "Student's name"), ("section", "Student's grade / section"),
              ("reason", "Reason for visit"))

    def purpose(self):
        return f"Parent visit: {self._info['reason']}"

    def describe(self):
        return f"Parent of {self._info['student']} ({self._info['section']})"


class Delivery(Visitor):
    TYPE = "Delivery"
    FIELDS = (("company", "Company / courier"), ("item", "Item being delivered"),
              ("recipient", "Recipient / office"))

    def purpose(self):
        return f"Delivery of {self._info['item']}"

    def describe(self):
        return f"{self._info['company']} for {self._info['recipient']}"


# ----------------------------------------------------------------------------
# VisitorPass
# ----------------------------------------------------------------------------
class VisitorPass:
    PREFIX = "GATELOG:"
    ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no confusing 0/O/1/I

    def __init__(self, pass_id, code, visitor_id, visitor_type, name, purpose, details,
                 created_at, expires_at, status, used_at=None, log_id=None):
        self.pass_id, self.code, self.visitor_id = pass_id, code, visitor_id
        self.visitor_type, self.name = visitor_type, name
        self.purpose, self.details = purpose, details
        self.created_at, self.expires_at = created_at, expires_at
        self.status, self.used_at, self.log_id = status, used_at, log_id

    @classmethod
    def new_code(cls):
        return "".join(secrets.choice(cls.ALPHABET) for _ in range(10))

    @classmethod
    def payload(cls, code):
        """Text stored inside the QR image."""
        return cls.PREFIX + code

    @classmethod
    def clean_code(cls, scanned):
        text = (scanned or "").strip().upper()
        return text[len(cls.PREFIX):] if text.startswith(cls.PREFIX) else text

    def is_past_expiry(self):
        return parse_time(self.expires_at) < datetime.now()


# ----------------------------------------------------------------------------
# Staff  (encapsulated password)
# ----------------------------------------------------------------------------
class Staff:
    MIN_PASSWORD = 6

    def __init__(self, staff_id, name, username, password_hash=""):
        self.staff_id, self.name, self.username = staff_id, name, username
        self.__hash = password_hash          # private: never shown or returned

    @staticmethod
    def hash_password(password):
        salt = secrets.token_hex(8)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
        return f"{salt}${digest}"

    def check_password(self, password):
        try:
            salt, digest = self.__hash.split("$", 1)
        except ValueError:
            return False
        test = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
        return hmac.compare_digest(test, digest)
