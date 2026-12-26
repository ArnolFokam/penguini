project('penguini', 'c',
  version: '0.1.0',
  meson_version: '>=0.61',
  default_options: ['c_std=c11', 'warning_level=2', 'werror=true'])

gtk = dependency('gtk+-3.0')

# The floating box the user types or speaks into.
prompt = executable('penguini-prompt', 'ui/prompt.c',
  dependencies: gtk, install: true)
test('prompt-ui', find_program('tests/prompt.sh'), args: [prompt])

# The phantom cursor.
ghost = executable('penguini-ghost', 'ui/ghost.c',
  dependencies: gtk, install: true)
test('ghost-cursor', find_program('tests/ghost.sh'), args: [ghost])

# Loop mode, with a stand-in for Claude Code.
test('loop-mode', find_program('tests/loop.py'))

# The driver's paste and clipboard tools, with a stand-in desktop.
test('clipboard-tools', find_program('tests/paste.py'))
