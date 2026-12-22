# Shared key-rotation test vector (S-V7)

The panel made these files (`test_rotation_vector.py` re-derives every one from documented seeds; no signing half of a key is
committed, not even a test one). The platform repository carries the **same bytes** in
`backend/core/test_vectors/features_rotation/`, added in platform commit
`069140e77ae22d9526aeb5e6f9bdadd017110b86` (P-ROT-a) and unchanged on platform `main` at
`1395b71f352cff876aae268d4d3b7b10079650e8` when GAP 7 compared them. GAP 7 (`test_mac_rotation.py`) pins each file
by its sha256 and proves the panel's Mac-rotation verifier (`features.signer.verify_mac_rotation`) and the
`features rotate` framing (`remote.actions.rotation_stdin`) with them. Never edit them here.

| File | sha256 |
| --- | --- |
| `features-new-key.json` | `40f86bb5619e759c20d1e7539db2f4cb73d546a8191bfcf97390889a55df10d1` |
| `new_public_key.txt` | `aeaef77e8f24f2f8595bc66b858b7f767afc6e0281da6c359e16baae007b894c` |
| `old_public_key.txt` | `554a871fe4c39b00954c27183537bc56e7a604ee9729f34bd21d2a2d588515b0` |
| `rotation-one-byte-changed.json` | `d238ef2cd9418471ef0a46bff1ec57c62f99da6e831c00f7ab64f61325ac515a` |
| `rotation.json` | `e0cdb7865ef37d0154370ec361d6cca0499399bb976a045ff07125e0887d01c2` |
