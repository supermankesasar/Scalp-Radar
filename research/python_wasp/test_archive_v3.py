import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from .archive_v3 import pack,digest,cleanup,source_folder,read_files,verify,git,stage_parts

ID="v3-20261202T000000_000000Z"

class ArchiveTest(unittest.TestCase):
    def test_git_tree_preserves_windows_journal_bytes(self):
        journal = b'{"cycle":1}\r\n{"cycle":2}\r\n'
        parts = pack(ID, {"status": "FINISHED"}, {"cycles.jsonl": journal})
        prefix = f"runs/{ID}/"
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "repo"
            git(d, "init", str(repo))
            git(repo, "config", "core.autocrlf", "true")
            git(repo, "config", "core.safecrlf", "false")
            scratch = Path(d) / "chunk"
            scratch.write_bytes(journal)
            filtered = git(repo, "hash-object", "-w", str(scratch)).decode().strip()
            self.assertEqual(git(repo, "cat-file", "blob", filtered), journal.replace(b"\r\n", b"\n"))

            stage_parts(repo, scratch, prefix, parts)
            tree = git(repo, "write-tree").decode().strip()
            with patch("research.python_wasp.archive_v3.remote_bytes",
                       side_effect=lambda path, ref: git(repo, "show", f"{ref}:{path}")):
                verify(prefix, tree, parts)

    def test_exact_parts(self):
        data=b"x"*800000
        files={"summary.json":data}
        parts=pack(ID,{"status":"FINISHED"},files)
        manifest=json.loads(parts["manifest.json"])
        entry=manifest["files"]["summary.json"]
        self.assertEqual(entry["sha256"],digest(data))
        self.assertEqual(b"".join(parts[p["path"]] for p in entry["parts"]),data)
        self.assertEqual(len(entry["parts"]),3)
    def test_remote_mismatch(self):
        with patch("research.python_wasp.archive_v3.remote_bytes",return_value=b"wrong"):
            with self.assertRaises(RuntimeError):verify("runs/test/","abc",{"x":b"right"})
    def test_cleanup_guard(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/ID;p.mkdir()
            (p/"summary.json").write_bytes(b"changed")
            with self.assertRaises(RuntimeError):cleanup(p,{"summary.json":b"original"})
            self.assertTrue((p/"summary.json").exists())
            cleanup(p,{"summary.json":b"changed"})
            self.assertFalse(p.exists())
    def test_terminal_and_allowlist(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/ID;p.mkdir()
            (p/"summary.json").write_text('{"schema":"hybrid-v3-status","status":"RUNNING"}')
            with self.assertRaises(ValueError):read_files(source_folder(d,ID))
            (p/"unrelated.db").touch()
            with self.assertRaises(ValueError):source_folder(d,ID)
