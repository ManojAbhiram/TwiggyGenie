"""Strict input gates and machine-readable result contracts for the eight MCP tools."""

from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from .rules import normalize_allergen

Diet = Literal["jain", "veg", "eggetarian", "nonveg", "egg"]
Allergens = Annotated[list[Annotated[str, AfterValidator(normalize_allergen)]], Field(max_length=24)]
Price = Annotated[int, Field(ge=0, le=10_000_000)]
Quantity = Annotated[int, Field(ge=1, le=100)]
Spice = Annotated[int, Field(ge=0, le=5)]
Minutes = Annotated[int, Field(ge=1, le=1440)]
DishID = Annotated[str, Field(pattern=r"^D[0-9]{4}$")]
Ref = Annotated[str, Field(min_length=1, max_length=160)]


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Patch(Args):
    max_total: Price | None = None
    inclusive: bool | None = None
    exclude_allergens: Allergens | None = None
    unverified_exclusion: bool | None = Field(
        default=None,
        description="Set true when an exclusion cannot be checked against the menu. Only a new meal clears it.",
        json_schema_extra={"const": True},
    )
    diet: Diet | None = None
    min_spice: Spice | None = None
    max_spice: Spice | None = None
    max_eta: Minutes | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if not self.model_fields_set or any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError("Each meal limit needs an explicit value")
        if self.inclusive is not None and self.max_total is None:
            raise ValueError("Specify max_total with inclusive")
        if self.unverified_exclusion is False:
            raise ValueError("An unverified exclusion lasts until the next meal")
        return self


class Filters(Args):
    query: str = Field(default="", max_length=150)
    city: str | None = Field(default=None, max_length=50)
    cuisine: str | None = Field(default=None, max_length=60)
    diet: Diet | None = None
    min_rating: float = Field(default=0, ge=0, le=5)
    min_price: Price = 0
    max_price: Price | None = None
    max_spice: Spice | None = None
    min_spice: Spice | None = None
    max_eta: Minutes | None = None
    exclude_allergens: Allergens = Field(default_factory=list)
    quantity: Quantity = 1


class Search(Filters):
    open_only: bool = True
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=20)
    dish_limit: int = Field(default=6, ge=1, le=25)


class Menu(Filters):
    restaurant_id: str = Field(pattern=r"^R[0-9]{3}$")


class Write(Args):
    request_id: Ref | None = None


class Line(Args):
    dish_id: DishID
    quantity: Quantity = 1


class Edit(Write):
    """Use an expected revision on every edit except a simple add."""

    operation: Literal[
        "add",
        "add_many",
        "set",
        "remove",
        "swap",
        "set_constraints",
        "restrict",
        "approve_budget",
        "replace_restaurant",
        "start_new_order",
    ] = "add"
    dish_id: DishID | None = None
    previous_dish_id: DishID | None = None
    quantity: Quantity | None = None
    constraints: Patch | None = None
    expected_revision: int | None = Field(default=None, ge=0)
    decision_id: Ref | None = Field(
        default=None,
        description="Required for approve_budget and replace_restaurant. Use the current proposal's ID.",
    )
    amount: Price | None = None
    lines: list[Line] | None = Field(default=None, min_length=1, max_length=25)
    items: list[Line] | None = Field(
        default=None,
        min_length=1,
        max_length=25,
        description="For add_many, supply each dish once with the quantity to add.",
    )

    @model_validator(mode="after")
    def variant(self) -> Self:
        if self.operation != "add" and self.expected_revision is None:
            raise ValueError("Request view_cart and include expected_revision")
        required, optional = {
            "add": ({"dish_id"}, {"quantity", "constraints"}),
            "add_many": ({"items"}, {"constraints"}),
            "set": ({"dish_id", "quantity"}, {"constraints"}),
            "remove": ({"dish_id"}, set()),
            "swap": ({"dish_id", "previous_dish_id"}, {"quantity", "constraints"}),
            "set_constraints": ({"constraints"}, set()),
            "restrict": ({"constraints"}, set()),
            "approve_budget": ({"amount"}, {"decision_id"}),
            "replace_restaurant": ({"lines"}, {"decision_id"}),
            "start_new_order": (set(), set()),
        }[self.operation]
        payload = self.model_fields_set - {"operation", "expected_revision", "request_id"}
        if not required <= payload or payload - required - optional:
            raise ValueError(f"Wrong fields for operation {self.operation}")
        if any(getattr(self, k) is None for k in payload):
            raise ValueError("Omit optional fields instead of supplying null")
        entries = self.lines or self.items
        if entries and len({item.dish_id for item in entries}) != len(entries):
            raise ValueError("Supply each dish once and combine quantities")
        return self


