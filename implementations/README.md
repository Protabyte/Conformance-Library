# Implementations

Each program reads one request and writes one outcome, as the [profile](../specification/PROFILE.md) describes. One Python verifier judges them all with the same cases.

| Folder | How it works | Needs | Build, from its folder |
|---|---|---|---|
| `python` | Evaluates the rules in `spec.json` | Pinned packages | None |
| `csharp` | Evaluates the rules in `spec.json` | .NET 10 SDK, pinned NuGet packages | `dotnet build -c Release -p:RestoreLockedMode=true` |
| `go` | The three examples written by hand | Go 1.27, no packages | `go build -trimpath -o out/evaluate .` |
| `typescript` | The three examples written by hand | Node.js 22.6 or later, for `--experimental-strip-types`, no packages. Tested with 26.7 only | None |
| `rust` | The three examples written by hand | Rust, no crates | `cargo build --release --locked` |

Then run `sh check.sh csharp go typescript rust` from the repository root. After every change to C#, Go or Rust source, build again first: the verifier runs and names the built program, and does not notice newer source.

The hand-written versions do not read `spec.json`. A new capability or version needs new code there, and they answer `unsupported` until then.
