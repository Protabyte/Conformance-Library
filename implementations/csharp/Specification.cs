using NJsonSchema;

namespace Protabyte.Specification;

using Map = Dictionary<string, object?>;

/// <summary>The specification is not valid.</summary>
public sealed class SpecificationException(string message) : Exception(message);

public sealed record Field(string Name, string Type, bool Optional, bool Nullable, long Min, long Max, List<string> Enum);

/// <summary>Loads a specification and refuses one that is structurally or semantically invalid.</summary>
public sealed class Specification
{
    private static readonly HashSet<string> BuiltInErrors =
    [
        "unknown_field", "missing_field", "null_not_allowed", "wrong_type", "out_of_range", "value_not_allowed",
        "numeric_overflow", "division_by_zero",
    ];

    public object? Document { get; }
    public string Digest { get; }
    public string Id { get; }
    public string Version { get; }
    public List<Field> Inputs { get; }
    public List<Field> Outputs { get; }
    public List<(string Code, Expression When)> ErrorRules { get; } = [];
    public Dictionary<string, Expression> OutputRules { get; } = [];
    public List<(string Requirement, Expression Condition)> Assertions { get; } = [];

    public Specification(string path)
    {
        try
        {
            var text = Tree.Decode(File.ReadAllBytes(path));
            Document = path.EndsWith(".json", StringComparison.Ordinal) ? Tree.ParseJson(text) : Tree.ParseYaml(text);
            Digest = Tree.Digest(Document);
        }
        catch (DataException error)
        {
            throw new SpecificationException(error.Message);
        }

        var problem = Schema().Validate(Tree.Canonical(Document)).FirstOrDefault();
        if (problem is not null) throw new SpecificationException($"schema: {problem.Path}: {problem.Kind}");

        var root = (Map)Document!;
        Id = (string)root["id"]!;
        Version = (string)root["version"]!;
        Inputs = Items(root, "inputs").Select(ToField).ToList();
        Outputs = Items(root, "outputs").Select(ToField).ToList();
        CheckMeaning(root);
    }

    private static JsonSchema Schema()
    {
        using var stream = typeof(Specification).Assembly.GetManifestResourceStream("specification.schema.json")!;
        using var reader = new StreamReader(stream);
        return JsonSchema.FromJsonAsync(reader.ReadToEnd()).GetAwaiter().GetResult();
    }

    private static IEnumerable<Map> Items(Map map, string key) => ((List<object?>)map[key]!).Cast<Map>();

    private static Field ToField(Map map) => new(
        (string)map["name"]!,
        (string)map["type"]!,
        map.GetValueOrDefault("optional") is true,
        map.GetValueOrDefault("nullable") is true,
        map.GetValueOrDefault("min") as long? ?? 0,
        map.GetValueOrDefault("max") as long? ?? 0,
        (map.GetValueOrDefault("enum") as List<object?>)?.Cast<string>().ToList() ?? []);

    private void CheckMeaning(Map root)
    {
        var requirements = Items(root, "requirements").ToList();
        var codes = Items(root, "errors").Select(e => (string)e["code"]!).ToList();
        var inputs = Unique("input", Inputs.Select(f => f.Name));
        var outputs = Unique("output", Outputs.Select(f => f.Name));
        var declared = Unique("error", codes);
        Unique("requirement", requirements.Select(r => (string)r["id"]!));

        if (codes.FirstOrDefault(BuiltInErrors.Contains) is { } builtIn)
            throw new SpecificationException($"error {builtIn} is built in and cannot be redefined");
        if (Inputs.Concat(Outputs).FirstOrDefault(f => f.Type == "int" && f.Min > f.Max) is { } inverted)
            throw new SpecificationException($"{inverted.Name}: min is greater than max");

        var overInput = new Dictionary<string, HashSet<string>> { ["input"] = inputs };
        var overBoth = new Dictionary<string, HashSet<string>> { ["input"] = inputs, ["output"] = outputs };
        var profileRules = new List<string>();
        foreach (var requirement in requirements)
        {
            var id = (string)requirement["id"]!;
            var rule = (Map)requirement["rule"]!;
            if (rule.TryGetValue("profile", out var profile))
            {
                profileRules.Add((string)profile!);
            }
            else if (rule.TryGetValue("error", out var error))
            {
                if (!declared.Contains((string)error!)) throw new SpecificationException($"{id}: error {error} is not declared");
                ErrorRules.Add(((string)error!, Compile(id, (string)rule["when"]!, overInput)));
            }
            else if (rule.TryGetValue("output", out var output))
            {
                var expression = Compile(id, (string)rule["value"]!, overInput);
                if (!outputs.Contains((string)output!) || !OutputRules.TryAdd((string)output!, expression))
                    throw new SpecificationException($"{id}: output {output} is undeclared or already defined");
            }
            else
            {
                Assertions.Add((id, Compile(id, (string)rule["assert"]!, overBoth)));
            }
        }

        if (profileRules.Count(p => p == "input-validation") != 1 || profileRules.Count(p => p == "checked-arithmetic") > 1)
            throw new SpecificationException("input-validation must appear once, checked-arithmetic at most once");
        if (OutputRules.Count != outputs.Count) throw new SpecificationException("every output needs exactly one rule");
        if (!declared.SetEquals(ErrorRules.Select(r => r.Code))) throw new SpecificationException("every declared error needs a rule");
    }

    private static HashSet<string> Unique(string label, IEnumerable<string> names)
    {
        var seen = new HashSet<string>(StringComparer.Ordinal);
        foreach (var name in names)
            if (!seen.Add(name)) throw new SpecificationException($"duplicate {label} {name}");
        return seen;
    }

    private static Expression Compile(string requirement, string text, Dictionary<string, HashSet<string>> fields)
    {
        try
        {
            ExpressionProfile.Check(text, fields);
            return new Expression(text);
        }
        catch (ProfileException error)
        {
            throw new SpecificationException($"{requirement}: {error.Message}");
        }
    }
}
