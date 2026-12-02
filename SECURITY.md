# Security policy

## Supported versions

Fixes go into the latest release.

## Reporting a vulnerability

Please report it in private, with GitHub's form:
[open a security advisory](https://github.com/YasserShkeir/quickset/security/advisories/new).
Do not open a public issue for it.

Include what you can of these:

- what the problem is, and what someone could do with it;
- the route and the request that show it;
- the versions of quickset, django-bolt, Django, Python and PostgreSQL.

## What counts

quickset serves a route from SQL that it recorded. These are in scope:

- a request that gets rows which the plain Django-Bolt route would not return;
- a way for a request to change the SQL that is sent;
- a route that reaches the `native` tier although it has authentication,
  guards or middleware;
- memory unsafety in the native executor.

A request that gets a different answer for another reason is a bug, and a
serious one. Report it in the issue tracker, unless it shows data that it
should not.

## What to expect

I aim to acknowledge a report within 48 hours and to give a first assessment
within 7 days. The fix and the date of disclosure are agreed with the reporter.
