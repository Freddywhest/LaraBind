<?php

declare(strict_types=1);

namespace LaraBind;

if (!class_exists(__NAMESPACE__ . '\\BindingCodec', false)) {

final class BindingCodec
{
    private const MAX_ITEMS = 65536;
    private const MAX_TEXT_LIST_BYTES = 512 * 1024;
    private const MAX_WIRE_BYTES = 4 * 1024 * 1024;
    private const MAX_DEPTH = 16;
    private const F32_MAX = 3.4028234663852886e+38;

    private const INT_BOUNDS = [
        'i8' => [-128, 127],
        'i16' => [-32768, 32767],
        'i32' => [-2147483648, 2147483647],
        'i64' => [PHP_INT_MIN, PHP_INT_MAX],
        'u8' => [0, 255],
        'u16' => [0, 65535],
        'u32' => [0, 4294967295],
    ];

    public static function encodeInt(int $value, string $tag, string $path = '$'): Value
    {
        self::checkInt($value, $tag, $path);
        return new Value(Value::I64, $value);
    }

    public static function decodeInt(Value $value, string $tag, string $path = '$'): int
    {
        if ($value->tag !== Value::I64 || !is_int($value->data)) {
            throw new \UnexpectedValueException("Invalid integer ABI tag at $path.");
        }
        self::checkInt($value->data, $tag, $path);
        return $value->data;
    }

    public static function checkInt(int $value, string $tag, string $path = '$'): int
    {
        [$min, $max] = self::INT_BOUNDS[$tag]
            ?? throw new \InvalidArgumentException("Unknown integer type $tag at $path.");
        if ($value < $min || $value > $max) {
            throw new \InvalidArgumentException("Integer out of $tag range at $path.");
        }
        return $value;
    }

    public static function encodeFloat(float $value, string $tag, string $path = '$'): Value
    {
        return new Value(Value::F64, self::checkFloat($value, $tag, $path));
    }

    public static function decodeFloat(Value $value, string $tag, string $path = '$'): float
    {
        if ($value->tag !== Value::F64 || !is_float($value->data)) {
            throw new \UnexpectedValueException("Invalid float ABI tag at $path.");
        }
        if (!is_finite($value->data)) {
            throw new \UnexpectedValueException("Non-finite float rejected for $tag at $path.");
        }
        if ($tag === 'f32') {
            if (abs($value->data) > self::F32_MAX) {
                throw new \UnexpectedValueException("Float exceeds f32 range at $path.");
            }
            if (unpack('g', pack('g', $value->data))[1] !== $value->data) {
                throw new \UnexpectedValueException("Lossy f32 conversion at $path.");
            }
        }
        return $value->data;
    }

    public static function checkFloat(float $value, string $tag, string $path = '$'): float
    {
        if (!is_finite($value)) {
            throw new \InvalidArgumentException("Non-finite float rejected for $tag at $path.");
        }
        if ($tag === 'f32') {
            if (abs($value) > self::F32_MAX) {
                throw new \InvalidArgumentException("Float exceeds f32 range at $path.");
            }
            if (unpack('g', pack('g', $value))[1] !== $value) {
                throw new \InvalidArgumentException("Lossy f32 conversion at $path.");
            }
        }
        return $value;
    }

    public static function encodeU64(UInt64 $value): Value
    {
        return new Value(Value::BYTES, $value->toLittleEndianBytes());
    }

    public static function decodeU64(Value $value, string $path = '$'): UInt64
    {
        $bytes = self::bytes($value);
        if (strlen($bytes) !== 8) {
            throw new \UnexpectedValueException("Invalid u64 byte length at $path.");
        }
        return UInt64::fromLittleEndianBytes($bytes);
    }

    public static function encodeInstant(\DateTimeImmutable $value): Value
    {
        $utc = $value->setTimezone(new \DateTimeZone('UTC'));
        $seconds = (int) $utc->format('U');
        $nanos = ((int) $utc->format('u')) * 1000;
        return new Value(Value::BYTES, pack('PV', $seconds, $nanos));
    }

    public static function decodeInstant(Value $value, string $path = '$'): \DateTimeImmutable
    {
        $bytes = self::bytes($value);
        if (strlen($bytes) !== 12) {
            throw new \UnexpectedValueException("Invalid instant payload length at $path.");
        }
        return self::instantFromBytes($bytes, 0, $path);
    }

    private static function instantFromBytes(string $bytes, int $offset, string $path): \DateTimeImmutable
    {
        $seconds = unpack('P', $bytes, $offset)[1];
        $nanos = unpack('V', $bytes, $offset + 8)[1];
        if ($nanos > 999_999_999) {
            throw new \UnexpectedValueException("Invalid instant nanoseconds at $path.");
        }
        if ($nanos % 1000 !== 0) {
            throw new \UnexpectedValueException(
                "Instant sub-microsecond precision ($nanos ns) cannot convert losslessly to PHP DateTimeImmutable at $path."
            );
        }
        $micros = intdiv($nanos, 1000);
        $utc = new \DateTimeZone('UTC');
        $dt = (new \DateTimeImmutable('@' . $seconds))->setTimezone($utc);
        return $micros === 0 ? $dt : $dt->modify("+{$micros} microseconds");
    }

    /**
     * Encode any recursive compound, record or enum schema into a bounded BYTES Value.
     *
     * @param array<string, array<string, mixed>> $types
     */
    public static function encodeSchema(mixed $value, string $tag, array $types = [], string $path = '$'): Value
    {
        $buffer = '';
        self::writeItem($buffer, $value, self::expandLegacy($tag), $types, $path, 0, []);
        return new Value(Value::BYTES, $buffer);
    }

    /**
     * Decode any recursive compound, record or enum schema from a bounded BYTES Value.
     *
     * @param array<string, array<string, mixed>> $types
     */
    public static function decodeSchema(Value $value, string $tag, array $types = [], string $path = '$'): mixed
    {
        $bytes = self::bytes($value);
        $length = strlen($bytes);
        if ($length > self::MAX_WIRE_BYTES) {
            throw new \UnexpectedValueException("Oversized wire payload at $path.");
        }
        $offset = 0;
        $decoded = self::readItem($bytes, $length, $offset, self::expandLegacy($tag), $types, $path, 0);
        if ($offset !== $length) {
            throw new \UnexpectedValueException("Trailing bytes in wire payload at $path.");
        }
        return $decoded;
    }

    private static function expandLegacy(string $tag): string
    {
        return match ($tag) {
            'optional_i64' => 'optional<i64>',
            'optional_text' => 'optional<text>',
            'list_i64' => 'list<i64>',
            'list_text' => 'list<text>',
            'map_text' => 'map<text,text>',
            default => $tag,
        };
    }

    private static function appendBytes(string &$buffer, string $chunk, string $path): void
    {
        if (strlen($chunk) > self::MAX_WIRE_BYTES - strlen($buffer)) {
            throw new \InvalidArgumentException("Wire payload exceeds 4 MiB limit at $path.");
        }
        $buffer .= $chunk;
    }

    /**
     * @param array<string, array<string, mixed>> $types
     * @param array<int, true> $seen
     */
    private static function writeItem(
        string &$buffer,
        mixed $value,
        string $tag,
        array $types,
        string $path,
        int $depth,
        array $seen,
    ): void {
        if ($depth > self::MAX_DEPTH) {
            throw new \InvalidArgumentException("Maximum nesting depth " . self::MAX_DEPTH . " exceeded at $path.");
        }
        $tag = self::expandLegacy($tag);
        if ($tag === 'bool') {
            if (!is_bool($value)) {
                throw new \InvalidArgumentException("Expected bool at $path.");
            }
            self::appendBytes($buffer, $value ? "\x01" : "\x00", $path);
            return;
        }
        if (isset(self::INT_BOUNDS[$tag])) {
            if (!is_int($value)) {
                throw new \InvalidArgumentException("Expected int ($tag) at $path.");
            }
            self::checkInt($value, $tag, $path);
            $packed = match ($tag) {
                'i8' => pack('c', $value),
                'u8' => pack('C', $value),
                'i16' => substr(pack('v', $value & 0xffff), 0, 2),
                'u16' => pack('v', $value),
                'i32' => substr(pack('V', $value & 0xffffffff), 0, 4),
                'u32' => pack('V', $value),
                'i64' => pack('P', $value),
            };
            self::appendBytes($buffer, $packed, $path);
            return;
        }
        if ($tag === 'u64') {
            if (!$value instanceof UInt64) {
                throw new \InvalidArgumentException("Expected LaraBind\\UInt64 at $path.");
            }
            self::appendBytes($buffer, $value->toLittleEndianBytes(), $path);
            return;
        }
        if ($tag === 'f32' || $tag === 'f64') {
            if (!is_float($value) && !is_int($value)) {
                throw new \InvalidArgumentException("Expected float ($tag) at $path.");
            }
            if (is_int($value) && ((float) $value >= 9223372036854775808.0 || (int) (float) $value !== $value)) {
                throw new \InvalidArgumentException("Lossy integer to float conversion at $path.");
            }
            $checked = self::checkFloat((float) $value, $tag, $path);
            self::appendBytes($buffer, $tag === 'f32' ? pack('g', $checked) : pack('e', $checked), $path);
            return;
        }
        if ($tag === 'text') {
            if (!is_string($value) || preg_match('//u', $value) !== 1) {
                throw new \InvalidArgumentException("Expected valid UTF-8 string at $path.");
            }
            self::appendBytes($buffer, pack('V', strlen($value)) . $value, $path);
            return;
        }
        if ($tag === 'bytes') {
            if (!is_string($value)) {
                throw new \InvalidArgumentException("Expected byte string at $path.");
            }
            self::appendBytes($buffer, pack('V', strlen($value)) . $value, $path);
            return;
        }
        if ($tag === 'instant') {
            if (!$value instanceof \DateTimeImmutable) {
                throw new \InvalidArgumentException("Expected DateTimeImmutable at $path.");
            }
            $utc = $value->setTimezone(new \DateTimeZone('UTC'));
            self::appendBytes($buffer, pack('PV', (int) $utc->format('U'), ((int) $utc->format('u')) * 1000), $path);
            return;
        }
        if (str_starts_with($tag, 'optional<') && str_ends_with($tag, '>')) {
            $inner = substr($tag, 9, -1);
            if ($value === null) {
                self::appendBytes($buffer, "\x00", $path);
            } else {
                self::appendBytes($buffer, "\x01", $path);
                if (str_starts_with(self::expandLegacy($inner), 'optional<')) {
                    if (!$value instanceof Some) {
                        throw new \InvalidArgumentException("Expected nested option wrapper at $path.");
                    }
                    $value = $value->value;
                }
                self::writeItem($buffer, $value, $inner, $types, $path, $depth + 1, $seen);
            }
            return;
        }
        if (str_starts_with($tag, 'list<') && str_ends_with($tag, '>')) {
            if (!is_array($value) || !array_is_list($value)) {
                throw new \InvalidArgumentException("Expected list array at $path.");
            }
            $count = count($value);
            if ($count > self::MAX_ITEMS) {
                throw new \InvalidArgumentException("List exceeds " . self::MAX_ITEMS . " items at $path.");
            }
            $inner = substr($tag, 5, -1);
            self::appendBytes($buffer, pack('V', $count), $path);
            foreach ($value as $idx => $item) {
                self::writeItem($buffer, $item, $inner, $types, "{$path}[{$idx}]", $depth + 1, $seen);
            }
            return;
        }
        if (str_starts_with($tag, 'map<') && str_ends_with($tag, '>')) {
            if (!is_array($value)) {
                throw new \InvalidArgumentException("Expected map array at $path.");
            }
            $count = count($value);
            if ($count > self::MAX_ITEMS / 2) {
                throw new \InvalidArgumentException("Map exceeds 32768 entries at $path.");
            }
            [$keyTag, $valTag] = self::splitMap($tag, $path);
            if ($keyTag === 'text') {
                foreach ($value as $k => $_) {
                    if (!is_string($k) || self::isCoercedIntKey($k)) {
                        throw new \InvalidArgumentException("Invalid or numeric-coerced string map key at $path.");
                    }
                }
                ksort($value, SORT_STRING);
                self::appendBytes($buffer, pack('V', $count), $path);
                $i = 0;
                foreach ($value as $k => $v) {
                    self::writeItem($buffer, $k, 'text', $types, $path, $depth + 1, $seen);
                    self::writeItem($buffer, $v, $valTag, $types, "{$path}[{$i}]", $depth + 1, $seen);
                    ++$i;
                }
                return;
            }
            if ($keyTag === 'i64') {
                foreach ($value as $k => $_) {
                    if (!is_int($k)) {
                        throw new \InvalidArgumentException("Integer map requires int keys at $path.");
                    }
                }
                ksort($value, SORT_REGULAR);
                self::appendBytes($buffer, pack('V', $count), $path);
                $i = 0;
                foreach ($value as $k => $v) {
                    self::writeItem($buffer, $k, 'i64', $types, $path, $depth + 1, $seen);
                    self::writeItem($buffer, $v, $valTag, $types, "{$path}[{$i}]", $depth + 1, $seen);
                    ++$i;
                }
                return;
            }
            throw new \InvalidArgumentException("Unsupported map key type $keyTag at $path.");
        }
        if (str_starts_with($tag, 'record:')) {
            $meta = $types[$tag] ?? throw new \InvalidArgumentException("Unknown record schema $tag at $path.");
            $class = $meta['php_class'] ?? throw new \InvalidArgumentException("Missing PHP class for $tag at $path.");
            if (!is_object($value) || !$value instanceof $class) {
                throw new \InvalidArgumentException("Expected instance of $class at $path.");
            }
            $oid = spl_object_id($value);
            if (isset($seen[$oid])) {
                throw new \InvalidArgumentException("Cyclic object graph rejected at $path.");
            }
            $seen[$oid] = true;
            foreach ($meta['fields'] as $field) {
                $prop = $field['php_name'] ?? $field['name'];
                self::writeItem($buffer, $value->$prop, $field['type'], $types, "{$path}.{$field['name']}", $depth + 1, $seen);
            }
            return;
        }
        if (str_starts_with($tag, 'enum:')) {
            $meta = $types[$tag] ?? throw new \InvalidArgumentException("Unknown enum schema $tag at $path.");
            $class = $meta['php_class'] ?? throw new \InvalidArgumentException("Missing PHP enum for $tag at $path.");
            if (!is_object($value) || !$value instanceof $class || !$value instanceof \UnitEnum) {
                throw new \InvalidArgumentException("Expected enum $class at $path.");
            }
            $index = array_search($value->name, $meta['variants'], true);
            if ($index === false) {
                throw new \InvalidArgumentException("Unknown enum variant {$value->name} for $class at $path.");
            }
            self::appendBytes($buffer, pack('V', $index), $path);
            return;
        }
        throw new \InvalidArgumentException("Unsupported schema tag $tag at $path.");
    }

    /**
     * @param array<string, array<string, mixed>> $types
     */
    private static function readItem(
        string $bytes,
        int $length,
        int &$offset,
        string $tag,
        array $types,
        string $path,
        int $depth,
    ): mixed {
        if ($depth > self::MAX_DEPTH) {
            throw new \UnexpectedValueException("Maximum nesting depth " . self::MAX_DEPTH . " exceeded at $path.");
        }
        $tag = self::expandLegacy($tag);
        if ($tag === 'bool') {
            self::requireBytes($length, $offset, 1, $path);
            $b = ord($bytes[$offset++]);
            if ($b > 1) {
                throw new \UnexpectedValueException("Invalid boolean byte $b at $path.");
            }
            return $b === 1;
        }
        if (isset(self::INT_BOUNDS[$tag])) {
            return match ($tag) {
                'i8' => (static function () use ($bytes, $length, &$offset, $path): int {
                    self::requireBytes($length, $offset, 1, $path);
                    $v = unpack('c', $bytes, $offset)[1];
                    $offset += 1;
                    return $v;
                })(),
                'u8' => (static function () use ($bytes, $length, &$offset, $path): int {
                    self::requireBytes($length, $offset, 1, $path);
                    return ord($bytes[$offset++]);
                })(),
                'i16' => (static function () use ($bytes, $length, &$offset, $path): int {
                    self::requireBytes($length, $offset, 2, $path);
                    $u = unpack('v', $bytes, $offset)[1];
                    $offset += 2;
                    return $u >= 0x8000 ? $u - 0x10000 : $u;
                })(),
                'u16' => (static function () use ($bytes, $length, &$offset, $path): int {
                    self::requireBytes($length, $offset, 2, $path);
                    $u = unpack('v', $bytes, $offset)[1];
                    $offset += 2;
                    return $u;
                })(),
                'i32' => (static function () use ($bytes, $length, &$offset, $path): int {
                    self::requireBytes($length, $offset, 4, $path);
                    $u = unpack('V', $bytes, $offset)[1];
                    $offset += 4;
                    return $u >= 0x80000000 ? $u - 0x100000000 : $u;
                })(),
                'u32' => (static function () use ($bytes, $length, &$offset, $path): int {
                    self::requireBytes($length, $offset, 4, $path);
                    $u = unpack('V', $bytes, $offset)[1];
                    $offset += 4;
                    return $u;
                })(),
                'i64' => (static function () use ($bytes, $length, &$offset, $path): int {
                    self::requireBytes($length, $offset, 8, $path);
                    $v = unpack('P', $bytes, $offset)[1];
                    $offset += 8;
                    return $v;
                })(),
            };
        }
        if ($tag === 'u64') {
            self::requireBytes($length, $offset, 8, $path);
            $slice = substr($bytes, $offset, 8);
            $offset += 8;
            return UInt64::fromLittleEndianBytes($slice);
        }
        if ($tag === 'f32') {
            self::requireBytes($length, $offset, 4, $path);
            $v = unpack('g', $bytes, $offset)[1];
            $offset += 4;
            if (!is_finite($v)) {
                throw new \UnexpectedValueException("Non-finite f32 rejected at $path.");
            }
            return $v;
        }
        if ($tag === 'f64') {
            self::requireBytes($length, $offset, 8, $path);
            $v = unpack('e', $bytes, $offset)[1];
            $offset += 8;
            if (!is_finite($v)) {
                throw new \UnexpectedValueException("Non-finite f64 rejected at $path.");
            }
            return $v;
        }
        if ($tag === 'text') {
            self::requireBytes($length, $offset, 4, $path);
            $size = unpack('V', $bytes, $offset)[1];
            $offset += 4;
            self::requireBytes($length, $offset, $size, $path);
            $item = substr($bytes, $offset, $size);
            $offset += $size;
            if (preg_match('//u', $item) !== 1) {
                throw new \UnexpectedValueException("Invalid UTF-8 at $path.");
            }
            return $item;
        }
        if ($tag === 'bytes') {
            self::requireBytes($length, $offset, 4, $path);
            $size = unpack('V', $bytes, $offset)[1];
            $offset += 4;
            self::requireBytes($length, $offset, $size, $path);
            $item = substr($bytes, $offset, $size);
            $offset += $size;
            return $item;
        }
        if ($tag === 'instant') {
            self::requireBytes($length, $offset, 12, $path);
            $dt = self::instantFromBytes($bytes, $offset, $path);
            $offset += 12;
            return $dt;
        }
        if (str_starts_with($tag, 'optional<') && str_ends_with($tag, '>')) {
            self::requireBytes($length, $offset, 1, $path);
            $present = ord($bytes[$offset++]);
            if ($present === 0) {
                return null;
            }
            if ($present !== 1) {
                throw new \UnexpectedValueException("Invalid optional presence tag $present at $path.");
            }
            $inner = substr($tag, 9, -1);
            $item = self::readItem($bytes, $length, $offset, $inner, $types, $path, $depth + 1);
            return str_starts_with(self::expandLegacy($inner), 'optional<') ? new Some($item) : $item;
        }
        if (str_starts_with($tag, 'list<') && str_ends_with($tag, '>')) {
            self::requireBytes($length, $offset, 4, $path);
            $count = unpack('V', $bytes, $offset)[1];
            $offset += 4;
            if ($count > self::MAX_ITEMS) {
                throw new \UnexpectedValueException("List count $count exceeds limit at $path.");
            }
            $inner = substr($tag, 5, -1);
            $out = [];
            for ($i = 0; $i < $count; ++$i) {
                $out[] = self::readItem($bytes, $length, $offset, $inner, $types, "{$path}[{$i}]", $depth + 1);
            }
            return $out;
        }
        if (str_starts_with($tag, 'map<') && str_ends_with($tag, '>')) {
            self::requireBytes($length, $offset, 4, $path);
            $count = unpack('V', $bytes, $offset)[1];
            $offset += 4;
            if ($count > self::MAX_ITEMS / 2) {
                throw new \UnexpectedValueException("Map count $count exceeds limit at $path.");
            }
            [$keyTag, $valTag] = self::splitMap($tag, $path);
            $out = [];
            $hasPrev = false;
            $prevKey = null;
            for ($i = 0; $i < $count; ++$i) {
                if ($keyTag === 'text') {
                    $k = self::readItem($bytes, $length, $offset, 'text', $types, $path, $depth + 1);
                    if (self::isCoercedIntKey($k) || ($hasPrev && strcmp($prevKey, $k) >= 0)) {
                        throw new \UnexpectedValueException("Invalid or unsorted string map key at $path.");
                    }
                    $prevKey = $k;
                    $hasPrev = true;
                    $out[$k] = self::readItem($bytes, $length, $offset, $valTag, $types, "{$path}[{$i}]", $depth + 1);
                } elseif ($keyTag === 'i64') {
                    $k = self::readItem($bytes, $length, $offset, 'i64', $types, $path, $depth + 1);
                    if ($hasPrev && $prevKey >= $k) {
                        throw new \UnexpectedValueException("Unsorted or duplicate integer map key at $path.");
                    }
                    $prevKey = $k;
                    $hasPrev = true;
                    $out[$k] = self::readItem($bytes, $length, $offset, $valTag, $types, "{$path}[{$i}]", $depth + 1);
                } else {
                    throw new \UnexpectedValueException("Unsupported map key type $keyTag at $path.");
                }
            }
            return $out;
        }
        if (str_starts_with($tag, 'record:')) {
            $meta = $types[$tag] ?? throw new \UnexpectedValueException("Unknown record schema $tag at $path.");
            $class = $meta['php_class'] ?? throw new \UnexpectedValueException("Missing PHP class for $tag at $path.");
            $args = [];
            foreach ($meta['fields'] as $field) {
                $args[] = self::readItem($bytes, $length, $offset, $field['type'], $types, "{$path}.{$field['name']}", $depth + 1);
            }
            return new $class(...$args);
        }
        if (str_starts_with($tag, 'enum:')) {
            $meta = $types[$tag] ?? throw new \UnexpectedValueException("Unknown enum schema $tag at $path.");
            $class = $meta['php_class'] ?? throw new \UnexpectedValueException("Missing PHP enum for $tag at $path.");
            self::requireBytes($length, $offset, 4, $path);
            $index = unpack('V', $bytes, $offset)[1];
            $offset += 4;
            $variantName = $meta['variants'][$index] ?? null;
            if ($variantName === null) {
                throw new \UnexpectedValueException("Unknown enum discriminant $index for $class at $path.");
            }
            foreach ($class::cases() as $case) {
                if ($case->name === $variantName) {
                    return $case;
                }
            }
            throw new \UnexpectedValueException("Missing PHP enum case $variantName on $class at $path.");
        }
        throw new \UnexpectedValueException("Unsupported schema tag $tag at $path.");
    }

    /** @return array{string, string} */
    private static function splitMap(string $tag, string $path): array
    {
        $inner = substr($tag, 4, -1);
        $comma = strpos($inner, ',');
        if ($comma === false) {
            throw new \InvalidArgumentException("Malformed map schema $tag at $path.");
        }
        return [substr($inner, 0, $comma), substr($inner, $comma + 1)];
    }

    private static function isCoercedIntKey(string $key): bool
    {
        return (string) (int) $key === $key;
    }

    private static function requireBytes(int $length, int $offset, int $needed, string $path): void
    {
        if ($needed < 0 || $needed > $length - $offset) {
            throw new \UnexpectedValueException("Truncated wire frame at $path.");
        }
    }

    /** @param array<string,string> $values */
    public static function encodeTextMap(array $values): Value
    {
        if (count($values) > self::MAX_ITEMS / 2) {
            throw new \InvalidArgumentException('Oversized text map.');
        }
        ksort($values, SORT_STRING);
        $frames = [];
        foreach ($values as $key => $item) {
            if (!is_string($key) || !is_string($item)) {
                throw new \InvalidArgumentException('Text maps require string keys and values.');
            }
            $frames[] = $key;
            $frames[] = $item;
        }
        return self::encodeTextList($frames);
    }

    /** @return array<string,string> */
    public static function decodeTextMap(Value $value): array
    {
        $frames = self::decodeTextList($value);
        $result = [];
        for ($i = 0; $i < count($frames); $i += 2) {
            $key = $frames[$i];
            if (!isset($frames[$i + 1]) || (string) (int) $key === $key
                || ($i > 0 && strcmp($frames[$i - 2], $key) >= 0)) {
                throw new \UnexpectedValueException('Invalid text map frames.');
            }
            $result[$key] = $frames[$i + 1];
        }
        return $result;
    }

    public static function encodeOptionalText(?string $value): Value
    {
        return self::encodeTextList($value === null ? [] : [$value]);
    }

    public static function decodeOptionalText(Value $value): ?string
    {
        $values = self::decodeTextList($value);
        if (count($values) > 1) {
            throw new \InvalidArgumentException('Expected at most one text value.');
        }
        return $values[0] ?? null;
    }

    public static function encodeOptional(?int $value): Value
    {
        return new Value(Value::BYTES, $value === null ? '' : pack('P', $value));
    }

    public static function decodeOptional(Value $value): ?int
    {
        $bytes = self::bytes($value);
        if ($bytes === '') {
            return null;
        }
        if (strlen($bytes) !== 8) {
            throw new \UnexpectedValueException('Invalid optional i64 binding value.');
        }
        return unpack('P', $bytes)[1];
    }

    /** @param list<int> $values */
    public static function encodeList(array $values): Value
    {
        if (!array_is_list($values) || count($values) > self::MAX_ITEMS) {
            throw new \InvalidArgumentException('Expected a list of at most 65536 i64 values.');
        }
        $encoded = '';
        foreach ($values as $value) {
            if (!is_int($value)) {
                throw new \InvalidArgumentException('Expected an integer in the i64 list.');
            }
            $encoded .= pack('P', $value);
        }
        return new Value(Value::BYTES, $encoded);
    }

    /** @return list<int> */
    public static function decodeList(Value $value): array
    {
        $bytes = self::bytes($value);
        $length = strlen($bytes);
        if ($length % 8 !== 0 || $length > self::MAX_ITEMS * 8) {
            throw new \UnexpectedValueException('Invalid i64 list binding value.');
        }
        return array_values(unpack('P*', $bytes));
    }

    /** @param list<string> $values */
    public static function encodeTextList(array $values): Value
    {
        if (!array_is_list($values) || count($values) > self::MAX_ITEMS) {
            throw new \InvalidArgumentException('Expected a bounded list of UTF-8 strings.');
        }
        $encoded = '';
        foreach ($values as $value) {
            if (!is_string($value) || strlen($value) > self::MAX_TEXT_LIST_BYTES - strlen($encoded) - 4
                || preg_match('//u', $value) !== 1) {
                throw new \InvalidArgumentException('Invalid or oversized UTF-8 text list item.');
            }
            $encoded .= pack('V', strlen($value)) . $value;
        }
        return new Value(Value::BYTES, $encoded);
    }

    /** @return list<string> */
    public static function decodeTextList(Value $value): array
    {
        $bytes = self::bytes($value);
        $length = strlen($bytes);
        if ($length > self::MAX_TEXT_LIST_BYTES) {
            throw new \UnexpectedValueException('Oversized text list payload.');
        }
        $values = [];
        for ($offset = 0; $offset < $length;) {
            if ($length - $offset < 4 || count($values) === self::MAX_ITEMS) {
                throw new \UnexpectedValueException('Invalid text list framing.');
            }
            $size = unpack('V', $bytes, $offset)[1];
            $offset += 4;
            if ($size > $length - $offset) {
                throw new \UnexpectedValueException('Truncated text list item.');
            }
            $item = substr($bytes, $offset, $size);
            if (preg_match('//u', $item) !== 1) {
                throw new \UnexpectedValueException('Invalid UTF-8 in text list item.');
            }
            $values[] = $item;
            $offset += $size;
        }
        return $values;
    }

    private static function bytes(Value $value): string
    {
        if ($value->tag !== Value::BYTES) {
            throw new \UnexpectedValueException('Expected a byte-backed binding value.');
        }
        return $value->data;
    }
}

class_alias(BindingCodec::class, 'PolyBind\\BindingCodec');

}
