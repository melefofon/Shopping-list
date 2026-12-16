from typing import Optional
from pydantic import BaseModel, Field


class ProductOffer(BaseModel):
    store: str  # avril | iga | provigo | maxi | lufa
    store_label: str
    title: str
    brand: Optional[str] = None
    price: Optional[float] = None
    original_price: Optional[float] = None
    discount_pct: Optional[int] = None
    size_text: Optional[str] = None
    unit_price: Optional[float] = None          # normalized numeric value
    unit_price_label: Optional[str] = None      # e.g. "$0.72 / 100g"
    unit_kind: Optional[str] = None             # "weight" | "volume" | "count"
    url: str
    image_url: Optional[str] = None
    source: str = "catalog"                     # "catalog" | "flyer" | "search_link"
    badges: list[str] = Field(default_factory=list)  # Organic, Local (Québec), Sale
    deal_indicator: Optional[str] = None        # e.g. "All-Time Low", "Real Deal (-24%)"
    deal_vs_avg_pct: Optional[float] = None
    in_stock: bool = True


class ComparisonRow(BaseModel):
    query: str
    bilingual_queries: list[str] = Field(default_factory=list)
    offers: dict[str, Optional[ProductOffer]] = Field(default_factory=dict)
    alternatives: dict[str, list[ProductOffer]] = Field(default_factory=dict)
    best_store_by_price: Optional[str] = None
    best_store_by_unit: Optional[str] = None
    selected_store: Optional[str] = None


class StoreTotal(BaseModel):
    store: str
    store_label: str
    total: float
    matched_count: int
    total_items: int
    missing_items: list[str] = Field(default_factory=list)


class SplitRecommendation(BaseModel):
    stores: list[str]
    store_labels: list[str]
    total: float
    matched_count: int
    savings_vs_best_single: float
    assignments: dict[str, str] = Field(default_factory=dict)  # query -> store


class SplitSummary(BaseModel):
    single_store_totals: list[StoreTotal] = Field(default_factory=list)
    best_two_store_split: Optional[SplitRecommendation] = None
    best_all_store_split: Optional[SplitRecommendation] = None


class FlyerDeal(BaseModel):
    id: str
    store: str
    store_label: str
    flyer_name: str
    valid_from: Optional[str] = None
    valid_to: Optional[str] = None
    is_upcoming: bool = False
    name: str
    brand: Optional[str] = None
    price: Optional[float] = None
    original_price: Optional[float] = None
    discount_pct: Optional[int] = None
    size_text: Optional[str] = None
    unit_price: Optional[float] = None
    unit_price_label: Optional[str] = None
    category: str  # Fruits | Vegetables | Herbs | Tofu/Tempeh/Seitan | Plant Milks | Meat/Dairy Alternatives
    badges: list[str] = Field(default_factory=list)
    deal_indicator: Optional[str] = None
    image_url: Optional[str] = None
    url: str


class LufaStatus(BaseModel):
    authenticated: bool = False
    next_basket_date: Optional[str] = None
    basket_status: Optional[str] = None
    pickup_location: Optional[str] = None
    pickup_address: Optional[str] = None
    pickup_hours: Optional[str] = None
    market_close_info: Optional[str] = None
    available_pups: list[dict] = Field(default_factory=list)
    note: Optional[str] = None


class KeepStatus(BaseModel):
    connected: bool = False
    note_title: str = "Shopping List"
    item_count: int = 0
    message: str = ""
