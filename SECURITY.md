# Security policy

## Report a vulnerability

Use GitHub's private report: <https://github.com/zystem/ci/security/advisories/new>
(the "Security" tab, "Report a vulnerability"). Please do not open a public
issue for a vulnerability. Say which commit of zystem/ci a caller pinned, what
you did, and what happened. You get an answer in 7 days.

A vulnerability here is anything that lets a caller's release be signed or
attested for files it did not build, lets an untrusted input (a branch name, a
tag, a pull request title) run as code in a job, gives a job more permissions
than the workflow's comment says, or lets a check pass that should fail.

## Disclosure

A fix of medium severity or higher is made within 60 days of the report (a
critical one as soon as it can be made and tested). It is published as a new
release; the advisory names the fixed commit, and the callers move to it
through their Dependabot pull request. The reporter is credited unless they
ask to stay unnamed.

## Supported versions

Only the latest release is fixed. Callers pin a commit hash, so they get a fix
only by moving the hash (Dependabot proposes it).

## Verify a release of zystem/ci

A release is an annotated tag signed with the maintainer's SSH key:

```
git clone https://github.com/zystem/ci && cd ci
git -c gpg.ssh.allowedSignersFile=docs/allowed_signers tag -v vX.Y.Z
```

The output must say `Good "git" signature`; compare the key's fingerprint with
the one on the maintainer's GitHub profile, since the file in the repository
is only as trustworthy as the repository.
