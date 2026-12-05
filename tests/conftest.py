from __future__ import annotations

import random

import pytest

from poker_core.config import GameConfig


@pytest.fixture
def engine():
    from poker_core.engine import GameEngine

    game = GameEngine(GameConfig(), rng=random.Random(42))
    game.start_hand()
    return game


@pytest.fixture
def heads_up_engine():
    from poker_core.engine import GameEngine

    game = GameEngine(GameConfig(player_count=2), rng=random.Random(42))
    game.start_hand()
    return game
