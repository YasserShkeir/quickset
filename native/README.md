# quickset-native

The native executor of [quickset](https://github.com/YasserShkeir/quickset), an
add-on for [Django-Bolt](https://github.com/dj-bolt/django-bolt). For a route on
the `native` tier, it reads the request, sends the recorded SQL to PostgreSQL
and writes the JSON in Rust, with no Python.

It does nothing on its own. Install it with quickset:

```bash
pip install "django-quickset[native]"
```

It needs Django-Bolt 0.14.0 or later, Python 3.12 or later and PostgreSQL. The
wheels are for Linux (glibc) and macOS, on x86-64 and arm64. On another system,
pip builds it from source, which needs a Rust toolchain and git.

[What the native tier does, and when a route can use it](https://github.com/YasserShkeir/quickset/blob/main/docs/DESIGN.md)
