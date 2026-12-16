import itertools
import re
import unicodedata
from typing import Optional

from backend.config import STORE_LABELS, STORES
from backend.models import (
    ComparisonRow,
    ProductOffer,
    SplitRecommendation,
    SplitSummary,
    StoreTotal,
)


def strip_accents(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", text.lower())
        if unicodedata.category(c) != "Mn"
    )


FRENCH_HINT_WORDS = {
    "ou", "de", "du", "des", "aux", "avec", "sans", "bio", "bios", "biologique",
    "biologiques", "frais", "fraiche", "fraiches", "legumes", "lait", "boisson",
    "beurre", "fromage", "vegetal", "vegetale", "pommes", "poivrons", "oignons",
    "epinards", "bleuets", "fraises", "framboises", "avocats", "champignons",
    "concombre", "tomates", "carottes", "laitue", "chou", "courge", "patates",
    "trempette", "bouchees", "tranches", "saucisse", "delices", "marche",
}


def _french_score(segment: str) -> int:
    # Count accented characters + French words
    accents = sum(1 for c in segment if ord(c) > 127 and c not in "™®°–—")
    words = re.findall(r"[a-zA-ZÀ-ÿ]+", segment.lower())
    fr_words = sum(1 for w in words if strip_accents(w) in FRENCH_HINT_WORDS)
    return accents * 2 + fr_words * 3


