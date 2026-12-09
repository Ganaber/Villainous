from typing import Final

# ===== START OF VILLAIN NAMES =====

# THE WORST TAKES IT ALL
WTIA_CAPTAIN_HOOK: Final[str] = "WTIA Captain Hook"
JAFAR: Final[str] = "Jafar"
WTIA_MALEFICENT: Final[str] = "WTIA Maleficent"
WTIA_PRINCE_JOHN: Final[str] = "WTIA Prince John"
QUEEN_OF_HEARTS: Final[str] = "Queen of Hearts"
WTIA_URSULA: Final[str] = "WTIA Ursula"

# WICKED TO THE CORE
DR_FACILIER: Final[str] = "Dr. Facilier"
EVIL_QUEEN: Final[str] = "Evil Queen"
HADES: Final[str] = "Hades"

# EVIL COMES PREPARED
RATIGAN: Final[str] = "Ratigan"
SCAR: Final[str] = "Scar"
YZMA: Final[str] = "Yzma"

# PERFECTLY WRETCHED
CRUELLA_DE_VIL: Final[str] = "Cruella de Vil"
MOTHER_GOTHEL: Final[str] = "Mother Gothel"
PETE: Final[str] = "Pete"

# DESPICABLE PLOTS
GASTON: Final[str] = "Gaston"
HORNED_KING: Final[str] = "Horned King"
LADY_TREMAINE: Final[str] = "Lady Tremaine"

# BIGGER AND BADDER
LOTSO: Final[str] = "Lotso"
MADAM_MIM: Final[str] = "Madam Mim"
SYNDROME: Final[str] = "Syndrome"

# INTRODUCTION TO EVIL
ITE_CAPTAIN_HOOK: Final[str] = "ITE Captain Hook"
ITE_MALEFICENT: Final[str] = "ITE Maleficent"
ITE_PRINCE_JOHN: Final[str] = "ITE Prince John"
ITE_URSULA: Final[str] = "ITE Ursula"

# FILLED WITH FRIGHT
OOGIE_BOOGIE: Final[str] = "Oogie Boogie"

# SUGAR AND SPITE
KING_CANDY: Final[str] = "King Candy"
SHERE_KHAN: Final[str] = "Shere Khan"

# TREACHEROUS TIDES
DAVY_JONES: Final[str] = "Davy Jones"
TAMATOA: Final[str] = "Tamatoa"

# SUCCESS AT ANY COST
ERNESTO_DE_LA_CRUZ: Final[str] = "Ernesto de la Cruz"
PRINCE_HANS: Final[str] = "Prince Hans"

# COME, WE FLY
SANDERSON_SISTERS: Final[str] = "Sanderson Sisters"

# ===== END OF VILLAIN NAMES =====

# ===== START OF EXPANSION NAMES =====

WORST_TAKES_IT_ALL: Final[str] = "The Worst Takes It All"
WICKED_TO_THE_CORE: Final[str] = "Wicked to the Core"
EVIL_COMES_PREPARED: Final[str] = "Evil Comes Prepared"
PERFECTLY_WRETCHED: Final[str] = "Perfectly Wretched"
DESPICABLE_PLOTS: Final[str] = "Despicable Plots"
BIGGER_AND_BADDER: Final[str] = "Bigger and Badder"
INTRODUCTION_TO_EVIL: Final[str] = "Introduction to Evil"
FILLED_WITH_FRIGHT: Final[str] = "Filled with Fright"
SUGAR_AND_SPITE: Final[str] = "Sugar and Spite"
TREACHEROUS_TIDES: Final[str] = "Treacherous Tides"
SUCCESS_AT_ANY_COST: Final[str] = "Success at Any Cost"
COME_WE_FLY: Final[str] = "Come, We Fly"

# ===== END OF EXPANSION NAMES =====
# ===== START OF GAME RULES =====

HAND_SIZE: Final[int] = 4 # Should this be a constant? It's a rule, but it could be changed (Jafar)

# ===== END OF GAME RULES =====

# ===== START OF COMMON WORDS =====
VILLAIN: Final[str] = "VILLAIN"
FATE: Final[str] = "FATE"

ALLY: Final[str] = "ALLY"
ITEM: Final[str] = "ITEM"
EFFECT: Final[str] = "EFFECT"
CONDITION: Final[str] = "CONDITION"
HERO: Final[str] = "HERO"

# ===== END OF COMMON WORDS =====

# ===== START OF ACTION INTENTS =====
MOVE: Final[str] = "MOVE"
PLAY_CARD: Final[str] = "PLAY_CARD"
GAIN_POWER: Final[str] = "GAIN_POWER"
VANQUISH: Final[str] = "VANQUISH"
DISCARD: Final[str] = "DISCARD"
ACTIVATE: Final[str] = "ACTIVATE"
REMOVE_ITEM: Final[str] = "REMOVE_ITEM"

# ===== END OF ACTION INTENTS =====


# ===== VILLAIN-SPECIFIC CONSTANTS =====
import engine.villains.prince_john.const as wtia_prince_john
