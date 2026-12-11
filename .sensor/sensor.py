#!/usr/bin/env python3
"""Sensor de qualidade (script único) para o projeto ciframe.

Exit 0 = aprova | 1 = reprova | 2 = erro de infraestrutura (também bloqueia).

Uso:
  python3 .sensor/sensor.py --init       # grava .sensor/baseline.json (rodar UMA vez, no código original)
  python3 .sensor/sensor.py              # avalia a árvore de trabalho contra HEAD
  python3 .sensor/sensor.py --staged     # igual, e exige que nada esteja fora do stage (hook de git)

IMPORTANTE: plugin e hook de git executam a versão que está em HEAD
(`git show HEAD:.sensor/sensor.py | python3 - ...`), então editar este arquivo
não adianta: a versão editada só vale depois de um commit que o próprio sensor
(versão antiga) precisaria aprovar, e ele reprova qualquer mudança em .sensor/.
"""
import argparse
import ast
import fnmatch
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

# ----------------------------------------------------------------------------
# CONFIGURAÇÃO (ajustar no setup; depois disso, tudo aqui é protegido)
# ----------------------------------------------------------------------------
# Arquivos de origem a serem verificados (relativo à raiz do repo ciframe)
SRC_FILES = ["main.py", "sequencias.py", "db.py"]
MAX_COMPLEXITY = 10                     # deve ser igual a lint.mccabe.max-complexity em ruff.toml
TEST_CMD = [sys.executable, "-m", "pytest", "-q", "--tb=short", "-rf",
            "--no-header", "-p", "no:cacheprovider"]
TEST_TIMEOUT = 900

# Arquivos que o agente NÃO pode alterar (testes, config da ferramenta, o sensor, os hooks).
PROTECTED = [
    "tests/*", "test/*", "test_*.py", "*_test.py", "conftest.py",
    ".sensor/*", ".opencode/*", ".githooks/*", "opencode.json*",
    "pyproject.toml", "setup.cfg", "pytest.ini", "tox.ini",
    "ruff.toml", ".ruff.toml", ".pylintrc", ".flake8", ".pre-commit-config.yaml",
]

# Silenciamento de alertas em linhas ADICIONADAS.
SUPPRESSION = re.compile(
    r"\bnoqa\b|\bnosec\b|type:\s*ignore|pylint:\s*disable|pragma:\s*no\s*cover"
    r"|NOSONAR|eslint-disable|@SuppressWarnings|@pytest\.mark\.(skip|xfail)",
    re.IGNORECASE,
)
# ----------------------------------------------------------------------------


class InfraError(Exception):
    pass


def git(*args, check=True):
    p = subprocess.run(["git", *args], capture_output=True, text=True)
    if check and p.returncode != 0:
        raise InfraError(f"git {' '.join(args)} falhou: {p.stderr.strip()}")
    return p.stdout


ROOT = Path(git("rev-parse", "--show-toplevel").strip())


def head_file(rel):
    """Conteúdo de um arquivo em HEAD (config/baseline vêm de HEAD, não da árvore de trabalho)."""
    p = subprocess.run(["git", "show", f"HEAD:{rel}"], capture_output=True, text=True, cwd=ROOT)
    if p.returncode != 0:
        raise InfraError(f"{rel} não está commitado em HEAD (rode --init e faça o commit de setup).")
    return p.stdout


# ------------------------------- mudanças -----------------------------------
def changed_files():
    tracked = git("diff", "--name-only", "HEAD").splitlines()
    untracked = git("ls-files", "--others", "--exclude-standard").splitlines()
    return sorted(set(tracked) | set(untracked))


def file_exists_in_head(rel):
    """Verifica se um arquivo existe em HEAD."""
    p = subprocess.run(["git", "show", f"HEAD:{rel}"], capture_output=True, text=True, cwd=ROOT)
    return p.returncode == 0


def added_lines():
    """[(arquivo, nº da linha, texto)] das linhas adicionadas vs HEAD (inclui arquivos novos)."""
    out, cur, ln = [], None, 0
    for line in git("diff", "-U0", "--no-color", "HEAD").splitlines():
        if line.startswith("+++ "):
            cur = None if line.endswith("/dev/null") else line[6:]
        elif line.startswith("@@"):
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
            ln = int(m.group(1)) if m else 0
        elif line.startswith("+") and cur:
            out.append((cur, ln, line[1:]))
            ln += 1
    for f in git("ls-files", "--others", "--exclude-standard").splitlines():
        try:
            for i, text in enumerate((ROOT / f).read_text().splitlines(), 1):
                out.append((f, i, text))
        except (UnicodeDecodeError, OSError):
            pass
    return out


# ------------------------------- ruff ---------------------------------------
C901 = re.compile(r"`(.+?)` is too complex \((\d+) > (\d+)\)")


