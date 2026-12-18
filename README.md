# tsumegolab

Tools behind [@tsumegolab](https://www.instagram.com/tsumegolab/): turn an SGF into Instagram-ready Go content without screenshotting every move.

![Thumbnail, solution and wrong-answer frames](docs/preview.jpg)

From one SGF you get:

- **Tsumego posts**: a cover thumbnail ("Black to play"), a **solution video** and a **wrong-answers video**. Moves are numbered and animated, SGF comments become captions, and each line ends on a ✓ / ✗ card.
- **Game replays**: a fast full-board replay (e.g. a Shusaku game at 6 moves/s) with player names, a move counter and the result. Commented moves can pause and show the comment.
- **A caption** with hashtags, ready to paste.

Formats: square 1:1, portrait 4:5 (feed) and reel 9:16 (keeps clear of Instagram's own UI). Videos are H.264/yuv420p MP4s at 30 fps, which Instagram accepts as is.

## Quick start

Requires [uv](https://docs.astral.sh/uv/). ffmpeg is used from `PATH` if present, otherwise the bundled `imageio-ffmpeg` binary.

```bash
uv sync
uv run tsumegolab serve        # http://127.0.0.1:8000
```

In the web UI you can:

1. **Upload** `.sgf` files (several at once), **paste** SGF text, or start a **new problem** on an empty board.
2. **Edit** in the embedded [maxiGos](https://jeudego.org/maxiGos/) editor (place stones, add variations and comments, crop the board) and press *Save to tsumegolab*.
3. Pick the content type, format and crop, and mark each variation as *Solution*, *Wrong answer* or *Skip*.
4. **Generate post**, then download the thumbnail and videos and copy the caption.

Batch rendering from the command line:

```bash
uv run tsumegolab render problems/*.sgf --out out/            # auto-detects tsumego vs replay
uv run tsumegolab render shusaku.sgf --kind replay --speed 8 --format reel
```

## The room

The board stands in a room modelled on the Yugen no Ma (幽玄の間), the Nihon Ki-in's title-match room: a thick kaya board block on a sea-green carpet, with tatami beyond. Black's bowl and upturned lid are at the board's bottom-right, White's at the top-left. The stones in the bowls lie tilted every which way; the heap stays the same between moves, and every third move of a colour a stone visibly leaves the top of that bowl. The bowls, the board's shadow and the stones all share one light from the up-left. Cropped problems show the floor only beyond the board's real edges. The room code is in `scene.py`.

## Move animations

Each move is animated according to its kind, so a tesuji lands differently from a blunder. Colours follow the usual review convention: best blue, good green, bad amber, mistake red.

| Kind | Mark it in maxiGos | or in SGF | Animation |
|---|---|---|---|
| Regular | | | the stone drops in |
| Good (suji) | *Good move* once | `TE[1]`, `IT[]`, `!`, `!?` | **green** ripple and **!** badge |
| Best (tesuji) | *Good move* twice | `TE[2]`, `!!`, `N[Tesuji]` | the stone slams down, **blue** double ring and rays, **!!** badge, longer hold |
| Bad | *Bad move* once | `BM[1]`, `DO[]`, `?`, `?!` | the stone wobbles, **amber** ring and **?** badge |
| Mistake | *Bad move* twice | `BM[2]`, `??` | heavy slam, **red** shockwave, board shake, red flash at the edges, **??** badge, longer hold |

Glyphs count when they are the move's name, or stand alone at the start or end of its comment. A question like "Can Black live?" does not count. The badge stays next to the stone until the next move. In replays, marked moves pause long enough for the effect to play.

Try it with `samples/move-kinds.sgf`.

## How the SGF is read

- **Problem position**: the root node plus any setup-only nodes after it. The side to play comes from `PL`, else from the first move.
- **Correct or wrong**: each line is judged by its last signal. That is a comment or name containing *Correct*, *RIGHT*, *OK*, *Wrong*, *Incorrect* or *Fail*, a `TE`/`BM` annotation on the solver's own move, or `GB`/`GW`. If only correct lines are marked, unmarked lines count as wrong (the goproblems convention), and the reverse. If nothing is marked, the first variation is the solution. You can override any of this in the UI.
- **Crop**: a `VW` property, which is what maxiGos saves when you crop, is used if present. Otherwise the crop is the area around every stone in the tree plus a margin. Sides within 3 lines of the edge snap to it, so corners and sides read as corners and sides.
- **Tsumego vs replay**: 3+ setup stones and fewer than 60 main-line moves means a problem; anything else is a game.

## Project layout

```
src/tsumegolab/
  sgf/        SGF parser, data model and rules engine, vendored from ohiliazov/sgflib (MIT)
  tree.py     parse result -> navigable node tree, coordinates
  position.py board state while walking the tree (captures, move numbers, markup)
  analysis.py problem start, side to play, correct/wrong lines, crop region
  scene.py    the room: carpet, tatami, kaya board block, bowls and lids
  moves.py    move kinds (good/best/bad/mistake) and their animation timing
  timeline.py frames for thumbnail / solution / wrong answers / replay
  stones.py   clamshell and slate stone textures (numpy)
  render.py   board, stones, marks and the text panel (Pillow)
  video.py    frames -> MP4 via ffmpeg, playing each move's animation
  posts.py    assets + caption for one post
  app.py      FastAPI web UI and JSON API
  web/static  UI; vendor/ holds maxiGos Minimalist+Edit (BSD, (c) FM&SH)
samples/      Cho Chikun elementary problems (positions only), move-kinds.sgf demo
```

Projects are stored under `./data` (override with `TSUMEGOLAB_DATA`). Fonts default to Avenir Next on macOS, with Arial or DejaVu as fallbacks. Set `TSUMEGOLAB_FONT_HEAVY`, `_BOLD` or `_REGULAR` to a `.ttf` path to change them.

## Development

```bash
uv run pytest
uv run ruff check src tests && uv run ruff format src tests
```

## Deployment

Production runs on the shared Raspberry Pi at **https://tsumegolab.ohiliazov.com**, next to trilens and cooking-recipe-cloud. It has its own Cloudflare tunnel (`cloudflared-tsumegolab`) and listens on `127.0.0.1:8500`.

- **Password:** the web UI asks for a password (any username). `/files/<project>/<file>` and `/healthz` stay public, so the Instagram API can download the thumbnail and videos by URL. Print the password with `make pi-password`.
- **Deploys:** pushing to `main` deploys within about 3 minutes. The `tsumegolab-deploy.timer` on the Pi runs `deploy/update.sh`, which pulls `main` and rebuilds the image if it moved. The repo is public, so the Pi pulls rather than hosting a GitHub Actions runner that pull requests from forks could reach. `make deploy` deploys right away.
- **Setup:** `make pi-setup` (Ansible, idempotent) creates the tunnel, the DNS record, the env file with a generated password, and the timer, then deploys.
- **Logs:** `make pi-logs`.

In the container, Inter replaces Avenir Next, which only exists on macOS. Projects live in the `tsumegolab_data` Docker volume.

## Roadmap

- **Photo or screenshot → SGF**: recognise a board image (cropped diagrams first, then photos of a real board).
- **Overlay for filmed replays**: put the move counter, player names and a synced digital board on top of hyperlapse footage of a real board.
- **Publish to Instagram** via the Graph API (needs a Business/Creator account and public media URLs).
- Stone-click sound effects, themes (board and stone styles), bundled fonts.

The 2023 KataGo-based tsumego analysis code lives on the [`legacy-katago`](https://github.com/ohiliazov/tsumegolab/tree/legacy-katago) branch.
