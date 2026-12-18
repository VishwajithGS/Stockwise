"""Derive a product category from its description with simple keyword rules.

Rules are checked in order and the first match wins, so more specific themes
(Christmas, bags, lighting) come before broad ones (kitchen, storage, decor).
A keyword matches as a whole word, also in plural (BAG matches BAGS).
"""

import re

OTHER = "Other"

CATEGORY_RULES: list[tuple[str, list[str]]] = [
    (
        "Christmas",
        ["CHRISTMAS", "XMAS", "ADVENT", "SANTA", "REINDEER", "SNOWFLAKE", "BAUBLE",
         "NATIVITY", "SNOWMAN", "TINSEL", "STOCKING"],
    ),
    (
        "Bags",
        ["BAG", "HANDBAG", "WASHBAG", "TOTEBAG", "SHOULDER BAG", "TOTE", "SHOPPER",
         "RUCKSACK", "BACKPACK", "SATCHEL"],
    ),
    (
        "Candles & Lighting",
        ["CANDLE", "CANDLEHOLDER", "CANDLESTICK", "T-LIGHT", "TEALIGHT", "TEA LIGHT",
         "LANTERN", "LIGHT", "LAMP", "LAMPSHADE", "LED", "TORCH", "INCENSE", "MATCHES"],
    ),
    (
        "Jewellery & Accessories",
        ["NECKLACE", "BRACELET", "EARRING", "CHOKER", "RING", "BANGLE", "BROOCH", "CHARM",
         "DIAMANTE", "JEWEL", "HAIR", "HAIRBAND", "HAIRCLIP", "CLIP", "PURSE", "WALLET",
         "KEYRING", "KEY-RING", "KEY-CHAIN", "SCARF", "GLOVES", "UMBRELLA", "SUNGLASSES",
         "COMPACT MIRROR", "PASSPORT", "LUGGAGE TAG", "BADGE"],
    ),
    (
        "Party & Gifts",
        ["PARTY", "BIRTHDAY", "BUNTING", "BALLOON", "CONFETTI", "GARLAND", "PINATA",
         "CRACKER", "GIFT", "RIBBON", "WRAP", "WRAPPING", "TISSUE", "CAKE CASES", "EASTER",
         "BUNNIES"],
    ),
    (
        "Stationery & Cards",
        ["CARD", "PAPER", "NOTEBOOK", "NOTEPAD", "NOTE", "PAD", "BOOK", "POCKET BOOK",
         "SCRAP BOOK", "SKETCHBOOK", "BOOKMARK", "DIARY", "JOURNAL", "CALENDAR", "PENCIL",
         "PEN", "CRAYONS", "CHALK", "ERASER", "STICKER", "STAMP", "TAPE", "ENVELOPE",
         "HOLE PUNCH", "ORIGAMI"],
    ),
    (
        "Toys, Games & Crafts",
        ["TOY", "GAME", "PUZZLE", "JIGSAW", "DOMINOES", "DOLL", "DOLLY", "TEDDY", "BEAR",
         "SOLDIER", "SPACEBOY", "SKIPPING", "SPINNING TOP", "MAGIC", "PLAYHOUSE",
         "POPPY'S PLAYHOUSE", "CHILDRENS", "CHILDREN'S", "KIDS", "KIT", "FELTCRAFT",
         "HELICOPTER", "GNOME", "BALL", "MOBILE", "CREEPY CRAWLIE"],
    ),
    (
        "Garden & Outdoor",
        ["GARDEN", "PLANT", "PLANTER", "WATERING", "TROWEL", "SEED", "HERB", "FLOWER",
         "PEONY", "BIRD", "BIRDHOUSE", "FEEDER", "PICNIC", "PARASOL", "HAMMOCK"],
    ),
    (
        "Kitchen & Dining",
        ["MUG", "CUP", "TEACUP", "SAUCER", "PLATE", "BOWL", "DISH", "TEAPOT", "TEA",
         "COFFEE", "CAKE", "CAKESTAND", "BAKING", "OVEN", "MOULD", "JELLY", "BISCUIT",
         "BREAD", "MILK", "SUGAR", "JAM", "RECIPE", "PANTRY", "KITCHEN", "LUNCH", "JUG",
         "BOTTLE", "FLASK", "GLASS", "TUMBLER", "BEAKER", "STRAWS", "NAPKIN", "PLACEMAT",
         "COASTER", "DOILY", "DOILIES", "APRON", "TEA TOWEL", "TEATOWEL", "TRAY",
         "CUTLERY", "SPOON", "FORK", "KNIFE", "CHOPSTICKS", "EGG", "SCALES", "FLY SWAT"],
    ),
    (
        "Storage",
        ["BOX", "TIN", "JAR", "POT", "BASKET", "CRATE", "HAMPER", "TRUNK", "CADDY", "BIN",
         "CONTAINER", "STORAGE", "DRAWER", "CASE", "HOLDER"],
    ),
    (
        "Home Decor",
        ["SIGN", "PLAQUE", "FRAME", "PHOTO", "PICTURE", "ART", "MIRROR", "CLOCK", "HEART",
         "STAR", "BUTTERFLY", "LOVEBIRD", "DECORATION", "ORNAMENT", "HANGING", "WREATH",
         "CHIME", "BELL", "WINDMILL", "FLAG", "BEADS", "VASE", "CUSHION", "CUSHION COVER",
         "BLANKET", "THROW", "QUILT", "RUG", "CURTAIN", "DOOR", "DOORMAT", "DOORSTOP",
         "WALL", "HOOK", "PEG", "COAT RACK", "MAGNET", "LETTERS", "TILE", "KNOB",
         "DRAWERKNOB", "STOOL", "CHAIR", "TABLE", "SHELF", "CABINET", "CHEST", "ORGANISER",
         "IRONING", "BATH", "BATHROOM", "TOILET", "SOAP", "TOWEL", "TISSUES",
         "HOT WATER BOTTLE", "FAN"],
    ),
]


def _compile(words: list[str]) -> re.Pattern[str]:
    alternatives = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    return re.compile(rf"(?<![A-Z0-9])(?:{alternatives})(?:S|ES)?(?![A-Z0-9])")


_COMPILED = [(name, _compile(words)) for name, words in CATEGORY_RULES]

CATEGORY_NAMES = [name for name, _ in CATEGORY_RULES] + [OTHER]


def categorise(description: str | None) -> str:
    text = (description or "").upper()
    for name, pattern in _COMPILED:
        if pattern.search(text):
            return name
    return OTHER