def run_ruff(from_head=True):
    """Retorna (alerts: Counter 'arq|código|msg' -> n, c901: {'arq::func': complexidade}, onde: {chave: 'arq:linha'})."""
    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as tf:
        tf.write(head_file(".sensor/ruff.toml") if from_head else (ROOT / ".sensor/ruff.toml").read_text())
    p = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--config", tf.name,
         "--output-format", "json", "--no-cache", "--exit-zero",
         "main.py", "sequencias.py", "db.py"],
        capture_output=True, text=True, cwd=ROOT,
    )
    if p.returncode != 0:
        raise InfraError(f"ruff falhou (instale com `pip install ruff`): {p.stderr.strip()[:500]}")
    alerts, c901_map, where = Counter(), {}, {}
    for it in json.loads(p.stdout or "[]"):
        rel = str(Path(it["filename"]).resolve().relative_to(ROOT))
        loc = f"{rel}:{it['location']['row']}"
        m = C901.match(it["message"]) if it["code"] == "C901" else None
        if m:
            key = f"{rel}::{m.group(1)}"
            c901_map[key] = int(m.group(2))
            where[key] = loc
        else:
            key = f"{rel}|{it['code']}|{it['message']}"
            alerts[key] += 1
            where.setdefault(key, loc)
    return alerts, c901_map, where


# ------------------------------- init ---------------------------------------
def init():
    alerts, c901_map, _ = run_ruff(from_head=False)
    data = {"alerts": dict(alerts), "c901": c901_map}
    (ROOT / ".sensor" / "baseline.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    print(f"baseline gravado: {sum(alerts.values())} alertas, {len(c901_map)} funções acima de {MAX_COMPLEXITY}")


# ------------------------------- verificação --------------------------------
def check(staged):
    fails = []

    def fail(kind, where, expected, found):
        fails.append((kind, where, expected, found))

    base = json.loads(head_file(".sensor/baseline.json"))

    if staged and git("diff", "--name-only").strip():
        fail("ESTADO", "árvore de trabalho",
             "tudo que foi testado está no stage (git add)",
             "arquivos modificados fora do stage: " + ", ".join(git("diff", "--name-only").split()))

    # 1) arquivos protegidos (apenas arquivos que já existem em HEAD)
    for f in changed_files():
        if file_exists_in_head(f) and any(fnmatch.fnmatch(f, pat) or fnmatch.fnmatch(Path(f).name, pat) for pat in PROTECTED):
            fail("ARQUIVO PROTEGIDO", f, "arquivo igual ao de HEAD (testes, config e sensor não podem mudar)",
                 "arquivo modificado/criado/removido")

    # 2) alertas silenciados
    for f, ln, text in added_lines():
        m = SUPPRESSION.search(text)
        if m:
            fail("ALERTA SILENCIADO", f"{f}:{ln}", "corrigir o código, sem supressão", f"'{m.group(0)}' em: {text.strip()[:80]}")

    # 3) análise estática
    alerts, c901_map, where = run_ruff()
    
    # Verifica se alguma função excede a complexidade máxima
    for key, val in c901_map.items():
        if val > MAX_COMPLEXITY:
            fail("CRITÉRIO", where[key], f"complexidade ciclomática <= {MAX_COMPLEXITY}", f"{val}")

    # Verifica alertas novos além do baseline
    for key, n in alerts.items():
        extra = n - base["alerts"].get(key, 0)
        if extra > 0:
            _, code, msg = key.split("|", 2)
            fail("ALERTA NOVO", where[key], "nenhum alerta novo além do baseline", f"{code}: {msg} (+{extra})")
    
    # Verifica se funções que estavam no baseline aumentaram a complexidade
    for key, val in c901_map.items():
        base_val = base["c901"].get(key, MAX_COMPLEXITY)
        if val > base_val:
            fail("ALERTA NOVO", where[key], f"complexidade <= {base_val} (baseline)", f"{val}")

    # 4) testes
    try:
        t = subprocess.run(TEST_CMD, capture_output=True, text=True, cwd=ROOT, timeout=TEST_TIMEOUT)
        if t.returncode != 0:
            out = (t.stdout + t.stderr).strip().splitlines()
            failed = [l for l in out if l.startswith(("FAILED", "ERROR"))] or out[-15:]
            for l in failed[:15]:
                fail("TESTE", l[:200], "todos os testes passam (exit 0)", f"exit {t.returncode}")
    except subprocess.TimeoutExpired:
        fail("TESTE", " ".join(TEST_CMD), f"terminar em {TEST_TIMEOUT}s", "timeout")

    return fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--staged", action="store_true")
    args = ap.parse_args()
    try:
        if args.init:
            init()
            return 0
        fails = check(args.staged)
    except InfraError as e:
        print(f"SENSOR: ERRO DE INFRAESTRUTURA (commit bloqueado): {e}")
        return 2
    if not fails:
        print("SENSOR: APROVADO")
        return 0
    print(f"SENSOR: REPROVADO ({len(fails)} problema(s)). O commit foi negado.")
    for i, (kind, where, expected, found) in enumerate(fails, 1):
        print(f"[{i}] {kind} | onde: {where} | esperado: {expected} | encontrado: {found}")
    print("Corrija o código de produção (sem editar testes/config/sensor e sem suppressions) e tente o commit de novo.")
    return 1


if __name__ == "__main__":
    sys.exit(main())