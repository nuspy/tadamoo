# Vendored tools: agent-desktop and agent-browser

Two programs by Vercel Labs, both Apache-2.0, are part of TaDaMoo: **agent-desktop** (computer control: [computer-control.md](computer-control.md)) and **agent-browser** (the default driver of the browser tools: [browser-backends.md](browser-backends.md)). Their source, as it is upstream, is in `third_party/`; the integration is Python in `tadamoo/`. The Rust is not modified.

| | agent-desktop | agent-browser |
|---|---|---|
| Upstream | github.com/vercel-labs/agent-desktop | github.com/vercel-labs/agent-browser |
| In the repository | `third_party/agent-desktop/` (Cargo.toml and lock, rust-toolchain, crates, src, skills, providers) | `third_party/agent-browser/` (LICENSE, README, `cli/`: Cargo.toml and lock, build.rs, cdp-protocol, src) |
| Release in use | in `third_party/<name>/UPSTREAM.md` (release, commit, date) | same |
| Built with | `cargo build --release -p agent-desktop` (the toolchain its `rust-toolchain.toml` pins) | `cargo build --release` in `cli/` (two jobs at a time) |
| Licence | Apache-2.0, no NOTICE file; dependencies limited to Apache, MIT, MPL-2.0, Unicode and Unlicense by its `deny.toml` | Apache-2.0, no NOTICE file |

Only what compiles is kept: documentation, sites, images, benchmarks, evals, scripts and tests of upstream are not. agent-browser's dashboard (a web page it embeds) is not built: its own placeholder page is embedded. Both trees were compiled from these subsets on Windows (Rust 1.93, MSVC). `THIRD_PARTY_LICENSES` names both; `.gitattributes` keeps `third_party/` byte for byte.

## Updating

`python tools/vendor_update.py agent-desktop [tag]` and `... agent-browser [tag]` download the release's source (the latest without a tag), replace the kept paths, apply every `third_party/<name>/patches/*.patch` (made against the upstream tree) and rewrite `UPSTREAM.md`. A patch that no longer applies stops the update and is kept to be fixed. The patches are below. After an update: run the tests (`tests/test_computer*.py`, `tests/test_browser_ab*.py`, and `TADAMOO_TEST_AGENT_BROWSER=<program> pytest tests/test_browser.py`), then the workflow.

## Local patches

`third_party/agent-desktop/patches/0001-fast-saved-refs.patch` (applied again at every update): with `AGENT_DESKTOP_FAST_REFS=1`, a ref without an element token that was unique at capture is resolved by landing at its recorded path and confirming the landed element against its recorded predicate, without counting the whole window. A ref scoped by a chain of ancestors also needs each ancestor to be one of the elements the descent passed through, in order, each matched by exactly one of them and by more than its role (`PlatformAdapter::resolve_locator_trail`, implemented for Windows). Any other ref, and any landing that does not confirm, takes the full resolution. Off in the program by default: the count is what refuses a ref that became ambiguous after its capture; TaDaMoo turns it on (computer-control.md). On Windows (Explorer, 213 refs) it applies to about three quarters of them, at about 55 to 85 ms instead of 250 to 480 ms, and gave the same element as the full resolution for every ref of three windows.

`third_party/agent-desktop/patches/0002-posted-button-press.patch`: a classic Windows button (user32, WinForms, VCL: a window of its own) is pressed by a posted message instead of the accessibility default action. That
action runs the button's handler inside the call, so a handler that opens a modal dialog held the call (about 7 s) and left every window of the program unreadable until the dialog closed.

`third_party/agent-desktop/patches/0003-view-rows.patch`: with `AGENT_DESKTOP_VIEW_ROWS=1`, a row of a list that is out of view is listed without its cells, and a list ends shortly after its rows in view. Every element
costs a call to the program that owns the window, so a table of hundreds of rows otherwise spends the whole deadline on cells nobody sees and the buttons after it are never read. Off by default; TaDaMoo turns it on for
`computer_ui_tree`, and leaves it off when `computer_rows` asks for every row.

## Building

The GitHub workflow **vendored-tools** (`.github/workflows/vendored-tools.yml`, started by hand: `gh workflow run vendored-tools.yml`) builds both programs for Windows x64 and Linux x64 (Linux in Ubuntu 22.04, the glibc floor of upstream's own release; agent-desktop's clipboard helper goes beside it), lists the licences of all dependencies (`cargo license`, `cargo deny list`, and agent-desktop's own `cargo deny check licenses`) and attaches per system `tadamoo-vendored-tools-<target>.tar.gz` (`tools/vendored/<name>/` with LICENSE and UPSTREAM.md, the licence files, a SHA-256). Nothing else runs it.

## Where a program is looked for

`tadamoo/vendored.py`: `<data>/tools/<name>/` first (a newer release the person took, for agent-desktop with the button in Wallet > Computer control or `python -m tadamoo.computer install`), then `<program folder>/tools/vendored/<name>/` (what the installers ship), then PATH. The program's own state (agent-desktop's snapshots, agent-browser's sockets and configuration) is in the `<data>/tools/<name>/` folder, not in the user's home.

## What the installers do

- **Windows** (`compile_and_package.ps1`): puts both into the stage's `tools\vendored\<name>\` from the workflow's archive (`-VendoredArchive`, or `dist\cache\vendored\`), else builds them with cargo from `third_party\`, else warns and goes on without (`-SkipVendored` skips); runs each once to see that it starts; copies their licences into `licenses\`. `third_party\` itself is not packaged.
- **Linux complete release**: `tools/vendored/` from the workflow's Linux archive is unpacked into the release tree before it is packed (`tar xzf tadamoo-vendored-tools-x86_64-unknown-linux-gnu.tar.gz -C tadamoo-<version>/`); `deploy/linux/install.sh` copies it with the program (not `third_party/`), makes the programs runnable and says when they are absent.
- With a program absent, computer control uses the system's own backend and the browser tools TaDaMoo's own driver.

## Defaults

Computer control is **on** (the permission levels decide what runs; Wallet > Computer control turns it off) and uses agent-desktop when it is found. The browser driver is agent-browser, or TaDaMoo's own by one selector in Wallet > Browser, for everything (see browser-backends.md). agent-browser's `install` (a download of Chrome for Testing) is not used: the Edge or Chrome already on the PC is, by path, or one already running through the DevTools port.
