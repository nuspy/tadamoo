# agent-browser (vendored)

- Repository: https://github.com/vercel-labs/agent-browser
- Release: v0.45.1
- Commit: d0f06133e8e30f699c6ac7d435e4dd04c899beea
- Fetched: 2026-12-17
- Licence: Apache-2.0 (the upstream LICENSE is kept here; upstream has no NOTICE file)
- Kept (184 files): LICENSE, README.md, cli/Cargo.toml, cli/Cargo.lock, cli/build.rs, cli/cdp-protocol, cli/src
- Not kept: documentation, sites, images, benchmarks, evals, scripts and tests of the upstream repository
- Build: cargo build --release (from third_party/agent-browser/cli); the dashboard is not built: the program embeds upstream's placeholder page
- Local changes: patches/0001-quiet-tab-switch.patch (applied again at every update)
- Update: `python tools/vendor_update.py agent-browser [tag]`

The integration with TaDaMoo is in `tadamoo/` (Python), not in this folder.