def _smart_case(text: str) -> str:
    """Convert ALL-CAPS shouting to clean Title Case while preserving units and normal-case text."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return text
    upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
    if upper_ratio < 0.7:
        return text
    out = text.lower().title()
    # Keep common units/abbreviations clean
    out = re.sub(r"\b(Ml|Kg|Lb|Lbs|Oz|Un|Ea|Pc|Qc)\b", lambda m: m.group(1).lower() if m.group(1) not in ("Pc", "Qc") else m.group(1).upper(), out)
    out = re.sub(r"\bG\b", "g", out)
    out = re.sub(r"\bL\b", "L", out)
    out = re.sub(r"'S\b", "'s", out)
    return out


def clean_display_title(raw_title: str) -> str:
    """
    Strip duplicated French text from bilingual Flipp titles (e.g. 'BLEUETS | BLUEBERRIES, 340 G'
    -> 'Blueberries, 340 g') and normalize ALL-CAPS so titles stay concise and clean.
    """
    if not raw_title:
        return ""
    text = re.sub(r"\s+", " ", raw_title).strip()

    if "|" in text:
        parts = [p.strip() for p in text.split("|") if p.strip()]
        if len(parts) >= 2:
            # Pick the least-French part (usually the English half on the right)
            en_part = min(parts, key=_french_score)
            other_parts = [p for p in parts if p != en_part]
            # Preserve size if it was only written on the French half
            size_re = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:kg|g|ml|l|lb|lbs|oz|un\.?)\b", re.I)
            if not size_re.search(en_part):
                for op in other_parts:
                    m = size_re.search(op)
                    if m:
                        en_part = f"{en_part} ({m.group(0)})"
                        break
            text = en_part

    text = text.replace("™", "").replace("®", "").replace(" MD ", " ").strip(" ,-/|")
    text = re.sub(r"\s+", " ", text).strip()
    return _smart_case(text)


# ---------------------------------------------------------------------------
# 1. Bilingual (FR/EN) Grocery Dictionary & Plant-Based Query Expansion
# ---------------------------------------------------------------------------
BILINGUAL_SYNONYMS: dict[str, list[str]] = {
    # Plant proteins
    "tofu": ["tofu", "tofu ferme", "tofu extra ferme"],
    "tempeh": ["tempeh"],
    "seitan": ["seitan"],
    "tvp": ["tvp", "proteine vegetale texturee", "pvt"],
    "edamame": ["edamame", "feves edamame"],
    "chickpeas": ["chickpeas", "pois chiches"],
    "pois chiches": ["pois chiches", "chickpeas"],
    "lentils": ["lentils", "lentilles"],
    "lentilles": ["lentilles", "lentils"],
    "black beans": ["black beans", "haricots noirs"],
    "haricots noirs": ["haricots noirs", "black beans"],
    "hummus": ["hummus", "houmous"],
    "houmous": ["houmous", "hummus"],
    "nutritional yeast": ["nutritional yeast", "levure alimentaire", "levure nutritionnelle"],
    "levure alimentaire": ["levure alimentaire", "nutritional yeast"],
    # Generic dairy/meat terms -> automatically expanded to plant-based equivalents
    "milk": ["oat milk", "boisson avoine", "soy milk", "boisson soya", "plant milk"],
    "lait": ["boisson avoine", "boisson soya", "boisson vegetale", "oat milk"],
    "oat milk": ["oat milk", "boisson avoine", "lait avoine"],
    "soy milk": ["soy milk", "boisson soya", "lait soya"],
    "almond milk": ["almond milk", "boisson amande", "lait amande"],
    "butter": ["vegan butter", "plant-based butter", "beurre vegetal", "margarine vegetale"],
    "beurre": ["beurre vegetal", "vegan butter", "margarine vegetale"],
    "yogurt": ["plant-based yogurt", "vegan yogurt", "yogourt vegetal", "yogourt coco", "yogourt avoine"],
    "yogourt": ["yogourt vegetal", "yogourt coco", "yogourt avoine", "plant-based yogurt"],
    "cheese": ["vegan cheese", "plant-based cheese", "fromage vegetal", "fauxmage"],
    "fromage": ["fromage vegetal", "fauxmage", "vegan cheese"],
    "cream cheese": ["vegan cream cheese", "fromage a la creme vegetal"],
    "sour cream": ["vegan sour cream", "creme sure vegetale"],
    "sausage": ["plant-based sausage", "vegan sausage", "saucisse vegetale", "gusta"],
    "saucisse": ["saucisse vegetale", "plant-based sausage", "gusta"],
    "burger": ["veggie burger", "plant-based burger", "burger vegetal"],
    "ground": ["plant-based ground", "hache vegetal", "sans viande"],
    "bacon": ["plant-based bacon", "vegan bacon", "bacon vegetal"],
    "mayo": ["vegan mayo", "mayonnaise vegetale", "vegenaise"],
    "mayonnaise": ["mayonnaise vegetale", "vegan mayo"],
    "ice cream": ["plant-based ice cream", "non-dairy frozen dessert", "dessert glace vegetal"],
    "creme": ["creme vegetale", "creme soya", "creme avoine", "plant-based cream"],
    "cream": ["plant-based cream", "oat cream", "soy cream", "creme vegetale"],
    # Produce (Fruits, Veggies, Herbs)
    "apples": ["apples", "pommes"],
    "pommes": ["pommes", "apples"],
    "bananas": ["bananas", "bananes"],
    "bananes": ["bananes", "bananas"],
    "berries": ["berries", "petits fruits", "bleuets", "framboises"],
    "blueberries": ["blueberries", "bleuets"],
    "bleuets": ["bleuets", "blueberries"],
    "strawberries": ["strawberries", "fraises"],
    "fraises": ["fraises", "strawberries"],
    "raspberries": ["raspberries", "framboises"],
    "oranges": ["oranges", "clementines"],
    "lemons": ["lemons", "citrons"],
    "citrons": ["citrons", "lemons"],
    "limes": ["limes"],
    "avocado": ["avocado", "avocats"],
    "avocados": ["avocados", "avocats"],
    "avocats": ["avocats", "avocados"],
    "spinach": ["spinach", "epinards"],
    "epinards": ["epinards", "spinach"],
    "kale": ["kale", "chou frise"],
    "lettuce": ["lettuce", "laitue"],
    "laitue": ["laitue", "lettuce"],
    "arugula": ["arugula", "roquette"],
    "broccoli": ["broccoli", "brocoli"],
    "brocoli": ["brocoli", "broccoli"],
    "cauliflower": ["cauliflower", "chou-fleur"],
    "carrots": ["carrots", "carottes"],
    "carottes": ["carottes", "carrots"],
    "tomatoes": ["tomatoes", "tomates"],
    "tomates": ["tomates", "tomatoes"],
    "cucumber": ["cucumber", "concombre"],
    "concombre": ["concombre", "cucumber"],
    "peppers": ["bell peppers", "poivrons"],
    "poivrons": ["poivrons", "bell peppers"],
    "mushrooms": ["mushrooms", "champignons"],
    "champignons": ["champignons", "mushrooms"],
    "onions": ["onions", "oignons"],
    "oignons": ["oignons", "onions"],
    "garlic": ["garlic", "ail"],
    "ail": ["ail", "garlic"],
    "potatoes": ["potatoes", "pommes de terre", "patates"],
    "sweet potatoes": ["sweet potatoes", "patates douces"],
    "zucchini": ["zucchini", "courgette"],
    "celery": ["celery", "celeri"],
    "cilantro": ["cilantro", "coriandre"],
    "coriandre": ["coriandre", "cilantro"],
    "parsley": ["parsley", "persil"],
    "persil": ["persil", "parsley"],
    "basil": ["basil", "basilic"],
    "basilic": ["basilic", "basil"],
    "mint": ["mint", "menthe"],
    "green onions": ["green onions", "oignons verts", "echalotes"],
    "ginger": ["ginger", "gingembre"],
    # Pantry staples
    "oats": ["oats", "avoine", "flocons avoine"],
    "olive oil": ["olive oil", "huile olive"],
    "maple syrup": ["maple syrup", "sirop erable"],
    "peanut butter": ["peanut butter", "beurre arachide"],
    "almond butter": ["almond butter", "beurre amande"],
    "tahini": ["tahini", "tahin"],
    "bread": ["bread", "pain"],
    "pasta": ["pasta", "pates"],
    "rice": ["rice", "riz"],
    "quinoa": ["quinoa"],
    "coffee": ["coffee", "cafe"],
}

GENERIC_ANIMAL_TERMS = {
    "butter", "beurre", "yogurt", "yogourt", "cheese", "fromage",
    "milk", "lait", "sausage", "saucisse", "bacon", "burger",
    "cream", "creme", "cream cheese", "sour cream", "mayo",
    "mayonnaise", "ice cream", "ground", "nuggets", "chicken",
    "poulet", "beef", "boeuf", "hot dog", "deli", "meatball",
}


def expand_bilingual_queries(query: str) -> list[str]:
    """Return bilingual FR/EN search variants, automatically steering generic terms to plant-based."""
    clean = query.strip()
    norm = strip_accents(clean)
    variants: list[str] = []

    if norm in BILINGUAL_SYNONYMS:
        variants.extend(BILINGUAL_SYNONYMS[norm])
    else:
        # Check if any dictionary key is a whole-word match inside the query
        matched_generic = False
        for key, syns in BILINGUAL_SYNONYMS.items():
            if re.search(rf"\b{re.escape(key)}\b", norm):
                if key in GENERIC_ANIMAL_TERMS and not any(
                    pb in norm for pb in ("vegan", "vegetal", "plant", "oat", "soy", "soya", "almond", "amande", "coco", "peanut", "arachide", "cashew", "cajou")
                ):
                    matched_generic = True
                    variants.extend(syns[:3])
                else:
                    variants.append(clean)
                    variants.extend(syns[:2])
                break
        if not matched_generic and not variants:
            variants.append(clean)

    # Deduplicate preserving order
    seen: set[str] = set()
    result: list[str] = []
    for v in variants:
        k = strip_accents(v)
        if k not in seen:
            seen.add(k)
            result.append(v)
    return result[:4]


# ---------------------------------------------------------------------------
# 2. Plant-Based & Dietary Filter
# ---------------------------------------------------------------------------
PLANT_BASED_POSITIVE_MARKERS = [
    "vegan", "vegetal", "vegetale", "vegetaux", "vegetalien", "vegetalienne",
    "plant-based", "plant based", "a base de plantes", "sans produits laitiers",
    "dairy-free", "dairy free", "non-dairy", "non dairy", "sans viande", "meatless",
    "fauxmage", "tofu", "tempeh", "seitan", "soya", "soy ", "oat ", "avoine",
    "almond", "amande", "cashew", "cajou", "coconut", "noix de coco", "coco",
    "hemp", "chanvre", "pea protein", "proteine de pois", "chickpea", "pois chiches",
    "veggie", "vege", "sans oeufs", "egg-free", "vegenaise",
    # Well-known Quebec plant-based brands
    "silk", "earth's own", "earths own", "oatly", "alpro", "natura", "so delicious",
    "daiya", "violife", "miyoko", "nuts for cheese", "gusta", "yves", "lightlife",
    "beyond meat", "beyond ", "impossible", "gardein", "field roast", "tofurky",
    "unisoya", "sunrise", "sol cuisine", "becel plant", "becel vegetal",
    "maison riviera", "riviera coco", "riviera avoine", "veg nature", "vegnature",
    "happy planet", "good karma", "ripple", "califia", "elmhurst", "chobani oat",
    "zengarry", "fauxmagerie", "nafsika", "sheese", "follow your heart",
    "melt organic", "earth balance", "flora plant", "country crock plant",
    "la fourmi bionique", "prana", "tempea", "nobel", "tofu-t",
]

ANIMAL_EXCLUDE_PATTERNS = [
    # Meat & Poultry
    r"\bboeuf\b", r"\bbeef\b", r"\bporc\b", r"\bpork\b", r"\bpoulet\b", r"\bchicken\b",
    r"\bdinde\b", r"\bturkey\b", r"\bveau\b", r"\bveal\b", r"\bagneau\b", r"\blamb\b",
    r"\bcanard\b", r"\bduck\b", r"\bjambon\b", r"\bham\b", r"\bsalami\b", r"\bpepperoni\b",
    r"\bprosciutto\b", r"\bchorizo\b", r"\bviande\b", r"\bsteak\b", r"\broti\b", r"\broast\b",
    r"\bfilet mignon\b", r"\bcotelette\b", r"\bribs?\b", r"\bcotes levees\b",
    r"\bpoitrine\b", r"\bcuisse\b", r"\bailes de\b", r"\bwings\b", r"\bbacon\b",
    r"\bsaucisse\b", r"\bsausage\b", r"\bcharcuterie\b", r"\bfoie\b", r"\bpat[eé]\b",
    r"\bcretons\b", r"\btourtiere\b", r"\bbologna\b", r"\bmortadell", r"\bpastrami\b",
    # Seafood
    r"\bsaumon\b", r"\bsalmon\b", r"\bthon\b", r"\btuna\b", r"\bcrevette", r"\bshrimp\b",
    r"\bpoisson\b", r"\bfish\b", r"\btruite\b", r"\btrout\b", r"\bmorue\b", r"\bcod\b",
    r"\btilapia\b", r"\bhomard\b", r"\blobster\b", r"\bcrabe\b", r"\bcrab\b",
    r"\bcalmar\b", r"\bsquid\b", r"\bhuitre", r"\boyster", r"\bmoule", r"\bmussel",
    r"\bsardine", r"\banchoi", r"\bhareng\b", r"\bmaquereau\b", r"\bpetoncle", r"\bscallop",
    # Eggs & Dairy
    r"\boeufs?\b", r"\beggs?\b", r"\bomelette\b", r"\bquiche\b",
    r"\blait\b", r"\bmilk\b", r"\bcreme\b", r"\bcream\b", r"\bbeurre\b", r"\bbutter\b",
    r"\bfromage\b", r"\bcheese\b", r"\bcheddar\b", r"\bmozzarella\b", r"\bparmesan\b",
    r"\bbrie\b", r"\bcamembert\b", r"\bgouda\b", r"\bfeta\b", r"\bricotta\b",
    r"\bmascarpone\b", r"\bprovolone\b", r"\bsuisse\b", r"\bhavarti\b", r"\bgruyere\b",
    r"\byogourt\b", r"\byogurt\b", r"\bkefir\b", r"\bskyr\b", r"\bwhey\b", r"\blactose\b",
    r"\bmayonnaise\b", r"\bmayo\b", r"\bcreme glacee\b", r"\bice cream\b",
    # Non-food / pet / household noise in flyers
    r"\bchat\b", r"\bchien\b", r"\bcat food\b", r"\bdog food\b", r"\blitiere\b",
    r"\bpapier\b", r"\bdetergent\b", r"\bsavon\b", r"\bshamp", r"\bdentifrice\b",
    r"\bcouche", r"\bdiaper", r"\bbiere\b", r"\bbeer\b", r"\bvin\b", r"\bwine\b",
]

# Nut butters & cocoa butter are plant-based even though they contain "butter/beurre"
SAFE_BUTTER_OR_CREAM_EXCEPTIONS = [
    "peanut butter", "beurre d'arachide", "beurre arachide",
    "almond butter", "beurre d'amande", "beurre amande",
    "cashew butter", "beurre de cajou", "sunflower butter",
    "tahini", "apple butter", "beurre de pomme", "cocoa butter",
    "coconut milk", "lait de coco", "coconut cream", "creme de coco",
    "butternut", "butter lettuce", "laitue boston", "laitue beurre",
    "eggplant", "aubergine", "cream of mushroom",
]


def is_plant_based(title: str, brand: Optional[str] = None, query: Optional[str] = None) -> bool:
    """Return True if the product is plant-based (excludes meat, fish, dairy, eggs)."""
    combined = strip_accents(f"{brand or ''} {title or ''}")

    # 1. Explicit nut-butter / coconut milk / butternut / eggplant exceptions
    for exc in SAFE_BUTTER_OR_CREAM_EXCEPTIONS:
        combined = combined.replace(exc, " ")

    # 2. Check if it explicitly declares itself plant-based / vegan
    has_plant_marker = any(m in combined for m in PLANT_BASED_POSITIVE_MARKERS)

    # Even if a brand like "Silk" or "Natura" appears, reject explicit meat/seafood/egg
    hard_meat_egg = [
        r"\bboeuf\b", r"\bbeef\b", r"\bporc\b", r"\bpork\b", r"\bpoulet\b", r"\bchicken\b",
        r"\bdinde\b", r"\bturkey\b", r"\bveau\b", r"\bagneau\b", r"\bjambon\b", r"\bham\b",
        r"\bsaumon\b", r"\bsalmon\b", r"\bthon\b", r"\btuna\b", r"\bcrevette", r"\bshrimp\b",
        r"\bpoisson\b", r"\bfish\b", r"\bhomard\b", r"\boeufs?\b", r"\beggs?\b",
    ]
    if has_plant_marker:
        # Allow "sans poulet" / "faux poulet" / "plant-based chicken" / "sans oeufs"
        if any(p in combined for p in ("sans ", "faux", "vegan", "vegetal", "plant-based", "plant based", "beyond", "impossible", "gardein", "yves", "lightlife", "gusta", "field roast", "tofurky")):
            return True
        for pat in hard_meat_egg:
            if re.search(pat, combined):
                return False
        return True

    # 3. No plant-based marker -> reject if any animal/dairy/egg/non-food keyword matches
    for pat in ANIMAL_EXCLUDE_PATTERNS:
        if re.search(pat, combined):
            return False

    return True


# ---------------------------------------------------------------------------
# 2b. Fresh-over-Frozen/Processed Offer Ranking
# ---------------------------------------------------------------------------
PROCESSED_OR_FROZEN_TERMS = [
    "frozen", "surgele", "surgelee", "surgeles", "congele", "congelee",
    "canned", "en conserve", "boite", "jar", "bocal", "pickled", "marine",
    "dip", "trempette", "chips", "croustilles", "soup", "soupe", "sauce",
    "puree", "juice", "jus", "powder", "poudre", "dried", "seche", "sechee",
    "rice", "riz", "riced", "pizza", "crust", "croute", "fries", "frites",
    "plateau", "platter", "tray", "gnocchi", "wings", "tortilla", "crumble",
    "bites", "poppers", "nuggets", "battered", "breaded", "pane",
]


def offer_rank_key(offer: ProductOffer, query: str) -> tuple[int, float, float]:
    """
    Rank candidates so fresh produce beats frozen/canned/prepared items unless
    the user explicitly asked for frozen/canned/etc. in their query.
    Lower tuple = better rank.
    """
    q_norm = strip_accents(query or "")
    t_norm = strip_accents(f"{offer.brand or ''} {offer.title or ''}")

    penalty = 0
    for term in PROCESSED_OR_FROZEN_TERMS:
        if term in t_norm and term not in q_norm:
            penalty += 1

    # Bonus if query words appear directly in title
    q_words = [w for w in re.split(r"\W+", q_norm) if len(w) >= 3]
    if q_words and not any(w in t_norm for w in q_words):
        penalty += 2

    up = offer.unit_price if offer.unit_price is not None else 9999.0
    pr = offer.price if offer.price is not None else 9999.0
    return (penalty, up, pr)


# ---------------------------------------------------------------------------
# 3. Normalized Unit Price Parser ($/100g, $/100ml, $/unit)
# ---------------------------------------------------------------------------
SIZE_PATTERNS = [
    # Multi-pack: e.g. "6 x 100 g" or "4x125ml"
    (re.compile(r"(\d+)\s*[xX×]\s*(\d+(?:[.,]\d+)?)\s*(kg|g|gr|l|ml|oz|lb|lbs)\b", re.I), "multipack"),
    # Single weight/volume: e.g. "454 g", "1.89 L", "2 lb", "946 ml", "350g"
    (re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|g|gr|l|ml|oz|lb|lbs)\b", re.I), "single"),
    # Per lb / per kg pricing text: e.g. "/lb", "/ kg", "la lb"
    (re.compile(r"(?:/|par|la|le)\s*(kg|lb|lbs|100\s*g)\b", re.I), "per_unit"),
    # Count pack: e.g. "6 un.", "12 pack", "4 pk"
    (re.compile(r"(\d+)\s*(un\.?|unites?|pack|pk|ct|morceaux|tranches|slices)\b", re.I), "count"),
]


def parse_unit_price(
    price: Optional[float],
    text: str,
    extra_size_text: Optional[str] = None,
) -> tuple[Optional[str], Optional[float], Optional[str], Optional[str]]:
    """
    Parse package size and compute normalized unit price.
    Returns: (size_text, unit_price, unit_price_label, unit_kind)
    - Weight normalized to $/100g
    - Volume normalized to $/100ml
    - Count normalized to $/unit
    """
    if price is None or price <= 0:
        return extra_size_text, None, None, None

    blob = f"{extra_size_text or ''} {text or ''}".strip()

    for pattern, kind in SIZE_PATTERNS:
        m = pattern.search(blob)
        if not m:
            continue

        if kind == "multipack":
            qty = int(m.group(1))
            val = float(m.group(2).replace(",", "."))
            unit = m.group(3).lower()
            total_val = qty * val
            size_str = f"{qty} x {m.group(2)} {m.group(3)}"
            return _normalize(price, total_val, unit, size_str)

        if kind == "single":
            val = float(m.group(1).replace(",", "."))
            unit = m.group(2).lower()
            size_str = f"{m.group(1)} {m.group(2)}"
            return _normalize(price, val, unit, size_str)

        if kind == "per_unit":
            unit = m.group(1).lower().replace(" ", "")
            if unit == "kg":
                up = round(price / 10.0, 2)
                return "1 kg", up, f"${up:.2f} / 100g", "weight"
            if unit in ("lb", "lbs"):
                up = round(price / 4.53592, 2)
                return "1 lb", up, f"${up:.2f} / 100g", "weight"
            if unit == "100g":
                up = round(price, 2)
                return "100 g", up, f"${up:.2f} / 100g", "weight"

        if kind == "count":
            qty = int(m.group(1))
            if qty > 0:
                up = round(price / qty, 2)
                return f"{qty} un.", up, f"${up:.2f} / un.", "count"

    return extra_size_text, round(price, 2), f"${price:.2f} / ea", "count"


def _normalize(price: float, val: float, unit: str, size_str: str) -> tuple[str, Optional[float], Optional[str], Optional[str]]:
    if val <= 0:
        return size_str, None, None, None
    if unit in ("g", "gr"):
        grams = val
        up = round((price / grams) * 100.0, 2)
        return size_str, up, f"${up:.2f} / 100g", "weight"
    if unit == "kg":
        grams = val * 1000.0
        up = round((price / grams) * 100.0, 2)
        return size_str, up, f"${up:.2f} / 100g", "weight"
    if unit in ("lb", "lbs"):
        grams = val * 453.592
        up = round((price / grams) * 100.0, 2)
        return size_str, up, f"${up:.2f} / 100g", "weight"
    if unit == "oz":
        grams = val * 28.3495
        up = round((price / grams) * 100.0, 2)
        return size_str, up, f"${up:.2f} / 100g", "weight"
    if unit == "ml":
        ml = val
        up = round((price / ml) * 100.0, 2)
        return size_str, up, f"${up:.2f} / 100ml", "volume"
    if unit == "l":
        ml = val * 1000.0
        up = round((price / ml) * 100.0, 2)
        return size_str, up, f"${up:.2f} / 100ml", "volume"
    return size_str, None, None, None


# ---------------------------------------------------------------------------
# 4. Badges (Organic, Local (Québec), Sale)
# ---------------------------------------------------------------------------
def detect_badges(
    title: str,
    brand: Optional[str] = None,
    store: Optional[str] = None,
    price: Optional[float] = None,
    original_price: Optional[float] = None,
    discount_pct: Optional[int] = None,
    is_flyer: bool = False,
) -> list[str]:
    badges: list[str] = []
    norm = strip_accents(f"{brand or ''} {title or ''}")

    if re.search(r"\b(bio|bios|biologique|biologiques|organic)\b", norm):
        badges.append("Organic")

    if (
        store == "lufa"
        or re.search(r"\b(quebec|qc|aliments du quebec|local|locale|locaux|serres|savourez|estrie)\b", norm)
    ):
        badges.append("Local (Québec)")

    if (
        is_flyer
        or (discount_pct is not None and discount_pct > 0)
        or (price is not None and original_price is not None and original_price > price)
        or re.search(r"\b(rabais|special|promo|sale|solde)\b", norm)
    ):
        badges.append("Sale")

    return badges


# ---------------------------------------------------------------------------
# 5. Flyer Category Classifier (Fresh Produce & Plant-Based Only)
# ---------------------------------------------------------------------------
FLYER_CATEGORIES: dict[str, list[str]] = {
    "Tofu/Tempeh/Seitan": [
        "tofu", "tempeh", "seitan", "unisoya", "sunrise", "tempea", "pvt", "proteine vegetale",
    ],
    "Plant Milks": [
        "boisson d'avoine", "boisson avoine", "lait d'avoine", "oat milk", "oat beverage",
        "boisson de soya", "boisson soya", "lait de soya", "soy milk", "soy beverage",
        "boisson d'amande", "boisson amande", "almond milk", "almond beverage",
        "boisson vegetale", "boisson de coco", "coconut milk", "lait de coco",
        "boisson de cajou", "cashew milk", "silk", "earth's own", "earths own",
        "oatly", "natura", "califia", "so delicious", "alpro", "ripple",
    ],
    "Meat/Dairy Alternatives": [
        "fauxmage", "fromage vegetal", "vegan cheese", "violife", "daiya", "miyoko",
        "nuts for cheese", "zengarry", "sheese", "beurre vegetal", "vegan butter",
        "becel vegetal", "becel plant", "margarine vegetale", "earth balance",
        "yogourt vegetal", "yogourt coco", "yogourt avoine", "plant-based yogurt",
        "riviera coco", "riviera avoine", "saucisse vegetale", "gusta", "beyond meat",
        "beyond burger", "impossible", "yves", "lightlife", "gardein", "field roast",
        "tofurky", "sol cuisine", "burger vegetal", "veggie burger", "hache vegetal",
        "sans viande", "meatless", "plant-based", "plant based", "vegetalien",
        "a base de plantes", "vegenaise", "mayonnaise vegetale", "dessert glace vegetal",
        "creme vegetale", "creme sure vegetale", "hummus", "houmous", "falafel",
    ],
    "Herbs": [
        "coriandre", "cilantro", "persil", "parsley", "basilic", "basil", "menthe", "mint",
        "aneth", "dill", "romarin", "rosemary", "thym", "thyme", "ciboulette", "chives",
        "origan", "oregano", "sauge", "sage", "estragon", "tarragon", "fines herbes",
        "herbes fraiches", "fresh herbs",
    ],
    "Fruits": [
        "pomme", "apple", "banane", "banana", "orange", "clementine", "mandarine",
        "pamplemousse", "grapefruit", "citron", "lemon", "lime", "fraise", "strawberr",
        "bleuet", "blueberr", "framboise", "raspberr", "mure", "blackberr", "canneberge",
        "cranberr", "raisin", "grape", "poire", "pear", "peche", "peach", "nectarine",
        "prune", "plum", "cerise", "cherr", "mangue", "mango", "ananas", "pineapple",
        "kiwi", "melon", "cantaloup", "pasteque", "watermelon", "grenade", "pomegranate",
        "papaye", "papaya", "avocat", "avocado", "figue", "fig ", "datte", "date",
        "petits fruits", "berries", "kaki", "persimmon", "litchi", "lychee", "noix de coco fraiche",
    ],
    "Vegetables": [
        "brocoli", "broccoli", "chou-fleur", "chou fleur", "cauliflower", "chou ", "cabbage",
        "choux de bruxelles", "brussels", "kale", "chou frise", "epinard", "spinach",
        "laitue", "lettuce", "romaine", "roquette", "arugula", "mesclun", "salade",
        "carotte", "carrot", "tomate", "tomato", "concombre", "cucumber", "poivron",
        "pepper", "champignon", "mushroom", "oignon", "onion", "echalote", "shallot",
        "ail ", "garlic", "pomme de terre", "pommes de terre", "patate", "potato",
        "patate douce", "sweet potato", "courgette", "zucchini", "courge", "squash",
        "citrouille", "pumpkin", "celeri", "celery", "asperge", "asparagus",
        "haricot vert", "green bean", "pois mange-tout", "pois sucres", "snap pea",
        "betterave", "beet", "radis", "radish", "navet", "turnip", "rutabaga",
        "panais", "parsnip", "poireau", "leek", "fenouil", "fennel", "aubergine",
        "eggplant", "mais ", "corn ", "gingembre", "ginger", "curcuma", "turmeric",
        "bok choy", "pak choi", "endive", "artichaut", "artichoke", "edamame",
        "legumes frais", "fresh vegetables", "crudites", "micro-pousses", "pousses",
    ],
}

# Words that indicate processed junk/baked goods/drinks rather than fresh produce
PRODUCE_FALSE_POSITIVES = [
    "chips", "croustilles", "jus ", "juice", "biscuit", "cookie", "gateau", "cake",
    "tarte", "pie", "bonbon", "candy", "chocolat", "chocolate", "savon", "soap",
    "bougie", "candle", "the ", "tea ", "tisane", "cafe", "coffee", "biere", "vin ",
    "cidre", "vodka", "gin ", "cocktail", "soda", "boisson gazeuse", "sirop", "syrup",
    "confiture", "jam ", "marmelade", "compote", "conserve", "canned", "soupe", "soup",
    "sauce", "ketchup", "salsa", "vinaigrette", "dressing", "marinade", "epice",
    "spice", "assaisonnement", "seasoning", "moulu", "ground ", "poudre", "powder",
    "shampooing", "lotion", "creme main", "dentifrice", "cereal", "granola", "barre",
    "muffin", "croissant", "brioche", "yogourt", "fromage", "creme glacee", "sorbet",
]


def classify_flyer_deal(name: str, brand: Optional[str] = None) -> Optional[str]:
    """
    Classify a flyer item into one of the 6 target categories:
    Fruits, Vegetables, Herbs, Tofu/Tempeh/Seitan, Plant Milks, Meat/Dairy Alternatives.
    Returns None if it's not fresh produce or a plant-based product.
    """
    if not is_plant_based(name, brand):
        return None

    norm = strip_accents(f" {brand or ''} {name or ''} ")

    # Check plant-based specialty categories first (even if they contain "sauce" or "boisson")
    for cat in ("Tofu/Tempeh/Seitan", "Plant Milks", "Meat/Dairy Alternatives"):
        for kw in FLYER_CATEGORIES[cat]:
            if strip_accents(kw) in norm:
                return cat

    # For Fresh Produce (Herbs, Fruits, Vegetables), filter out processed false positives
    for fp in PRODUCE_FALSE_POSITIVES:
        if fp in norm:
            return None

    for cat in ("Herbs", "Fruits", "Vegetables"):
        for kw in FLYER_CATEGORIES[cat]:
            if strip_accents(kw) in norm:
                return cat

    return None


# ---------------------------------------------------------------------------
# 6. Best Store / Multi-Store Split Calculator
# ---------------------------------------------------------------------------
def compute_split_summary(rows: list[ComparisonRow], optimize_by: str = "price") -> SplitSummary:
    """
    Compute single-store totals, best 2-store split, and best all-store split.
    optimize_by: "price" (sticker price) or "unit" (normalized unit price).
    """
    total_items = len(rows)
    single_totals: list[StoreTotal] = []

    for store in STORES:
        total = 0.0
        matched = 0
        missing: list[str] = []
        for row in rows:
            offer = row.offers.get(store)
            if offer and offer.price is not None:
                total += offer.price
                matched += 1
            else:
                missing.append(row.query)
        single_totals.append(
            StoreTotal(
                store=store,
                store_label=STORE_LABELS[store],
                total=round(total, 2),
                matched_count=matched,
                total_items=total_items,
                missing_items=missing,
            )
        )

    def _score(offer: ProductOffer) -> float:
        if optimize_by == "unit" and offer.unit_price is not None:
            return offer.unit_price
        return offer.price if offer.price is not None else 999999.0

    # Baseline: best single store (highest matched count, then lowest total)
    valid_singles = [s for s in single_totals if s.matched_count > 0]
    best_single = (
        sorted(valid_singles, key=lambda s: (-s.matched_count, s.total))[0]
        if valid_singles
        else None
    )

    # Helper to evaluate a subset of stores
    def _eval_subset(subset: tuple[str, ...]) -> Optional[SplitRecommendation]:
        total = 0.0
        matched = 0
        assignments: dict[str, str] = {}
        for row in rows:
            candidates = [
                (s, row.offers[s])
                for s in subset
                if row.offers.get(s) is not None and row.offers[s].price is not None
            ]
            if not candidates:
                continue
            best_s, best_offer = min(candidates, key=lambda x: _score(x[1]))
            assignments[row.query] = best_s
            total += best_offer.price or 0.0
            matched += 1
        if matched == 0:
            return None

        # Compare savings on the overlapping items with best_single (or total vs best_single)
        savings = 0.0
        if best_single:
            single_overlap = 0.0
            split_overlap = 0.0
            for row in rows:
                s_offer = row.offers.get(best_single.store)
                assigned_s = assignments.get(row.query)
                a_offer = row.offers.get(assigned_s) if assigned_s else None
                if s_offer and s_offer.price is not None and a_offer and a_offer.price is not None:
                    single_overlap += s_offer.price
                    split_overlap += a_offer.price
            savings = max(0.0, round(single_overlap - split_overlap, 2))

        used_stores = sorted(set(assignments.values()), key=lambda s: STORES.index(s))
        return SplitRecommendation(
            stores=used_stores,
            store_labels=[STORE_LABELS[s] for s in used_stores],
            total=round(total, 2),
            matched_count=matched,
            savings_vs_best_single=savings,
            assignments=assignments,
        )

    # Best 2-store split
    two_splits = [
        res for combo in itertools.combinations(STORES, 2)
        if (res := _eval_subset(combo)) is not None
    ]
    best_two = (
        sorted(two_splits, key=lambda r: (-r.matched_count, r.total))[0]
        if two_splits
        else None
    )

    # Best all-store split
    best_all = _eval_subset(tuple(STORES))

    return SplitSummary(
        single_store_totals=sorted(single_totals, key=lambda s: (-s.matched_count, s.total)),
        best_two_store_split=best_two,
        best_all_store_split=best_all,
    )
