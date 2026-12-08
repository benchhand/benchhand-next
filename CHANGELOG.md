# Changelog

## [0.3.0-rc.2](https://github.com/benchhand/benchhand-next/compare/rc/v0.3.0-rc.1...rc/v0.3.0-rc.2) (2026-12-07)


### Features

* **config:** providers.select narrows a project's providers by manifest name (009/010 bhn-fw0s) ([272a0ec](https://github.com/benchhand/benchhand-next/commit/272a0ec71a555d51f998acb37073523e750d84dd))
* **contracts:** provider/cli 0.1.0, the provider CLI mount's inputs and two descriptors (010 bhn-falo) ([c51e6b3](https://github.com/benchhand/benchhand-next/commit/c51e6b3cca7c3389add0838b599ae2bc53287f56))
* **storage:** kept and disposable state tables; reset only on confirmed corruption (security cut S7) ([#237](https://github.com/benchhand/benchhand-next/issues/237)) ([a131f8d](https://github.com/benchhand/benchhand-next/commit/a131f8d37917eb6c3dc62d2cc3f6540677bb2523))


### Bug Fixes

* **config:** one shared limit gate refuses unusable limit values (005 bhn-i5fi) ([#210](https://github.com/benchhand/benchhand-next/issues/210)) ([551db1c](https://github.com/benchhand/benchhand-next/commit/551db1c6d6e49bb3196d5d78f4810dc7f34f0f19))


### Refactors

* **config:** plain precedence, retired keys and fixed job caps (security cut S4) ([#228](https://github.com/benchhand/benchhand-next/issues/228)) ([1b1b33a](https://github.com/benchhand/benchhand-next/commit/1b1b33a24baf1e9a1fabdbd0d7aac80e0f5fa3de))
* **guide,config:** plain packaged reads, realpath provider dedupe (security cut S17) ([#240](https://github.com/benchhand/benchhand-next/issues/240)) ([67f4c30](https://github.com/benchhand/benchhand-next/commit/67f4c3009aa8a87aab8df98ba9cfec9ddb5f7128))
* **middleware:** plain root containment, no file identity, schema test in contracts (security cut S14) ([#241](https://github.com/benchhand/benchhand-next/issues/241)) ([a5a607a](https://github.com/benchhand/benchhand-next/commit/a5a607a222ab0c8bd0402bdee9fc9605535912aa))
* **record:** fixed read caps and one bounded YAML loader (security cut S9) ([#233](https://github.com/benchhand/benchhand-next/issues/233)) ([a382944](https://github.com/benchhand/benchhand-next/commit/a3829443abde7b55402c4b78a26f5a89480a04d2))
* **record:** writes through inside/read_regular/write_atomic, no folder identity (security cut S10) ([#242](https://github.com/benchhand/benchhand-next/issues/242)) ([c0fa73d](https://github.com/benchhand/benchhand-next/commit/c0fa73da3574e9abc96a17ade536097237b41174))
* **storage:** one project lock, atomic writes and lock-free coherent reads (security cut S5) ([#226](https://github.com/benchhand/benchhand-next/issues/226)) ([db51e62](https://github.com/benchhand/benchhand-next/commit/db51e62ce08822c8437b369189de37d179a3d1e2))
* **storage:** open the state DB by path, drop link, mode, owner and identity checks (security cut S6) ([#232](https://github.com/benchhand/benchhand-next/issues/232)) ([261f384](https://github.com/benchhand/benchhand-next/commit/261f384b76ac4f5ffc94ce046dfd9d96855415b6))

## Changelog
