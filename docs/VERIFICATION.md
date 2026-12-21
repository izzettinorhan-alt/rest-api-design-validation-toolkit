# Verification boundaries

- Run the entire suite; do not infer release status from a subset.
- Unit and loopback tests are not live production attestations.
- Full OpenAPI-specific document validation and positive HTTP/3 wire exchange
  remain open; the selected profile performs actual JSON Schema checks.
- The capstone is a synthetic, bounded, local service. It is not durable,
  distributed, or a full OAuth deployment.
- Performance measurements describe a local fixture only.
- Review record integrity checks are not authenticated release authorization.
- Software is provided under MIT without a commercial support commitment.

Report the Python version, OS, OpenSSL version, exact package revision and
complete failure log when reporting a reproducible problem. Never include
real tokens, credentials, private request bodies or private server addresses.
