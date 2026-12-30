using System.Globalization;
using System.Numerics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using YamlDotNet.Core;
using YamlDotNet.Core.Events;

namespace Protabyte.Specification;

/// <summary>The document cannot be read without guessing.</summary>
public sealed class DataException(string message) : Exception(message);

/// <summary>
/// Restricted YAML and JSON reading, canonical JSON, and digests. A document is a tree of
/// dictionary, list, string, long, bool and null. JSON requests may also hold BigInteger
/// (an integer beyond 64 bits) or double (any other number); neither is allowed in a document.
/// </summary>
public static partial class Tree
{
    /// <summary>2^53 - 1, the largest integer every JSON reader agrees on.</summary>
    public const long SafeMax = 9007199254740991;

    [GeneratedRegex(@"\A-?(0|[1-9][0-9]*)\z")]
    private static partial Regex Integer();

    [GeneratedRegex(@"\A([-+]?(\.[0-9]+|[0-9][0-9_]*(\.[0-9]*)?)([eE][-+]?[0-9]+)?|0[xob][0-9A-Fa-f]+|~|[-+]?\.(inf|nan)|null|true|false|yes|no|on|off|y|n)\z", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex Ambiguous();

    /// <summary>Places where YAML libraries were seen to disagree: control characters, halves of surrogate pairs, and a comment that touches a quote.</summary>
    [GeneratedRegex(@"[\x00-\x09\x0B\x0C\x0E-\x1F\x7F]|\\u[dD][89A-Fa-f]|[""']#")]
    private static partial Regex Disputed();

    private const int MaxDepth = 64;
    private static readonly UTF8Encoding StrictUtf8 = new(encoderShouldEmitUTF8Identifier: false, throwOnInvalidBytes: true);

    /// <summary>UTF-8 without a byte order mark. Nothing is replaced or skipped.</summary>
    public static string Decode(byte[] data)
    {
        if (data.AsSpan().StartsWith(Encoding.UTF8.Preamble)) throw new DataException("the text starts with a byte order mark");
        try
        {
            return StrictUtf8.GetString(data);
        }
        catch (DecoderFallbackException)
        {
            throw new DataException("the text is not valid UTF-8");
        }
    }

    /// <summary>For authors only. What is evaluated and verified is the exported JSON.</summary>
    public static object? ParseYaml(string text)
    {
        if (Disputed().Match(text) is { Success: true } disputed)
            throw new DataException($"YAML libraries read {JsonSerializer.Serialize(disputed.Value)} differently: write it another way");
        try
        {
            var parser = new Parser(new StringReader(text));
            parser.Consume<StreamStart>();
            if (!parser.TryConsume<DocumentStart>(out _)) throw new DataException("the document is empty");
            var root = Node(parser, 1);
            parser.Consume<DocumentEnd>();
            if (!parser.TryConsume<StreamEnd>(out _)) throw new DataException("only one document is allowed");
            return root;
        }
        catch (YamlException error)
        {
            throw new DataException("invalid YAML: " + error.Message);
        }
    }

    private static object? Node(IParser parser, int depth)
    {
        if (parser.Accept<AnchorAlias>(out _)) throw new DataException("anchors and aliases are not allowed");
        if (parser.Accept<NodeEvent>(out var start))
        {
            if (!start.Anchor.IsEmpty) throw new DataException("anchors and aliases are not allowed");
            if (!start.Tag.IsEmpty) throw new DataException("tags are not allowed");
        }
        if (parser.TryConsume<Scalar>(out var scalar))
            return scalar.Style == ScalarStyle.Plain ? Plain(scalar.Value) : scalar.Value;
        if (depth > MaxDepth) throw new DataException($"nested deeper than {MaxDepth}");
        if (parser.TryConsume<SequenceStart>(out _))
        {
            var items = new List<object?>();
            while (!parser.TryConsume<SequenceEnd>(out _)) items.Add(Node(parser, depth + 1));
            return items;
        }
        parser.Consume<MappingStart>();
        var map = new Dictionary<string, object?>(StringComparer.Ordinal);
        while (!parser.TryConsume<MappingEnd>(out _))
        {
            if (Node(parser, depth + 1) is not string key) throw new DataException("mapping keys must be text");
            if (map.ContainsKey(key)) throw new DataException($"duplicate key '{key}'");
            map[key] = Node(parser, depth + 1);
        }
        return map;
    }

    private static object? Plain(string value)
    {
        switch (value)
        {
            case "null": return null;
            case "true": return true;
            case "false": return false;
        }
        if (Integer().IsMatch(value) && value != "-0")
            return long.TryParse(value, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out var number)
                ? number
                : throw new DataException($"integer {value} is outside the safe range");
        if (value.Length == 0 || Ambiguous().IsMatch(value))
            throw new DataException($"ambiguous unquoted value '{value}': quote it");
        return value;
    }

    public static object? ParseJson(string text)
    {
        try
        {
            using var document = JsonDocument.Parse(text, new JsonDocumentOptions { AllowDuplicateProperties = false, MaxDepth = MaxDepth });
            return FromJson(document.RootElement);
        }
        catch (Exception error) when (error is JsonException or InvalidOperationException)
        {
            throw new DataException("invalid JSON: " + error.Message);
        }
    }

    private static object? FromJson(JsonElement element)
    {
        switch (element.ValueKind)
        {
            case JsonValueKind.Null: return null;
            case JsonValueKind.True: return true;
            case JsonValueKind.False: return false;
            case JsonValueKind.String: return element.GetString();
            case JsonValueKind.Array: return element.EnumerateArray().Select(FromJson).ToList();
            case JsonValueKind.Object:
                return element.EnumerateObject().ToDictionary(p => p.Name, p => FromJson(p.Value), StringComparer.Ordinal);
        }
        var raw = element.GetRawText();
        if (!Integer().IsMatch(raw)) return element.GetDouble();
        var number = BigInteger.Parse(raw, CultureInfo.InvariantCulture);
        if (number >= long.MinValue && number <= long.MaxValue) return (long)number;
        return number;
    }

    /// <summary>The RFC 8785 form, for trees with ASCII keys and integers in the safe range.</summary>
    public static string Canonical(object? value)
    {
        var builder = new StringBuilder();
        Write(builder, value);
        return builder.ToString();
    }

    public static string Digest(object? value) =>
        Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(Canonical(value))));

