# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

# Approved releases. Keep declarations literal so both Bash and tap_ops.releases can read this file.
# Review new releases with: python3 -m tap_ops.releases -versions ops/versions.sh
# Update each release's version and archive checksums together after review and testing.
# SQLite also needs its release year in the archive path. Checksums are for the downloaded archives.

# Python versions omit the git tag prefix v; prerelease suffixes aN, bN and rcN are supported.
py_point_version="3.15.2"
py_sha256='8b5536d280142ecf6cdfe15d12a21ba1c65e300bbf7b28a8d0cdb849575797de'

sqlite_version='3.54.1'
sqlite_zip_remote_path='2026/sqlite-src-3540100.zip'
sqlite_sha3='877c6f4996ce7adb368686bce21638de9e3d91534832ad3d9d119037d1bc22ad'

uv_version="0.13.12"
uv_sha256_linux_x86_64="0bc2e0afabc7791518b20545e54bc5dec8c401b4063ce4b5060133a73210f8ee"
uv_sha256_linux_aarch64="33566e9a9736a658745e843cae59e9d749c46b370ec1a96394a1bbae4cfc64bc"
uv_sha256_macos_arm64="d905e1a64548255c3ed1235fc933e5f7d0d5b7351d2b458c715d47577fe1412c"
uv_sha256_macos_x86_64="ed4e96c5b2c69dc1d3f0866ad5e3b659eeb6bd3e0f2dcf60b7c7d8fa39e77e72"

vector_version='0.63.0'
vector_sha256_linux_aarch64='c7f0139eda43604fa2d0beea811c00c48818615747d1ab55720f1be13101fabf'
vector_sha256_linux_x86_64='f55cdc13e8e1f6930ba7e812d7791e0aa443a4caf7e5d830eec4051030d4a52c'
vector_sha256_macos_arm64='9ee68426941755b74c5033fdad27e87484d0c4da607c5f41b379660fa2e9db1f'
