# Testing Strategy

## Unit tests

Unit tests run without PipeWire, BlueZ, Bluetooth hardware, or Internet access.
They cover:

- domain validation and route policies;
- target selection and ambiguity;
- configuration serialization and invalid data;
- adapter command construction and parsing;
- application-service success and error paths;
- cross-process route session serialization, ownership restoration, locking,
  and CLI lifecycle errors;
- API validation and authorization once the API exists.

## Integration tests

Integration tests run against an explicitly prepared user session. They may use
real PipeWire and WirePlumber processes, but must not mutate unrelated system
configuration. They cover sink discovery, route creation, route teardown,
reconnect behavior, and status reporting.

## Hardware tests

Hardware tests use the JBL Charge 3 and JBL Go 3 reference devices. They must
record:

- operating-system and package versions;
- Bluetooth profiles and codec state;
- selected PipeWire node identifiers;
- volume behavior;
- measured output timing and drift;
- disconnect and reconnect behavior.

Hardware results are the only basis for claiming physical compatibility or
synchronization.

## Local commands

```bash
python -m pytest -q
ruff check .
```

Run them from the project `.venv`. If dependencies cannot be installed, report
the exact failure and do not install globally or bypass system package
protections.

## CI

CI runs pytest and Ruff on the supported Python baseline. CI must remain
independent of physical Bluetooth hardware.
