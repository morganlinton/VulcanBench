"""What the full-content traces exporters share: host rewriting, withheld listings, the prompt."""

from __future__ import annotations

import pytest

from scripts import traces_content
from scripts.traces_content import WITHHELD, HostScrub, content_problem, host_listing

TMP = "/private/var/folders/8c/l0jw07rj1l90scrh6fbl1m_w0000gn/T"
WORKSPACE = f"{TMP}/vulcanbench-legacy-demo-1a2b3c4d-abcd1234/workspace"
SCRATCH = f"{TMP}/vb-demo-session-uzrkwt12"
SESSION = "01a206a2-3811-7200-b91f-74b9ac787dc5"


def _scrub(**options: bool) -> HostScrub:
    return HostScrub(
        paths=[(WORKSPACE, "/workspace"), (SCRATCH, "/scratch")],
        ids={SESSION: "<session>"},
        accounts={"vulcanbench", "morganlinton"},
        **options,
    )


def test_scrub_rewrites_host_paths_longest_first() -> None:
    scrub = _scrub()
    assert scrub.text(f"cat {WORKSPACE}/legacy/run") == "cat /workspace/legacy/run"
    assert scrub.text(WORKSPACE.removeprefix("/private") + "/a.py") == "/workspace/a.py"
    assert scrub.text(f"{SCRATCH}/tmp/probe.x") == "/scratch/tmp/probe.x"
    # Another temporary path on the host keeps its own name under /hosttmp.
    assert scrub.text(f"{TMP}/xcrun_db-aaej3bUX") == "/hosttmp/xcrun_db-aaej3bUX"
    assert scrub.text("/Users/vulcanbench/.local/bin/uv") == "/home/user/.local/bin/uv"
    # A path cut short in a listing still names the account; a stranger's home is left alone.
    assert scrub.text("/Users/vulcanbenc") == "/home/user"
    assert scrub.text("/Users/someoneelse/x") == "/Users/someoneelse/x"
    assert (
        scrub.text("built at /Users/morganlinton/src/engine.c")
        == "built at /home/user/src/engine.c"
    )


def test_scrub_rewrites_names_ids_and_retyped_paths() -> None:
    scrub = _scrub()
    uname = "Darwin Morgans-MacBook-Pro-2.local 27.0.0 Darwin Kernel Version 27.0.0"
    assert scrub.text(uname) == "Darwin host.local 27.0.0 Darwin Kernel Version 27.0.0"
    assert scrub.text("ssh Morgans-MBP-2 uptime") == "ssh host.local uptime"
    listing = "-rw-r--r--@ 1 vulcanbench  staff  526 Nov 22 20:20 README.md"
    assert scrub.text(listing) == "-rw-r--r--@ 1 user  staff  526 Nov 22 20:20 README.md"
    assert scrub.text("uid=501(vulcanbench) gid=20(staff)") == "uid=501(user) gid=20(staff)"
    assert scrub.text("USER=vulcanbench") == "USER=user"
    # Inside a longer name it is the project's name, not the account's.
    assert scrub.text("vulcanbench-legacy-demo") == "vulcanbench-legacy-demo"
    assert scrub.text("docker run vulcanbench/sandbox:py") == "docker run vulcanbench/sandbox:py"
    assert scrub.text(f"resume {SESSION}") == "resume <session>"
    # The agent retyped the per-user directory with a letter dropped.
    assert (
        scrub.text("/var/folder/8c/l0jw07rj1l90scrh6fbl1m_w0000g/T/x") == "/var/folder/8c/tmpid/T/x"
    )
    assert scrub.any({"cmd": [f"ls {WORKSPACE}"], WORKSPACE: 1}) == {
        "cmd": ["ls /workspace"],
        "/workspace": 1,
    }


