# Engine Playbooks (`engines/playbooks/`)

Each file `<engine_id>.md` in this directory documents a visual novel engine reverse engineered or verified with `vn-forge`:

- Archive magic bytes & container format
- Script encoding & inline control tag rules
- Textbox / choice length limits
- Font, shaping, and runtime quirks (diacritics, RTL, `Q.SAVE`/`Q.LOAD`)
- Round-trip verification steps

When `vn-reverse-engineer` solves a new engine, it calls `scaffold_engine_adapter_tool(...)` to generate both a quarantined adapter and a playbook here, then `promote_adapter(...)` and `prepare_engine_contribution_tool(...)` so the community can grow engine coverage continuously via clean Git branches & Pull Requests.
