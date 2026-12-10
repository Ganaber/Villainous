from typing import Any

from engine.board import Board
from engine.cards.card import Card
from engine.deck import Deck
from engine.location import Location
from engine.villain import Villain
from engine.villain_extras import VillainExtras

import engine.cards.common as card_functions
import engine.actions.common as actions
import engine.effects.common as effects
from engine.villains.prince_john import const
from engine import constants as g_const
from engine.cards.trigger_type import TriggerType
from engine.effects.effect import Effect
from engine.choices import ChoiceContext, ChoicePurpose


class PrinceJohn(Villain):
    """WTIA Prince John. Wins by starting his turn with 20+ Power."""

    def __init__(self, extras: dict[VillainExtras, Any] | None = None) -> None:
        super().__init__(g_const.WTIA_PRINCE_JOHN, extras)

    def win_condition(self, game_state, player) -> bool:
        return player.power.amount >= const.WIN_POWER

    def get_villain_deck(self) -> Deck:
        # Each copy must be its own Card instance, so build them with factories.
        def beautiful_lovely_taxes() -> Card:
            return Card(const.BEAUTIFUL_LOVELY_TAXES, 0, const.BEAUTIFUL_LOVELY_TAXES_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.EFFECT, g_const.VILLAIN,
                        can_play=card_functions.prince_john_can_pay_cost(0),
                        effects={TriggerType.ON_PLAY: effects.gain_power_per_hero()})

        def imprison() -> Card:
            return Card(const.IMPRISON, 2, const.IMPRISON_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.EFFECT, g_const.VILLAIN,
                        can_play=card_functions.all_of(card_functions.king_richard_stopper(),
                                                       card_functions.hero_outside_jail()),
                        effects={TriggerType.ON_PLAY: effects.move_hero_to(const.THE_JAIL, exclude=const.THE_JAIL)})

        def rhino_guards() -> Card:
            return Card(const.RHINO_GUARDS, 3, const.RHINO_GUARDS_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.ALLY, g_const.VILLAIN, strength=4)

        def warrant() -> Card:
            return Card(const.WARRANT, 1, const.WARRANT_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.ITEM, g_const.VILLAIN,
                        effects={TriggerType.ON_HERO_PLAYED: effects.gain_power(2)})

        def wolf_archers() -> Card:
            return Card(const.WOLF_ARCHERS, 2, const.WOLF_ARCHERS_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.ALLY, g_const.VILLAIN, strength=2, vanquish_range=1)

        def bow_and_arrows() -> Card:
            return Card(const.BOW_AND_ARROWS, 1, const.BOW_AND_ARROWS_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.ITEM, g_const.VILLAIN,
                        strength=1, attaches_to=g_const.ALLY, protects_ally=True,
                        can_play=card_functions.requires_ally_on_board())

        def cowardice() -> Card:
            return Card(const.COWARDICE, 0, const.COWARDICE_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.CONDITION, g_const.VILLAIN,
                        can_play=card_functions.cowardice_condition(),
                        effects={TriggerType.ON_PLAY: effects.play_ally_free()})

        def greed() -> Card:
            return Card(const.GREED, 0, const.GREED_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.CONDITION, g_const.VILLAIN,
                        can_play=card_functions.greed_condition(),
                        effects={TriggerType.ON_PLAY: effects.gain_power(3)})

        def set_a_trap() -> Card:
            return Card(const.SET_A_TRAP, 1, const.SET_A_TRAP_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.EFFECT, g_const.VILLAIN,
                        can_play=card_functions.all_of(card_functions.king_richard_stopper(),
                                                       card_functions.can_vanquish()),
                        effects={TriggerType.ON_PLAY: Effect.sequence(
                            "Set a Trap",
                            effects.optional(
                                effects.move_ally(),
                                "Move an ally?",
                                ChoiceContext(
                                    ChoicePurpose.MOVE_ALLY_IF_NEEDED,
                                ),
                            ),
                            effects.vanquish(),
                        )})

        def golden_arrow() -> Card:
            return Card(const.GOLDEN_ARROW, 0, const.GOLDEN_ARROW_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.ITEM, g_const.VILLAIN,
                        attaches_to=g_const.ALLY,
                        can_play=card_functions.requires_ally_on_board(),
                        effects={TriggerType.ON_VANQUISH: effects.gain_power(2)})

        def intimidation() -> Card:
            return Card(const.INTIMIDATION, 2, const.INTIMIDATION_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.EFFECT, g_const.VILLAIN,
                        can_play=card_functions.king_richard_stopper(),
                        effects={TriggerType.ON_PLAY: effects.vanquish(discard_allies=False)})

        def king_richards_crown() -> Card:
            return Card(const.KING_RICHARDS_CROWN, 1, const.KING_RICHARDS_CROWN_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.ITEM, g_const.VILLAIN,
                        cost_reduction=1)

        def nutsy() -> Card:
            return Card(const.NUTSY, 2, const.NUTSY_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.ALLY, g_const.VILLAIN, strength=2, aura_strength=1)

        def sheriff_of_nottingham() -> Card:
            return Card(const.SHERIFF_OF_NOTTINGHAM, 3, const.SHERIFF_OF_NOTTINGHAM_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.ALLY, g_const.VILLAIN, strength=3,
                        effects={TriggerType.START_OF_TURN: Effect.sequence(
                            "Sheriff of Nottingham",
                            effects.optional(effects.move_self(), "Move the Sheriff?"),
                            effects.gain_power_if_hero_at_self(1),
                        )})

        def sir_hiss() -> Card:
            return Card(const.SIR_HISS, 2, const.SIR_HISS_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.ALLY, g_const.VILLAIN, strength=2, unlock_actions=True)

        def trigger() -> Card:
            return Card(const.TRIGGER, 2, const.TRIGGER_FRONT_IMAGE_PATH, const.VILLAIN_CARD_BACK_IMAGE_PATH, g_const.ALLY, g_const.VILLAIN, strength=4, aura_strength=-1)

        card_list: list[Card] = []
        for _ in range(3):
            card_list += [beautiful_lovely_taxes(), imprison(), rhino_guards(), warrant(), wolf_archers()]
        for _ in range(2):
            card_list += [bow_and_arrows(), cowardice(), greed(), set_a_trap()]
        card_list += [golden_arrow(), intimidation(), king_richards_crown(), nutsy(),
                      sheriff_of_nottingham(), sir_hiss(), trigger()]

        return Deck(card_list)

    def get_fate_deck(self) -> Deck:
        def clever_disguise() -> Card:
            return Card(const.CLEVER_DISGUISE, 0, const.CLEVER_DISGUISE_FRONT_IMAGE_PATH, const.FATE_CARD_BACK_IMAGE_PATH, g_const.ITEM, g_const.FATE,
                        attaches_to=g_const.HERO, prevents_vanquish=True, removable_cost=2)

        def steal_from_the_rich() -> Card:
            return Card(const.STEAL_FROM_THE_RICH, 0, const.STEAL_FROM_THE_RICH_FRONT_IMAGE_PATH, const.FATE_CARD_BACK_IMAGE_PATH, g_const.EFFECT, g_const.FATE,
                        can_play=card_functions.requires_hero_on_board(),
                        effects={TriggerType.ON_PLAY: effects.steal_power_to_hero()})

        def alan_a_dale() -> Card:
            return Card(const.ALAN_A_DALE, 0, const.ALAN_A_DALE_FRONT_IMAGE_PATH, const.FATE_CARD_BACK_IMAGE_PATH, g_const.HERO, g_const.FATE, strength=2, aura_strength=1, aura_target=g_const.HERO)

        def friar_tuck() -> Card:
            return Card(const.FRIAR_TUCK, 0, const.FRIAR_TUCK_FRONT_IMAGE_PATH, const.FATE_CARD_BACK_IMAGE_PATH, g_const.HERO, g_const.FATE, strength=3,
                        effects={TriggerType.ON_PLAY: effects.discard_named_at_self(const.WARRANT)})

        def king_richard() -> Card:
            return Card(const.KING_RICHARD, 0, const.KING_RICHARD_FRONT_IMAGE_PATH, const.FATE_CARD_BACK_IMAGE_PATH, g_const.HERO, g_const.FATE, strength=5)

        def lady_kluck() -> Card:
            return Card(const.LADY_KLUCK, 0, const.LADY_KLUCK_FRONT_IMAGE_PATH, const.FATE_CARD_BACK_IMAGE_PATH, g_const.HERO, g_const.FATE, strength=6,
                        cannot_enter=[const.THE_JAIL])

        def little_john() -> Card:
            return Card(const.LITTLE_JOHN, 0, const.LITTLE_JOHN_FRONT_IMAGE_PATH, const.FATE_CARD_BACK_IMAGE_PATH, g_const.HERO, g_const.FATE, strength=5,
                        effects={TriggerType.ON_PLAY: effects.steal_power_to_self()})

        def maid_marian() -> Card:
            return Card(const.MAID_MARIAN, 0, const.MAID_MARIAN_FRONT_IMAGE_PATH, const.FATE_CARD_BACK_IMAGE_PATH, g_const.HERO, g_const.FATE, strength=3,
                        effects={TriggerType.ON_DISCARD: effects.play_named_at_self_location(const.ROBIN_HOOD)})

        def robin_hood() -> Card:
            return Card(const.ROBIN_HOOD, 0, const.ROBIN_HOOD_FRONT_IMAGE_PATH, const.FATE_CARD_BACK_IMAGE_PATH, g_const.HERO, g_const.FATE, strength=5,
                        power_gain_reduction=1)

        def skippy() -> Card:
            return Card(const.SKIPPY, 0, const.SKIPPY_FRONT_IMAGE_PATH, const.FATE_CARD_BACK_IMAGE_PATH, g_const.HERO, g_const.FATE, strength=2,
                        immune_to=[const.WOLF_ARCHERS])

        def toby() -> Card:
            return Card(const.TOBY, 0, const.TOBY_FRONT_IMAGE_PATH, const.FATE_CARD_BACK_IMAGE_PATH, g_const.HERO, g_const.FATE, strength=2,
                        effects={TriggerType.ON_DISCARD: effects.return_self_to_deck()})

        card_list: list[Card] = []
        for _ in range(3):
            card_list += [clever_disguise(), steal_from_the_rich()]
        card_list += [alan_a_dale(), friar_tuck(), king_richard(), lady_kluck(), little_john(),
                      maid_marian(), robin_hood(), skippy(), toby()]

        return Deck(card_list)

    def get_board(self) -> Board:
        sherwood_forest = Location(const.SHERWOOD_FOREST,
            top_actions=[actions.gain_power(1), actions.pending("Discard a Card", actions.DISCARD)],
            bottom_actions=[actions.pending("Play a Card", actions.PLAY_CARD), actions.pending("Fate", actions.FATE)],
        )
        friar_tucks_church = Location(const.FRIAR_TUCKS_CHURCH,
            top_actions=[actions.gain_power(2), actions.pending("Play a Card", actions.PLAY_CARD)],
            bottom_actions=[actions.pending("Play a Card", actions.PLAY_CARD), actions.pending("Move an Ally or Item", actions.MOVE)],
        )
        nottingham = Location(const.NOTTINGHAM,
            top_actions=[actions.pending("Fate", actions.FATE), actions.gain_power(1)],
            bottom_actions=[actions.pending("Vanquish", actions.VANQUISH), actions.pending("Play a Card", actions.PLAY_CARD)],
        )
        the_jail = Location(const.THE_JAIL,
            top_actions=[],
            bottom_actions=[actions.gain_power(3), actions.pending("Play a Card", actions.PLAY_CARD), actions.pending("Discard a Card", actions.DISCARD)],
        )

        return Board(
            [sherwood_forest, friar_tucks_church, nottingham, the_jail],
            front_image_path=const.BOARD_IMAGE_PATH,
            mover_image_path=const.MOVER_IMAGE_PATH,
        )