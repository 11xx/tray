# Changelog

Dated progress, newest first. Each day's bullets summarize changes for people using tray.

## 2026.11.19

- New installations transcribe recorded notes with `depose`. Existing transcriber settings,
  including an explicit `ai-transcribe` command, continue to work.
- Recorded notes use the structured ai-transcribe notes result, including untimed text and
  silence. A recording's transcript, reading route, observed model and USD costs are shared
  by every note holding it and are available on item reads (`tray-item/5`, `tray-list/5`).
  Older text-only transcripts remain readable.

## 2026.11.17

- A read of the store while its first note is being written, by `tray` or the service, reads
  the new store instead of refusing it as `tray-store/1`.
- On the phone in dark and black, an archived note's edge is a deeper amber, darker than an
  open note's yellow, so the two tell apart at a glance down the list under Handled.
- On the phone, Discard on an opened failed note offers Undo, as every other Discard does:
  the receipt says "Note discarded" over what the note held, and Undo puts it back in the
  queue as it was, its photos and recordings, why it failed and its place.
- On the phone, the note box's foot offers Discard draft, a bin after Camera, while the
  composer holds anything and no recording runs. It empties the draft in one tap, its text
  and every photo and recording, and the receipt says "Draft discarded" with Undo, which
  puts the draft back as it was, Link included.
- A note with no place yet, or none ever, can be archived: it leaves the open list, and
  the count of open notes arc's intake reads, without being triaged, and stays findable.
  `tray archive ID` archives an open note and `tray unarchive ID` brings it back to open
  with everything it held; `tray list --state archived` lists the archived notes, and
  `tray triage` files an archived note as it does an open one. Purge keeps an archived
  note's media. `tray show --json` says when a note was last archived and unarchived
  (`tray-item/4`, `tray-list/4`, `tray-receipt/3`). The service archives and unarchives
  any note for any client, `POST /items/<ID>/archive` and `/unarchive`, behind the client
  gate, and every open client follows at once.
- On the phone, an opened note offers Archive at the left of its foot row, whichever
  device sent it, beside Discard on a note this phone sent. The note leaves the list and
  the open count, and the receipt says "Note archived" with Undo. Handled shows an archived
  note on an amber edge, and an archived note opened there offers Unarchive.
- In Emacs, `A` in the list or a note's read view archives an open note and unarchives an
  archived one. The list leaves archived notes out until `H` shows them, sorted after the
  open ones.
- A development copy run from a checkout with uncommitted changes names a build of its own
  for each state of the phone app's files, so `scripts/update_dev.py` after another edit
  reaches an open app as an update; Settings shows the build's digest by its first 7 hex
  digits after `.dirty`. A deploy of other uncommitted edits could leave an open app on the
  first deploy's files.
- In Emacs, `RET` or `f` on a photo in a note's read view opens it in a buffer of its own,
  standing as the read view shows it, where `+` and `-` zoom, `0` fits it to the window,
  `f` visits the raw file, `w` copies its name and `q` closes it. A photo opened from the
  read view could show sideways, or mirrored the wrong way.
- Selecting an opened note's text, a drag whose end runs past the words, beside a line or
  below the last line, ends the selection on that line, however fast it moves. A quick
  drag to the end of a transcript could stop a few words short.
- While a note the phone could not send waits for Retry, an error such as "Recording failed"
  or "Could not queue" shows in the notice above the dock for eight seconds, and then the
  notice with Retry comes back.
- The phone app restores the draft it keeps before it shows the note field, without waiting
  on the service, so text typed as the app opens while the service is slow or silent no
  longer replaces the draft's text.
- The phone app gives up an upload the service does not answer, after five seconds and a
  second more for every 4 KiB it carries, and tries it again later. A note sent while the
  service's address is silent, as with the tailnet down, says "kept" before its Undo goes,
  and Undo waits on the upload at most as long. A large photo or recording on a slow link
  still goes up.
- `tray serve` stops on SIGTERM or SIGINT whenever it lands. One that arrived as the service
  started, or just as it began or ended its wait, could leave it running until something
  killed it, so `systemctl --user restart` stalled until systemd's stop timeout.

## 2026.11.10

- The service can refuse a phone app too old for it. `min_client`, unset by default, names
  the oldest version of the app the service answers. An older app is refused its list,
  notes, settings, labels, Discard and Restore, and says "Update needed": it gets the new
  version at once and reloads into it, without waiting for a pause but never cutting off a
  recording, and its Update looks for the new version again. Its captures still upload and
  its draft stays, so nothing an older app holds is lost. `tray config --json` shows the key.
