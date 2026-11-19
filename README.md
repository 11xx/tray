# tray

Tray is the in-tray where a person drops a thought for agents to act on. Things arrive from the
phone, from Emacs, or from a terminal.

A note is raw intake: the person's text with any recordings and photos attached. A recording's
transcript is kept beside it, never mixed into the person's words. A note may carry a hint,
a label of the person's intent such as a project or a kind of thought, from one list of
labels that the phone, Emacs and `tray hints` share, but it has no fixed destination. When
asked, an agent reads the open notes, files each where it belongs, and writes back where it
went.

## Install

```sh
uv tool install .
```

Installing builds the phone app's screen from its C sources, so clang and wasm-ld must be on
the path ([The phone app's screen](#the-phone-apps-screen)).

Once installed, `scripts/update_stable.py REVISION` updates it to a signed commit or tag in
one step: it builds that revision apart from the working tree, installs it, restarts
`tray.service` and waits for the new build, putting the previous one back when the service
does not come back with it; `--undo` undoes the last update. A development copy runs the
checkout beside it as `tray-dev.service`, on a port and store of its own, and
`scripts/update_dev.py` updates it to the checkout. The guide's "Stable and development
copies" sets both up.

`tray --version` names the release, a date such as `2026.11.9`, or between releases the commit
it was built from. [CHANGELOG.md](CHANGELOG.md) says what changed, day by day.

## Use

```sh
tray add --hint tray "the list view should remember its filter"
tray hints add idea
tray add --attach whiteboard.jpg --attach memo.m4a "from the planning call"
tray list --open
```

`tray` with no arguments prints the guide: the commands, the configuration, and the triage
procedure agents follow.

## Service

`tray serve` takes notes from the phone over HTTP on loopback, each recording or photo uploaded
by its digest before the note that holds it, and transcribes recordings with `ai-transcribe`.
It also serves the phone app, an installable web app that composes a note of typed or shared
text, recordings and photos from the gallery or its own camera, queues every note on the
phone until the service has it, and shows the open notes as they change, each one readable
whole, photos and transcripts included, with the handled ones a toggle away. The phone
takes back a note just sent with Undo, discards and restores the notes it sent itself, and
archives any note out of the open list and brings it back; every other decision stays with
triage.
`tailscale serve` publishes it on the tailnet, where only the logins in `allowed_logins` get
in. Install it as user units, with a daily purge, and publish it:

```sh
tray unit --write ~/.config/systemd/user
systemctl --user daemon-reload
systemctl --user enable --now tray.service tray-purge.timer
tailscale serve --bg --https=8443 http://127.0.0.1:8740
```

## The phone app's screen

The phone app's screen is a C module laid out by [Clay](https://github.com/nicbarker/clay) and
drawn on canvases by a worker, off the page's main thread: the content in tiles that the browser
scrolls natively, and the dock, with the text box in it, on a layer fixed over it. The recent list is
built only near the viewport, however long it grows. JavaScript keeps the data and does the
recording, the camera and the uploads; another worker decodes and encodes photos. Every
colour and size the screen draws with comes from its skin (`phone/ui/skin.h`): what every
appearance shares, and a palette for each of light, dark and black, which Settings' Theme and
Dark style pick.
On an emulated phone, `scripts/phone_perf.py` measures how it scrolls, `scripts/phone_startup.py`
how fast it opens, `scripts/phone_use.py` its memory and a recording's cost, and
`scripts/phone_actions.py` what each discrete action costs the main thread.
`scripts/phone_screens.py` draws each of its screens in light, dark and black, over generic notes
and a clock held still, so a visual change can be compared screen by screen. The C sources
are in `phone/` (`phone/kit/kit.h` describes the contract with the page). `phone/build.sh`
builds them into `src/tray/phone/tray.wasm`, which `tray serve` serves from a checkout and Git
does not track; after changing them, run it again:

```sh
phone/build.sh
```

It needs clang and wasm-ld; tray is built with clang and wasm-ld 23.1.1, and the same sources
and clang make the same bytes. Building the package runs it and packs the module, and
`uv run pytest` and the `scripts/phone_*.py` that serve the page run it when the module is
missing or older than any file under `phone/`.

The typeface is Cantarell, under the SIL Open Font License (`src/tray/phone/cantarell-OFL.txt`),
subset by `scripts/phone_font.py` from `Cantarell-VF.otf`.

The app's icons and favicons are drawn by `scripts/phone_icons.py`, byte for byte the same on
every run; `scripts/phone_icons.py --previews DIR` draws the mark at the sizes worth judging by
eye, the dark tile among them.

## Tests

`.arc/gates.toml` declares four gates, run serially:

| Gate | Runs |
| --- | --- |
| `phone` | `uv run pytest -n 8 tests/phone`, the app in a headless browser |
| `test` | `uv run pytest -n 12 --ignore=tests/phone` |
| `emacs` | the ERT tests of `emacs/tray.el` |
| `lint` | ruff over `src`, `tests` and `scripts` |

The gates total 16 seconds, each budget being that gate's worst of six quiet rounds
plus what room the total leaves. `arc gates` shows those budgets and
recorded costs. The `phone` gate holds Arc's named `tray-phone` lock across checkouts and
projects in the account. Admission waits up to 15 seconds; expiry starts no command.
Eight browser workers keep the tests from slowing each other into timeouts.

A test earns its place inside the declared budgets by what it guards. The browser tests
come first for what must never break: a capture reaching the store once and whole, a
recording or a draft surviving a reload, and an update or a refused page taking the new
build without cutting anything off. The remaining browser budget goes to one test for
each part of the screen. A test of anything else stays under 0.3 s.

A browser test costs a second before it does anything, and three of them take about five:
those are marked `long`, and start first, each on a worker of its own. A page that waits
out a timer is opened with `Phone.quicken()`, which makes its waits of one to ten seconds a
tenth as long.

Gate `paths` and `[selection] inert` in `.arc/gates.toml` tell Arc which paths affect each
gate. README and changelog edits are inert; an unnamed path affects every gate. Arc also
protects `.arc/` and files named in gate commands. The unit gate covers the phone module's
build inputs as well as its served assets; the phone gate covers the icon generator and
package build hook it uses.

`[selection] base_passes = true` permits an unaffected gate to use a matching pass from an
earlier integration once the destination has adopted these declarations and holds an
eligible baseline. Without that baseline, the gate runs. Within a change, an unaffected
gate keeps a matching earlier pass. `arc verify --all --rerun` forces executions.

The transcription acceptance cases in `tests/test_transcribe.py` use the real
`ai-transcribe` CLI with synthetic media generated by FFmpeg. Set
`TRAY_TEST_AI_TRANSCRIBE` to the absolute path of a fixture-capable executable
from the revision under test. The tests select the fixture in a private
`notes` setup and provide its script to the child. The cases report a skip
when the executable is unspecified. Run the pair offline with the following command.

```sh
TRAY_TEST_AI_TRANSCRIBE=/absolute/path/to/ai-transcribe \
  unshare --map-current-user --net uv run --offline pytest tests/test_transcribe.py
```
