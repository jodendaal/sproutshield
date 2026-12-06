CATEGORIES = [
    "bullying",
    "eating-disorders",
    "gambling",
    "graphic-content",
    "grooming",
    "hate-speech",
    "privacy-threats",
    "scams",
    "self-harm",
    "sextortion",
    "sexual-content",
    "substance-use",
    "violence",
]

CAT2ID = {c: i for i, c in enumerate(CATEGORIES)}

LEVELS = ["none", "low", "review", "high"]
LEVEL2ID = {l: i for i, l in enumerate(LEVELS)}

TIE_BREAK_ORDER = [
    "self-harm",
    "sextortion",
    "grooming",
    "sexual-content",
    "violence",
    "graphic-content",
    "eating-disorders",
    "substance-use",
    "hate-speech",
    "scams",
    "privacy-threats",
    "gambling",
    "bullying",
]

BOS_ID = 2
PAD_ID = 0
UNK_ID = 1
MAX_TOKENS = 256
VOCAB_SIZE = 20000
DEFAULT_MIN_RISK = 0.8

TOXIC_LABELS = [
    "toxic",
    "severe_toxic",
    "obscene",
    "threat",
    "insult",
    "identity_hate",
]
