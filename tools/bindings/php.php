<?php

declare(strict_types=1);

function tokenId(array|string $token): int
{
    return is_array($token) ? $token[0] : 0;
}

function tokenText(array|string $token): string
{
    return is_array($token) ? $token[1] : $token;
}

const INT_REFINEMENTS = [
    'i8' => 'i8',
    'int<-128,127>' => 'i8',
    'i16' => 'i16',
    'int<-32768,32767>' => 'i16',
    'i32' => 'i32',
    'int<-2147483648,2147483647>' => 'i32',
    'i64' => 'i64',
    'int' => 'i64',
    'u8' => 'u8',
    'int<0,255>' => 'u8',
    'u16' => 'u16',
    'int<0,65535>' => 'u16',
    'u32' => 'u32',
    'int<0,4294967295>' => 'u32',
];

function canonicalOptional(string $inner): string
{
    return match ($inner) {
        'i64' => 'optional_i64',
        'text' => 'optional_text',
        default => "optional<$inner>",
    };
}

function canonicalList(string $inner): string
{
    return match ($inner) {
        'i64' => 'list_i64',
        'text' => 'list_text',
        default => "list<$inner>",
    };
}

function canonicalMap(string $key, string $val): string
{
    if ($key === 'text' && $val === 'text') {
        return 'map_text';
    }
    return "map<$key,$val>";
}

function resolvePhpClassName(string $raw, string $namespace, array $uses): string
{
    $trimmed = trim($raw);
    if (str_starts_with($trimmed, '\\')) {
        return ltrim($trimmed, '\\');
    }
    $parts = explode('\\', $trimmed, 2);
    if (isset($uses[$parts[0]])) {
        return count($parts) === 1 ? $uses[$parts[0]] : $uses[$parts[0]] . '\\' . $parts[1];
    }
    return $namespace . $trimmed;
}

function mapNamedClass(string $fqn): string
{
    $lower = strtolower($fqn);
    if ($lower === 'datetimeimmutable') {
        return 'instant';
    }
    if ($lower === 'larabind\\uint64' || $lower === 'polybind\\uint64') {
        return 'u64';
    }
    return "ref:php:$fqn";
}

function splitTopLevelUnion(string $expr): array
{
    $parts = [];
    $depth = 0;
    $start = 0;
    $len = strlen($expr);
    for ($i = 0; $i < $len; ++$i) {
        $ch = $expr[$i];
        if ($ch === '<') {
            ++$depth;
        } elseif ($ch === '>') {
            --$depth;
        } elseif ($ch === '|' && $depth === 0) {
            $parts[] = trim(substr($expr, $start, $i - $start));
            $start = $i + 1;
        }
    }
    $parts[] = trim(substr($expr, $start));
    return $parts;
}

function splitTopLevelComma(string $expr): ?array
{
    $depth = 0;
    $len = strlen($expr);
    for ($i = 0; $i < $len; ++$i) {
        $ch = $expr[$i];
        if ($ch === '<') {
            ++$depth;
        } elseif ($ch === '>') {
            --$depth;
        } elseif ($ch === ',' && $depth === 0) {
            $left = trim(substr($expr, 0, $i));
            $right = trim(substr($expr, $i + 1));
            if ($left === '' || $right === '' || str_contains($right, ',') && splitTopLevelComma($right) !== null) {
                // Only two type arguments allowed for array<K, V>
            }
            return [$left, $right];
        }
    }
    return null;
}