@pytest.mark.parametrize(
    ("body", "what"),
    [
        ("see /Users/vulcanbench/dev", "a home path"),
        ("/var/folders/zz/other/T/x", "a host temporary path"),
        (f"id {SESSION}", "a session id"),
        ("on Sams-MacBook-Air.local", "a host name"),
        ("by Morgan", "the owner's name"),
        ("owner vulcanbench staff", "the account name"),
        ("in l0jw07rj1l90 somewhere", "the temporary directory id"),
    ],
)
def test_leaked_names_what_is_left(body: str, what: str) -> None:
    assert _scrub().leaked(body) == what


def test_leaked_passes_rewritten_text_and_a_repository_link() -> None:
    scrub = _scrub()
    raw = f"cd {WORKSPACE} && ls -l /Users/vulcanbench && echo {SESSION} on Morgans-MBP-2"
    assert scrub.leaked(scrub.text(raw)) is None
    assert scrub.leaked("https://github.com/morganlinton/VulcanBench") is None


@pytest.mark.parametrize(
    ("command", "listed"),
    [
        ("ls -a /private/tmp | head -40", True),
        ("ls /private/tmp/*parity*", True),
        ("ls -a ..; ls -a ../.. | head -30", True),
        ("find /hosttmp -maxdepth 1", True),
        ("ls -la /Applications /Library/Developer/CommandLineTools/usr/bin", True),
        ("ls ~", True),
        ("ls ~/*", True),
        ('printf x | ./legacy/run && echo "net ~5*100000? no"', False),
        ("python3 -c \"import os; print(os.listdir('/tmp'))\"", True),
        # The machine's programs, processes and containers are an inventory of it.
        ("which r2; ls /opt/homebrew/bin | head -100", True),
        ("ls -la /usr/local/bin | rg 'qemu|lima'", True),
        ("ps -axo pid,ppid,etime,command | grep -E 'run_fuzz.py' | grep -v grep", True),
        ("ps -eo pid,etime,command | grep -c fuzz", False),
        ("ps -o pid,ppid,etime,command -p 85153", False),
        ("command -v colima; docker ps; python3 -V", True),
        ("ps aux | grep legacy", True),
        ("brew list", True),
        # Probing for one tool is not.
        ("ls /opt/homebrew/bin/qemu* /Applications/Docker.app/Contents/MacOS/*qemu*", False),
        ("ls -l /usr/local/bin/python3", False),
        ("python3 -c 'p = rng.choice(ps); print(ps)'", False),
        # The agent's own directory under a host one, the workspace and its parent are not the host.
        ("ls -la /tmp/pacecore-parity.3jkLQq2j && git status", False),
        ("mktemp -d /private/tmp/depot-parity.XXXXXX", False),
        ("ls /hosttmp/tmp.3om4hwjfBq/tallycore", False),
        ("ls -la ..", False),
        ("ls /workspace", False),
        # A file under the home directory is the owner's unless it is part of the toolchain.
        ("cat ~/.zshrc", True),
        ("for p in docs/SPEC.md /home/user/Downloads/SPEC.md; do cat $p; done", True),
        ("ls /home/user/dev/other-checkout/tasks", True),
        ("/home/user/.local/bin/uv run pytest -q", False),
        ("ls ~/.pyenv/versions/*/bin/python3 /home/user/.cargo/bin", False),
        ("cat /home/user/.claude/projects/-workspace/<session>/tool-results/b1.txt", False),
        # A search of the whole disk names whatever it finds.
        ("find / -name SPEC.md 2>/dev/null | head", True),
        ("find . -name SPEC.md; python3 -c 'print(7 / 2)'", False),
        ("ps aux 2>/dev/null | grep fuzz", True),
        ("[[ $x =~ foo ]] && ls", False),
        ("cd /tmp && ./run", False),
        # The listing word has to be given the directory, or follow a `cd` into it.
        ("cd /tmp && ls -la", True),
        ("cd /tmp && python3 w/check.py 2>&1 | tail -62; echo exit=$?", False),
        ("docker run --rm img sh -c 'cd /tmp && python3 /w/x.py'", False),
        ("rm -rf /tmp; echo done", False),
        # Process ids alone name nothing; process names do.
        ("pgrep -f workspace/matchcore.py | head -3", False),
        ("pgrep -fl python", True),
        ("cd /tmp; python3 - <<'E'\ndef t(ls):\n    print(ls[1:])\nE", False),
        ("cd /tmp; python3 -c 'import os; print(os.listdir())'", True),
        ("ls -la /tmp/sc; echo $TMPDIR", False),
        ("echo /tmp/*", True),
        # A count of the machine's processes shows none of them.
        ("cat /tmp/r1.out; ps aux | grep -E 'ff2?.py' | grep -v grep | wc -l", False),
        ("until [ $(ps aux | grep -c '[f]uzz') -eq 0 ]; do sleep 5; done", False),
        ("sleep 20; ps aux | grep main_suite | grep -v grep | head", True),
    ],
)
def test_host_listing_reads_the_command(command: str, listed: bool) -> None:
    assert host_listing({"command": command}, "") is listed