    private static void Write(StringBuilder builder, object? value)
    {
        switch (value)
        {
            case null: builder.Append("null"); break;
            case bool flag: builder.Append(flag ? "true" : "false"); break;
            case long number when number is >= -SafeMax and <= SafeMax:
                builder.Append(number.ToString(CultureInfo.InvariantCulture));
                break;
            case string text: WriteText(builder, text); break;
            case List<object?> items:
                builder.Append('[');
                for (var i = 0; i < items.Count; i++)
                {
                    if (i > 0) builder.Append(',');
                    Write(builder, items[i]);
                }
                builder.Append(']');
                break;
            case Dictionary<string, object?> map:
                builder.Append('{');
                var first = true;
                foreach (var key in map.Keys.Order(StringComparer.Ordinal))
                {
                    if (!Ascii.IsValid(key)) throw new DataException($"key '{key}' is not ASCII");
                    if (!first) builder.Append(',');
                    first = false;
                    WriteText(builder, key);
                    builder.Append(':');
                    Write(builder, map[key]);
                }
                builder.Append('}');
                break;
            default: throw new DataException($"{value} is not allowed in a document");
        }
    }

    private static void WriteText(StringBuilder builder, string text)
    {
        builder.Append('"');
        for (var i = 0; i < text.Length; i++)
        {
            var c = text[i];
            if (char.IsSurrogate(c))
            {
                if (i + 1 >= text.Length || !char.IsSurrogatePair(c, text[i + 1]))
                    throw new DataException("text contains an unpaired surrogate");
                builder.Append(c).Append(text[++i]);
                continue;
            }
            builder.Append(c switch
            {
                '"' => "\\\"",
                '\\' => "\\\\",
                '\b' => "\\b",
                '\f' => "\\f",
                '\n' => "\\n",
                '\r' => "\\r",
                '\t' => "\\t",
                < ' ' => "\\u" + ((int)c).ToString("x4", CultureInfo.InvariantCulture),
                _ => c.ToString(),
            });
        }
        builder.Append('"');
    }
}
