# agent-desktop (vendored)

- Repository: https://github.com/vercel-labs/agent-desktop
- Release: v1.4.1
- Commit: e00ed7ab4b53e5dbbe2a01600783b33ca97fbd29
- Fetched: 2026-12-17
- Licence: Apache-2.0 (the upstream LICENSE is kept here; upstream has no NOTICE file)
- Kept (3144 files): Cargo.toml, Cargo.lock, rust-toolchain.toml, clippy.toml, deny.toml, LICENSE, README.md, crates, src, skills, providers
- Not kept: documentation, sites, images, benchmarks, evals, scripts and tests of the upstream repository
- Build: cargo build --release -p agent-desktop (from third_party/agent-desktop)
- Local changes: patches/0001-fast-saved-refs.patch, patches/0002-posted-button-press.patch, patches/0003-view-rows.patch (applied again at every update)
- Update: `python tools/vendor_update.py agent-desktop [tag]`

The integration with TaDaMoo is in `tadamoo/` (Python), not in this folder.
