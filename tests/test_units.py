import os
import re


def sections(text):
    """The printed units by name, split at their `# ---- NAME` lines."""
    parts = re.split(r"^# ---- (\S+)\n", text, flags=re.MULTILINE)
    assert parts[0] == ""
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def test_units_name_the_absolute_tray_and_the_hardening_keys(tray, tmp_path, env):
    """tray unit prints tray.service, tray-purge.service and tray-purge.timer
    running tray by its absolute path, quoted and escaped for systemd, with
    the hardening and restart keys; the purge runs daily and catches up.
    Rejects a unit that depends on PATH or loses its hardening."""
    bin_dir = tmp_path / "my bin%$"
    bin_dir.mkdir()
    program = bin_dir / "tray"
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    units = sections(tray("unit").stdout)
    assert list(units) == ["tray.service", "tray-purge.service", "tray-purge.timer"]
    quoted = '"' + str(program).replace("%", "%%").replace("$", "$$") + '"'
    service = units["tray.service"].splitlines()
    for line in (
        f"ExecStart={quoted} serve",
        "Restart=on-failure",
        "UMask=0077",
        "NoNewPrivileges=yes",
        "KillMode=mixed",
        "WantedBy=default.target",
    ):
        assert line in service
    purge = units["tray-purge.service"].splitlines()
    for line in (f"ExecStart={quoted} purge", "Type=oneshot", "UMask=0077"):
        assert line in purge
    timer = units["tray-purge.timer"].splitlines()
    assert "OnCalendar=daily" in timer and "Persistent=true" in timer

    config = tmp_path / "tray.toml"
    config.write_text("")
    named = sections(
        tray("--config", str(config), "unit", "--executable", "/x/tray").stdout
    )
    assert f'ExecStart="/x/tray" --config "{config}" serve' in named["tray.service"]


def test_unit_write_writes_the_three_files(tray, tmp_path):
    """--write DIR writes each unit as its own file, the same text as printed,
    and prints the paths. Rejects a --write that prints instead."""
    printed = sections(tray("unit", "--executable", "/opt/tray/bin/tray").stdout)
    target = tmp_path / "units"
    result = tray("unit", "--executable", "/opt/tray/bin/tray", "--write", str(target))
    assert result.stdout.splitlines() == [str(target / name) for name in printed]
    assert {path.name: path.read_text() for path in target.iterdir()} == printed


def test_unit_refuses_control_characters(tray):
    """A path with a newline cannot be written into a unit. Rejects injected
    unit lines."""
    result = tray(
        "unit", "--executable", "/opt/tray\nExecStartPre=/bin/false", check=False
    )
    assert result.returncode == 1 and "control characters" in result.stderr


def test_checkout_units_run_the_development_copy_beside_stable(tray, tmp_path):
    """tray unit --checkout DIR prints tray-dev.service, tray-dev-purge.service
    and tray-dev-purge.timer running DIR's own environment with the given
    configuration and the same hardening, while tray unit without it still
    prints the stable units unchanged. Rejects a development unit that runs
    the installed tool, shares the stable unit's name or configuration, or
    loses its hardening, and a --checkout that changes the stable units."""
    checkout = tmp_path / "check out"
    (checkout / "src" / "tray").mkdir(parents=True)
    (checkout / "src" / "tray" / "cli.py").write_text("")
    config = tmp_path / "dev.toml"
    config.write_text('listen = "127.0.0.1:8741"\ninstance_label = "dev"\n')

    stable = sections(tray("unit", "--executable", "/x/tray").stdout)
    dev = sections(
        tray("--config", str(config), "unit", "--checkout", str(checkout)).stdout
    )
    assert list(dev) == [
        "tray-dev.service",
        "tray-dev-purge.service",
        "tray-dev-purge.timer",
    ]
    command = f'"{checkout}/.venv/bin/tray" --config "{config}"'
    for name, stable_name in zip(dev, stable, strict=True):
        assert dev[name] == stable[stable_name].replace('"/x/tray"', command)
    assert f"ExecStart={command} serve" in dev["tray-dev.service"].splitlines()
    assert f"ExecStart={command} purge" in dev["tray-dev-purge.service"].splitlines()
    assert 'ExecStart="/x/tray" serve' in stable["tray.service"].splitlines()

    alone = tray("unit", "--checkout", str(checkout), check=False)
    assert alone.returncode == 1 and "configuration of its own" in alone.stderr
    elsewhere = tray(
        "--config", str(config), "unit", "--checkout", str(tmp_path), check=False
    )
    assert elsewhere.returncode == 1 and "not a tray checkout" in elsewhere.stderr
