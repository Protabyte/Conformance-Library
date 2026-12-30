using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using Protabyte.Specification;
using Map = System.Collections.Generic.Dictionary<string, object?>;

// The same commands exist in the Python implementation; see its __main__.py.
var utf8 = new UTF8Encoding(false);
using var output = new StreamWriter(Console.OpenStandardOutput(), utf8) { NewLine = "\n" };
var pretty = new JsonSerializerOptions { WriteIndented = true, NewLine = "\n", Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };
try
{
    switch (args)
    {
        case ["validate", var path]:
            _ = new Specification(path);
            return 0;
        case ["digest", var path]:
            output.WriteLine(new Specification(path).Digest);
            return 0;
        case ["export", var path]:
            output.WriteLine(JsonSerializer.Serialize(new Specification(path).Document, pretty));
            return 0;
        case ["evaluate", var path]:
            if (!path.EndsWith(".json", StringComparison.Ordinal)) throw new DataException("only the exported JSON is evaluated: use export first");
            var specification = new Specification(path);
            if (Tree.ParseJson(ReadInput()) is not Map request || request.GetValueOrDefault("input") is not Map input)
                throw new DataException("the request needs an input object");
            var supported = request.GetValueOrDefault("capability") as string == specification.Id
                && request.GetValueOrDefault("version") as string == specification.Version;
            output.WriteLine(Tree.Canonical(supported ? Evaluator.Evaluate(specification, input) : new Map { ["kind"] = "unsupported" }));
            return 0;
        case ["canonicalize"]:
            output.WriteLine(Tree.Canonical(Tree.ParseJson(ReadInput())));
            return 0;
        case ["profile", var path]:
            foreach (var item in ((List<object?>)((Map)Tree.ParseJson(File.ReadAllText(path))!)["cases"]!).Cast<Map>())
            {
                Result result;
                try { result = new Expression((string)item["expression"]!).Evaluate(new Map { ["input"] = item["input"] }); }
                catch (ProfileException) { result = new(null, "fault"); }
                var shown = result.Error is null ? new Map { ["value"] = result.Value } : new Map { ["error"] = result.Error };
                output.WriteLine(JsonSerializer.Serialize(new Map { ["id"] = item["id"], ["result"] = shown }));
            }
            return 0;
        case ["identify"]:
            // The dependency files sit beside this program and are part of its artifact digest.
            output.WriteLine(JsonSerializer.Serialize(new Map
            {
                ["runtime"] = RuntimeInformation.FrameworkDescription,
                ["dependencies"] = new[] { typeof(Celly.CelEnv), typeof(NJsonSchema.JsonSchema), typeof(YamlDotNet.Core.Parser) }
                    .Select(type => new Map
                    {
                        ["name"] = type.Assembly.GetName().Name,
                        // Not the assembly version, which some libraries do not keep in step with the package.
                        ["version"] = type.Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()!.InformationalVersion.Split('+')[0],
                        ["sha256"] = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(type.Assembly.Location))),
                    }).ToList(),
            }));
            return 0;
        default:
            Console.Error.WriteLine("commands: validate SPEC, digest SPEC, export SPEC, evaluate SPEC, canonicalize, profile CASES, identify");
            return 64;
    }
}
catch (Exception error) when (error is SpecificationException or DataException)
{
    Console.Error.WriteLine("invalid: " + error.Message);
    return 2;
}
catch (SpecificationDefectException error)
{
    Console.Error.WriteLine("specification defect: " + error.Message);
    return 3;
}

static string ReadInput()
{
    using var buffer = new MemoryStream();
    using var input = Console.OpenStandardInput();
    input.CopyTo(buffer);
    return Tree.Decode(buffer.ToArray());
}
