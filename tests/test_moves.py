import pytest

from tsumegolab.analysis import Region, problem_lines, summary
from tsumegolab.moves import EFFECT_SECONDS, MIN_HOLD, move_kind
from tsumegolab.render import FORMATS, Renderer
from tsumegolab.timeline import ReplayOptions, TsumegoOptions, replay_frames, solution_frames
from tsumegolab.tree import load_sgf

KINDS_SGF = (
    "(;GM[1]FF[4]SZ[9]AB[cc][dc][ec]AW[cd][dd][ed][fc]"
    ";B[fd];W[ge]TE[1];B[fe]TE[2];W[gd]BM[1];B[gc]BM[2])"
)


def first_move(props: str):
    return load_sgf(f"(;SZ[9];B[cc]{props})").root.children[0]


@pytest.mark.parametrize(
    ("props", "kind"),
    [
        ("", "regular"),
        ("TE[1]", "good"),
        ("TE[2]", "best"),
        ("BM[1]", "bad"),
        ("BM[2]", "very_bad"),
        ("IT[]", "good"),
        ("DO[]", "bad"),
        ("N[!!]", "best"),
        ("C[?? Black collapses]", "very_bad"),
        ("C[Nice shape !]", "good"),
        ("C[Is this alive?]", "regular"),  # a question, not a glyph
        ("N[Tesuji]", "best"),
        ("N[Suji]", "good"),
    ],
)
def test_move_kind(props, kind):
    assert move_kind(first_move(props)) == kind


def test_kinds_reach_snapshots_and_hold_longer():
    record = load_sgf(KINDS_SGF)
    frames = solution_frames(record, TsumegoOptions(verdicts={0: "correct"}, move_seconds=0.5))
    kinds = [f.snapshot.move_kind for f in frames[1:6]]
    assert kinds == ["regular", "good", "best", "bad", "very_bad"]
    for frame in frames[1:5]:  # the last move's frame is followed by the end card
        assert frame.duration >= MIN_HOLD[frame.snapshot.move_kind]
    assert summary(record)["move_kinds"] == {"good": 1, "best": 1, "bad": 1, "very_bad": 1}
    assert "W G5!" in problem_lines(record)[0].label


def test_replay_pauses_on_marked_moves():
    frames = replay_frames(load_sgf(KINDS_SGF), ReplayOptions(moves_per_second=10))
    assert frames[1].duration == pytest.approx(0.1)
    assert frames[3].duration == MIN_HOLD["best"]


def test_opponent_annotations_do_not_decide_verdict():
    # White's blunder inside Black's correct line must not make the line wrong
    sgf = "(;SZ[9]PL[B]AB[cc][dc]AW[cd][dd](;B[ed];W[ec]BM[1];B[fd])(;B[bd]))"
    assert [line.verdict for line in problem_lines(load_sgf(sgf))] == ["correct", "wrong"]


@pytest.mark.parametrize("index", [1, 2, 3, 4, 5])
def test_effects_render_and_differ_from_settled(index):
    record = load_sgf(KINDS_SGF)
    frames = solution_frames(record, TsumegoOptions(verdicts={0: "correct"}))
    renderer = Renderer(record.size, Region(0, 0, 8, 8), FORMATS["square"])
    frame, prev = frames[index], frames[index - 1].snapshot
    settled = renderer.render(frame).tobytes()
    kind = frame.snapshot.move_kind
    times = (0.05, 0.15) if kind == "regular" else (0.05, 0.25, EFFECT_SECONDS[kind] * 0.6)
    for elapsed in times:
        assert renderer.render(frame, prev, elapsed).tobytes() != settled
    assert renderer.render(frame, prev, 5.0).size == (1080, 1080)
