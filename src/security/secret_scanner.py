"""Analyseur statique autonome de secrets pour le dépôt et la CI (Étape 19).

Détecte sans dépendance externe :
- les fichiers secrets suivis par erreur (`.env`, clés privées `.pem`/`.key`/`.p12`) ;
- les en-têtes de clés privées RSA/EC/OpenSSH/PGP ;
- les jetons API/Cloud (GitHub PAT, AWS AKIA, Google AIza, Slack, clés sk-) ;
- les URI PostgreSQL / MongoDB contenant un mot de passe en clair ;
- les assignations littérales de mots de passe ou jetons codés en dur.
Les extraits rapportés sont systématiquement masqués (`***REDACTED***`).
"""

from __future__ import annotations

import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from src.security.schemas import SecretFinding, SecretScanReport

_SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "data",
        "logs",
        ".agents",
    }
)

_BINARY_SUFFIXES: frozenset[str] = frozenset(
    {
        ".parquet",
        ".duckdb",
        ".wal",
        ".db",
        ".sqlite",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".ico",
        ".pdf",
        ".jar",
        ".whl",
        ".gz",
        ".zip",
        ".tar",
        ".pyc",
        ".so",
    }
)

_FORBIDDEN_FILENAMES: frozenset[str] = frozenset(
    {
        ".env",
        ".env.local",
        ".env.production",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
    }
)
_FORBIDDEN_KEY_SUFFIXES: frozenset[str] = frozenset({".pem", ".key", ".p12", ".pfx"})

_REGEX_RULES: tuple[tuple[str, str, str, re.Pattern[str]], ...] = (
    (
        "SEC-KEY-001",
        "CRITICAL",
        "Clé privée cryptographique détectée dans le code source",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    ),
    (
        "SEC-TOK-001",
        "HIGH",
        "Jeton personnel GitHub (ghp_ / github_pat_) détecté",
        re.compile(r"\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b"),
    ),
    (
        "SEC-TOK-002",
        "HIGH",
        "Clé d'accès AWS (AKIA) détectée",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    ),
    (
        "SEC-TOK-003",
        "HIGH",
        "Clé API externe (sk- / AIza / xox-) détectée",
        re.compile(
            r"\b(?:sk-[A-Za-z0-9]{28,}|AIza[0-9A-Za-z_-]{35}|xox[baprs]-[A-Za-z0-9-]{20,})\b"
        ),
    ),
    (
        "SEC-URI-001",
        "HIGH",
        "Mot de passe intégré en clair dans une URI PostgreSQL ou MongoDB",
        re.compile(r"(?i)(?:postgres(?:ql)?|mongodb(?:\+srv)?)://[^:\s/'\"]+:[^@\s/${'\"]{4,}@"),
    ),
)

_CRED_ASSIGNMENT_RE: re.Pattern[str] = re.compile(
    r"""(?i)\b(password|passwd|secret|api_key|auth_token|private_key)\b\s*[:=]\s*["']([^"'$\n]{8,})["']"""
)

_ALLOWED_PLACEHOLDER_PREFIXES: tuple[str, ...] = (
    "CHANGE_ME_DEV_ONLY_",
    "dev_insecure_salt_replace_in_production",
    "<CHANGE_ME",
    "YOUR_",
    "example_",
)

_BENIGN_VALUES_LOWER: frozenset[str] = frozenset(
    {
        "password",
        "secret",
        "auth_token",
        "api_key",
        "private_key",
        "***redacted***",
        "[redacted]",
        "redacted",
        "sha512",
        "hmac-sha256",
        "pseudonymization_salt",
        "postgres_password",
        "openhim_root_password",
        "openhim_client_password",
        "hapi_fhir_auth_token",
    }
)


def _redact_line(line: str, secret_fragment: str) -> str:
    """Masque le fragment sensible dans la ligne rapportée."""
    cleaned = line.strip()
    if secret_fragment:
        cleaned = cleaned.replace(secret_fragment, "***REDACTED***")
    return cleaned[:140]


