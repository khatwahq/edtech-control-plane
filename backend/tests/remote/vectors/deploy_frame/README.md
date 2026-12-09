# Shared deploy-frame test vector

**In the control plane:** copied verbatim (every file but this README, which gains only this paragraph) from the platform repository's `backend/core/test_vectors/deploy_frame/` on platform `main` at commit `c329fde5c97d0be7e8aec6ba42b191b35376d56d`, where it came with platform PR 182 (merge commit `e368352e7c1b2226f092dfc99f6a8cc1a2ebd197`). The panel's tests (`tests/remote/test_deploy_frame.py`) pin the six files by the sha256 below and build `frame.bin` from them with `remote.services._frame`. Copy them again from the platform if it ever changes them; never edit them here.

What deploy.sh's stdin reader (`read_frame` in `scripts/server/deploy.sh`) must accept, as fixed bytes. The
format is in docs/DEPLOY_SCRIPT.md, section "Stdin". The control plane's panel copies these files verbatim and
asserts that its writer produces `frame.bin` byte for byte from `token.txt`, `release.json` and `release.json.sig`.
**Do not regenerate or edit these files.** Each file is pinned by sha256 in `scripts/tests/test_deploy_frame_vector.py`,
so a change fails CI and the control plane has to copy the vector again.

Everything here is made up. The release is not real, and the digests point at no image. The key is a throwaway
TEST key, not the release key. Its private half was generated in a temporary folder and deleted right after
signing, so it exists nowhere.

## Files

| File | Bytes | What |
| --- | --- | --- |
| `release.json` | 2152 | A made-up stable schema 1 release `v1.4.0`, laid out like `scripts/release.py manifest` writes it (`json.dumps(indent=2, ensure_ascii=False)` + `\n`). It has one client, `sample-client`, and the 3 images `edtech-backend`, `edtech-frontend-sample-client` and `edtech-dashboard-sample-client` with `sha256:<64 hex>` digests. It ends with `\n`. Its `changelog_markdown` holds non-ASCII characters (2139 characters, 2152 bytes), so a writer that counts characters instead of bytes fails. |
| `release.json.sig` | 314 | The armored SSH signature of `release.json` (`-----BEGIN SSH SIGNATURE-----` … `-----END SSH SIGNATURE-----\n`), namespace `edtech-release-v1`, made by the test key. |
| `test_signer.pub` | 111 | The test key's public line (`ssh-ed25519 … test-only-deploy-frame-vector`). |
| `allowed_signers` | 127 | The line a server would pin at `/etc/edtech/release_signers` for that key: `edtech-release namespaces="edtech-release-v1" ssh-ed25519 …` (`release_sign.py allowed-signers`). |
| `token.txt` | 43 | The made-up registry token `TEST-deploy-frame-vector_not-a-real-token-0`: 43 URL-safe characters, **no trailing newline**. |
| `frame.bin` | 2519 | The exact stdin bytes, built from the 3 files above. |

## Byte layout of `frame.bin`

```
offset  length  bytes
0       43      token.txt
43      1       \n
44      5       "2152\n"         L = byte length of release.json, decimal ASCII, no sign, no leading zero
49      2152    release.json     (its own final \n is byte 2200; no separator follows it)
2201    4       "314\n"          S = byte length of release.json.sig
2205    314     release.json.sig (ends with \n)
2519            end: stdin is closed, nothing follows
```

That is `token \n L \n release.json S \n release.json.sig`. There is no `\r`, no blank line before the token, and
nothing after the signature. deploy.sh accepts a length line matching `^[1-9][0-9]{0,6}$` within
`1 ≤ L ≤ 1048576` and `1 ≤ S ≤ 16384`.

## How the files were made (once, 2026-12-09)

```sh
V=backend/core/test_vectors/deploy_frame
# release.json: a short Python script (json.dumps(doc, indent=2, ensure_ascii=False) + "\n"). The made-up digests
#   are sha256("deploy-frame-vector <repository>"), and git_sha is sha1("deploy-frame-vector git sha").
K=$(mktemp -d); chmod 700 "$K"
ssh-keygen -q -t ed25519 -N '' -C test-only-deploy-frame-vector -f "$K/key"
cp "$K/key.pub" $V/test_signer.pub
RELEASE_SIGNING_KEY=$(cat "$K/key") python3 scripts/release_sign.py sign --manifest $V/release.json \
  --public-key $V/test_signer.pub --version v1.4.0 --out $V/release.json.sig   # as the release workflow signs
rm -rf "$K"                                                                       # the private key is gone
python3 scripts/release_sign.py allowed-signers --public-key $V/test_signer.pub > $V/allowed_signers
printf '%s' 'TEST-deploy-frame-vector_not-a-real-token-0' > $V/token.txt
{ cat $V/token.txt; printf '\n'
  printf '%s\n' "$(wc -c < $V/release.json | tr -d ' ')"; cat $V/release.json
  printf '%s\n' "$(wc -c < $V/release.json.sig | tr -d ' ')"; cat $V/release.json.sig; } > $V/frame.bin
```

## Tests

- `scripts/tests/test_deploy_frame_vector.py` runs in CI "release guards" and locally with
  `python3 -m unittest discover -s scripts/tests`. It pins each file by sha256 and checks the layout above, the
  token, and that `release.json` passes deploy.sh's checks (schema, version, stable, client, repositories,
  digests). It also verifies the signature with `allowed_signers`, exactly as deploy.sh calls `ssh-keygen -Y verify`,
  and runs the harness below.
- `scripts/server/tests/frame-vector.sh` cuts deploy.sh's own functions out of it by name. It feeds `frame.bin` to
  `read_frame` and checks that it gets back byte-identical `release.json` and `release.json.sig` and the token
  line. It also checks that broken frames are refused. With `--full` (root, GNU coreutils), it also runs deploy.sh's
  `release_check` with the test key pinned. That covers a real run and a dry-run (verified), a dry-run with stdin
  closed (`not_provided`), only the token line (refused), a truncated frame, another client or another version
  (refused), and bytes after the signature (never read). With no key pinned, it checks that nothing of stdin is
  read. `scripts/server/tests/run.sh` (CI "server scripts") runs it on the runner and, with `--full`, as root inside
  the throwaway Ubuntu server on the installed deploy.sh.

## sha256

```
b327ea7bfd0dc1a04db93be91e5780bd874dc7a8940f1c408e63d8b137038450  allowed_signers
cfd1538df9354ed854f81dc07f52f07dc302d5b9eb504813d6e551c084484f9d  frame.bin
dedc3fb1c90675bab3737cad844010da42bbd45a2299f98b98846a338f458b8c  release.json
49686763aeddebce296a5fd95f15fcf0739ee78325a165b04e1434ed98c0158b  release.json.sig
0f8c002a73265f8409049ca6de98807e938dda21939da7f2f00b0e64d850844c  test_signer.pub
ce74a78225e710e4387caab92e2596a7bd41d00e0ab6e3ddc24a0b14c7c2977b  token.txt
```
