# Contributing to Argus

Use the Go toolchain specified by go.mod. Keep policy decisions in the shared gateway and add regression coverage for changed behavior. Use synthetic inputs and temporary audit paths. Never commit credentials or customer logs.

```sh
go vet ./...
go test -race -count=1 ./...
go build -o /tmp/argus ./cmd/argus
/tmp/argus demo
/tmp/argus verify --config argus.yaml --require rest,mcp
go test ./cmd/argus -run '^$' -bench BenchmarkDurableCall
```

Set FASTMCP_ENV to an isolated FastMCP environment for the external protocol test. See the CI matrix for supported versions.