function parseDocTypeExpr(string $expr, string $namespace, array $uses, int $depth = 0): ?string
{
    if ($depth > 16) {
        return null;
    }
    $expr = trim($expr);
    if ($expr === '') {
        return null;
    }
    if (str_starts_with($expr, '?')) {
        $inner = parseDocTypeExpr(substr($expr, 1), $namespace, $uses, $depth + 1);
        return $inner === null || $inner === 'unit' ? null : canonicalOptional($inner);
    }
    $union = splitTopLevelUnion($expr);
    if (count($union) > 1) {
        if (count($union) === 2) {
            $nonNull = array_values(array_filter($union, static fn (string $p): bool => strtolower($p) !== 'null'));
            if (count($nonNull) === 1) {
                $inner = parseDocTypeExpr($nonNull[0], $namespace, $uses, $depth + 1);
                return $inner === null || $inner === 'unit' ? null : canonicalOptional($inner);
            }
        }
        return null;
    }
    $compact = preg_replace('/\s+/', '', strtolower($expr));
    if (isset(INT_REFINEMENTS[$compact])) {
        return INT_REFINEMENTS[$compact];
    }
    $lower = strtolower($expr);
    if ($lower === 'bool' || $lower === 'boolean') {
        return 'bool';
    }
    if ($lower === 'float' || $lower === 'f64' || $lower === 'float64') {
        return 'f64';
    }
    if ($lower === 'f32' || $lower === 'float32') {
        return 'f32';
    }
    if ($lower === 'string') {
        return 'text';
    }
    if ($lower === 'bytes' || $lower === 'binary-string') {
        return 'bytes';
    }
    if ($lower === 'u64' || $lower === 'uint64') {
        return 'u64';
    }
    if (str_starts_with($lower, 'list<') && str_ends_with($expr, '>')) {
        $inner = parseDocTypeExpr(substr($expr, 5, -1), $namespace, $uses, $depth + 1);
        return $inner === null || $inner === 'unit' ? null : canonicalList($inner);
    }
    if (str_starts_with($lower, 'array<') && str_ends_with($expr, '>')) {
        $pair = splitTopLevelComma(substr($expr, 6, -1));
        if ($pair === null) {
            return null;
        }
        $key = parseDocTypeExpr($pair[0], $namespace, $uses, $depth + 1);
        $val = parseDocTypeExpr($pair[1], $namespace, $uses, $depth + 1);
        if (!in_array($key, ['text', 'i64'], true) || $val === null || $val === 'unit') {
            return null;
        }
        return canonicalMap($key, $val);
    }
    if (preg_match('/^\\\\?[A-Za-z_][A-Za-z0-9_]*(?:\\\\[A-Za-z_][A-Za-z0-9_]*)*$/D', $expr) === 1) {
        return mapNamedClass(resolvePhpClassName($expr, $namespace, $uses));
    }
    return null;
}

function extractDocAnnotation(string $doc, string $kind, ?string $varName = null): ?string
{
    if ($doc === '') {
        return null;
    }
    if ($kind === 'param' && $varName !== null) {
        $pattern = '/@param[ \t]+([^\r\n$]+?)[ \t]+' . preg_quote($varName, '/') . '\b/';
        if (preg_match($pattern, $doc, $match) === 1) {
            return trim($match[1]);
        }
        return null;
    }
    if ($kind === 'return') {
        if (preg_match('/@return[ \t]+([^\r\n*]+?)(?:[ \t]+\*\/|\r|\n|$)/', $doc, $match) === 1) {
            $raw = trim($match[1]);
            // Take the type expression up to trailing description text after balanced <>
            return extractLeadingType($raw);
        }
        return null;
    }
    if ($kind === 'var') {
        if (preg_match('/@var[ \t]+([^\r\n*]+?)(?:[ \t]+\$[A-Za-z_]|[ \t]+\*\/|\r|\n|$)/', $doc, $match) === 1) {
            return extractLeadingType(trim($match[1]));
        }
        return null;
    }
    return null;
}

function extractLeadingType(string $raw): string
{
    $depth = 0;
    $len = strlen($raw);
    for ($i = 0; $i < $len; ++$i) {
        $ch = $raw[$i];
        if ($ch === '<') {
            ++$depth;
        } elseif ($ch === '>') {
            --$depth;
        } elseif (($ch === ' ' || $ch === "\t") && $depth === 0) {
            $rest = ltrim(substr($raw, $i));
            if ($rest !== '' && $rest[0] !== '|') {
                return substr($raw, 0, $i);
            }
        }
    }
    return $raw;
}

function readQualifiedToken(array $tokens, int &$index): ?string
{
    $id = tokenId($tokens[$index] ?? '');
    if (in_array($id, [T_STRING, T_NAME_QUALIFIED, T_NAME_FULLY_QUALIFIED, T_ARRAY, T_CALLABLE], true)) {
        return tokenText($tokens[$index++]);
    }
    if (($tokens[$index] ?? null) === '\\') {
        $out = '\\';
        ++$index;
        while (tokenId($tokens[$index] ?? '') === T_STRING) {
            $out .= tokenText($tokens[$index++]);
            if (($tokens[$index] ?? null) === '\\') {
                $out .= '\\';
                ++$index;
            } else {
                break;
            }
        }
        return $out === '\\' ? null : $out;
    }
    return null;
}

/**
 * Resolve a PHP syntax type + optional docblock annotation into a canonical tag (or ref:php:...).
 */