class Preview(Write):
    action: Literal["preview", "decline"] = "preview"
    expected_revision: int | None = Field(default=None, ge=0)
    confirmation_id: Ref | None = None
    decision_id: Ref | None = None

    @model_validator(mode="after")
    def variant(self) -> Self:
        if self.action == "decline" and not self.confirmation_id:
            raise ValueError("Decline requires confirmation_id")
        if self.action == "preview" and (self.confirmation_id or self.decision_id):
            raise ValueError("Start a review without supplying a previous confirmation")
        return self


class Place(Write):
    confirmation_id: Ref
    decision_id: Ref | None = None
    challenge_id: Ref | None = None


class Track(Args):
    order_id: Ref | None = None
    action_id: Ref | None = None

    @model_validator(mode="after")
    def exclusive(self) -> Self:
        if bool(self.order_id) == bool(self.action_id):
            raise ValueError("Supply order_id or action_id, never both")
        return self


class Cancel(Write):
    order_id: Ref


INPUTS = {
    "search_restaurants": Search,
    "get_menu": Menu,
    "view_cart": Args,
    "add_to_cart": Edit,
    "preview_order": Preview,
    "place_order": Place,
    "track_order": Track,
    "cancel_order": Cancel,
}


class Restaurant(BaseModel):
    id: str
    name: str
    cuisine: str
    city: str
    rating: float
    price_band: int
    is_open: bool
    open_hours: str
    lat: float
    lng: float


class Dish(BaseModel):
    id: str
    name: str
    restaurant_id: str
    restaurant_name: str
    price: int
    rating: float
    veg_type: str
    allergens: list[str]
    spice_level: int
    jain_friendly: bool
    prep_minutes: int
    eta_minutes: int | None
    available: bool
    reason: str | None


class MatchingRestaurant(Restaurant):
    dishes: list[Dish]
    matching_count: int


class Results(BaseModel):
    restaurants: list[MatchingRestaurant]
    total: int
    has_more: bool


class MenuResult(BaseModel):
    restaurant: Restaurant
    dishes: list[Dish]


class CartLine(Dish):
    dish_id: str
    quantity: int
    subtotal: int


class Decision(BaseModel):
    decision_id: str
    decision_version: int
    expires_at: float
    revision: int


class Proposal(Decision):
    operation: Literal["approve_budget", "replace_restaurant"]
    amount: int | None = None
    lines: list[Line] | None = None


class Summary(BaseModel):
    lines: list[CartLine]
    total: int
    eta_minutes: int | None
    restaurant: Restaurant | None
    address: str


class Review(Summary, Decision):
    confirmation_id: str
    action_id: str
    challenge_id: str | None
    status: str


class Cart(Summary):
    revision: int
    budget: int | None
    constraints: dict
    warnings: list[str]
    preview: Review | None
    proposal: Proposal | None


class ReviewResult(Cart):
    confirmation_id: str | None = None
    action_id: str | None = None
    decision_id: str | None = None
    decision_version: int | None = None
    expires_at: float | None = None
    challenge_id: str | None = None
    status: str


class Event(BaseModel):
    status: str
    at: float


class Order(Summary):
    order_id: str
    status: str
    created_at: float
    arrives_at: float
    remaining_minutes: int
    cancel_until: float
    can_cancel: bool
    timeline: list[Event]
    action_id: str


class Placement(Summary):
    status: str
    action_id: str
    code: str | None = None
    confirmation_id: str | None = None
    decision_id: str | None = None
    decision_version: int | None = None
    expires_at: float | None = None
    revision: int | None = None
    challenge_id: str | None = None
    order_id: str | None = None
    created_at: float | None = None
    arrives_at: float | None = None
    remaining_minutes: int | None = None
    cancel_until: float | None = None
    can_cancel: bool | None = None
    timeline: list[Event] | None = None


class Tracking(BaseModel):
    status: str
    action_id: str
    order_id: str | None = None
    reason: str | None = None
    lines: list[CartLine] | None = None
    restaurant: Restaurant | None = None
    total: int | None = None
    address: str | None = None
    eta_minutes: int | None = None
    created_at: float | None = None
    arrives_at: float | None = None
    remaining_minutes: int | None = None
    cancel_until: float | None = None
    can_cancel: bool | None = None
    timeline: list[Event] | None = None


OUTPUTS = {
    "search_restaurants": Results,
    "get_menu": MenuResult,
    "view_cart": Cart,
    "add_to_cart": Cart,
    "preview_order": ReviewResult,
    "place_order": Placement,
    "track_order": Tracking,
    "cancel_order": Order,
}
