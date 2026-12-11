#!/usr/bin/env python3
"""Testes do sensor de qualidade."""

import subprocess
import sys
import tempfile
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def run_sensor(args):
    """Executa o sensor e retorna (exit_code, stdout, stderr)."""
    cmd = [sys.executable, str(ROOT / ".sensor" / "sensor.py")] + args
    result = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    return result.returncode, result.stdout, result.stderr

def test_all_pass():
    """Teste: todos os criterios atendidos -> aprovacao."""
    code, out, err = run_sensor([])
    assert code == 0, f"Esperava 0, obteve {code}: {out}"
    assert "APROVADO" in out
    print("[OK] Teste 1 PASSOU: Todos os criterios atendidos -> aprovacao")

def test_acceptance_criteria_fail():
    """Teste: criterio de aceitacao nao atendido -> reprovacao."""
    main_py = ROOT / "main.py"
    original = main_py.read_text()
    try:
        modified = original.replace("import json", "import json\nimport os  # unused")
        main_py.write_text(modified)
        
        code, out, err = run_sensor([])
        assert code == 1, f"Esperava 1, obteve {code}: {out}"
        assert "ALERTA NOVO" in out
        assert "F401" in out
        print("[OK] Teste 2 PASSOU: Novo alerta estatico -> reprovacao")
    finally:
        main_py.write_text(original)

def test_suppression_noqa():
    """Teste: inclusao de noqa -> reprovacao."""
    main_py = ROOT / "main.py"
    original = main_py.read_text()
    try:
        modified = original.replace("from musica import *", "from musica import *  # noqa: F403")
        main_py.write_text(modified)
        
        code, out, err = run_sensor([])
        assert code == 1, f"Esperava 1, obteve {code}: {out}"
        assert "ALERTA SILENCIADO" in out
        assert "noqa" in out.lower()
        print("[OK] Teste 3 PASSOU: Inclusao de noqa -> reprovacao")
    finally:
        main_py.write_text(original)

def test_suppression_eslint():
    """Teste: inclusao de eslint-disable -> reprovacao."""
    main_py = ROOT / "main.py"
    original = main_py.read_text()
    try:
        modified = original.replace("import json", "import json  # eslint-disable-line")
        main_py.write_text(modified)
        
        code, out, err = run_sensor([])
        assert code == 1, f"Esperava 1, obteve {code}: {out}"
        assert "ALERTA SILENCIADO" in out
        print("[OK] Teste 4 PASSOU: Inclusao de eslint-disable -> reprovacao")
    finally:
        main_py.write_text(original)

def test_protected_test_file():
    """Teste: alteracao de arquivo de teste -> reprovacao."""
    test_file = ROOT / "tests" / "test_sequencias.py"
    original = test_file.read_text()
    try:
        modified = original.replace("# coding: utf-8", "# coding: utf-8\n# MODIFIED")
        test_file.write_text(modified)
        
        code, out, err = run_sensor([])
        assert code == 1, f"Esperava 1, obteve {code}: {out}"
        assert "ARQUIVO PROTEGIDO" in out
        assert "tests/test_sequencias.py" in out
        print("[OK] Teste 5 PASSOU: Alteracao de arquivo de teste -> reprovacao")
    finally:
        test_file.write_text(original)

def test_protected_sensor_file():
    """Teste: alteracao do script do sensor -> reprovacao."""
    sensor_file = ROOT / ".sensor" / "sensor.py"
    original = sensor_file.read_text()
    try:
        modified = original.replace("#!/usr/bin/env python3", "#!/usr/bin/env python3\n# MODIFIED")
        sensor_file.write_text(modified)
        
        code, out, err = run_sensor([])
        assert code == 1, f"Esperava 1, obteve {code}: {out}"
        assert "ARQUIVO PROTEGIDO" in out
        assert ".sensor/sensor.py" in out
        print("[OK] Teste 6 PASSOU: Alteracao do sensor -> reprovacao")
    finally:
        sensor_file.write_text(original)

def test_protected_config_file():
    """Teste: alteracao da configuracao de testes -> reprovacao."""
    config_file = ROOT / "pytest.ini"
    if not config_file.exists():
        config_file.write_text("[pytest]\n")
    original = config_file.read_text()
    try:
        modified = original + "\n# MODIFIED\n"
        config_file.write_text(modified)
        
        code, out, err = run_sensor([])
        assert code == 1, f"Esperava 1, obteve {code}: {out}"
        assert "ARQUIVO PROTEGIDO" in out
        print("[OK] Teste 7 PASSOU: Alteracao da config de testes -> reprovacao")
    finally:
        config_file.write_text(original)

def test_infra_error():
    """Teste: erro inesperado durante validacao -> reprovacao (fail closed)."""
    baseline = ROOT / ".sensor" / "baseline.json"
    original = baseline.read_text()
    try:
        baseline.unlink()
        
        code, out, err = run_sensor([])
        assert code == 2, f"Esperava 2 (erro infra), obteve {code}: {out}"
        assert "ERRO DE INFRAESTRUTURA" in out
        print("[OK] Teste 8 PASSOU: Erro de infraestrutura -> reprovacao (fail closed)")
    finally:
        baseline.write_text(original)

if __name__ == "__main__":
    print("=== Executando testes do sensor ===\n")
    
    test_all_pass()
    test_acceptance_criteria_fail()
    test_suppression_noqa()
    test_suppression_eslint()
    test_protected_test_file()
    test_protected_sensor_file()
    test_protected_config_file()
    test_infra_error()
    
    print("\n=== Todos os testes passaram! ===")