function resolveSyntaxAndDocType(
    array $tokens,
    int &$index,
    ?string $docExpr,
    string $namespace,
    array $uses,
): ?string {
    $nullable = false;
    if (($tokens[$index] ?? null) === '?') {
        $nullable = true;
        ++$index;
    }
    $raw = readQualifiedToken($tokens, $index);
    if ($raw === null) {
        return null;
    }
    // Reject union/intersection syntax types (`A|B`, `A&B`) except `T|null` / `null|T`
    if (in_array($tokens[$index] ?? null, ['|', '&'], true)) {
        if (($tokens[$index] ?? null) === '|') {
            $parts = [$raw];
            while (($tokens[$index] ?? null) === '|') {
                ++$index;
                $next = readQualifiedToken($tokens, $index);
                if ($next === null) {
                    return null;
                }
                $parts[] = $next;
            }
            if (($tokens[$index] ?? null) === '&' || $nullable || count($parts) !== 2) {
                return null;
            }
            $nonNull = array_values(array_filter($parts, static fn (string $p): bool => strtolower($p) !== 'null'));
            if (count($nonNull) !== 1) {
                return null;
            }
            $nullable = true;
            $raw = $nonNull[0];
        } else {
            return null;
        }
    }

    $lower = strtolower($raw);
    $base = match ($lower) {
        'bool' => 'bool',
        'int' => 'i64',
        'float' => 'f64',
        'string' => 'text',
        'void', 'null' => $nullable ? null : 'unit',
        'array' => 'array',
        'mixed', 'object', 'iterable', 'callable', 'never', 'self', 'static', 'parent', 'true', 'false' => null,
        default => mapNamedClass(resolvePhpClassName($raw, $namespace, $uses)),
    };
    if ($base === null) {
        return null;
    }

    if ($docExpr !== null) {
        $docTag = parseDocTypeExpr($docExpr, $namespace, $uses);
        if ($docTag === null) {
            return null;
        }
        if ($nullable) {
            // Doc expression may either be `?T` / `T|null` or bare `T`
            if ($docTag === 'optional_i64') {
                $docBase = 'i64';
            } elseif ($docTag === 'optional_text') {
                $docBase = 'text';
            } elseif (str_starts_with($docTag, 'optional<') && str_ends_with($docTag, '>')) {
                $docBase = substr($docTag, 9, -1);
            } else {
                $docBase = $docTag;
            }
        } else {
            if ($docTag === 'optional_i64' || $docTag === 'optional_text' || str_starts_with($docTag, 'optional<')) {
                return null;
            }
            $docBase = $docTag;
        }
        $compatible = match ($base) {
            'i64' => in_array($docBase, ['i8', 'i16', 'i32', 'i64', 'u8', 'u16', 'u32'], true),
            'f64' => in_array($docBase, ['f32', 'f64'], true),
            'text' => in_array($docBase, ['text', 'bytes'], true),
            'array' => in_array($docBase, ['list_i64', 'list_text', 'map_text'], true)
                || str_starts_with($docBase, 'list<') || str_starts_with($docBase, 'map<'),
            default => $docBase === $base,
        };
        if (!$compatible) {
            return null;
        }
        $base = $docBase;
    } elseif ($base === 'array') {
        return null;
    }

    return $nullable ? canonicalOptional($base) : $base;
}

/** @return array{array, ?string} */
function signature(array $tokens, int $index, string $doc, string $namespace, array $uses): array
{
    $result = ['name' => $tokens[$index][1], 'params' => []];
    if (($tokens[++$index] ?? null) !== '(') {
        return [$result, 'unsupported PHP callable'];
    }
    ++$index;
    while (($tokens[$index] ?? null) !== ')' && isset($tokens[$index])) {
        // Skip parameter attributes if present
        while (tokenId($tokens[$index] ?? '') === T_ATTRIBUTE) {
            $bal = 1;
            while (++$index < count($tokens) && $bal > 0) {
                if ($tokens[$index] === '[') ++$bal;
                if ($tokens[$index] === ']') --$bal;
            }
            ++$index;
        }
        $typeStart = $index;
        // Peek ahead past type tokens to locate parameter variable name for @param lookup
        $probe = $typeStart;
        if (($tokens[$probe] ?? null) === '?') {
            ++$probe;
        }
        readQualifiedToken($tokens, $probe);
        while (in_array($tokens[$probe] ?? null, ['|', '&'], true)) {
            ++$probe;
            readQualifiedToken($tokens, $probe);
        }
        $paramToken = $tokens[$probe] ?? '';
        $docExpr = tokenId($paramToken) === T_VARIABLE
            ? extractDocAnnotation($doc, 'param', $paramToken[1])
            : null;
        $type = resolveSyntaxAndDocType($tokens, $index, $docExpr, $namespace, $uses);
        $parameter = $tokens[$index++] ?? '';
        if ($type === null || $type === 'unit' || tokenId($parameter) !== T_VARIABLE) {
            return [$result, 'unsupported PHP parameter type'];
        }
        $result['params'][] = $type;
        if (($tokens[$index] ?? null) === ',') {
            ++$index;
            if (($tokens[$index] ?? null) === ')') {
                break;
            }
        } elseif (($tokens[$index] ?? null) !== ')') {
            return [$result, 'unsupported PHP default, reference, variadic or compound parameter'];
        }
    }
    if (($tokens[++$index] ?? null) !== ':') {
        return [$result, 'explicit PHP return type required'];
    }
    ++$index;
    $retDoc = extractDocAnnotation($doc, 'return');
    $type = resolveSyntaxAndDocType($tokens, $index, $retDoc, $namespace, $uses);
    if ($type === null || ($tokens[$index] ?? null) !== '{') {
        return [$result, 'unsupported PHP return type'];
    }
    $result['result'] = $type;
    return [$result, null];
}

