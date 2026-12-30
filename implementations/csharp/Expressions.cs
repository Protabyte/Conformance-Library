using System.Globalization;
using System.Numerics;
using System.Text.RegularExpressions;
using Celly;
using Celly.Checking;
using Celly.Types;
using Celly.Values;

namespace Protabyte.Specification;

/// <summary>The expression uses something outside the supported profile.</summary>
public sealed class ProfileException(string message) : Exception(message);

/// <summary>
/// A filter over tokens. It decides which CEL is allowed; it never evaluates anything.
/// </summary>
public static partial class ExpressionProfile
{
    [GeneratedRegex("""\G\s*(?:(?<name>[A-Za-z_][A-Za-z0-9_]*)|(?<int>(?:0|[1-9][0-9]*)(?![0-9A-Za-z_.]))|(?<text>'[^'"\\\r\n]*'|"[^'"\\\r\n]*")|(?<op>&&|\|\||[=!<>]=|[<>+\-*/%!?:().]))""")]
    private static partial Regex Token();

    private enum Kind { None, Name, Int, Text, Op }

    /// <param name="fields">Maps an allowed root (input, output) to its declared field names.</param>
    public static void Check(string expression, IReadOnlyDictionary<string, HashSet<string>> fields)
    {
        var text = expression.TrimEnd();
        var tokens = new List<(Kind Kind, string Value)>();
        for (var position = 0; position < text.Length;)
        {
            var match = Token().Match(text, position);
            if (!match.Success) throw new ProfileException($"not in the profile at character {position}");
            tokens.Add(match.Groups["name"].Success ? (Kind.Name, match.Groups["name"].Value)
                : match.Groups["int"].Success ? (Kind.Int, match.Groups["int"].Value)
                : match.Groups["text"].Success ? (Kind.Text, match.Groups["text"].Value)
                : (Kind.Op, match.Groups["op"].Value));
            position = match.Index + match.Length;
        }

        (Kind Kind, string Value) At(int index) => index >= 0 && index < tokens.Count ? tokens[index] : (Kind.None, "");
        bool IsOp(int index, string op) => At(index) == (Kind.Op, op);

        for (var i = 0; i < tokens.Count; i++)
        {
            var (kind, value) = tokens[i];
            if (kind == Kind.Int && BigInteger.Parse(value, CultureInfo.InvariantCulture) > Tree.SafeMax)
                throw new ProfileException($"integer {value} is outside the safe range");
            if (kind == Kind.Op && value == "." && (At(i - 1).Kind != Kind.Name || At(i + 1).Kind != Kind.Name))
                throw new ProfileException("a dot may only select a declared field");
            if (kind != Kind.Name) continue;

            if (IsOp(i - 1, "."))
            {
                var root = At(i - 2).Value;
                if (!fields.TryGetValue(root, out var names) || !names.Contains(value))
                    throw new ProfileException($"{root}.{value} is not declared");
                if (IsOp(i + 1, ".") || IsOp(i + 1, "("))
                    throw new ProfileException($"{root}.{value} cannot be called or selected from");
            }
            else if (value == "has")
            {
                if (!IsOp(i + 1, "(") || !fields.ContainsKey(At(i + 2).Value) || !IsOp(i + 3, ".") || !IsOp(i + 5, ")"))
                    throw new ProfileException("has() takes exactly one declared field");
            }
            else if (fields.ContainsKey(value))
            {
                if (!IsOp(i + 1, ".")) throw new ProfileException($"{value} must be followed by a field name");
            }
            else if (value is not ("true" or "false" or "null"))
            {
                throw new ProfileException($"{value} is not in the profile");
            }
        }
    }
}

/// <summary>Either a value (long, bool, string or null) or an error code.</summary>
public readonly record struct Result(object? Value, string? Error);

/// <summary>A compiled expression. The only type that touches the CEL library.</summary>
public sealed class Expression
{
    private static readonly CelEnv Environment = CelEnv.Create(new CelEnvSettings
    {
        Declarations =
        [
            new VariableDecl("input", CelType.Map(CelType.String, CelType.Dyn)),
            new VariableDecl("output", CelType.Map(CelType.String, CelType.Dyn)),
        ],
    });

    private readonly CelProgram program;

    public Expression(string text)
    {
        try
        {
            program = Environment.Compile(text);
        }
        catch (Exception error)
        {
            throw new ProfileException("CEL cannot compile it: " + error.Message);
        }
    }

    public Result Evaluate(IReadOnlyDictionary<string, object?> variables) => program.Eval(variables) switch
    {
        BoolValue value => new(value.Value, null),
        IntValue value => new(value.Value, null),
        StringValue value => new(value.Value, null),
        NullValue => new(null, null),
        // The library reports errors as text only, so compare with the text it uses itself.
        // Anything unrecognized becomes a fault, which can never count as a pass.
        ErrorValue error when error.Message == ErrorValue.Overflow().Message => new(null, "numeric_overflow"),
        ErrorValue error when error.Message == ErrorValue.DivideByZero().Message
            || error.Message == ErrorValue.ModulusByZero().Message => new(null, "division_by_zero"),
        _ => new(null, "fault"),
    };
}
