# Rule contract 0.2

Typed authoring contracts and validation probes. These probes are not executable campaign content. The first live runtime and 14 migrated definitions are documented in [运行时与填表示例](../../../../docs/RULE-RUNTIME.zh-CN.md).

See [完整说明](../../../../docs/RULE-EXECUTOR-v0.2.zh-CN.md).

- `templates/`: five base content kinds.
- `probes/`: one typed structural probe for each of the 24 mechanisms.
- `examples/`: six source-linked composition probes, not complete official-rule conversions.
- `mechanism-matrix.json`: previous gap, current model, operation and probe.
- `rule-pack.schema.json`: JSON Schema 2020-12.
- `rule-intent.schema.json`: typed controller/AI input; no submitted dice or damage.
- `suspended-intent.schema.json`: persisted event/choice/cost/roll/task/token protocol.

Validate from the project root with `.venv/bin/python scripts/validate_rule_pack.py <path>`.
