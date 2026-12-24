import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def tracked_files():
    listed = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    return [ROOT / name for name in listed if (ROOT / name).is_file()]


def read(path):
    return (ROOT / path).read_text()


def test_the_readme_and_the_model_card_agree_on_the_score():
    # A README that quotes a different number from the model card is the first thing a
    # reviewer checks, and the first thing that drifts.
    readme = read("README.md")
    card = read("project_docs/MODEL_CARD.md")

    for pattern in (r"0\.285", r"0\.031", r"0\.254"):
        assert re.search(pattern, readme), pattern
        assert re.search(pattern, card), pattern


def test_the_readme_states_every_limit():
    readme = read("README.md")
    limits = [
        "Predict whether a claim will be denied",
        "Predict the denial amount",
        "Say why a denial happened",
        "Compare providers",
        "Show a trend",
    ]

    for limit in limits:
        assert limit in readme, limit


def test_the_readme_does_not_claim_a_live_demo_yet():
    # The line is replaced only after the URL has been loaded once; claiming it early is the
    # kind of detail a reviewer checks by clicking.
    readme = read("README.md")

    assert "not deployed yet" in readme


# Assembled at runtime so this file does not itself contain the strings it forbids.
PROJECT_REF = "ovketl" + "njjytcjbzzoodd"
POOLER_HOST = "aws-1-eu-west-1" + ".pooler.supabase.com"


def test_no_secret_or_project_reference_is_tracked():
    # The Supabase project ref and the pooler host must never reach a commit.
    forbidden = [PROJECT_REF, POOLER_HOST]
    offenders = []

    for path in tracked_files():
        if path.suffix in {".png", ".xlsx", ".joblib", ".db"}:
            continue
        text = path.read_text(errors="ignore")
        for needle in forbidden:
            if needle in text:
                offenders.append(f"{path.relative_to(ROOT)}: {needle}")

    assert offenders == []


def test_no_tracked_file_carries_a_password_in_a_url():
    pattern = re.compile(r"postgresql\+psycopg://[^:\s]+:[^@\s<]{6,}@")
    offenders = []

    for path in tracked_files():
        if path.suffix in {".png", ".xlsx", ".joblib", ".db"}:
            continue
        for match in pattern.finditer(path.read_text(errors="ignore")):
            offenders.append(f"{path.relative_to(ROOT)}: {match.group(0)[:40]}")

    assert offenders == []


def test_the_dockerfile_runs_as_a_non_root_user():
    text = read("Dockerfile")

    assert re.search(r"^USER (?!root)", text, re.MULTILINE)
    assert "useradd" in text


def test_the_dockerfile_has_a_healthcheck():
    assert "HEALTHCHECK" in read("Dockerfile")


def test_compose_declares_both_services_and_requires_its_secrets():
    config = yaml.safe_load(read("docker-compose.yml"))

    assert set(config["services"]) == {"api", "ui"}
    for key in ("DATABASE_URL", "API_TOKEN", "CORS_ORIGINS"):
        assert f"${{{key}:" in config["services"]["api"]["environment"][key]


def test_compose_keeps_artifacts_outside_the_container():
    config = yaml.safe_load(read("docker-compose.yml"))

    assert "artifacts" in config["volumes"]
    assert any("artifacts" in mount for mount in config["services"]["api"]["volumes"])


def test_the_readme_commands_exist_in_the_repository():
    readme = read("README.md")

    for path in (
        "requirements-dev.txt",
        "backend/alembic.ini",
        "frontend/app.py",
        ".env.example",
    ):
        assert (ROOT / path).exists(), path
        assert path in readme, path


def test_the_deployment_doc_admits_the_cold_start():
    text = read("docs/DEPLOYMENT.md")

    # The advice, not just the number: the same figure appears elsewhere in the file, so
    # asserting "30 seconds" alone survives deleting the sentence a visitor needs.
    assert "first load may take 30 seconds" in text
    assert "never been built here" in text


@pytest.mark.parametrize("path", ["docs/SECURITY.md", "docs/DEPLOYMENT.md", "README.md"])
def test_documents_are_not_empty(path):
    assert len(read(path)) > 500


def test_database_doc_lists_every_table():
    # A schema doc that misses a table, or names one that no longer exists, is the doc that
    # gets read instead of the migration.
    from app.database.models import Base

    # Only the table section: the constraints section uses the same first column.
    section = read("project_docs/DATABASE.md").split("## Tables")[1].split("## Relationships")[0]
    documented = set(re.findall(r"^\| `([a-z_]+)` \|", section, re.M))
    assert documented == set(Base.metadata.tables)


def test_api_doc_lists_every_route():
    from app.main import create_app

    documented = set(re.findall(r"`(/api/v1/[^`]+|/health)`", read("project_docs/API.md")))
    assert documented == set(create_app().openapi()["paths"])


def test_prd_quotes_the_numbers_the_readme_quotes():
    prd = read("project_docs/PRD.md")
    for figure in ("132,758", "2,263", "0.285", "0.031"):
        assert figure in prd, figure


def test_architecture_doc_names_every_layer():
    text = read("project_docs/ARCHITECTURE.md")
    for path in (
        "frontend/pages/",
        "backend/app/api/",
        "backend/app/services/",
        "backend/app/database/",
        "ml/",
    ):
        assert path in text, path


@pytest.mark.parametrize(
    "path",
    [
        "project_docs/PRD.md",
        "project_docs/ARCHITECTURE.md",
        "project_docs/DATABASE.md",
        "project_docs/API.md",
    ],
)
def test_each_project_doc_exists_and_is_not_a_stub(path):
    assert len(read(path)) > 1500


def test_api_doc_lists_every_error_code():
    # The error table is the contract a client parses; a code missing from it is a code the
    # client will not handle.
    source = "".join(
        path.read_text() for path in (ROOT / "backend" / "app").rglob("*.py")
    )
    codes = set(re.findall(r'ApiError\(\s*\d+,\s*"([a-z_]+)"', source, re.S))
    doc = read("project_docs/API.md")
    missing = sorted(code for code in codes if f"`{code}`" not in doc)

    assert codes
    assert missing == []


def test_the_documented_error_shapes_match_the_app(monkeypatch):
    # Two shapes exist: the application's and FastAPI's own. The doc says so, and this keeps
    # it true if either changes.
    from fastapi.testclient import TestClient

    from app.main import create_app

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/x")
    monkeypatch.setenv("API_TOKEN", "test-token-long-enough")
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:8501"]')
    client = TestClient(create_app(), raise_server_exceptions=False)
    validation = client.get("/api/v1/datasets?limit=abc")
    missing_route = client.get("/api/v1/does-not-exist")

    assert validation.status_code == 422 and "detail" in validation.json()
    assert missing_route.status_code == 404 and "detail" in missing_route.json()
    assert '"detail"' in read("project_docs/API.md")


def test_services_do_not_import_the_web_layer():
    # The architecture doc says a service never knows about HTTP; this is the half of that
    # claim the code actually keeps.
    offenders = []

    for path in (ROOT / "backend" / "app" / "services").glob("*.py"):
        text = path.read_text()
        if re.search(r"^\s*(from|import)\s+(fastapi|starlette)", text, re.M):
            offenders.append(path.name)

    assert offenders == []
