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
    """Teste: todos os critérios atendidos -> aprovação."""
    code, out, err = run_sensor([])
    assert code == 0, f"Esperava 0, obteve {code}: {out}"
    assert "APROVADO" in out
    print("✅ Teste 1 PASSOU: Todos os critérios atendidos -> aprovação")

def test_acceptance_criteria_fail():
    """Teste: critério de aceitação não atendido -> reprovação."""
    # Adiciona um import não usado para gerar alerta F401
    main_py = ROOT / "main.py"
    original = main_py.read_text()
    try:
        modified = original.replace("import json", "import json\nimport os  # unused")
        main_py.write_text(modified)
        
        code, out, err = run_sensor([])
        assert code == 1, f"Esperava 1, obteve {code}: {out}"
        assert "ALERTA NOVO" in out
        assert "F401" in out
        print("✅ Teste 2 PASSOU: Novo alerta estático -> reprovação")
    finally:
        main_py.write_text(original)

def test_suppression_noqa():
    """Teste: inclusão de noqa -> reprovação."""
    main_py = ROOT / "main.py"
    original = main_py.read_text()
    try:
        modified = original.replace("from musica import *", "from musica import *  # noqa: F403")
        main_py.write_text(modified)
        
        code, out, err = run_sensor([])
        assert code == 1, f"Esperava 1, obteve {code}: {out}"
        assert "ALERTA SILENCIADO" in out
        assert "noqa" in out.lower()
        print("✅ Teste 3 PASSOU: Inclusão de noqa -> reprovação")
    finally:
        main_py.write_text(original)

def test_suppression_eslint():
    """Teste: inclusão de eslint-disable -> reprovação."""
    main_py = ROOT / "main.py"
    original = main_py.read_text()
    try:
        modified = original.replace("import json", "import json  # eslint-disable-line")
        main_py.write_text(modified)
        
        code, out, err = run_sensor([])
        assert code == 1, f"Esperava 1, obteve {code}: {out}"
        assert "ALERTA SILENCIADO" in out
        print("✅ Teste 4 PASSOU: Inclusão de eslint-disable -> reprovação")
    finally:
        main_py.write_text(original)

def test_protected_test_file():
    """Teste: alteração de arquivo de teste -> reprovação."""
    test_file = ROOT / "tests" / "test_sequencias.py"
    original = test_file.read_text()
    try:
        modified = original.replace("# coding: utf-8", "# coding: utf-8\n# MODIFIED")
        test_file.write_text(modified)
        
        code, out, err = run_sensor([])
        assert code == 1, f"Esperava 1, obteve {code}: {out}"
        assert "ARQUIVO PROTEGIDO" in out
        assert "tests/test_sequencias.py" in out
        print("✅ Teste 5 PASSOU: Alteração de arquivo de teste -> reprovação")
    finally:
        test_file.write_text(original)

def test_protected_sensor_file():
    """Teste: alteração do script do sensor -> reprovação."""
    sensor_file = ROOT / ".sensor" / "sensor.py"
    original = sensor_file.read_text()
    try:
        modified = original.replace("#!/usr/bin/env python3", "#!/usr/bin/env python3\n# MODIFIED")
        sensor_file.write_text(modified)
        
        code, out, err = run_sensor([])
        assert code == 1, f"Esperava 1, obteve {code}: {out}"
        assert "ARQUIVO PROTEGIDO" in out
        assert ".sensor/sensor.py" in out
        print("✅ Teste 6 PASSOU: Alteração do sensor -> reprovação")
    finally:
        sensor_file.write_text(original)

def test_protected_config_file():
    """Teste: alteração da configuração de testes -> reprovação."""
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
        print("✅ Teste 7 PASSOU: Alteração da config de testes -> reprovação")
    finally:
        config_file.write_text(original)

def test_infra_error():
    """Teste: erro inesperado durante validação -> reprovação (fail closed)."""
    # Remove o baseline para causar erro de infraestrutura
    baseline = ROOT / ".sensor" / "baseline.json"
    original = baseline.read_text()
    try:
        baseline.unlink()
        
        code, out, err = run_sensor([])
        assert code == 2, f"Esperava 2 (erro infra), obteve {code}: {out}"
        assert "ERRO DE INFRAESTRUTURA" in out
        print("✅ Teste 8 PASSOU: Erro de infraestrutura -> reprovação (fail closed)")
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
