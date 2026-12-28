# CI Integration & Git Clean Filter Guide

## Prevent `.xcstrings` diff churn locally

```bash
xcstrings-bridge install-filter --apply
```

Verify formatting in CI without mutating files:

```bash
xcstrings-bridge format --check ios/App/Localizable.xcstrings
```

## Enforce iOS-to-Android string parity in CI

```bash
xcstrings-bridge check \
  --strict \
  --catalog ios/App/Localizable.xcstrings \
  --out android/app/src/main/res \
  --android-src android/app
```