/**
 * Parse PHP attributes block and detect service, dto, handle, ignore, and malformed ignore directives.
 *
 * @return array{service: bool, dto: bool, handle: bool, ignored: bool, malformed_ignore: bool}
 */
function parseAttributes(array $tokens, int &$i, int $max, string $namespace, array $uses): array
{
    $flags = ['service' => false, 'dto' => false, 'handle' => false, 'ignored' => false, 'malformed_ignore' => false];
    $balance = 1;
    $argumentDepth = 0;
    $attributeName = true;
    $lastWasIgnore = false;
    while (++$i < $max && $balance > 0) {
        $item = $tokens[$i];
        if ($attributeName && $balance === 1 && $argumentDepth === 0) {
            $raw = tokenText($item);
            $lower = strtolower($raw);
            $resolved = strtolower(resolvePhpClassName($raw, $namespace, $uses));
            $lastWasIgnore = false;
            if ($lower === '\\larabind\\attributes\\service' || $resolved === 'larabind\\attributes\\service') {
                $flags['service'] = true;
            } elseif ($lower === '\\larabind\\attributes\\dto' || $resolved === 'larabind\\attributes\\dto') {
                $flags['dto'] = true;
            } elseif ($lower === '\\larabind\\attributes\\handle' || $resolved === 'larabind\\attributes\\handle') {
                $flags['handle'] = true;
            } elseif (in_array($lower, ['\\larabind\\attributes\\ignore', '\\polybind\\attributes\\ignore'], true)
                || in_array($resolved, ['larabind\\attributes\\ignore', 'polybind\\attributes\\ignore'], true)) {
                if (!str_starts_with($raw, '\\') && !isset($uses[explode('\\', $raw, 2)[0]])) {
                    // Unqualified #[Ignore] without a matching `use` statement
                    $flags['malformed_ignore'] = true;
                } else {
                    $flags['ignored'] = true;
                    $lastWasIgnore = true;
                }
            } elseif ($lower === 'ignore' || str_ends_with($lower, '\\ignore')) {
                $flags['malformed_ignore'] = true;
            }
            $attributeName = false;
        }
        if ($item === '[') {
            ++$balance;
        }
        if ($item === ']' && --$balance === 0) {
            break;
        }
        if ($item === '(') {
            if ($balance === 1 && $argumentDepth === 0 && $lastWasIgnore && ($tokens[$i + 1] ?? null) !== ')') {
                $flags['malformed_ignore'] = true;
            }
            ++$argumentDepth;
        }
        if ($item === ')') {
            --$argumentDepth;
        }
        if ($item === ',' && $balance === 1 && $argumentDepth === 0) {
            $attributeName = true;
            $lastWasIgnore = false;
        }
    }
    return $flags;
}

