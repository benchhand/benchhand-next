# Changelog

## [0.3.0-rc.2](https://github.com/benchhand/benchhand-next/compare/rc/v0.3.0-rc.1...rc/v0.3.0-rc.2) (2026-12-06)


### Features

* **config:** providers.select narrows a project's providers by manifest name (009/010 bhn-fw0s) ([272a0ec](https://github.com/benchhand/benchhand-next/commit/272a0ec71a555d51f998acb37073523e750d84dd))
* **contracts:** provider/cli 0.1.0, the provider CLI mount's inputs and two descriptors (010 bhn-falo) ([c51e6b3](https://github.com/benchhand/benchhand-next/commit/c51e6b3cca7c3389add0838b599ae2bc53287f56))


### Bug Fixes

* **config:** one shared limit gate refuses unusable limit values (005 bhn-i5fi) ([#210](https://github.com/benchhand/benchhand-next/issues/210)) ([551db1c](https://github.com/benchhand/benchhand-next/commit/551db1c6d6e49bb3196d5d78f4810dc7f34f0f19))


### Refactors

* **config:** plain precedence, retired keys and fixed job caps (security cut S4) ([#228](https://github.com/benchhand/benchhand-next/issues/228)) ([1b1b33a](https://github.com/benchhand/benchhand-next/commit/1b1b33a24baf1e9a1fabdbd0d7aac80e0f5fa3de))
* **storage:** one project lock, atomic writes and lock-free coherent reads (security cut S5) ([#226](https://github.com/benchhand/benchhand-next/issues/226)) ([db51e62](https://github.com/benchhand/benchhand-next/commit/db51e62ce08822c8437b369189de37d179a3d1e2))
