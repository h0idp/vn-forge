# Managed External Tools (`tools/`)

`vn-forge` does **not** commit third-party binaries into Git. Instead, `tools/catalog.json` defines official upstream download/install recipes for common open-source visual novel extraction tools.

When you run `vn-forge install-tools` (or an agent calls `install_external_tools_tool`), `vn-forge` fetches the official upstream releases directly into `tools/bin/` (gitignored) and auto-discovers them when running engine recipes.

## Common Tools Included in `catalog.json`
- **VNTextPatch** (`arcusmaximus/VNTranslationTools`, MIT) — KiriKiri, Artemis, BGI, CatSystem2, Siglus, RealLive, Majiro, Softpal, NScripter, YU-RIS, QLIE, NeXAS.
- **GARbro-Mod** (`crskycode/GARbro`, MIT) — Archive unpacker (`.xp3`, `.pfs`, `.arc`, `.int`, `.ypf`, `.pack`, `.pac`).
- **rpatool** (`Shizmob/rpatool`, WTFPL) — Ren'Py `.rpa` archive unpacker/repacker.
- **unrpyc** (`CensoredUsername/unrpyc`) — Ren'Py `.rpyc` decompiler.
- **UberWolfCli & WolfTL** (`Sinflower/UberWolf`, `Sinflower/WolfTL`, MIT) — WOLF RPG Editor unpacker and string extractor/injector.
- **pylivemaker** (`pmrowla/pylivemaker`, GPL-3.0 — opt-in isolated `uv tool install`, never imported by `vn-forge`) — LiveMaker `.lsb` scripts.

## Growing the Catalog
When `vn-reverse-engineer` encounters an unknown engine and discovers an existing open-source community tool for it, call `register_external_tool_tool(...)` to record it in `tools/catalog.json`, install it on-demand into `tools/bin/`, and commit `tools/catalog.json` alongside `engines/registry.json` and `engines/playbooks/<id>.md`.
