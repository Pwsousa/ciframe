# Sensor de Qualidade de Código - ciframe

## Visão Geral

Este sensor implementa um gate de qualidade automatizado que bloqueia commits que violem critérios de qualidade estabelecidos. Ele funciona tanto dentro do OpenCode (via plugin) quanto fora dele (via hook Git nativo).

## Arquitetura

```
┌─────────────────────────────────────────────────────────────┐
│                    Sensor Central (.sensor/sensor.py)       │
│  - Verifica testes (pytest)                                 │
│  - Verifica análise estática (ruff)                         │
│  - Detecta supressão de alertas (noqa, eslint-disable, etc)│
│  - Protege arquivos críticos (testes, config, sensor)       │
│  - Compara com baseline em HEAD                             │
└─────────────────────────────────────────────────────────────┘
                              │
              ┌───────────────┴───────────────┐
              ▼                               ▼
    ┌─────────────────────┐         ┌─────────────────────┐
    │ Plugin OpenCode     │         │ Hook Git (pre-commit)│
    │ (.opencode/plugins/ │         │ (.githooks/pre-commit)│
    │  quality-sensor.ts) │         │                     │
    │                     │         │                     │
    │ - Hook 'evaluate'   │         │ - Executa sensor    │
    │ - Bloqueia commit   │         │   via: git show     │
    │   via ctx.permission│         │   HEAD:.sensor/     │
    │ - Detecta bypass    │         │   sensor.py | python│
    │   (--no-verify, etc)│         │   - --staged        │
    └─────────────────────┘         └─────────────────────┘
```

## Componentes

### 1. Sensor Central (`.sensor/sensor.py`)

Script Python único que executa todas as validações:

- **Exit codes**: `0` = aprova, `1` = reprova, `2` = erro de infraestrutura (fail closed)
- **Modos**: `--init` (cria baseline), padrão (check working tree), `--staged` (check staged + exige working tree limpa)

**Verificações implementadas:**

1. **Arquivos protegidos** - Impede modificação de:
   - Testes (`tests/*`, `test_*.py`, `*_test.py`, `conftest.py`)
   - Configurações (`pytest.ini`, `ruff.toml`, `pyproject.toml`, etc.)
   - Sensor e hooks (`.sensor/*`, `.opencode/*`, `.githooks/*`)
   - Apenas arquivos que já existem em HEAD são protegidos

2. **Supressão de alertas** - Detecta em linhas ADICIONADAS:
   - `# noqa`, `# nosec`, `# type: ignore`
   - `# pylint: disable`, `# pragma: no cover`
   - `/* eslint-disable */`, `// eslint-disable`
   - `@SuppressWarnings`, `@pytest.mark.skip/xfail`

3. **Análise estática (ruff)** - Compara com baseline:
   - Novos alertas além do baseline
   - Aumento de complexidade ciclomática (C901) além do baseline
   - Funções excedendo `max-complexity = 10`

4. **Testes automatizados** - Executa `pytest -q`:
   - Falha se qualquer teste falhar
   - Timeout de 900s

### 2. Plugin OpenCode (`.opencode/plugins/quality-sensor.ts`)

Intercepta tentativas de commit via hook `evaluate` da API V2 do OpenCode v2.2.5:

- Bloqueia edição direta de arquivos protegidos (feedback imediato)
- Detecta tentativas de bypass em comandos shell:
  - `--no-verify`, `-n`
  - `core.hooksPath`
  - Edição de `.git/hooks` ou `.git/config`
  - `git config`
  - Variáveis de ambiente (`GIT_DIR`, `HUSKY`, `SENSOR_`)
  - Comandos de plumbing (`commit-tree`, `update-ref`, etc.)
- Executa sensor da versão em HEAD (não da working tree)
- Retorna mensagem de erro via `ctx.session.prompt`

### 3. Hook Git (`.githooks/pre-commit`)

Proteção fora do OpenCode:

```bash
#!/bin/sh
git show HEAD:.sensor/sensor.py | python - --staged
```

- Executa sensor da versão em HEAD
- Usa `--staged` para exigir working tree limpa
- Instalação: `git config core.hooksPath .githooks`

### 4. Baseline (`.sensor/baseline.json`)

Registra estado inicial para comparação:

```json
{
  "alerts": { "arquivo|código|mensagem": count },
  "c901": { "arquivo::função": complexidade }
}
```

Criado com: `python .sensor/sensor.py --init` (uma vez, no código original)

## Critérios de Reprovação

