#!/usr/bin/env node
/** One-time setup: points git at the versioned hooks in .githooks/. Run: node scripts/setup-hooks.mjs */
import { execFileSync } from 'node:child_process'
import { chmodSync, readdirSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
execFileSync('git', ['config', 'core.hooksPath', '.githooks'], { cwd: root, stdio: 'inherit' })
for (const f of readdirSync(join(root, '.githooks'))) chmodSync(join(root, '.githooks', f), 0o755)
console.log('✔ Git hooks installed (.githooks): pre-commit, commit-msg, pre-push')