- Emacs's list sorts by state, open notes first, then filed, done and discarded. `o` sorts
  by the next column and `r` reverses the order, and the list opens sorted as you last left
  it, in a later Emacs too. An open read view follows its note as the list does, redrawing
  when the note changes. In a frame named `tray-list`, `q` on the last tray buffer closes
  the frame.
- In Emacs, one recording plays at a time and shows while it does. `P` plays the recording
  at point and pauses or resumes it, `s` stops it, and `,` and `.` seek. A line above the
  list and the read view shows its position, its length and its note, and the list marks
  the row. `p` no longer plays: `n`, `p`, `j` and `k` only move, and in the read view `TAB`
  and `S-TAB` move between parts. `q` kills the buffer with its window and `C-c C-k` the
  buffer alone, and playback stops with the last tray buffer. The list and the read view
  are colored by what each field is.
- A copy of the service with `instance_label` set installs on the phone under a name of its
  own, "Tray" with the label after it, such as "Tray dev", so the launcher and the app
  switcher tell it from the copy used day to day.
- The phone app updates in one step. While it is open it finds a new version within
  seconds of the service being updated, downloads it whole in the background, and reloads
  into it at the next pause: nothing recording, no Undo offered, not typing, no note or
  photo open. Until then the notice says "Update ready" and offers Update, which loads it
  at once. The note being written, the label picked and Link stay as they were, and the app
  never runs files of two versions together. Settings' Version names the version the phone
  runs. The first time, the new version runs once the app has been closed and opened
  again.
- A development copy of tray runs beside the one used day to day: `tray unit --checkout DIR`
  writes `tray-dev.service`, which runs a checkout on a port, configuration and store of its
  own, with a band saying so, and the phone installs it as a second app from its own
  address. `scripts/update_dev.py` updates it to the checkout. `scripts/update_stable.py
  REVISION` updates the installed copy in one step to a signed commit or tag, built apart
  from the working tree, and puts the previous build back when the service does not come
  back with the new one; `--undo` undoes the last update.
- The phone's photos zoom. A photo shown whole zooms as in a phone's gallery: pinch to zoom
  in about your fingers, drag it while zoomed, double tap to zoom in and again to zoom out,
  and it springs back to whole when let go smaller. It shows the photo at its full size, so
  zooming in shows its detail. On an opened note, spreading two fingers over a photo opens
  it whole and keeps zooming it under the same fingers.
- A note's four-character tail stands for its ID in `tray show`, `tray path`, `tray triage`,
  `tray transcribe` and Emacs's `tray-view`: `tray show o9fa` shows the note whose ID ends
  in `-o9fa`. The tail is matched in any case, and `o`, `i` and `l` are read as `0` and `1`
  when no note matches it as typed. A tail several notes share is refused, naming each note
  newest first.
- A new note's ID ends in four characters without `i`, `l`, `o` or `u`, so a tail read
  aloud or copied by eye is not taken for `1`, `0` or `v`. IDs made before keep working
  as they are.
- The phone's camera calls the main lens 1x, as the phone's own camera app does, and opens
  on it, even on a phone whose browser opens the ultrawide first: there the chips read
  "0.5x" and "1x" for the ultrawide and the main lens.
- The phone's progress lines move smoothly: the line under the receipt that shortens while
  Undo is offered, and the line that fills along Record while it is held to discard, no
  longer step a few pixels at a time. With reduced motion they still stand still.
- A note the service cannot store because of its own fault, such as a store of another
  version or a data directory with the wrong permissions, now waits on the phone and goes
  once the service is repaired, instead of being marked as a note the service could not
  read. The service answers such faults with 503, or 500 for any other of its own, and
  keeps 400 for a note that is malformed.
- Emacs's read view shows a photo upright when its camera recorded the turn as a tag rather
  than in its pixels, as many phones' gallery photos and Settings' Photos at Original keep
  it: the photo is turned, and mirrored where the tag says so, and still fits the view.
- The phone's camera offers the phone's own lenses where its browser reaches them, such
  as the ultrawide beside the main lens: a chip for each above Switch cameras, "0.5x" and
  "1x", the one showing filled with the zoom it holds. A tap opens that lens, and pinching
  in past 1x opens the ultrawide, out again the main lens. The first time each side of the
  phone shows, the camera takes a moment to find its lenses, and says so; the phone
  remembers them after that.
- The phone's camera shows its whole picture at its own shape, on a dark field above a dock
  like the app's: "Take photo" where Record is, and above it Switch cameras, the photos
  taken so far, how many, and Done. Pinching the picture zooms the camera itself, with the
  factor shown, and the photo is taken at that zoom. Held sideways, the viewfinder's
  controls turn to face you and the photo is saved upright, with the screen still portrait.
  A pill at the top offers the photo shapes the camera itself takes, such as 16:9 or 1:1
  beside its usual 4:3, and the phone remembers the choice. The app no longer zooms like a
  web page when pinched or double-tapped.
