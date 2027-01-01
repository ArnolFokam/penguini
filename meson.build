project('penguini', 'c',
  version: '0.3.0',
  meson_version: '>=0.61',
  default_options: ['c_std=c11', 'warning_level=2', 'werror=true'])

gtk = dependency('gtk+-3.0')

# The floating box the user types into.
prompt = executable('penguini-prompt', 'ui/prompt.c',
  dependencies: gtk, install: true)
test('prompt-ui', find_program('tests/prompt.sh'), args: [prompt])

# The phantom cursor.
ghost = executable('penguini-ghost', 'ui/ghost.c',
  dependencies: gtk, install: true)
test('ghost-cursor', find_program('tests/ghost.sh'), args: [ghost])

# The driver's paste and clipboard tools, with a stand-in desktop.
test('clipboard-tools', find_program('tests/paste.py'))

# Tasks from other agents, with a stand-in for Claude Code.
test('agent-socket', find_program('tests/remote.py'))
