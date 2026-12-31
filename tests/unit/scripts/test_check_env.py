"""check_env prints names only: a value must never reach stdout, stderr or the report."""

from pathlib import Path

from scripts import check_env
from scripts.check_env import env_file_names, project_ref_report, report

MARKER = "placeholder-marker"


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


def test_values_never_appear(tmp_path, capsys, monkeypatch):
    path = write(
        tmp_path, f"DB__DSN=postgresql://u:{MARKER}@h:5432/db\nSUPABASE_SECRET_KEY={MARKER}\n"
    )
    out = report(path, environ={})
    assert MARKER not in out
    assert check_env.main(["--env-file", str(path)]) == 0
    captured = capsys.readouterr()
    assert MARKER not in captured.out + captured.err


def test_invalid_values_report_the_name_only(tmp_path):
    path = write(tmp_path, f"API__CORS_ORIGINS=[not-json-{MARKER}\nENV=bogus-{MARKER}\n")
    out = report(path, environ={})
    assert MARKER not in out
    assert "ENV" in out.split("INVALID:")[1].splitlines()[0]


def test_missing_required_names_are_listed(tmp_path):
    out = report(write(tmp_path, "ENV=dev\n"), environ={})
    assert "REQUIRED, MISSING: " in out
    for name in ("DB__DSN", "REDIS__URL", "SUPABASE_SECRET_KEY", "AUTH__SUPABASE_URL"):
        assert name in out.split("REQUIRED, MISSING:")[1].splitlines()[0]


def test_a_name_in_the_process_environment_counts_as_present(tmp_path):
    out = report(write(tmp_path, "ENV=dev\n"), environ={"REDIS__URL": MARKER})
    assert "REDIS__URL" not in out.split("REQUIRED, MISSING:")[1].splitlines()[0]
    assert MARKER not in out


def test_obsolete_names_are_listed(tmp_path):
    out = report(
        write(tmp_path, "AZURE_OPENAI_KEY=x\nLLM__OPENAI__API_KEY=x\nDB__DSN=x\n"), environ={}
    )
    obsolete = out.split("UNKNOWN/OBSOLETE:")[1].splitlines()[0]
    assert "AZURE_OPENAI_KEY" in obsolete
    assert "LLM__OPENAI__API_KEY" not in obsolete  # an adapter's own name is known


def test_parser_handles_export_quotes_comments(tmp_path):
    path = write(tmp_path, "# DB__DSN=commented\nexport REDIS__URL='x'\n\n  ENV = dev\n")
    assert env_file_names(path) == {"REDIS__URL", "ENV"}


def test_show_project_ref_prints_no_secret(tmp_path):
    path = write(
        tmp_path,
        "AUTH__SUPABASE_URL=https://gtjxwtrjcslpilrufyzv.supabase.co\n"
        f"DB__DSN=postgresql://app_backend.gtjxwtrjcslpilrufyzv:{MARKER}@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres\n",
    )
    out = project_ref_report(path, environ={})
    assert out == (
        "supabase_url_ref=gtjxwtrjcslpilrufyzv  "
        "db_dsn_host=aws-0-ap-southeast-1.pooler.supabase.com  db_dsn_user_role=app_backend"
    )
    assert MARKER not in out


def test_show_project_ref_says_unknown_when_missing(tmp_path):
    assert "supabase_url_ref=unknown" in project_ref_report(
        write(tmp_path, "ENV=dev\n"), environ={}
    )


def test_env_example_has_only_known_names_and_no_azure():
    example = Path(__file__).resolve().parents[3] / ".env.example"
    text = example.read_text(encoding="utf-8")
    names = {
        m.group(1).upper()
        for line in text.splitlines()
        if (m := check_env._LINE.match(line.lstrip("# ")))
    }
    unknown = sorted(
        n for n in names if n not in check_env.known_names() and not n.startswith("VITE_")
    )
    assert unknown == []
    assert "AZURE" not in text.upper()
    assert not set(check_env.RUNTIME_NEEDED) - names


def test_strict_fails_on_an_unsafe_deployment_and_prints_names_only(tmp_path, capsys, monkeypatch):
    for name in ("ENV", "DB__DSN", "REDIS__URL", "API__CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    path = write(
        tmp_path,
        f"ENV=prod\nAPI__CORS_ORIGINS=https://{MARKER}.example\nREDIS__URL=redis://{MARKER}\n",
    )
    assert check_env.main(["--env-file", str(path), "--strict"]) == 1
    out = capsys.readouterr().out
    assert "DB__DSN" in out
    assert MARKER not in out


def test_strict_passes_for_local_development(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("ENV", raising=False)
    assert check_env.main(["--env-file", str(write(tmp_path, "ENV=dev\n")), "--strict"]) == 0
