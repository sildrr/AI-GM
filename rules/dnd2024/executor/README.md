# D&D 2024 execution contracts

Latest authoring version: [0.2](v0.2/README.md). See [v0.2 design](../../../docs/RULE-EXECUTOR-v0.2.zh-CN.md).

## Preserved version 0.1

Authoring schema and examples, not a connected interpreter. All examples are drafts.

See [design and audit guide](../../../docs/RULE-EXECUTOR.zh-CN.md).

- `rule-pack.schema.json`: generated JSON Schema 2020-12.
- `templates/`: action, subclass, feat, feature and spell packs.
- `examples/advanced.json`: persistent modifiers and explicitly unsupported mechanics.
- `mechanisms.json`: review taxonomy; matches are candidates, never coverage proofs.

Validate with `.venv/bin/python scripts/validate_rule_pack.py <path>` from the project root.
Generated examples use source identities and hashes from the existing catalogue.