- Installing tray from its source builds the phone app's screen from its C sources, so
  clang and wasm-ld need to be installed first; without them the install stops and names
  them.

- Everything that makes a note on the phone now sits at the bottom of the screen, where a
  thumb rests: the note box, its parts, Link, Photo, Camera and Send, over the destinations
  and Record, and the list of notes takes the rest of the screen. The note box grows upward
  a line at a time to six lines, takes a yellow edge once it holds anything, and Send turns
  green when there is something to send. While typing, the whole dock rides on the
  keyboard instead of stepping aside. A picked destination, and Handled while on, are
  filled dark. Undo, errors and work under way show in the notice above the dock.
- Record on the phone is one wide button that stays put: recording turns it red in place,
  with a stop mark, the time over "Tap to send, hold to discard" and the input level at its
  end, and holding it to discard fills a line along its foot. After a send a dark receipt
  above the dock says what went and where, such as "Recording sent, 0:07, for arc", or
  "kept" once the upload fails and the note waits on the phone, with
  Undo and a line that shortens as Undo's time runs out; it then leaves for good, where a
  "Note queued" line used to stay on.
- Link on the phone turns on by itself as soon as the note box holds anything, so a
  recording then joins the note being written; turned off or on by hand it stays that way
  for that note, and after Send it goes back to what was set by hand. Opened again with a
  note still in the box, the app shows Link as set by hand. Turning Link on during a
  recording keeps that recording for the note. The Record shortcut on the home screen
  always records a note of its own.
- A note the service would not take opens on the phone like any other note when tapped,
  with its text, recordings and photos, why it was not sent in plain words, such as "The
  note is too large for the service.", and Discard; its slip in the list carries no
  button. When Retry could not send any of them, the red notice says "1 note cannot be
  sent" and "Open it to discard it" instead of offering Retry, and Retry sends again only
  the notes it can. Notes waiting while the phone is offline no longer each repeat that
  the service is unreachable: the notice says it once.
- An opened note on the phone counts its recordings rather than listing their lengths,
  which their labels already give, and its text fills the whole width of its column
  before breaking a line. With Handled on, open notes say "open" at the end of their line,
  and a day's heading sits a little apart from a handled note above it, as it does from an
  open one. The record bar's two lines sit closer together, and while Record is held to
  discard, its words sit clear of the line along its foot.
- The destination picked on the phone stays picked after Send for as long as the app
  stays open, and clears when the app is opened anew or comes back after ten minutes or
  more away.
- Hints are now labels the person keeps: one list, held by the service, that the phone,
  Emacs and `tray hints` all show and edit. On the phone, a round + at the start of the
  row, where "For" stood, opens a short field with the keyboard to add a label at the
  row's end; an empty label, or one already there, is refused with a word. Holding a
  label removes it, with Undo on the receipt to put it back in its place. A note keeps the
  hint it was made with, whatever happens to the label. The config's `destinations`
  becomes `hints` and starts the list until it is first edited; the old name still
  works. Triage reads a hint as the person's intent, usually a project or a kind of
  thought, together with what the note says.

## 2026.11.9

- The phone app's Settings are always there at the end of the page, with no Show or Hide:
  the microphone, Photos, Theme and Dark style, then the recording quality and the version.
  Photos, Theme and Dark style are each one pill split into its choices, the chosen one
  filled; Photos, which used to be the Keep original photos switch, reads Smaller or
  Original and keeps the choice already made. The version fits its line on a narrow phone.
- The phone's notes lie as a pile. Open notes are white slips with a yellow edge, under the
  day they came in, and handled ones lie flat with their state in bold and where they went
  on a line of their own. Recent counts the open notes in the whole store. Notes waiting to
  upload are slips too, under "Waiting to upload", saying waiting, sending or failed and why.
  One notice above the dock says how many notes were not sent, and its Retry sends them all
  again. Offline, a dark line says notes
  wait on the phone. The destinations sit on one row that scrolls sideways, and an empty
  tray says what to do. A copy of the service set up for testing can name itself with
  `instance_label`, shown in an amber band on the phone, whose Record then says "into the
  test copy".
- An opened note on the phone is a slip across the whole screen, headed by its date and
  a cross that closes it, with a Close button at its foot and Discard or Restore beside it
  when this phone may change it. A note sent from elsewhere says "Sent from another device"
  where Discard would be. Several recordings are numbered, "Recording 2 of 3", a recording
  that could not be transcribed says so and that it is kept, and photos show whole at their
  own shape, one across the note or several in two columns.