def _collect_candidate_files(target_path: Path, use_git_ls_files: bool) -> list[Path]:
    root = Path(target_path).resolve()
    if root.is_file():
        return [root]

    if use_git_ls_files and (root / ".git").exists():
        proc = subprocess.run(
            ["git", "ls-files"],
            cwd=str(root),
            check=False,
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            return [
                root / rel
                for rel in proc.stdout.splitlines()
                if rel.strip() and (root / rel).is_file()
            ]

    files: list[Path] = []
    for item in sorted(root.rglob("*")):
        if not item.is_file():
            continue
        rel_parts = set(item.relative_to(root).parts[:-1])
        if rel_parts & _SKIP_DIRS:
            continue
        files.append(item)
    return files


def scan_repository_secrets(
    target_path: Path = Path("."),
    *,
    use_git_ls_files: bool = True,
    include_tests: bool = False,
    output_json_path: Path | None = None,
) -> SecretScanReport:
    """Exécute l'analyse statique de secrets sur `target_path`."""
    root = Path(target_path).resolve()
    candidates = _collect_candidate_files(root, use_git_ls_files=use_git_ls_files)
    findings: list[SecretFinding] = []
    scanned_count = 0

    for fpath in candidates:
        try:
            rel_str = str(fpath.relative_to(root)) if root.is_dir() else fpath.name
        except ValueError:
            rel_str = str(fpath)

        rel_norm = rel_str.replace("\\", "/")
        if not include_tests and (rel_norm.startswith("tests/") or "/tests/" in rel_norm):
            continue

        # 1. Vérification des noms de fichiers secrets interdits dans le dépôt
        fname = fpath.name
        if fname in _FORBIDDEN_FILENAMES or (
            fpath.suffix.lower() in _FORBIDDEN_KEY_SUFFIXES and fname != ".env.example"
        ):
            findings.append(
                SecretFinding(
                    file_path=rel_norm,
                    line_number=1,
                    rule_id="SEC-FILE-001",
                    severity="CRITICAL",
                    description=f"Fichier sensible interdit suivi dans le dépôt : `{fname}`",
                    redacted_snippet=f"FILE:{fname} (***REDACTED***)",
                )
            )
            scanned_count += 1
            continue

        if fpath.suffix.lower() in _BINARY_SUFFIXES:
            continue

        try:
            text = fpath.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        scanned_count += 1
        is_env_example = fname == ".env.example"
        is_doc_file = rel_norm.startswith("docs/") or rel_norm.endswith(".md")

        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue

            # 2. Règles d'expressions régulières haute confiance (clés privées, tokens, URI)
            matched_high_conf = False
            for rule_id, severity, desc, pattern in _REGEX_RULES:
                m = pattern.search(line)
                if m is not None:
                    # Ignorer la règle elle-même dans .gitleaks.toml ou secret_scanner.py
                    if fname in {".gitleaks.toml", "secret_scanner.py"} and (
                        "re.compile" in line or "regex =" in line or "-----BEGIN (" in line
                    ):
                        continue
                    findings.append(
                        SecretFinding(
                            file_path=rel_norm,
                            line_number=lineno,
                            rule_id=rule_id,
                            severity=severity,
                            description=desc,
                            redacted_snippet=_redact_line(line, m.group(0)),
                        )
                    )
                    matched_high_conf = True
                    break

            if matched_high_conf or is_env_example or is_doc_file:
                continue

            if stripped.startswith("#") or stripped.startswith("//"):
                continue

            # 3. Assignations littérales suspectes de mots de passe / secrets en code ou config
            cm = _CRED_ASSIGNMENT_RE.search(line)
            if cm is not None:
                val = cm.group(2).strip()
                if val.lower() in _BENIGN_VALUES_LOWER:
                    continue
                if any(val.startswith(pref) for pref in _ALLOWED_PLACEHOLDER_PREFIXES):
                    continue
                if val.startswith("${") or val.startswith("os.environ") or "getenv" in line:
                    continue
                findings.append(
                    SecretFinding(
                        file_path=rel_norm,
                        line_number=lineno,
                        rule_id="SEC-CRED-001",
                        severity="HIGH",
                        description=f"Secret ou mot de passe littéral assigné à `{cm.group(1)}`",
                        redacted_snippet=_redact_line(line, val),
                    )
                )

    report = SecretScanReport(
        scanned_at=datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        target_path="." if root == Path.cwd().resolve() else str(root),
        files_scanned=scanned_count,
        findings_count=len(findings),
        passed=len(findings) == 0,
        findings=findings,
    )

    if output_json_path is not None:
        out_p = Path(output_json_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(
            json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    return report