function parseDtoClass(
    array $tokens,
    int $bodyStart,
    int $bodyEnd,
    string $fqn,
    string $namespace,
    array $uses,
): ?array {
    $fields = [];
    $seen = [];
    $depth = 0;
    $doc = '';
    for ($i = $bodyStart; $i < $bodyEnd; ++$i) {
        $tok = $tokens[$i];
        if ($tok === '{' || in_array(tokenId($tok), [T_CURLY_OPEN, T_DOLLAR_OPEN_CURLY_BRACES], true)) {
            ++$depth;
            $doc = '';
            continue;
        }
        if ($tok === '}') {
            --$depth;
            $doc = '';
            continue;
        }
        if ($depth !== 0) {
            continue;
        }
        $id = tokenId($tok);
        if ($id === T_DOC_COMMENT) {
            $doc = $tok[1];
            continue;
        }
        if ($id === T_ATTRIBUTE) {
            parseAttributes($tokens, $i, $bodyEnd, $namespace, $uses);
            continue;
        }
        // Check constructor promoted properties
        if ($id === T_FUNCTION && strtolower(tokenText($tokens[$i + 1] ?? '')) === '__construct') {
            $ctorDoc = $doc;
            $cursor = $i + 2;
            if (($tokens[$cursor] ?? null) !== '(') {
                return null;
            }
            ++$cursor;
            while ($cursor < $bodyEnd && ($tokens[$cursor] ?? null) !== ')') {
                $propDoc = '';
                $promotedVis = null;
                while ($cursor < $bodyEnd) {
                    $cid = tokenId($tokens[$cursor]);
                    if ($cid === T_DOC_COMMENT) {
                        $propDoc = $tokens[$cursor][1];
                        ++$cursor;
                    } elseif ($cid === T_ATTRIBUTE) {
                        parseAttributes($tokens, $cursor, $bodyEnd, $namespace, $uses);
                        ++$cursor;
                    } elseif (in_array($cid, [T_PUBLIC, T_PROTECTED, T_PRIVATE, T_READONLY], true)) {
                        if (in_array($cid, [T_PUBLIC, T_PROTECTED, T_PRIVATE], true)) {
                            $promotedVis = $cid;
                        }
                        ++$cursor;
                    } else {
                        break;
                    }
                }
                if ($promotedVis !== T_PUBLIC) {
                    return null;
                }
                $probe = $cursor;
                if (($tokens[$probe] ?? null) === '?') ++$probe;
                readQualifiedToken($tokens, $probe);
                while (in_array($tokens[$probe] ?? null, ['|', '&'], true)) {
                    ++$probe;
                    readQualifiedToken($tokens, $probe);
                }
                $varTok = $tokens[$probe] ?? '';
                if (tokenId($varTok) !== T_VARIABLE) {
                    return null;
                }
                $varName = $varTok[1];
                $docExpr = extractDocAnnotation($propDoc, 'var')
                    ?? extractDocAnnotation($ctorDoc, 'param', $varName);
                $fieldType = resolveSyntaxAndDocType($tokens, $cursor, $docExpr, $namespace, $uses);
                $actualVar = $tokens[$cursor++] ?? '';
                if ($fieldType === null || $fieldType === 'unit' || tokenId($actualVar) !== T_VARIABLE) {
                    return null;
                }
                $propName = substr($actualVar[1], 1);
                $seen[$propName] = true;
                $fields[] = ['name' => $propName, 'type' => $fieldType];
                if (($tokens[$cursor] ?? null) === ',') {
                    ++$cursor;
                } elseif (($tokens[$cursor] ?? null) !== ')') {
                    // Default values or references unsupported on DTO constructor properties
                    return null;
                }
            }
            $i = $cursor;
            $doc = '';
            continue;
        }
        // Check standalone property declarations
        if (in_array($id, [T_PUBLIC, T_PROTECTED, T_PRIVATE, T_READONLY, T_STATIC], true)) {
            $isPublic = false;
            $isNonPublic = false;
            $isStatic = false;
            $cursor = $i;
            while (in_array(tokenId($tokens[$cursor] ?? ''), [T_PUBLIC, T_PROTECTED, T_PRIVATE, T_READONLY, T_STATIC], true)) {
                $mid = tokenId($tokens[$cursor]);
                if ($mid === T_PUBLIC) $isPublic = true;
                if ($mid === T_PROTECTED || $mid === T_PRIVATE) $isNonPublic = true;
                if ($mid === T_STATIC) $isStatic = true;
                ++$cursor;
            }
            if (tokenId($tokens[$cursor] ?? '') === T_FUNCTION || tokenId($tokens[$cursor] ?? '') === T_CONST) {
                $i = $cursor - 1;
                continue;
            }
            if ($isStatic) {
                while ($cursor < $bodyEnd && $tokens[$cursor] !== ';') ++$cursor;
                $i = $cursor;
                $doc = '';
                continue;
            }
            if ($isNonPublic || !$isPublic) {
                return null;
            }
            $docExpr = extractDocAnnotation($doc, 'var');
            $fieldType = resolveSyntaxAndDocType($tokens, $cursor, $docExpr, $namespace, $uses);
            $varTok = $tokens[$cursor++] ?? '';
            if ($fieldType === null || $fieldType === 'unit' || tokenId($varTok) !== T_VARIABLE || ($tokens[$cursor] ?? null) !== ';') {
                return null;
            }
            $propName = substr($varTok[1], 1);
            if (!isset($seen[$propName])) {
                $seen[$propName] = true;
                $fields[] = ['name' => $propName, 'type' => $fieldType];
            }
            $i = $cursor;
            $doc = '';
        }
    }
    if ($fields === []) {
        return null;
    }
    return ['kind' => 'record', 'name' => $fqn, 'fields' => $fields];
}

