# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

# Approved releases. Keep declarations literal so both Bash and tap_ops.releases can read this file.
# Review new releases with: python3 -m tap_ops.releases -versions ops/versions.sh
# Update each release's version and archive checksums together after review and testing.
# SQLite also needs its release year in the archive path. Checksums are for the downloaded archives.

# Python versions omit the git tag prefix v; prerelease suffixes aN, bN and rcN are supported.
py_point_version="3.15.3"
py_sha256='56662f9aa410e0477977b21dcda5f81884e5e0083c915e7259d2f4ccde4fb1a8'

sqlite_version='3.55.0'
sqlite_zip_remote_path='2026/sqlite-src-3550000.zip'
sqlite_sha3='1f452f4ec87773effe57e6cb21a437383b90837d4ad68873de3cecca3c193f0f'

uv_version="0.13.15"
uv_sha256_linux_x86_64="0bfe1e1319fcf977189b2cae1e39de6525f9412714a580b5c6d209d03e7dceab"
uv_sha256_linux_aarch64="9c7ffc5ef480251577f6388ef1c09b5d717a61df5b23bdbd03ebf63ee9102767"
uv_sha256_macos_arm64="fd5de59c5e2bb987ee79ecfc4176973a0ad0befa8a8833e2dbf09a17678a6c21"
uv_sha256_macos_x86_64="75e3ab5a3697d6dcc63c1a164d22e1737b7f3d14f81ee0a139eae6727f95def5"

vector_version='0.63.0'
vector_sha256_linux_aarch64='c7f0139eda43604fa2d0beea811c00c48818615747d1ab55720f1be13101fabf'
vector_sha256_linux_x86_64='f55cdc13e8e1f6930ba7e812d7791e0aa443a4caf7e5d830eec4051030d4a52c'
vector_sha256_macos_arm64='9ee68426941755b74c5033fdad27e87484d0c4da607c5f41b379660fa2e9db1f'
