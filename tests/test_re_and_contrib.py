"""Tests for reverse-engineering tools, RPG Maker adapter, recipes, API loop, XOR bundle, and contribution flow."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from vn_forge.adapters import (
    RpgMakerMvMzAdapter,
    check_external_tools,
    get_engine_recipe,
    run_roundtrip_test,
)
from vn_forge.api_worker import translate_all_batches_via_api
from vn_forge.batcher import merge_batch_results, plan_batches
from vn_forge.contribution import (
    get_contribution_mode,
    prepare_engine_contribution,
    scaffold_engine_adapter,
)
from vn_forge.engine_registry import promote_quarantined_adapter
from vn_forge.handoff import (
    build_patch_manifest,
    find_game_icon,
    normalize_win_version,
    sanitize_exe_stem,
)
from vn_forge.re_tools import inspect_binary_headers, inspect_pe_imports, scan_text_encodings
from vn_forge.schemas import Glossary, ProjectMeta, ScriptDocument, ScriptEntry


def test_inspect_binary_headers_and_xor_probe(tmp_path: Path) -> None:
    (tmp_path / "data.xp3").write_bytes(b"XP3\r\n \n\x1a\x8b\x67\x01" + b"\x00" * 64)
    (tmp_path / "img.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    plain = b'*define\r\ncaption "Demo VN"\r\n; start script\r\ngame\r\n*start\r\nhello world!\r\n' * 3
    (tmp_path / "nscript.dat").write_bytes(bytes(b ^ 0x84 for b in plain))

    res = inspect_binary_headers(tmp_path)
    by_name = {item["file"]: item for item in res["files"]}
    assert by_name["data.xp3"]["signature"] == "KiriKiri XP3 archive"
    assert by_name["img.png"]["signature"] == "PNG image"
    assert by_name["nscript.dat"]["xor_hint"]["suspected_xor_key"] == "0x84"


def test_inspect_pe_imports_on_windows_python() -> None:
    if sys.platform != "win32":
        return
    res = inspect_pe_imports(sys.executable)
    assert res["arch"] in ("x86", "x64", "arm64")
    assert res["dll_count"] >= 1
    assert ".text" in res["sections"]


def test_scan_text_encodings(tmp_path: Path) -> None:
    cp932_file = tmp_path / "script_sjis.bin"
    cp932_file.write_bytes(
        b"\x00\x00"
        + "おはよう、{F0}。今日も早いね。".encode("cp932")
        + b"\x00\x00"
        + "生徒会に行こう。".encode("cp932")
        + b"\x00"
    )
    res_sjis = scan_text_encodings(cp932_file)
    assert res_sjis["recommended_encoding"] == "cp932"
    assert "{F0}" in res_sjis["detected_tag_patterns"].get("curly_tags", [])

    u16_file = tmp_path / "script_u16.bin"
    u16_file.write_bytes(b"\xff\xfe" + "こんにちは[name]さん。".encode("utf-16-le"))
    res_u16 = scan_text_encodings(u16_file)
    assert res_u16["bom"] == "utf-16-le"
    assert res_u16["recommended_encoding"] == "utf-16-le"


def test_rpgmaker_mv_mz_extract_roundtrip_and_inject(tmp_path: Path) -> None:
    src = tmp_path / "game"
    data_dir = src / "data"
    data_dir.mkdir(parents=True)

    map1 = {
        "displayName": "学園前",
        "events": [
            None,
            {
                "id": 1,
                "pages": [
                    {
                        "list": [
                            {"code": 101, "indent": 0, "parameters": ["", 0, 0, 2, "まどか"]},
                            {"code": 401, "indent": 0, "parameters": ["おはよう、\\N[1]！"]},
                            {"code": 102, "indent": 0, "parameters": [["一緒に行く", "あとで行く"], 1]},
                        ]
                    }
                ],
            },
        ],
    }
    actors = [None, {"id": 1, "name": "主人公", "nickname": "", "profile": "高校生"}]
    system = {"gameTitle": "サンプルVN", "terms": {"messages": {"saveMessage": "セーブしますか？"}}}

    (data_dir / "Map001.json").write_text(json.dumps(map1, ensure_ascii=False), encoding="utf-8")
    (data_dir / "Actors.json").write_text(json.dumps(actors, ensure_ascii=False), encoding="utf-8")
    (data_dir / "System.json").write_text(json.dumps(system, ensure_ascii=False), encoding="utf-8")

    adapter = RpgMakerMvMzAdapter()
    doc, report = adapter.extract(src, project_id="rpgm-demo")
    assert report.entry_count == 8
    assert any(e.speaker == "まどか" and e.entry_type == "dialogue" for e in doc.entries)
    assert any(e.entry_type == "choice" and e.original == "一緒に行く" for e in doc.entries)

    rt = run_roundtrip_test(adapter, src)
    assert rt["passed"] is True

    for e in doc.entries:
        if e.original == "おはよう、\\N[1]！":
            e.translation = "¡Buenos días, \\N[1]!"
    out = tmp_path / "out"
    adapter.inject(src, out, doc)
    patched_map = json.loads((out / "data" / "Map001.json").read_text(encoding="utf-8"))
    assert patched_map["events"][1]["pages"][0]["list"][1]["parameters"][0] == "¡Buenos días, \\N[1]!"
    orig_map = json.loads((src / "data" / "Map001.json").read_text(encoding="utf-8"))
    assert orig_map["events"][1]["pages"][0]["list"][1]["parameters"][0] == "おはよう、\\N[1]！"


def test_recipes_and_external_tool_check() -> None:
    tools = check_external_tools()
    assert "vntextpatch" in tools
    assert "garbro" in tools
    rec = get_engine_recipe("kirikiri")
    assert rec["has_recipe"] is True
    assert "garbro" in rec["required_tools_status"]
    unknown = get_engine_recipe("unknown_custom_99")
    assert unknown["has_recipe"] is False


def test_translate_all_batches_api_retries_and_resumes(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    doc = ScriptDocument(
        project_id="demo",
        engine_id="renpy",
        entries=[
            ScriptEntry(id="L1", file="s.rpy", scene="s1", original="おはよう"),
            ScriptEntry(id="L2", file="s.rpy", scene="s2", original="おやすみ"),
        ],
    )
    meta = ProjectMeta(
        project_id="demo",
        title="Demo",
        source_dir=str(tmp_path),
        engine_id="renpy",
        adapter="builtin:renpy",
    )
    glossary = Glossary(project_id="demo")
    plan_batches(doc, meta, glossary, work / "batches", batch_size=1)

    attempts = {"count": 0}

    def fake_api(batch_path, shared_prefix_path, output_path, **kwargs):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("Transient network blip")
        batch = json.loads(Path(batch_path).read_text(encoding="utf-8"))
        out = [{"id": it["id"], "translation": f"TR:{it['original']}", "flag": False} for it in batch["items"]]
        Path(output_path).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        return {"ok": True, "model": "mock", "count": len(out), "usage": {}, "items": out}

    def merge_cb(bid: str, path: str) -> dict:
        items = json.loads(Path(path).read_text(encoding="utf-8"))
        return merge_batch_results(doc, items)

    res = translate_all_batches_via_api(
        work_dir=work,
        merge_callback=merge_cb,
        completed_batches=[],
        max_retries=2,
        retry_backoff_s=0.0,
        translate_fn=fake_api,
    )
    assert res["ok"] is True
    assert res["processed_count"] == 2
    assert attempts["count"] == 3
    assert doc.entries[0].translation == "TR:おはよう"
    assert doc.entries[1].translation == "TR:おやすみ"


def test_patch_payload_xor_diff_bundle(tmp_path: Path) -> None:
    orig = tmp_path / "orig"
    patched = tmp_path / "patched"
    payload = tmp_path / "payload"
    orig.mkdir()
    patched.mkdir()
    (orig / "s.txt").write_bytes(b"original_jp_bytes")
    (patched / "s.txt").write_bytes(b"translated_es_bytes_extra!")
    (patched / "new.dll").write_bytes(b"dll_bytes")

    man = build_patch_manifest(
        project_id="demo",
        target_lang="es-419",
        original_dir=orig,
        patched_dir=patched,
        output_path=tmp_path / "patch_manifest.json",
        title="Demo VN",
        payload_dir=payload,
        use_xor_diff=True,
    )
    assert man["modified_files"][0]["strategy"] == "xor_diff"
    diff_file = payload / man["modified_files"][0]["payload_file"]
    assert diff_file.is_file()
    assert (payload / "patch_manifest.json").is_file()
    assert (payload / "files" / "new.dll").is_file()

    orig_b = (orig / "s.txt").read_bytes()
    diff_b = diff_file.read_bytes()
    common = min(len(orig_b), len(diff_b))
    recovered = bytes(orig_b[i] ^ diff_b[i] for i in range(common)) + diff_b[common:]
    assert recovered == b"translated_es_bytes_extra!"


def test_scaffold_promote_and_clean_git_contribution(tmp_path: Path) -> None:
    (tmp_path / "engines" / "quarantine").mkdir(parents=True)
    (tmp_path / "engines" / "playbooks").mkdir(parents=True)
    reg = tmp_path / "engines" / "registry.json"
    reg.write_text(json.dumps({"schema_version": "1.0.0", "engines": []}), encoding="utf-8")

    subprocess.run(["git", "init", "-b", "main"], cwd=str(tmp_path), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "add", "."], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(tmp_path), check=True, capture_output=True)

    sc = scaffold_engine_adapter(
        engine_id="my_custom_vn",
        engine_name="My Custom VN",
        extensions=[".mcv"],
        encoding="cp932",
        quarantine_dir=tmp_path / "engines" / "quarantine",
        playbooks_dir=tmp_path / "engines" / "playbooks",
    )
    assert Path(sc["adapter_path"]).is_file()
    assert Path(sc["playbook_path"]).is_file()

    not_ready = prepare_engine_contribution("my_custom_vn", repo_dir=tmp_path, create_commit=False)
    assert not_ready["ready"] is False

    promote_quarantined_adapter(
        "my_custom_vn",
        roundtrip_verified=True,
        quarantine_dir=tmp_path / "engines" / "quarantine",
        registry_path=reg,
    )
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "secret.bin").write_bytes(b"do_not_commit")

    res = prepare_engine_contribution("my_custom_vn", repo_dir=tmp_path, create_commit=True)
    assert res["ready"] is True
    assert res["committed"] is True
    assert res["pushed"] is False
    assert res["contribution_mode"] == "community"
    assert res["ask_user_before_push"] is True
    assert res["branch"] == "feat/engine-my_custom_vn"
    assert "engines/playbooks/my_custom_vn.md" in res["committed_files"]
    assert all(not f.startswith("work/") for f in res["committed_files"])


def test_contribution_mode_maintainer_vs_community_auto_mode(tmp_path: Path) -> None:
    # 1. Non-git directory -> local_only
    non_git = tmp_path / "zip_copy"
    non_git.mkdir()
    assert get_contribution_mode(non_git)["mode"] == "local_only"

    # 2. Create bare upstream remote + cloned working repo
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "engines" / "quarantine").mkdir(parents=True)
    (repo / "engines" / "playbooks").mkdir(parents=True)
    reg = repo / "engines" / "registry.json"
    reg.write_text(json.dumps({"schema_version": "1.0.0", "engines": []}), encoding="utf-8")

    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo), check=True)
    subprocess.run(["git", "remote", "add", "origin", "https://github.com/h0idp/vn-forge.git"], cwd=str(repo), check=True)
    subprocess.run(["git", "add", "."], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)

    # Community clone pointing to upstream h0idp/vn-forge
    cmode = get_contribution_mode(repo)
    assert cmode["mode"] == "community"
    assert cmode["origin_is_upstream"] is True
    assert cmode["auto_commit_local"] is True
    assert cmode["auto_push"] is False
    assert cmode["ask_user_before_push"] is True

    scaffold_engine_adapter(
        engine_id="comm_eng",
        engine_name="Community Engine",
        extensions=[".cmn"],
        quarantine_dir=repo / "engines" / "quarantine",
        playbooks_dir=repo / "engines" / "playbooks",
    )
    promote_quarantined_adapter(
        "comm_eng",
        roundtrip_verified=True,
        quarantine_dir=repo / "engines" / "quarantine",
        registry_path=reg,
    )
    comm_res = prepare_engine_contribution("comm_eng", repo_dir=repo, auto_mode=True)
    assert comm_res["committed"] is True
    assert comm_res["pushed"] is False
    assert comm_res["ask_user_before_push"] is True
    assert comm_res["community_pr_prompt"] is not None
    assert any("gh repo fork h0idp/vn-forge" in cmd for cmd in comm_res["next_commands"])

    # 3. Maintainer mode with local bare remote -> auto-commits AND auto-pushes
    subprocess.run(["git", "remote", "set-url", "origin", str(bare)], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "--local", "vnforge.maintainer", "true"], cwd=str(repo), check=True)
    mmode = get_contribution_mode(repo)
    assert mmode["mode"] == "maintainer"
    assert mmode["auto_push"] is True
    assert mmode["ask_user_before_push"] is False

    scaffold_engine_adapter(
        engine_id="maint_eng",
        engine_name="Maintainer Engine",
        extensions=[".mnt"],
        quarantine_dir=repo / "engines" / "quarantine",
        playbooks_dir=repo / "engines" / "playbooks",
    )
    promote_quarantined_adapter(
        "maint_eng",
        roundtrip_verified=True,
        quarantine_dir=repo / "engines" / "quarantine",
        registry_path=reg,
    )
    (repo / "work").mkdir(exist_ok=True)
    (repo / "work" / "game_dump.xp3").write_bytes(b"secret")

    maint_res = prepare_engine_contribution("maint_eng", repo_dir=repo, auto_mode=True)
    assert maint_res["committed"] is True
    assert maint_res["pushed"] is True
    assert maint_res["ask_user_before_push"] is False
    assert all(not f.startswith("work/") for f in maint_res["committed_files"])
    heads = subprocess.run(
        ["git", "--git-dir", str(bare), "branch", "--list", "feat/engine-maint_eng"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "feat/engine-maint_eng" in heads


def test_patcher_helpers_title_version_and_icon_detection(tmp_path: Path) -> None:
    assert sanitize_exe_stem("Subarashiki Hibi: ~Furenzoku Sonzai~") == "Subarashiki-Hibi-~Furenzoku-Sonzai~"
    assert sanitize_exe_stem("   ") == "vn-forge"
    assert normalize_win_version("2.1") == "2.1.0.0"
    assert normalize_win_version("1.2.3.4.5") == "1.2.3.4"

    game_dir = tmp_path / "vn_game"
    (game_dir / "nested").mkdir(parents=True)
    (game_dir / "nested" / "sub.ico").write_bytes(b"\x00\x00\x01\x00")
    assert find_game_icon(game_dir).name == "sub.ico"

    (game_dir / "icon.ico").write_bytes(b"\x00\x00\x01\x00")
    assert find_game_icon(game_dir).name == "icon.ico"