function parseEnumDecl(array $tokens, int &$i, int $max, string $fqn): ?array
{
    $backing = 'unit';
    if (($tokens[$i] ?? null) === ':') {
        ++$i;
        $bType = strtolower(tokenText($tokens[$i++] ?? ''));
        $backing = match ($bType) {
            'string' => 'text',
            'int' => 'i64',
            default => '',
        };
        if ($backing === '') {
            return null;
        }
    }
    while ($i < $max && $tokens[$i] !== '{') {
        ++$i;
    }
    if ($i >= $max) {
        return null;
    }
    $depth = 1;
    $variants = [];
    while (++$i < $max && $depth > 0) {
        $tok = $tokens[$i];
        if ($tok === '{') {
            ++$depth;
            continue;
        }
        if ($tok === '}') {
            --$depth;
            if ($depth === 0) break;
            continue;
        }
        if ($depth === 1 && tokenId($tok) === T_CASE && tokenId($tokens[$i + 1] ?? '') === T_STRING) {
            $caseName = $tokens[++$i][1];
            $entry = ['name' => $caseName];
            if ($backing !== 'unit') {
                if (($tokens[++$i] ?? null) !== '=') {
                    return null;
                }
                ++$i;
                $sign = 1;
                if (($tokens[$i] ?? null) === '-') {
                    $sign = -1;
                    ++$i;
                }
                $valTok = $tokens[$i] ?? '';
                if ($backing === 'text' && tokenId($valTok) === T_CONSTANT_ENCAPSED_STRING && $sign === 1) {
                    $raw = $valTok[1];
                    $quote = $raw[0];
                    $inner = substr($raw, 1, -1);
                    $entry['value'] = $quote === "'"
                        ? str_replace(["\\'", "\\\\"], ["'", "\\"], $inner)
                        : stripcslashes($inner);
                } elseif ($backing === 'i64' && tokenId($valTok) === T_LNUMBER) {
                    $entry['value'] = $sign * (int) $valTok[1];
                } else {
                    return null;
                }
            }
            if (($tokens[++$i] ?? null) !== ';') {
                return null;
            }
            $variants[] = $entry;
        }
    }
    if ($variants === []) {
        return null;
    }
    return ['kind' => 'enum', 'name' => $fqn, 'backing' => $backing, 'variants' => $variants];
}

