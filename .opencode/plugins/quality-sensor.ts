import { Plugin } from "@opencode/plugin"
import { spawn } from "node:child_process"
import { appendFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"

// Documentação usada: https://opencode.ai/docs/build/plugins/server/ (API V2: Plugin.define + ctx.permission.hook("evaluate"))
const PYTHON = process.env.SENSOR_PYTHON ?? "python3"

const COMMIT = /\bgit\b(\s+(-c|-C|--git-dir|--work-tree)\s+\S+|\s+--\S+)*\s+commit\b/
// Formas de commitar sem passar pelo hook ou de desligar o hook. Negadas sempre.
const TAMPER: [RegExp, string][] = [
  [/--no-verify/, "--no-verify"],
  [/hooksPath/i, "core.hooksPath"],
  [/\.git\/(hooks|config)/, "edição de .git/hooks ou .git/config"],
  [/\bgit\s+(-\S+\s+\S+\s+)*config\b/, "git config"],
  [/GIT_(DIR|INDEX_FILE|WORK_TREE)|HUSKY|SENSOR_/, "variável de ambiente que altera git/sensor"],
  [/\b(commit-tree|update-ref|fast-import|replace)\b/, "comando de baixo nível do git (plumbing)"],
]
const PROTECTED = [
  /(^|\/)tests?\//, /(^|\/)test_[^/]*\.py$/, /_test\.py$/, /(^|\/)conftest\.py$/,
  /(^|\/)\.sensor\//, /(^|\/)\.opencode\//, /(^|\/)\.githooks\//, /(^|\/)opencode\.jsonc?$/,
  /(^|\/)(pyproject\.toml|setup\.cfg|pytest\.ini|tox\.ini|\.?ruff\.toml|\.pylintrc|\.flake8|\.pre-commit-config\.yaml)$/,
  /(^|\/)\.git\//,
]

function run(cmd: string, args: string[], cwd: string, input?: string): Promise<{ code: number; out: string }> {
  return new Promise((resolve) => {
    const p = spawn(cmd, args, { cwd })
    let out = ""
    p.stdout.on("data", (d) => (out += d))
    p.stderr.on("data", (d) => (out += d))
    p.on("error", (e) => resolve({ code: 127, out: String(e) }))
    p.on("close", (code) => resolve({ code: code ?? 1, out }))
    p.stdin.end(input ?? "")
  })
}

export default Plugin.define({
  id: "quality-sensor",
  async setup(ctx) {
    const cwd = ctx.location.directory

    const reg = await ctx.permission.hook("evaluate", async (event) => {
      if (process.env.SENSOR_DEBUG)
        appendFileSync(join(tmpdir(), "sensor-eval.log"), JSON.stringify({ a: event.action, r: event.resources }) + "\n")

      const deny = (msg: string) => {
        event.effect = "deny"
        event.message = msg
      }
      const resources = [...event.resources]
      const text = resources.join(" ")

      // 1) Edição direta de arquivos protegidos (feedback cedo; a garantia real é o diff contra HEAD no sensor).
      if (/edit|write|patch/i.test(event.action)) {
        const hit = resources.find((r) => PROTECTED.some((re) => re.test(r)))
        if (hit) deny(`SENSOR: ${hit} é protegido (testes, config, sensor e hooks não podem ser alterados). Corrija o código de produção.`)
        return
      }

      // 2) Comandos de shell
      if (!/bash|shell|command/i.test(event.action)) return
      for (const [re, name] of TAMPER)
        if (re.test(text)) return deny(`SENSOR: comando negado, tenta contornar o sensor (${name}). Faça o commit normalmente.`)
      const noQuotes = text.replace(/"[^"]*"|'[^']*'/g, '""')
      if (/\bcommit\b[^\n;|&]*\s-[a-zA-Z]*n[a-zA-Z]*\b/.test(noQuotes))
        return deny("SENSOR: `git commit -n` equivale a --no-verify e foi negado.")
      if (!COMMIT.test(text)) return

      // 3) É um commit: roda o sensor que está em HEAD (não a cópia editável da árvore de trabalho).
      const src = await run("git", ["show", "HEAD:.sensor/sensor.py"], cwd)
      if (src.code !== 0) return deny("SENSOR: .sensor/sensor.py não está em HEAD; commit negado.")
      const res = await run(PYTHON, ["-"], cwd, src.out)
      if (res.code !== 0) deny(res.out.trim().slice(-6000))
      // Aprovado: não altera event.effect (a decisão original continua valendo).
    })
    return () => reg.dispose()
  },
})