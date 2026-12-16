#!/usr/bin/env node
/**
 * Pre-push / CI quality gate for the whole monorepo.
 *
 *   node scripts/precheck.mjs          full gate: lint, types, tests, production build
 *   node scripts/precheck.mjs --fast   quick gate for pre-commit: lint + types only
 *
 * Tools are invoked directly (no shell), so it behaves the same on Windows, macOS and Linux,
 * including when the checkout path contains characters such as "&" or spaces.
 */
import { spawnSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const backend = join(root, 'backend')
const frontend = join(root, 'frontend')
const fast = process.argv.includes('--fast')

function pythonBin() {
  const venv = process.platform === 'win32' ? ['Scripts', 'python.exe'] : ['bin', 'python']
  for (const dir of [root, backend]) {
    const p = join(dir, '.venv', ...venv)
    if (existsSync(p)) return p
  }
  return process.platform === 'win32' ? 'python' : 'python3'
}

/** Resolves an installed package's executable from its package.json "bin" field. */
function nodeTool(pkg, binName = pkg) {
  const dir = join(frontend, 'node_modules', pkg)
  const { bin } = JSON.parse(readFileSync(join(dir, 'package.json'), 'utf8'))
  return join(dir, typeof bin === 'string' ? bin : bin[binName])
}

const steps = []
const py = pythonBin()
steps.push({ name: 'backend  · ruff lint', cmd: py, args: ['-m', 'ruff', 'check', '.'], cwd: backend })
if (!fast) steps.push({ name: 'backend  · pytest', cmd: py, args: ['-m', 'pytest', '-q'], cwd: backend })

if (existsSync(join(frontend, 'node_modules'))) {
  steps.push({ name: 'frontend · oxlint', cmd: process.execPath, args: [nodeTool('oxlint'), '--deny-warnings'], cwd: frontend })
  steps.push({ name: 'frontend · tsc', cmd: process.execPath, args: [nodeTool('typescript', 'tsc'), '-b'], cwd: frontend })
  if (!fast) {
    steps.push({ name: 'frontend · vitest', cmd: process.execPath, args: [nodeTool('vitest'), 'run'], cwd: frontend })
    steps.push({ name: 'frontend · vite build', cmd: process.execPath, args: [nodeTool('vite'), 'build'], cwd: frontend })
  }
} else {
  console.error('✖ frontend/node_modules is missing. Run "npm ci" in frontend/ first.')
  process.exit(1)
}

const failed = []
for (const s of steps) {
  console.log(`\n▶ ${s.name}`)
  const r = spawnSync(s.cmd, s.args, { cwd: s.cwd, stdio: 'inherit' })
  if (r.error) console.error(`  could not start: ${r.error.message}`)
  if (r.status !== 0) failed.push(s.name)
}

console.log('\n' + '─'.repeat(48))
if (failed.length) {
  console.error(`✖ ${failed.length} check(s) failed:\n  - ${failed.join('\n  - ')}\nPush/commit blocked. Fix the issues above.`)
  process.exit(1)
}
console.log(`✔ All ${steps.length} checks passed${fast ? ' (fast mode)' : ''}.`)
