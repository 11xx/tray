# tray

Tray is the in-tray where a person drops a thought for agents to act on. Things arrive from the
phone (voice or text), from Emacs, or from a terminal.

An item is raw intake. It may carry a destination hint, but it has no fixed destination. When
asked, an agent reads the open items, files each where it belongs, and writes back where it went.

## Install

```sh
uv tool install .
```

## Use

```sh
tray add --hint arc "the list view should remember its filter"
tray list --open
```

`tray` with no arguments prints the guide: the commands, the configuration, and the triage
procedure agents follow.