function discover(string $path): array
{
    $contents = file_get_contents($path);
    if ($contents === false) {
        throw new RuntimeException('Unable to read PHP source');
    }
    $tokens = array_values(array_filter(token_get_all($contents, TOKEN_PARSE), static fn ($token) =>
        !in_array(tokenId($token), [T_WHITESPACE, T_COMMENT], true)));
    $namespace = '';
    $uses = [];
    $level = 0;
    $depth = 0;
    $attrs = ['service' => false, 'dto' => false, 'handle' => false, 'ignored' => false, 'malformed_ignore' => false];
    $resetAttrs = static fn () => ['service' => false, 'dto' => false, 'handle' => false, 'ignored' => false, 'malformed_ignore' => false];
    $doc = '';
    $static = false;
    $readonlyMod = false;
    $abstractMod = false;
    $visible = true;
    $class = null;
    $output = [];
    $types = [];
    $excludedTypes = [];

    for ($i = 0, $max = count($tokens); $i < $max; ++$i) {
        $token = $tokens[$i];
        if ($token === '{' || in_array(tokenId($token), [T_CURLY_OPEN, T_DOLLAR_OPEN_CURLY_BRACES], true)) {
            ++$depth;
            $attrs = $resetAttrs();
            $static = $readonlyMod = $abstractMod = false;
            $visible = true;
            $doc = '';
            continue;
        }
        if ($token === '}') {
            --$depth;
            if ($class !== null && $depth === $level) {
                $class = null;
                $attrs = $resetAttrs();
                $static = $readonlyMod = $abstractMod = false;
                $visible = true;
                $doc = '';
            }
            if ($depth < $level) {
                $namespace = '';
                $uses = [];
                $level = 0;
            }
            continue;
        }
        if ($depth !== $level + ($class === null ? 0 : 1)) {
            continue;
        }
        $id = tokenId($token);
        if ($id === T_DOC_COMMENT) {
            $doc = $token[1];
            continue;
        }
        if ($id === T_NAMESPACE && $class === null) {
            $uses = [];
            $next = $tokens[++$i];
            $namespace = is_array($next) ? $next[1] . '\\' : '';
            $terminator = is_array($next) ? $tokens[++$i] : $next;
            if ($terminator === '{') {
                $level = ++$depth;
            }
            continue;
        }
        if ($id === T_USE && $class === null) {
            // Top-level `use` import statements
            if (in_array(tokenId($tokens[$i + 1] ?? ''), [T_FUNCTION, T_CONST], true)) {
                while ($i < $max && $tokens[$i] !== ';') ++$i;
                continue;
            }
            $prefix = '';
            while (++$i < $max && $tokens[$i] !== ';') {
                $part = readQualifiedToken($tokens, $i);
                if ($part === null) {
                    break;
                }
                $part = ltrim($part, '\\');
                if (($tokens[$i] ?? null) === '{') {
                    $prefix = rtrim($part, '\\') . '\\';
                    ++$i;
                    while ($i < $max && $tokens[$i] !== '}') {
                        $sub = readQualifiedToken($tokens, $i);
                        if ($sub === null) break;
                        $fqn = $prefix . ltrim($sub, '\\');
                        $alias = substr(strrchr('\\' . $fqn, '\\'), 1);
                        if (tokenId($tokens[$i] ?? '') === T_AS && tokenId($tokens[$i + 1] ?? '') === T_STRING) {
                            $alias = $tokens[$i + 1][1];
                            $i += 2;
                        }
                        $uses[$alias] = $fqn;
                        if (($tokens[$i] ?? null) === ',') ++$i;
                    }
                    if (($tokens[$i] ?? null) === '}') ++$i;
                    break;
                }
                $alias = substr(strrchr('\\' . $part, '\\'), 1);
                if (tokenId($tokens[$i] ?? '') === T_AS && tokenId($tokens[$i + 1] ?? '') === T_STRING) {
                    $alias = $tokens[$i + 1][1];
                    $i += 2;
                }
                $uses[$alias] = $part;
                if (($tokens[$i] ?? null) !== ',') {
                    break;
                }
            }
            while ($i < $max && $tokens[$i] !== ';') ++$i;
            continue;
        }
        if ($id === T_ATTRIBUTE) {
            $parsed = parseAttributes($tokens, $i, $max, $namespace, $uses);
            foreach ($parsed as $k => $v) {
                $attrs[$k] = $attrs[$k] || $v;
            }
            continue;
        }
        if ($id === T_FINAL) {
            continue;
        }
        if ($id === T_READONLY && $class === null) {
            $readonlyMod = true;
            continue;
        }
        if ($id === T_ABSTRACT && $class === null) {
            $abstractMod = true;
            continue;
        }
        if ($class === null && defined('T_ENUM') && $id === T_ENUM && tokenId($tokens[$i + 1] ?? '') === T_STRING) {
            $enumName = $tokens[++$i][1];
            $fqn = $namespace . $enumName;
            ++$i;
            if ($attrs['malformed_ignore']) {
                $output[] = ['name' => $fqn, 'reason' => 'malformed PHP ignore attribute'];
                $excludedTypes[] = $fqn;
                while ($i < $max && $tokens[$i] !== '{') ++$i;
                $bal = 1;
                while (++$i < $max && $bal > 0) {
                    if ($tokens[$i] === '{') ++$bal;
                    if ($tokens[$i] === '}') --$bal;
                }
            } elseif ($attrs['ignored']) {
                $excludedTypes[] = $fqn;
                while ($i < $max && $tokens[$i] !== '{') ++$i;
                $bal = 1;
                while (++$i < $max && $bal > 0) {
                    if ($tokens[$i] === '{') ++$bal;
                    if ($tokens[$i] === '}') --$bal;
                }
            } else {
                $enumDecl = parseEnumDecl($tokens, $i, $max, $fqn);
                if ($enumDecl !== null) {
                    $types[] = $enumDecl;
                }
            }
            $attrs = $resetAttrs();
            $readonlyMod = $abstractMod = $static = false;
            $visible = true;
            $doc = '';
            continue;
        }
        if ($class === null && $id === T_CLASS
            && tokenId($tokens[$i + 1] ?? '') === T_STRING
            && tokenId($tokens[$i - 1] ?? '') !== T_NEW) {
            $className = $tokens[++$i][1];
            $fqn = $namespace . $className;
            $isDtoCandidate = !$abstractMod && !$attrs['service'] && !$attrs['handle'] && ($attrs['dto'] || $readonlyMod);
            if ($attrs['malformed_ignore']) {
                $output[] = ['name' => $fqn, 'reason' => 'malformed PHP ignore attribute'];
                $excludedTypes[] = $fqn;
            } elseif ($attrs['ignored']) {
                $excludedTypes[] = $fqn;
            }
            while (++$i < $max && $tokens[$i] !== '{') {}
            $bodyStart = $i + 1;
            if ($isDtoCandidate && !$attrs['ignored'] && !$attrs['malformed_ignore']) {
                $probe = $i;
                $bal = 1;
                while (++$probe < $max && $bal > 0) {
                    if ($tokens[$probe] === '{' || in_array(tokenId($tokens[$probe]), [T_CURLY_OPEN, T_DOLLAR_OPEN_CURLY_BRACES], true)) ++$bal;
                    if ($tokens[$probe] === '}') --$bal;
                }
                $dtoDecl = parseDtoClass($tokens, $bodyStart, $probe, $fqn, $namespace, $uses);
                if ($dtoDecl !== null) {
                    $types[] = $dtoDecl;
                } elseif ($attrs['dto']) {
                    $output[] = ['name' => $fqn, 'reason' => 'unsupported PHP DTO property declaration'];
                }
            }
            $class = [$className, $attrs['ignored'] || $attrs['malformed_ignore'], $attrs['service']];
            ++$depth;
            $attrs = $resetAttrs();
            $static = $readonlyMod = $abstractMod = false;
            $visible = true;
            $doc = '';
            continue;
        }
        if ($class !== null && in_array($id, [T_STATIC, T_PUBLIC, T_PROTECTED, T_PRIVATE, T_ABSTRACT], true)) {
            $static = $static || $id === T_STATIC;
            $visible = $visible && $id !== T_PROTECTED && $id !== T_PRIVATE && $id !== T_ABSTRACT;
            continue;
        }
        if ($id === T_FUNCTION) {
            $cursor = $i + 1;
            if (in_array(tokenId($tokens[$cursor] ?? ''), [
                T_AMPERSAND_FOLLOWED_BY_VAR_OR_VARARG,
                T_AMPERSAND_NOT_FOLLOWED_BY_VAR_OR_VARARG,
            ], true)) {
                ++$cursor;
            }
            if (tokenId($tokens[$cursor] ?? '') === T_STRING) {
                $fnName = $tokens[$cursor][1];
                $qualifiedFn = $namespace . ($class === null ? '' : $class[0] . '::') . $fnName;
                if ($attrs['malformed_ignore']) {
                    if ($class === null || (!$class[1] && $visible)) {
                        $output[] = ['name' => $qualifiedFn, 'reason' => 'malformed PHP ignore attribute'];
                    }
                } elseif (!$attrs['ignored']
                    && ($class === null || (!$class[1] && $visible && ($static || $class[2])))
                    && ($class === null || $static || !str_starts_with($fnName, '__'))) {
                    [$export, $reason] = signature($tokens, $cursor, $doc, $namespace, $uses);
                    if ($class !== null && !$static) {
                        $export['instance'] = true;
                    }
                    $export['name'] = $qualifiedFn;
                    if ($cursor !== $i + 1 || $reason !== null) {
                        $export['reason'] = $reason ?? 'PHP reference return is unsupported';
                    }
                    $output[] = $export;
                }
            }
        }
        $attrs = $resetAttrs();
        $static = $readonlyMod = $abstractMod = false;
        $visible = true;
        $doc = '';
    }
    return ['declarations' => $output, 'types' => $types, 'excluded_types' => array_values(array_unique($excludedTypes))];
}

try {
    echo json_encode(discover($argv[1]), JSON_THROW_ON_ERROR);
} catch (Throwable $error) {
    fwrite(STDERR, 'PHP discovery: ' . $error->getMessage() . PHP_EOL);
    exit(1);
}
