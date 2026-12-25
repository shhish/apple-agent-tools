# Using apple-design-lint

```sh
apple-design-lint path/to/MyApp              # every finding, with why and how to fix it
apple-design-lint path/to/MyApp --summary    # counts only
apple-design-lint path/to/MyApp --rule gradient
apple-design-lint path/to/MyApp --json       # for scripts and agents
```

It reads Swift files as text, so it is fast and needs no build, and it can be wrong. It doesn't replace looking at the screen. Test files are skipped by the design rules.

The exit code is 0 when no new error is found, 1 when there is one, and 2 for a wrong option or a broken config file. Advice never fails a run.

## When a rule is wrong for you

**One line:** say why, on the same line or the one above. A comment without a reason is itself an error.

```swift
// design-lint:allow fixed-wide-frame running text, capped for reading
.frame(width: 680)
```

**Whole files:** put them in `.design-lint.json` at the root of the repo.

```json
{
  "exceptions": [
    {
      "rule": "glass-in-content",
      "files": ["MyApp/Player/*"],
      "reason": "Player controls float over video",
      "decided": "2026-12-24",
      "source": "docs/design.md#player"
    }
  ]
}
```

All five fields are needed. `source` is wherever you wrote the decision down.

**Custom controls:** some advice asks for a system control. If you tried it and it can't do the job, say so once in the file, and the advice on that topic goes quiet:

```swift
// native-check: tried Gauge; it can't draw two rings around one centre
```

## An app that already has faults

Record them once, then only new ones fail:

```sh
apple-design-lint path/to/MyApp --init-baseline --reason "before the redesign"
```

This writes `.design-lint-baseline.json`; commit it. After fixing some, `--ratchet` removes them from the list so they can't come back. `--accept <fingerprint> --reason "…"` adds one on purpose.

## Planned system surfaces

If the repo has a `DESIGN_LANGUAGE.md` with this table, the lint compares it with the code: a widget nobody planned is an error, and a planned one that isn't built is advice.

```md
## System surfaces
| Surface | Decision | What, or why not |
| --- | --- | --- |
| Widgets | Adopt | The next workout |
| Live Activities | Skip | Nothing has a start and an end |
```

Decisions are Adopt, Skip or Later. The names it knows are Siri and App Intents, App Shortcuts, Siri AI tools, Spotlight, Widgets, Controls, Live Activities, Notifications, Sharing, Handoff, Focus filters, Alarms, Now Playing, Visual Intelligence and Apple Intelligence.

## In CI

```sh
apple-design-lint . --json > lint.json
```

Use a macOS runner: the symbol check reads the SF Symbols list that ships with the system.
