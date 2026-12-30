using System.Numerics;
using System.Text;

namespace Protabyte.Specification;

using Map = Dictionary<string, object?>;

/// <summary>The specification has no defined answer for this input. No outcome is reported.</summary>
public sealed class SpecificationDefectException(string message) : Exception(message);

/// <summary>Applies a specification to one input and returns one outcome.</summary>
public static class Evaluator
{
    public static Map Evaluate(Specification specification, Map input)
    {
        if (InputError(specification.Inputs, input) is { } inputError) return inputError;

        var variables = new Map { ["input"] = input };
        foreach (var (code, when) in specification.ErrorRules)
        {
            var result = when.Evaluate(variables);
            if (result.Error is not null) return ArithmeticError(code, result.Error);
            if (result.Value is not bool applies) throw new SpecificationDefectException($"{code}: the condition is not a boolean");
            if (applies) return Error(code);
        }

        var output = new Map();
        foreach (var field in specification.Outputs)
        {
            var result = specification.OutputRules[field.Name].Evaluate(variables);
            if (result.Error is not null) return ArithmeticError(field.Name, result.Error);
            var problem = Problem(field, result.Value);
            if (problem == "out_of_range") return Error("numeric_overflow");
            if (problem is not null) throw new SpecificationDefectException($"{field.Name}: the rule produced an invalid value ({problem})");
            output[field.Name] = result.Value;
        }

        variables["output"] = output;
        foreach (var (requirement, condition) in specification.Assertions)
            if (condition.Evaluate(variables) is not { Error: null, Value: true })
                throw new SpecificationDefectException($"{requirement}: the assertion does not hold");
        return new Map { ["kind"] = "output", ["output"] = output };
    }

    private static Map Error(string code, string? field = null)
    {
        var outcome = new Map { ["kind"] = "error", ["code"] = code };
        if (field is not null) outcome["field"] = field;
        return outcome;
    }

    private static Map ArithmeticError(string where, string code) =>
        code == "fault" ? throw new SpecificationDefectException($"{where}: the expression failed") : Error(code);

    // Ordinal comparison is by UTF-16 unit, which orders some characters differently. UTF-8 bytes sort by code point.
    private static readonly Comparer<string> ByCodePoint = Comparer<string>.Create(
        (a, b) => Encoding.UTF8.GetBytes(a).AsSpan().SequenceCompareTo(Encoding.UTF8.GetBytes(b)));

    private static Map? InputError(List<Field> fields, Map input)
    {
        var declared = fields.Select(f => f.Name).ToHashSet(StringComparer.Ordinal);
        if (input.Keys.Where(k => !declared.Contains(k)).Order(ByCodePoint).FirstOrDefault() is { } unknown)
            return Error("unknown_field", unknown);
        foreach (var field in fields)
        {
            if (!input.TryGetValue(field.Name, out var value))
            {
                if (field.Optional) continue;
                return Error("missing_field", field.Name);
            }
            if (Problem(field, value) is { } problem) return Error(problem, field.Name);
        }
        return null;
    }

    private static string? Problem(Field field, object? value) => (field.Type, value) switch
    {
        (_, null) => field.Nullable ? null : "null_not_allowed",
        ("bool", bool) => null,
        ("int", long number) => number >= field.Min && number <= field.Max ? null : "out_of_range",
        ("int", BigInteger) => "out_of_range",
        ("string", string text) => field.Enum.Contains(text, StringComparer.Ordinal) ? null : "value_not_allowed",
        _ => "wrong_type",
    };
}
