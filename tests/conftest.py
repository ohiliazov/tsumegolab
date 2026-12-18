import random
from pathlib import Path
from string import ascii_letters

import pytest

from tsumegolab.sgf import SGFBoard, SGFBoardError
from tsumegolab.sgf.enums import Player

DATA = Path(__file__).parent
SAMPLES = DATA.parent / "samples"


def random_game_sgf(moves: int = 120, size: int = 19, seed: int = 1) -> str:
    """A legal (if silly) game record, with captures, for replay tests."""
    rng = random.Random(seed)
    board = SGFBoard((size, size), Player.BLACK)
    nodes = []
    while len(nodes) < moves:
        x, y = rng.randrange(size), rng.randrange(size)
        color = board.player.value
        try:
            board.move((x, y))
        except SGFBoardError:
            continue
        comment = "C[Nice shape]" if len(nodes) == 10 else ""
        nodes.append(f";{color}[{ascii_letters[x]}{ascii_letters[y]}]{comment}")
    return (
        f"(;GM[1]FF[4]SZ[{size}]PB[Honinbo Shusaku]PW[Gennan Inseki]RE[B+2]DT[1846-09-11]"
        + "".join(nodes)
        + ")"
    )


@pytest.fixture
def sabaki_sgf() -> str:
    return (DATA / "sabaki.sgf").read_text()


@pytest.fixture
def game_sgf() -> str:
    return random_game_sgf()
