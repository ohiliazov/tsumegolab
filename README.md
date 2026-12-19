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
4. **Generate post**, then download the thumbnail and videos and copy the caption, or **publish** it to Instagram straight from the page (see [Publishing to Instagram](#publishing-to-instagram)).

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

## Publishing to Instagram

A rendered project can be posted to @tsumegolab from its page: the *Publish to Instagram* card under the post assets connects the account once, then shows what will be posted, the daily quota, progress and the link to the post.

- **Tsumego** → a **carousel**: thumbnail, solution video, wrong-answers video, with the caption from the page (edits included). With only a thumbnail it is a single image post. Render in **Square** or **Portrait**: feed images must be between 4:5 and 1.91:1, so a 9:16 carousel is refused before anything is sent.
- **Replay** → a **reel** (`replay.mp4`, best in the Reel format) with the thumbnail as its cover, also shared to the feed.

It uses the [Instagram API with Instagram Login](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login) and its [content publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing/) flow: one media container per item, created from a public URL under `TSUMEGOLAB_PUBLIC_URL/files/...`, polled until `FINISHED` (quickly at first, then once a minute, for at most about 5 minutes as Meta asks), then `media_publish`. Instagram only takes JPEG images, so a `thumbnail.jpg` copy is made when publishing. Publishing runs in the background; its state is kept in the project's `publish.json`, so the page can be closed meanwhile.

Limits that apply (Meta docs, December 2026): 50 published posts per account per 24 hours, a carousel counting as one (the page shows the live quota); captions up to 2,200 characters and 5 hashtags (Instagram cut it from 30; a caption with more is refused before anything is sent); reels 3 s to 15 min, MP4/H.264, at most 300 MB. Our videos already fit.

The token is a long-lived (60-day) Instagram user token. It stays on the server in `<data>/instagram.json` (mode 600) and never reaches the browser. The app refreshes it once it is a week old, checking every 12 hours and before each publish, so it does not lapse while the app keeps running. If it does lapse (the app was down for two months), connect again.

### One-time setup in Meta's dashboard

Do this once, logged in to Facebook as the person who manages @tsumegolab.

1. Make sure **@tsumegolab is a professional account** (Instagram app → Settings → Account type and tools → *Switch to professional account*, Creator or Business). No Facebook Page is needed for Instagram Login.
2. At [developers.facebook.com/apps](https://developers.facebook.com/apps) **create an app**: use case *Manage messaging & content on Instagram*, then a Business app. Any name, e.g. "tsumegolab".
3. In the app, open **Instagram → API setup with Instagram business login**:
   - Copy the **Instagram app ID** and **Instagram app secret** shown there. They are not the Meta app ID and secret on *App settings → Basic*.
   - Under *Generate access tokens*, **add @tsumegolab** as an account. This makes it an *Instagram Tester* of the app. Accept the invitation in the Instagram app (or on instagram.com → Settings → *Apps and websites* → *Tester invites*).
   - Under *Set up Instagram business login* → *Business login settings*, add the **OAuth redirect URI** `https://tsumegolab.ohiliazov.com/auth/instagram/callback` and save.
4. Permissions: the app asks for `instagram_business_basic` and `instagram_business_content_publish`. Both are available with **Standard Access**, which covers accounts that have a role on the app, like @tsumegolab after step 3. **No App Review** or business verification is needed to post to your own account; that is only for Advanced Access (other people's accounts).
5. Add the secrets to the Pi (below), deploy, open a rendered project and press **Connect Instagram**.

### Environment

Set these in `~/tsumegolab/.env.prod` on the Pi (`ansible/templates/env.prod.j2` lists them, commented out), then run `make deploy` to restart with them:

| Variable | What |
|---|---|
| `TSUMEGOLAB_PUBLIC_URL` | `https://tsumegolab.ohiliazov.com`. Builds redirect URIs and the public media URLs. |
| `TSUMEGOLAB_INSTAGRAM_APP_ID` | Instagram app ID (step 3) |
| `TSUMEGOLAB_INSTAGRAM_APP_SECRET` | Instagram app secret (step 3) |
| `TSUMEGOLAB_INSTAGRAM_USERNAME` | Optional: `tsumegolab`. Connecting any other account is refused. |

## Sign-in

The UI is behind a sign-in; `/files/...` and `/healthz` stay public so Instagram can download the media.

- **Sign in with GitHub** (the main way): only the GitHub logins in `TSUMEGOLAB_ALLOWED_GITHUB_USERS` get in. A signed, HttpOnly session cookie then lasts 30 days. *Sign out* is in the header.
- **Password** (`TSUMEGOLAB_PASSWORD`, HTTP basic auth, any username) keeps working as a fallback: *Use the password* on the sign-in page, or send it with each request from scripts. With only the password set, the app behaves as before: the browser asks for it.
- With neither configured (local development) the app is open.

GitHub rather than Instagram or Facebook for signing in: GitHub's OAuth apps need no review and no business account, and signing in stays separate from the Instagram connection, which is a one-time admin step whose token belongs to the app, not to a browser session. Google would work as well but needs a Cloud project and consent screen.

Setup: at [github.com/settings/developers](https://github.com/settings/developers) → *OAuth Apps* → *New OAuth App*, set the homepage URL to `https://tsumegolab.ohiliazov.com` and the callback URL to `https://tsumegolab.ohiliazov.com/auth/github/callback`, then generate a client secret. Add to `.env.prod`:

| Variable | What |
|---|---|
| `TSUMEGOLAB_GITHUB_CLIENT_ID` | the OAuth app's client ID |
| `TSUMEGOLAB_GITHUB_CLIENT_SECRET` | its client secret |
| `TSUMEGOLAB_ALLOWED_GITHUB_USERS` | comma-separated GitHub logins, e.g. `ohiliazov` |
| `TSUMEGOLAB_SESSION_SECRET` | signs session cookies: `openssl rand -hex 32`. Without it sessions end on every restart (each deploy). |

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
  auth.py     sign-in: GitHub OAuth with an allowlist, session cookie, password fallback
  instagram.py Instagram Login tokens and the container -> poll -> publish flow
  publishing.py routes for connecting Instagram and publishing a project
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

- **Sign-in:** GitHub sign-in and/or the password (any username), see [Sign-in](#sign-in). `/files/<project>/<file>` and `/healthz` stay public, so the Instagram API can download the thumbnail and videos by URL. Print the password with `make pi-password`.
- **Secrets** live only in `~/tsumegolab/.env.prod` on the Pi. After editing it, `make deploy` restarts the app with the new values.
- **Deploys:** pushing to `main` deploys within about 3 minutes. The `tsumegolab-deploy.timer` on the Pi runs `deploy/update.sh`, which pulls `main` and rebuilds the image if it moved. The repo is public, so the Pi pulls rather than hosting a GitHub Actions runner that pull requests from forks could reach. `make deploy` deploys right away.
- **Setup:** `make pi-setup` (Ansible, idempotent) creates the tunnel, the DNS record, the env file with a generated password, and the timer, then deploys.
- **Logs:** `make pi-logs`.

In the container, Inter replaces Avenir Next, which only exists on macOS. Projects live in the `tsumegolab_data` Docker volume.

## Roadmap

- **Photo or screenshot → SGF**: recognise a board image (cropped diagrams first, then photos of a real board).
- **Overlay for filmed replays**: put the move counter, player names and a synced digital board on top of hyperlapse footage of a real board.
- Stone-click sound effects, themes (board and stone styles), bundled fonts.

The 2023 KataGo-based tsumego analysis code lives on the [`legacy-katago`](https://github.com/ohiliazov/tsumegolab/tree/legacy-katago) branch.
