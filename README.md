# Lumo Live — source preview (0.70.0)

Lumo Live is an experimental local-first macOS AI workspace under active development. It presents a virtual office for organizing multiple specialist agents, routing tasks to a team, tracking project state, and reviewing deliverables. The underlying application uses Python and aiohttp, a local SQLite store, a browser-based 3D office built with Three.js, and a native Swift interface. It can connect to locally available AI models and Codex workflows.

## What this repository contains

This is a sanitized **development source snapshot**, not a packaged installer or a claim of a fully public production release. The source corresponds to the local 0.70.0 development version. Core orchestration, staff registry, task routing, project state, local web server, UI source, and representative tests are included. Personal workspace data, private notes, model files, credentials, generated projects, outputs, media, vendored dependencies, and local deployment files are deliberately excluded.

## Development

- Python 3.12: create an isolated environment and install `requirements.txt`.
- Node.js: run `npm ci --prefix room` and `npm ci --prefix engine`, then `npm run --prefix room build` and `npm run --prefix engine build` to generate browser bundles.
- The local app is designed around the loopback address `127.0.0.1:8766`; external services and local model runtimes are optional integrations and are not bundled. Some features require additional local resources omitted from this public preview. The full native installer and end-to-end workflows are not validated in this snapshot. Review the code and configuration before running it.
- Representative Python unit tests are included. Dependencies and tests may need platform-specific tools on macOS.

## Project status

Early development. Contributions and feedback on the code are welcome. Planned work includes reliable local and cloud agent handoffs, stronger validation of delivered artifacts, and an easier installation process for new contributors. No claims are made about production readiness or adoption.

## License

Original project source is released under the MIT license. Dependency and third-party material remain subject to their own licenses; see `ENGINE-LICENSE.txt` and `THREE-LICENSE.txt`.