- The phone app takes on its new look. The page is a deeper grey green, notes are square
  paper with an edge in their state's colour, yellow while open, and the buttons are slimmer
  pills with darker outlines that still take a full finger's tap. In light, the yellow edge
  has a thin dark line beside it so it can be seen. A note in Recent shows two lines of its
  text before it is cut, an opened note reads in more widely spaced lines, the recording
  timer is smaller, and the microphone choice in Settings ends in a down arrow.
- The phone app's Settings choose its look. **Theme** is System, which follows the phone's
  light or dark, Light or Dark; while it can be dark, **Dark style** is Standard or Black, a
  black page for OLED screens. A choice applies at once and is remembered, the app opens in it
  without a light flash, and the camera's viewfinder follows it.
- The phone app has a new icon, the waiting slip: a white slip with a yellow edge, leaning in a
  tray, on green, where an arrow into a box used to be. It has a one-colour form for Android's
  themed icons, and the browser tab shows the mark in green, drawn for its small size.
- Tray names its version everywhere: `tray --version`, a quiet line at the foot of the phone
  app's Settings, and `M-x tray-version` in Emacs, which shows `tray.el`'s version beside the
  program's. A release is its date, such as 2026.11.9; a build between releases names the
  release it leads to and the commit it came from. This changelog records what changed, day by
  day.
- The phone app composes a note of text, recordings and photos. Link, Photo and Camera sit
  along the foot of the note box: with Link on, a recording joins the note being written
  instead of being sent at once; Photo adds pictures from the phone's gallery, and Camera opens
  a viewfinder in the app, which Back closes. The box grows a line at a time as the text fills
  it, then scrolls, and the status line, Undo and Send share the row under it. Photos are made at most 2560 pixels on their longer side and lose their
  location, unless Settings keeps originals. A draft, with its recordings and photos, survives
  a reload or a closed app, and an opened note shows its photos full screen on a tap.
- The phone app can take back what it sent. After Send, the status line offers Undo for a few
  seconds and returns the note to the composer. An opened note this phone sent offers Discard,
  and under Handled a note it discarded offers Restore. Holding Record for a moment and a half
  drops the recording being made. A phone can discard or restore only the notes it sent; the
  Undo window and the hold are the `undo_seconds` and `discard_hold_ms` settings. A note that
  cannot be queued stays in the composer and says so.
- The phone's recent list shows the open notes. **Handled**, beside the heading, adds the
  filed, done and discarded ones, and the phone remembers the choice. A note triaged anywhere
  leaves the open list at once, and an empty list points to Handled.
- An opened note's text can be selected and copied: its body, each recording's transcript, and
  where it was filed. A long press selects a word, with the phone's own handles, Copy and
  Share; nothing else on the screen can be selected.
- The phone's recent list has no length limit, and **Show older items** goes as far back as
  there are notes. The screen is drawn off the page's main thread, so taps answer sooner and
  flings stay smooth; if that drawing fails, the page draws by itself.
- With the keyboard open, a tap on any control acts on it, and the record bar stays hidden
  until the keyboard has gone. The status line under Send shows only errors, Undo and work in
  progress, while a screen reader still hears every message.
- The microphone choices in Settings are named for what they are: the phone's own, or an
  attached Bluetooth, wired or USB headset, each with a line saying where it records from.
- During triage, a word a transcript probably misheard is read as meant; the agent asks about
  one only when it changes where a note goes or what it asks for.

## 2026.11.8

- Tray takes notes: `tray add` from a terminal, with a hint of where the note belongs and
  files attached, and `tray list`, `tray show`, `tray path`, `tray triage` and `tray purge` to
  read, file and clean up. A note is the person's text with recordings and photos as parts,
  each recording's transcript kept beside it, in Markdown or Org files.
- `tray serve` takes notes from the phone, transcribes recordings in the background and retries
  those that fail, and `tray unit` writes the systemd user units for the service and a daily
  purge of old media.
- The phone app records voice notes and sends typed or shared text. Notes wait on the phone
  until the service has them. Record and the destination buttons sit in a dock at the bottom of
  the screen, within reach of a thumb, and Settings picks the microphone.
- The phone's recent list follows the store live: a note added or triaged from the phone,
  Emacs or a terminal shows at once, a row opens to the whole note, and older notes load on
  request. Scrolling is native and smooth, the app opens straight from its cache, and pulling
  down no longer reloads it.
- Emacs captures notes with `tray-capture`, with recordings and photos attached, and lists them
  with `tray-list`, which refreshes itself when the notes change. A note opens to a read view
  of its text, transcripts and photos, and its arc target opens from the list or the view.
- Triage files each note with its arc address as the target, and `tray triage --amend`
  corrects a note already triaged. `scripts/migrate_store.py` converts an older store in place.
