<div align="center">

# apple-agent-tools

**Command-line tools that help Claude Code and Codex build better Apple apps.**

Coding agents remember an older SwiftUI, invent SF Symbols and can't fold an iPhone Duo.<br/>
These give them Apple's current docs, a design check that explains itself, and hands on the simulator.

[![MIT](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)
![macOS](https://img.shields.io/badge/macOS-Xcode_27-000000?style=flat-square&logo=apple&logoColor=white)
![69 design rules](https://img.shields.io/badge/design_rules-69-2ea44f?style=flat-square)

[The tools](#the-tools) · [Quick start](#quick-start) · [Tell your agent](#tell-your-agent) · [Lint guide](docs/design-lint.md)

</div>

---

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/demo-dark.svg">
    <img src="docs/readme/demo-light.svg" alt="Terminal: apple-design-lint on a SwiftUI screen finds a decorative gradient, a fixed font size, a frame sized to the main screen, and an SF Symbol called plus.cirle that does not exist. Each finding says how to fix it." width="100%">
  </picture>
</p>
<p align="center"><sub>Real output on a deliberately bad screen, trimmed to four of its six findings.</sub></p>

## The tools

| Tool | What it does | Try |
| --- | --- | --- |
| **`apple-design-lint`** | Checks SwiftUI code against 69 rules: Dynamic Type, Liquid Glass, iPhone Duo layouts, App Intents, Foundation Models, and symbols that don't exist | `apple-design-lint path/to/MyApp` |
| **`hig`** | Apple's whole Human Interface Guidelines as Markdown on your Mac, with what changed since last time | `hig sync` then `hig show toolbars` |
| **`apple-docs`** | The same for framework docs: App Intents, WidgetKit, ActivityKit, Foundation Models, Core Spotlight and more | `apple-docs search supportedModes` |
| **`duo-pose`** | Folds an iPhone Duo simulator, with no window and with the Mac locked | `duo-pose half <udid>` |
| **`duo-tap`** | Taps, holds and drags on the Duo's inner screen | `duo-tap <udid> tap 475 330` |

## How it fits together

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/how-it-fits-dark.svg">
    <img src="docs/readme/how-it-fits-light.svg" alt="Claude Code, Codex, you or CI run apple-agent-tools on your Mac. The tools read Apple's documentation, check your Swift code, and fold and touch an iPhone Duo simulator." width="100%">
  </picture>
</p>

- **Every finding says why, and what to use instead.** An agent can fix it without a second question.
- **Real symbol names.** The lint reads the SF Symbols list on your Mac, so a typo like `plus.cirle` fails before it ships as a blank icon.
- **Works on an app with history.** Record today's faults as a baseline, and only new ones fail.
- **Exceptions need a reason,** written next to the code or in a file, so the next agent knows it was on purpose.
- **Docs that notice change.** `hig sync` keeps a diff of what Apple edited and flags the pages design rules are usually built on.

## Quick start

```sh
git clone https://github.com/shhish/apple-agent-tools && cd apple-agent-tools
mkdir -p ~/.local/bin && ln -s "$PWD"/bin/* ~/.local/bin/   # needs ~/.local/bin on your PATH

hig sync                          # about 180 pages, under a minute
apple-design-lint path/to/MyApp
```

Nothing to install beyond Python 3.11 or newer. The two `duo-` tools compile a small helper with Xcode the first time.

> [!NOTE]
> The docs are for your own reference and stay in `~/Library/Caches/apple-docs` (`APPLE_DOCS_DIR` moves them). They are Apple's copyright, so don't commit or republish them.

## Tell your agent

Paste this into your project's `CLAUDE.md` or `AGENTS.md`:

```md
- Before designing a screen, read Apple's current page: `hig search <words>`, then `hig show <page>`.
- Check an API with `apple-docs search <name>` instead of relying on memory.
- After changing SwiftUI code, run `apple-design-lint .` and fix every error. If a rule is wrong for
  this case, add `// design-lint:allow <rule> <why>` on the line above.
- On an iPhone Duo, look at all three poses: `duo-pose closed|half|open <udid>`.
```

<details>
<summary><b>What the lint checks</b></summary>

| Area | For example |
| --- | --- |
| Text | Fixed font sizes, text shrunk to fit, light weights, uppercase labels |
| Colour and material | Gradients, decorative colour, glass or blur on content, shadows, hairlines |
| Layout | Sizes from the main screen or device type, wide fixed frames, equal safe areas on a folding phone |
| Controls | Images as buttons without a label, tap gestures standing in for buttons, hand-built close buttons and navigation bars |
| Symbols | Names that don't exist, were renamed, or are stretched |
| App Intents and Siri | Deprecated `openAppWhenRun`, tool intents without descriptions, invalid app skills |
| Foundation Models | No availability check, a fixed context size, prompts without evaluations |

`apple-design-lint --rules` prints all 69 with the reason and the fix. 42 are errors and 27 are advice, which never fails a run. The rules are opinionated: they follow the HIG closely and prefer system controls. [The guide](docs/design-lint.md) covers exceptions, baselines and CI.
</details>

<details>
<summary><b>Which framework docs</b></summary>

`apple-docs areas` lists them: `foundation-models`, `app-intents`, `widgets`, `spotlight`, `system-surfaces` (notifications, AlarmKit, Transferable, Visual Intelligence, Now Playing) and `platform-updates`. `apple-docs sync widgets` fetches one. To add a framework, add a few lines to `AREAS` in [`bin/apple-docs`](bin/apple-docs).
</details>

<details>
<summary><b>About the iPhone Duo tools</b></summary>

- `duo-pose closed|half|open <udid>` or an angle from 0 to 180; `duo-pose get <udid>` reads it. The simulator must already be booted.
- `duo-tap` uses landscape points on the inner screen, 951 × 669 unless you set `W=` and `H=`. A picture of that screen: `xcrun simctl io <udid> screenshot --display=3 inner.png`.
- `duo-tap` can't touch the cover screen.
- Both use private simulator interfaces, so an Xcode update can break them. `duo-pose get` failing is the sign.
</details>

<details>
<summary><b>Development</b></summary>

```sh
python3 -m pip install pytest && python3 -m pytest -q
```

The lint's symbol tests read the SF Symbols list, so run them on a Mac.
</details>

## Credits

`duo-pose` is adapted from [hinge](https://github.com/artemnovichkov/hinge), and three lint rules from [apple-design-skill](https://github.com/dickwu/apple-design-skill). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Not affiliated with Apple. MIT licensed, see [LICENSE](LICENSE).