| Critério | Detecção | Mensagem |
|----------|----------|----------|
| Arquivo protegido modificado | `git diff HEAD` + patterns | `ARQUIVO PROTEGIDO` |
| Supressão de alerta | Regex em linhas adicionadas | `ALERTA SILENCIADO` |
| Novo alerta ruff | Diff contra baseline | `ALERTA NOVO` |
| Complexidade aumentada | Diff contra baseline | `ALERTA NOVO` / `CRITÉRIO` |
| Teste falhando | `pytest` exit code != 0 | `TESTE` |
| Erro de infraestrutura | Exceção não tratada | `ERRO DE INFRAESTRUTURA` (exit 2) |

## Instalação e Uso

### Setup Inicial (uma vez por clone)

```bash
cd ciframe
git config core.hooksPath .githooks
python .sensor/sensor.py --init
git add .sensor/sensor.py .sensor/ruff.toml .sensor/baseline.json .githooks/pre-commit .opencode/plugins/quality-sensor.ts pytest.ini
git commit -m "chore: setup quality sensor"
```

### Uso Diário

```bash
# Commit normal (hook roda automaticamente)
git add .
git commit -m "minha mudança"

# Verificação manual
python .sensor/sensor.py          # working tree vs HEAD
python .sensor/sensor.py --staged # staged vs HEAD + working tree limpa
```

### No OpenCode

O plugin carrega automaticamente. Qualquer tentativa de commit via OpenCode passará pelo sensor.

## Testes do Sensor

```bash
cd ciframe
python .sensor/test_sensor.py
```

Cenários testados:
- ✅ Todos os critérios atendidos → aprovação
- ✅ Novo alerta estático → reprovação
- ✅ Inclusão de `noqa` → reprovação
- ✅ Inclusão de `eslint-disable` → reprovação
- ✅ Alteração de arquivo de teste → reprovação
- ✅ Alteração do sensor → reprovação
- ✅ Alteração de config de testes → reprovação
- ✅ Remoção de baseline.json → reprovação (arquivo protegido)

## Limitações de Segurança

### 1. `git commit --no-verify` (Bypass do Hook Local)
- **Problema**: Hook `pre-commit` é client-side e pode ser ignorado com `--no-verify`
- **Mitigação**: Plugin OpenCode intercepta o comando ANTES de executar e detecta `--no-verify`
- **Limitação residual**: Fora do OpenCode (terminal direto), o bypass funciona

### 2. Hooks Podem Ser Desabilitados
- **Problema**: `git config core.hooksPath ""` ou remoção do hook
- **Mitigação**: Sensor protege `.githooks/*` e `.git/config` contra modificação
- **Limitação residual**: Usuário com acesso direto ao `.git` pode contornar

### 3. Baseline Não Versionado
- **Problema**: Se baseline não estiver em HEAD, sensor falha (fail closed)
- **Mitigação**: Baseline é commitado e protegido

### 4. Defesa em Profundidade Recomendada
Para proteção completa em ambiente de equipe, configure **server-side hook** (pre-receive) no servidor Git:

```bash
# No servidor Git (bare repository)
cat > hooks/pre-receive << 'EOF'
#!/bin/sh
while read oldrev newrev refname; do
  # Exporta arquivos do commit para temp dir
  git archive $newrev | tar -x -C /tmp/sensor-check
  cd /tmp/sensor-check
  python .sensor/sensor.py
  if [ $? -ne 0 ]; then
    echo "REJECTED: Quality sensor failed"
    exit 1
  fi
done
EOF
chmod +x hooks/pre-receive
```

Isso garante validação obrigatória no push, impossível de contornar localmente.

## Versões

- **OpenCode**: v2.2.5 (API V2: `Plugin.define` + `ctx.permission.hook("evaluate")`)
- **Python**: 3.10+
- **Ruff**: Para análise estática
- **Pytest**: Para testes

## Arquivos do Sensor

```
ciframe/
├── .sensor/
│   ├── sensor.py          # Script central (protegido)
│   ├── ruff.toml          # Config ruff (protegido, lido de HEAD)
│   ├── baseline.json      # Baseline de alertas (protegido)
│   ├── test_sensor.py     # Testes do sensor
│   └── README.md          # Esta documentação
├── .opencode/
│   └── plugins/
│       └── quality-sensor.ts  # Plugin OpenCode (protegido)
├── .githooks/
│   └── pre-commit         # Hook Git (protegido)
├── pytest.ini             # Config pytest (protegido)
├── ruff.toml              # Config ruff (protegido)
└── tests/                 # Testes do projeto (protegidos)
```