import pytest

from tsumegolab.analysis import auto_region, guess_kind, problem_lines, start_node, to_play
from tsumegolab.position import Position
from tsumegolab.timeline import (
    ReplayOptions,
    TsumegoOptions,
    replay_frames,
    solution_frames,
    thumbnail_frame,
    wrong_frames,
)
from tsumegolab.tree import SGFError, human_point, load_sgf, parse_points


def test_load_sabaki(sabaki_sgf):
    record = load_sgf(sabaki_sgf)
    assert record.size == (19, 19)
    assert to_play(record) == "W"
    lines = problem_lines(record)
    assert [(line.verdict, line.explicit) for line in lines] == [
        ("correct", True),
        ("wrong", True),
    ]
    assert lines[0].label.startswith("W T18, B S18")


def test_invalid_sgf():
    with pytest.raises(SGFError):
        load_sgf("hello")


def test_compressed_points():
    assert sorted(parse_points(["aa:bb"], (19, 19))) == [(0, 0), (0, 1), (1, 0), (1, 1)]


def test_human_point():
    assert human_point((0, 0), (19, 19)) == "A19"
    assert human_point((8, 18), (19, 19)) == "J1"  # no I column
    assert human_point(None, (19, 19)) == "pass"


def test_capture_and_numbers():
    record = load_sgf("(;SZ[9]AB[ba][ab]AW[aa];B[cc];W[dd])")
    pos = Position(record.size)
    for node in [record.root, *record.root.main_line()]:
        pos.apply(node)
    snap = pos.snapshot()
    assert (0, 0) in snap.stones  # white aa has no liberties but was set up, not played

    record = load_sgf("(;SZ[9]AB[ba]AW[aa];B[ab])")
    pos = Position(record.size)
    pos.apply(record.root)
    pos.apply(record.root.children[0], number=1)
    snap = pos.snapshot()
    assert (0, 0) not in snap.stones
    assert snap.numbers == {(0, 1): 1}
    assert snap.last_move == (0, 1)


def test_numbers_drop_when_captured():
    # black 1 at aa is captured by white 2 at ab
    record = load_sgf("(;SZ[9]AW[ba];B[aa];W[ab])")
    pos = Position(record.size)
    pos.apply(record.root)
    for n, child in enumerate(record.root.main_line(), 1):
        pos.apply(child, number=n)
    assert pos.snapshot().numbers == {(0, 1): 2}


def test_illegal_move_is_forced():
    record = load_sgf("(;SZ[9]AB[aa];W[aa])")  # occupied point
    pos = Position(record.size)
    pos.apply(record.root)
    pos.apply(record.root.children[0])
    assert pos.snapshot().stones[(0, 0)] == "W"


def test_fallback_main_line_is_correct():
    record = load_sgf("(;SZ[9]AB[cc][dc]AW[cd][dd][ec](;B[ed])(;B[bd]))")
    assert [line.verdict for line in problem_lines(record)] == ["correct", "wrong"]
    assert all(not line.explicit for line in problem_lines(record))


def test_right_only_counts_in_caps():
    sgf = "(;SZ[9]AB[cc][dc][ee]AW[cd][dd][ec](;B[ed]C[Play on the right side])(;B[bd]C[RIGHT]))"
    lines = problem_lines(load_sgf(sgf))
    assert [line.verdict for line in lines] == ["wrong", "correct"]


def test_setup_nodes_are_part_of_start():
    record = load_sgf("(;SZ[9];AB[cc]AW[dd];B[ee])")
    assert start_node(record) is record.root.children[0]


def test_vw_crop_is_used():
    record = load_sgf("(;SZ[19]VW[aa:ii]AB[cc]AW[dd];B[ee])")
    region = auto_region(record)
    assert (region.x0, region.y0, region.x1, region.y1) == (0, 0, 8, 8)


def test_auto_region_hugs_corner(sabaki_sgf):
    region = auto_region(load_sgf(sabaki_sgf))
    assert region.y0 == 0 and region.x1 == 18
    assert region.cols < 19 and region.rows < 19


def test_kind(sabaki_sgf, game_sgf):
    assert guess_kind(load_sgf(sabaki_sgf)) == "tsumego"
    assert guess_kind(load_sgf(game_sgf)) == "replay"


def test_tsumego_frames(sabaki_sgf):
    record = load_sgf(sabaki_sgf)
    opts = TsumegoOptions()
    assert thumbnail_frame(record, opts).title == "White to play"
    solution = solution_frames(record, opts)
    assert solution[-1].badge == "correct"
    assert solution[-1].caption == "Black is dead."
    # frame 0 is the problem, frame 3 shows moves 1-3 numbered
    assert sorted(solution[3].snapshot.numbers.values()) == [1, 2, 3]
    # move 1 (W T18) is captured by black's move 8 and its number disappears with it
    assert 1 not in solution[-1].snapshot.numbers.values()
    wrong = wrong_frames(record, opts)
    assert wrong[-1].badge == "wrong"


def test_replay_frames(game_sgf):
    record = load_sgf(game_sgf)
    frames = replay_frames(record, ReplayOptions(moves_per_second=10, show_comments=True))
    assert len(frames) == 120 + 2
    assert frames[0].title == "Honinbo Shusaku vs Gennan Inseki"
    assert frames[-1].subtitle == "Result: B+2"
    commented = [f for f in frames if f.caption]
    assert commented and commented[0].duration >= 2.0


def test_properties_on_separate_lines():
    # maxigos writes one property per line; labels must not keep the newline
    record = load_sgf("(;\nAB[aa]\nSZ[9]\n;B[bb])")
    assert record.size == (9, 9)
    assert record.root.get("AB") == "aa"
