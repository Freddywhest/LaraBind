# Type system

Automatic conversion is strict and schema-guided. The following mappings are candidates for the generated schema. Each direction must preserve declared semantics or return a conversion error identifying the failing field or index.

| Logical type | Mapping and constraints |
| --- | --- |
| Boolean | PHP bool, Rust bool and Go bool. Validate the ABI encoding. |
| Signed integer | PHP int when in range, Rust fixed-width integer, Go fixed-width integer. Use explicit ABI width and range checks. |
| Unsigned integer | Rust and Go unsigned values. PHP representations beyond its native range require an explicit lossless representation or rejection. |
| Floating point | PHP float, Rust f64, Go float64. Specify rejection or preservation of nonfinite values per schema. Reject lossy narrowing unless explicitly requested. |
| Text and binary | Validate UTF-8 for text. Preserve embedded NUL and arbitrary bytes for binary. PHP string may represent either according to the schema. |
| Nullable values | Explicit absence mapped to PHP null, Rust Option and a declared nullable Go representation. Distinguish absence from empty collections and from missing fields. |
| Collections | Lists preserve order. Maps constrain key types and check PHP numeric-string key coercion and duplicate/colliding keys. Reject ambiguous mixed arrays without a declared shape. |
| Records and enums | Typed fields and known discriminants. Validate required fields and nested depth. Use separate policy for compatible additions. |
| Dates and times | Agree encoding for instant, precision and timezone semantics before making a portability claim. |
| Objects and callbacks | Declared value record or opaque checked handle. Callbacks have typed signatures, lifecycle and affinity. |
| Errors | Structured failure with language-native wrapping, specified in [Error handling](ERROR_HANDLING.md). |

Schemas must declare conversion limits and optionality. Reject cyclic graphs in value mode unless a defined graph encoding is added. Preserve identity through a handle in reference mode. Complex types and unsigned values beyond PHP's range require fixture-backed validation before support.

## i64 options and lists

The binding schema now distinguishes optional_i64 and list_i64 from bytes. The ABI transports their payload as an owned or copied byte value. A missing optional value is zero bytes, and a present one is exactly eight little-endian two's-complement bytes. Lists concatenate the same eight-byte representation in order, with a maximum of 65,536 entries. An empty list is allowed. Generated decoder and input checks reject malformed lengths and invalid list elements. These are bounded binding codecs. The native ABI remains the in-process transport.

Use PHP ?int, Rust Option<i64> or Go *int64 for nullable i64. A PHP array is interpreted as a list only with an attached @param or @return list<int> declaration. Rust Vec<i64> and Go []int64 identify the list directly. PHP preserves signed extremes under the existing 64-bit PHP requirement.

## UTF-8 text lists

The list_text logical type maps to PHP array with a matching list<string> doc annotation, Rust Vec<String>, or Go []string. The PHP runtime checks the live annotations against the manifest. Each item is a four-byte unsigned little-endian byte length followed by that many UTF-8 bytes. An empty list has no bytes. An empty string has a zero-length prefix. The codec preserves order, Unicode and embedded NUL. It rejects invalid UTF-8, incomplete framing, more than 65,536 items or more than 512 KiB including prefixes. The C ABI still carries the list as bytes.

## Nullable UTF-8 text

The optional_text type maps to PHP ?string, Rust Option<String> and Go *string. The byte payload uses the text list framing above with exactly zero or one item. Null uses zero bytes. A present empty string uses four zero bytes. A present string may contain embedded NUL and at most 524,284 UTF-8 bytes. Additional frames, malformed lengths and invalid UTF-8 are errors. Rebuild discovery tools and regenerate bindings together before loading a manifest that declares this type. Previously excluded public nullable string functions may now be exported. Review the manifest and apply ignore directives where necessary.

## UTF-8 maps

Use a PHP array with matching `@param array<string,string> $values` and `@return array<string,string>` annotations, Rust `BTreeMap<String, String>` imported from std::collections or Go `map[string]string`. The map_text schema encodes alternating key and value frames using the text list codec. Keys are strictly increasing by UTF-8 byte order. Values preserve embedded NUL. Limits are 32,768 pairs and 512 KiB including length prefixes. Empty and nil Go maps encode as an empty map. Insertion order is not preserved. Integer keys and canonical signed 64-bit decimal strings are rejected because PHP coerces those keys. Regenerate the manifest and review automatic exports after upgrading.

## Extended value bindings

See [compiled examples](../tests/bindings/value_types.py) for PHP DTOs, Rust public structs, Go structs and enum declarations. Use LaraBind\UInt64::fromDecimal for unsigned values above PHP_INT_MAX. Use DateTimeImmutable for instants. PHP rejects sub-microsecond precision. A PHP float intended for f32 must round-trip exactly, including inside a record. For example, 1.25 is exact and 0.1 requires an explicit application decision to round first.

A generated PHP caller represents a native `Option<Option<i64>>` or `**int64` with null for outer absence, `new LaraBind\Some(null)` for inner absence and `new LaraBind\Some(0)` for a present zero. Ordinary optional inputs remain nullable PHP values. Map diagnostics identify sorted positions without exposing request keys. Generated bindings load the verified bundle's codec. Composer loads Runtime.php, which loads Attributes.php, leaving the bundled codec available for older generations.

### Recursive Rust links

An exported Rust record may include a public `Option<Box<Self>>` field or the equivalent with the record's own name. The field uses the existing optional record frame. PHP sees a nullable generated DTO, Go sees a pointer to the corresponding value record and Rust reconstructs the box on decode. Object identity is local to each copy. The depth limit applies to record and optional layers. Arbitrary boxed types and pointer graphs have no automatic mapping.
