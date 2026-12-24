project('penguini', 'c',
  version: '0.1.0',
  meson_version: '>=0.61',
  default_options: ['c_std=c11', 'warning_level=2', 'werror=true'])

# Ubuntu 22.04 ships wlroots 0.15. Its API changes between releases,
# so pin the minor version.
wlroots = dependency('wlroots', version: ['>=0.15', '<0.16'])
wayland_server = dependency('wayland-server')

penguini = executable('penguini',
  'src/main.c',
  c_args: ['-DWLR_USE_UNSTABLE', '-D_POSIX_C_SOURCE=200809L'],
  dependencies: [wlroots, wayland_server],
  install: true)

test('headless-smoke', find_program('tests/smoke.sh'), args: [penguini])
