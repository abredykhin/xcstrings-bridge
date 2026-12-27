# xcstrings-bridge

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](#install)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0-34d399?style=flat-square)](#install)
[![iOS to Android](https://img.shields.io/badge/iOS%20.xcstrings-%E2%86%92%20Android%20XML-a855f7?style=flat-square)](#pipeline)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE)

**Kill noisy Xcode `.xcstrings` git diffs and compile iOS String Catalogs straight into crash-safe Android `strings.xml` and `<plurals>` resources.**

![xcstrings-bridge iOS to Android pipeline](docs/assets/hero.png)

## 🌉 What it fixes

Xcode rewrites `.xcstrings` JSON with non-deterministic key and locale ordering on every build. A one-line copy edit (or an AI coding agent touching one string) routinely blows up into a 2,000-line git diff and merge conflict.

## 📦 Install

```bash
pipx install git+https://github.com/abredykhin/xcstrings-bridge.git
```

Or run directly with `uvx`:

```bash
uvx --from git+https://github.com/abredykhin/xcstrings-bridge.git xcstrings-bridge clean < Localizable.xcstrings
```

## 🧹 Git clean filter setup

Configure `.gitattributes` and the local git filter so `.xcstrings` files are always staged in canonical sorted-key JSON:

```bash
xcstrings-bridge install-filter --apply
```

This adds `*.xcstrings filter=xcstrings` to `.gitattributes` and registers `filter.xcstrings.clean = xcstrings-bridge clean` in `.git/config`.

Format existing catalogs in place or verify them in CI:

```bash
xcstrings-bridge format Localizable.xcstrings
xcstrings-bridge format --check Localizable.xcstrings
```

## 📄 License

MIT
