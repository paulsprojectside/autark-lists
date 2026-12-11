# autark lists

The public lists of the application autark: merchants, suggested AI models, card and bank
codes, countries, template packages, ECB exchange rates and the number of the newest version.

- The application reads these files over HTTPS from `raw.githubusercontent.com`. It sends no key
  and no account; GitHub sees an internet address and a time.
- `manifest.toml` names every list file with its size and SHA-256. `manifest.sig` holds one
  Ed25519 signature of its exact bytes; the application checks it against the public keys that
  ship with it and refuses anything else.
- The workflow `lists` fetches the ECB rates, builds the views and the manifest, signs it with the
  private key held only in the environment secret `LIST_SIGNING_KEY`, and commits the result.
- The workflow `check` runs the tests and the checker of the lists on every push.
- No booking, amount, name or document is ever sent to or kept in this repository.
