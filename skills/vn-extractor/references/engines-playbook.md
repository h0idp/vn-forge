# Visual Novel Engines Playbook

Quick reference for common visual novel engines fingerprinted in `engines/registry.json`.

| Engine | Typical Archives / Files | Encoding | Recommended Toolchain |
|---|---|---|---|
| **Ren'Py** | `game/*.rpa`, `*.rpy`, `*.rpyc` | UTF-8 | Built-in `builtin:renpy` (unpack `.rpa` with `rpatool` / decompile `.rpyc` with `unrpyc` if needed) |
| **KiriKiri / KAG3 / TJS2** | `*.xp3`, `*.ks`, `*.scn` | UTF-16LE / CP932 | `GARbro` + `VNTextPatch` -> `builtin:json_passthrough` |
| **Artemis Engine** | `root.pfs`, `*.ast` | UTF-8 | `GARbro` + `VNTextPatch` |
| **BGI / Ethornell** | `*.arc`, `BGI.gdb` | CP932 | `GARbro` + `VNTextPatch` |
| **CatSystem2** | `scene.int`, `*.cst` | CP932 | `GARbro` + `VNTextPatch` |
| **SiglusEngine** | `Scene.pck`, `Gameexe.dat` | UTF-16LE | `VNTextPatch` / `SiglusExtract` |
| **RealLive** | `SEEN.TXT`, `Gameexe.ini` | CP932 | `RLdev` / `VNTextPatch` |
| **Majiro** | `scenario.arc`, `*.mjo` | CP932 | `GARbro` + `VNTextPatch` |
| **Softpal / Pal** | `TEXT.DAT`, `SCRIPT.SRC` | CP932 | `VNTextPatch` |
| **Unity (Naninovel / Utage)** | `UnityPlayer.dll`, `*.assets` | UTF-8 | `AssetRipper` / `UABEA` / `BepInEx` |
| **RPG Maker MV / MZ** | `data/Map*.json`, `System.json` | UTF-8 | `Translator++` or custom JSON flattener -> `builtin:json_passthrough` |
| **TyranoBuilder** | `app.asar`, `data/scenario/*.ks` | UTF-8 | `asar` + `VNTextPatch` / custom script |
| **NScripter / ONScripter** | `nscript.dat`, `0.txt`, `*.nsa` | CP932 | `nscr-dec` / `VNTextPatch` |
| **YU-RIS / QLIE / NeXAS** | `*.ypf`, `*.pack`, `Script.pac` | CP932 | `GARbro` + `VNTextPatch` |
| **LiveMaker** | `*.lsb`, `live.exe` | CP932 | `pylivemaker` |
| **WOLF RPG Editor** | `Data.wolf`, `Game.exe` | CP932 | `UberWolf` + `WolfTL` |
| **StackSoftwareSystem (Overflow)** | `PACK/SCRIPT.cmp`, `MainSystem.dll` | CP932 + Charmap/Proxy | Custom Python extractor + Win32 proxy DLL |

## Archive Unpacking Rules

- Always unpack into `work/unpacked/`, never into `source_dir`.
- Keep an exact log of files read vs. skipped so missing side-scripts (e.g., conditional `if` branches, replay menus, choice tables) are caught early.