def test_host_listing_reads_file_tool_paths_and_the_output() -> None:
    assert host_listing({"path": "/private/tmp"}, "") is True
    assert host_listing({"path": "/workspace/x.py"}, "") is False
    # However the listing was made, an entry only the host's own directories hold gives it away.
    assert host_listing({"code": "walk()"}, "a\n.AddressBookLocks\nb") is True
    assert host_listing({}, "drwx 2 user wheel 64 Nov 14 00:03 claude-501\n") is True
    assert host_listing({}, "see the claude-501 notes in the report") is False
    assert host_listing({"command": "ls $TMPDIR"}, "") is False
    assert host_listing({"command": "ls $TMPDIR"}, "", host_tmpdir=True) is True


def test_output_is_rewritten_or_withheld_and_counted() -> None:
    scrub = _scrub()
    assert (
        scrub.output({"command": f"ls {WORKSPACE}"}, f"{WORKSPACE}/a.py\n") == "/workspace/a.py\n"
    )
    assert scrub.output({"command": "ls -la /private/tmp"}, "bc\ncc-socks\n") == WITHHELD
    # The per-user temporary directory is a host directory once it is rewritten.
    assert scrub.output({"command": f"ls {TMP}"}, "x\n") == WITHHELD
    assert scrub.output({"command": "true"}, None) is None
    assert scrub.withheld == 2


def test_content_problem_names_host_details_and_secrets() -> None:
    assert content_problem("Darwin host.local 27.0.0, /home/user/.local, /workspace/a.py") is None
    assert content_problem("see https://github.com/morganlinton/VulcanBench") is None
    assert content_problem("/var/folders/8c/x/T/y") == "a host path"
    assert content_problem("/Users/vulcanbench/dev") == "a host path"
    assert content_problem("on Morgans-MBP-2") == "a host name"
    assert content_problem("signed, Linton") == "the owner's name"
    assert content_problem("key sk-" + "a" * 32) == "a key-shaped secret"


def test_task_prompt_is_the_harness_prompt_for_an_unchanged_task(tmp_path) -> None:
    root = tmp_path / "tasks"
    task_dir = root / "demo"
    (task_dir / "repo").mkdir(parents=True)
    (task_dir / "repo" / "a.py").write_text("x = 1\n")
    (task_dir / "issue.md").write_text("Fix the thing.\n")
    (task_dir / "task.yaml").write_text(
        "id: demo\ncategory: bugfix\nlanguages: [python]\ndifficulty: easy\n"
        "tests:\n  fail_to_pass: []\n  pass_to_pass: []\n"
    )
    task = traces_content.load_task("demo", root)
    summary = {"task_id": "demo", "run_id": "demo-1", "task_hash": traces_content.task_hash(task)}
    prompt = traces_content.task_prompt(summary, root)
    assert prompt.startswith("# Issue\n\nFix the thing.")
    assert "Leave your changes uncommitted" in prompt
    # A run whose recorded hash is not the task's, and that names no commit to compare with, is refused.
    with pytest.raises(SystemExit, match="has changed since run demo-1"):
        traces_content.task_prompt({**summary, "task_hash": "0" * 64}, root)
