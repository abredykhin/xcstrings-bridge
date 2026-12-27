# xcstrings-bridge

Zero-dependency CLI that canonicalizes Xcode `.xcstrings` files for clean git diffs and compiles iOS String Catalogs into Android `strings.xml` resources.

## Why

Xcode rewrites `.xcstrings` JSON with non-deterministic key and locale ordering on every build, turning a one-line copy tweak into a 2,000-line git diff.

## Install

```bash
pipx install git+https://github.com/abredykhin/xcstrings-bridge.git
```

Or run directly with `uvx`:

```bash
uvx --from git+https://github.com/abredykhin/xcstrings-bridge.git xcstrings-bridge clean < Localizable.xcstrings
```

## Git Clean Filter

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

## License

MIT
