<?php

declare(strict_types=1);

namespace LaraBind;

use LaraBind\Generated\Bindings;
use ReflectionClass;
use ReflectionEnum;
use ReflectionEnumBackedCase;
use ReflectionFunction;
use ReflectionMethod;
use ReflectionNamedType;
use ReflectionType;
use ReflectionUnionType;

final class Bundle
{
    private const BASE_TAGS = [
        'unit', 'bool', 'i8', 'i16', 'i32', 'i64', 'u8', 'u16', 'u32', 'u64',
        'f32', 'f64', 'text', 'bytes', 'instant',
        'optional_text', 'optional_i64', 'list_i64', 'list_text', 'map_text',
    ];

    private const INT_REFINEMENTS = [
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

    /**
     * Start a fresh runtime using a build directory. SHA-256 checks assume a
     * trusted immutable directory, or a bundle digest supplied by deployment.
     */
    public static function open(VerifiedBackend $backend, string $directory, ?string $expectedSha256 = null, ?\Closure $resolver = null, array $causeCodes = []): Runtime
    {
        $runtime = new Runtime($backend, $causeCodes);
        try {
            $root = realpath($directory);
            if ($root === false || !is_dir($root)) {
                throw new \RuntimeException('LaraBind bundle directory is unavailable.');
            }
            $index = self::file($root, 'bundle.json');
            if ($expectedSha256 !== null) {
                self::verify($index, $expectedSha256);
            }
            $bundle = self::json($index);
            if (($bundle['schema'] ?? null) !== 1 || ($bundle['abi'] ?? null) !== '1.2'
                || !is_array($bundle['files'] ?? null) || !is_array($bundle['providers'] ?? null)) {
                throw new \RuntimeException('Unsupported LaraBind bundle schema or ABI.');
            }
            $files = [];
            foreach ($bundle['files'] as $name => $sha) {
                $file = self::file($root, (string) $name);
                self::verify($file, $sha);
                $files[$name] = $file;
            }
            foreach (['manifest.json', 'php/Bindings.php', 'php/BindingCodec.php'] as $required) {
                if (!isset($files[$required])) {
                    throw new \RuntimeException("Missing LaraBind bundle entry: $required.");
                }
            }
            if (isset($files['build.json'])) {
                $target = self::json($files['build.json']);
                if (($target['platform'] ?? null) !== PHP_OS_FAMILY || ($target['machine'] ?? null) !== php_uname('m')) {
                    throw new \RuntimeException('Incompatible LaraBind target.');
                }
            }
            $manifest = self::json($files['manifest.json']);
            $digest = $manifest['sha256'] ?? null;
            unset($manifest['sha256']);
            if (($manifest['schema'] ?? null) !== 1 || ($manifest['abi'] ?? null) !== '1.2'
                || !is_array($manifest['exports'] ?? null) || !array_is_list($manifest['exports'])
                || !is_string($digest) || !hash_equals($digest, hash('sha256', self::canonical($manifest) . "\n"))) {
                throw new \RuntimeException('Invalid LaraBind export manifest fingerprint, schema or ABI.');
            }

            $types = [];
            if (array_key_exists('types', $manifest)) {
                if (!is_array($manifest['types']) || $manifest['types'] === [] || array_is_list($manifest['types'])) {
                    throw new \RuntimeException('Invalid LaraBind manifest types table.');
                }
                $types = $manifest['types'];
                self::inspectTypes($types);
            }

            $providers = self::inspectExports($manifest['exports'], $types);
            if (array_key_exists('error_codes', $manifest)) {
                $codes = $manifest['error_codes'];
                if (!is_array($codes) || array_is_list($codes)) {
                    throw new \RuntimeException('Invalid native error code map.');
                }
                $entries = array_column($manifest['exports'], null, 'name');
                foreach ($codes as $name => $code) {
                    if (($entries[$name]['fallible'] ?? false) !== true || !is_string($code)
                        || !preg_match('/^[A-Z][A-Z0-9_]{0,47}$/D', $code)) {
                        throw new \RuntimeException('Invalid native error mapping.');
                    }
                }
            }
            $listed = array_keys($bundle['providers']);
            sort($listed);
            if ($listed !== $providers) {
                throw new \RuntimeException('LaraBind bundle provider roles do not match export manifest.');
            }
            $bindingFile = $files['php/Bindings.php'];
            $legacy = 'PolyBind\\Generated\\Bindings';
            foreach ([Bindings::class, $legacy] as $type) {
                if (class_exists($type, false) && (new ReflectionClass($type))->getFileName() !== $bindingFile) {
                    throw new \RuntimeException('A different LaraBind binding generation is already active.');
                }
            }

            foreach ($bundle['providers'] as $role => $name) {
                if (!is_string($name) || !isset($files[$name]) || !str_starts_with($name, 'native/')) {
                    throw new \RuntimeException("Missing LaraBind native artifact for $role.");
                }
                $backend->loadVerified($files[$name], hash('sha256', "$digest:$role"));
            }
            require_once $bindingFile;
            if (!class_exists(Bindings::class, false) && class_exists($legacy, false)) {
                class_alias($legacy, Bindings::class);
            } elseif (!class_exists($legacy, false)) {
                class_alias(Bindings::class, $legacy);
            }
            if (Bindings::MANIFEST_SHA256 !== $digest) {
                throw new \RuntimeException('Generated PHP bindings do not match the LaraBind manifest.');
            }
            if (function_exists(__NAMESPACE__ . '\\Generated\\registerPhp')) {
                Generated\registerPhp($runtime, $resolver);
            } else {
                \PolyBind\Generated\registerPhp($runtime);
            }
            return $runtime;
        } catch (\Throwable $error) {
            $runtime->close();
            throw $error;
        }
    }

    private static function inspectTypes(array $types): void
    {
        $aliases = [];
        foreach ($types as $typeId => $schema) {
            if (!is_string($typeId) || !is_array($schema)) {
                throw new \RuntimeException('Invalid LaraBind type schema entry.');
            }
            $kind = $schema['kind'] ?? null;
            $lang = $schema['language'] ?? null;
            $symbol = $schema['symbol'] ?? null;
            $alias = $schema['alias'] ?? null;
            if (!in_array($lang, ['php', 'rust', 'go'], true)
                || !is_string($symbol) || $symbol === ''
                || !is_string($alias) || preg_match('/^[A-Z][A-Za-z0-9_]*$/D', $alias) !== 1
                || isset($aliases[strtolower($alias)])) {
                throw new \RuntimeException("Invalid or duplicate LaraBind type metadata: $typeId.");
            }
            $aliases[strtolower($alias)] = true;
            if ($kind === 'record') {
                if (!str_starts_with($typeId, 'record:')
                    || !is_array($schema['fields'] ?? null) || !array_is_list($schema['fields'])
                    || $schema['fields'] === [] || count($schema['fields']) > 256) {
                    throw new \RuntimeException("Invalid LaraBind record schema: $typeId.");
                }
                $fieldNames = [];
                foreach ($schema['fields'] as $field) {
                    $fname = $field['name'] ?? null;
                    $ftype = $field['type'] ?? null;
                    if (!is_string($fname) || preg_match('/^[A-Za-z_][A-Za-z0-9_]*$/D', $fname) !== 1
                        || isset($fieldNames[$fname]) || !is_string($ftype)
                        || !self::validTypeTag($ftype, $types, false)) {
                        throw new \RuntimeException("Invalid record field in $typeId.");
                    }
                    $fieldNames[$fname] = true;
                }
            } elseif ($kind === 'enum') {
                $backing = $schema['backing'] ?? null;
                $variants = $schema['variants'] ?? null;
                if (!str_starts_with($typeId, 'enum:')
                    || !in_array($backing, ['unit', 'text', 'i64'], true)
                    || !is_array($variants) || !array_is_list($variants)
                    || $variants === [] || count($variants) > 65536) {
                    throw new \RuntimeException("Invalid LaraBind enum schema: $typeId.");
                }
                $vNames = [];
                $vValues = [];
                foreach ($variants as $v) {
                    $vname = $v['name'] ?? null;
                    if (!is_array($v) || !is_string($vname) || preg_match('/^[A-Za-z_][A-Za-z0-9_]*$/D', $vname) !== 1
                        || isset($vNames[$vname])) {
                        throw new \RuntimeException("Invalid enum variant in $typeId.");
                    }
                    $vNames[$vname] = true;
                    if ($backing === 'unit') {
                        if (array_key_exists('value', $v)) {
                            throw new \RuntimeException("Unit enum variant cannot carry backing value in $typeId.");
                        }
                    } elseif ($backing === 'text') {
                        if (!is_string($v['value'] ?? null) || isset($vValues[$v['value']])) {
                            throw new \RuntimeException("Invalid or duplicate string enum value in $typeId.");
                        }
                        $vValues[$v['value']] = true;
                    } else {
                        if (!is_int($v['value'] ?? null) || isset($vValues[$v['value']])) {
                            throw new \RuntimeException("Invalid or duplicate int enum value in $typeId.");
                        }
                        $vValues[$v['value']] = true;
                    }
                }
            } else {
                throw new \RuntimeException("Unknown LaraBind type kind in $typeId.");
            }
        }
        // Reject direct (unindirected) record cycles
        foreach ($types as $typeId => $schema) {
            if (($schema['kind'] ?? null) === 'record' && self::hasDirectCycle($typeId, $types, [])) {
                throw new \RuntimeException("Direct recursive value record cycle in $typeId.");
            }
        }
        // Reflect PHP-owned records and enums against live runtime definitions
        foreach ($types as $typeId => $schema) {
            if ($schema['language'] === 'php') {
                if ($schema['kind'] === 'record') {
                    self::phpRecordSignature($schema, $types);
                } else {
                    self::phpEnumSignature($schema);
                }
            }
        }
    }

    private static function hasDirectCycle(string $current, array $types, array $visiting): bool
    {
        if (isset($visiting[$current])) {
            return true;
        }
        $schema = $types[$current] ?? null;
        if ($schema === null || ($schema['kind'] ?? null) !== 'record') {
            return false;
        }
        $visiting[$current] = true;
        foreach ($schema['fields'] as $field) {
            $ft = $field['type'];
            if (str_starts_with($ft, 'record:') && self::hasDirectCycle($ft, $types, $visiting)) {
                return true;
            }
        }
        return false;
    }

    private static function validTypeTag(string $tag, array $types, bool $allowUnit, int $depth = 0): bool
    {
        if ($depth > 16) {
            return false;
        }
        if ($tag === 'unit') {
            return $allowUnit;
        }
        if (in_array($tag, self::BASE_TAGS, true)) {
            return true;
        }
        if (str_starts_with($tag, 'optional<') && str_ends_with($tag, '>')) {
            $inner = substr($tag, 9, -1);
            if ($inner === 'i64' || $inner === 'text') {
                return false;
            }
            return self::validTypeTag($inner, $types, false, $depth + 1);
        }
        if (str_starts_with($tag, 'list<') && str_ends_with($tag, '>')) {
            $inner = substr($tag, 5, -1);
            if ($inner === 'i64' || $inner === 'text') {
                return false;
            }
            return self::validTypeTag($inner, $types, false, $depth + 1);
        }
        if (str_starts_with($tag, 'map<') && str_ends_with($tag, '>')) {
            $inner = substr($tag, 4, -1);
            $comma = strpos($inner, ',');
            if ($comma === false) {
                return false;
            }
            $k = substr($inner, 0, $comma);
            $v = substr($inner, $comma + 1);
            if (!in_array($k, ['text', 'i64'], true) || ($k === 'text' && $v === 'text')) {
                return false;
            }
            return self::validTypeTag($v, $types, false, $depth + 1);
        }
        if (str_starts_with($tag, 'record:') || str_starts_with($tag, 'enum:')) {
            return isset($types[$tag]);
        }
        return false;
    }

    private static function collectReferencedTypes(string $tag, array $types, array &$out): void
    {
        if (str_starts_with($tag, 'optional<') && str_ends_with($tag, '>')) {
            self::collectReferencedTypes(substr($tag, 9, -1), $types, $out);
        } elseif (str_starts_with($tag, 'list<') && str_ends_with($tag, '>')) {
            self::collectReferencedTypes(substr($tag, 5, -1), $types, $out);
        } elseif (str_starts_with($tag, 'map<') && str_ends_with($tag, '>')) {
            $inner = substr($tag, 4, -1);
            $comma = strpos($inner, ',');
            if ($comma !== false) {
                self::collectReferencedTypes(substr($inner, $comma + 1), $types, $out);
            }
        } elseif ((str_starts_with($tag, 'record:') || str_starts_with($tag, 'enum:')) && !isset($out[$tag])) {
            $schema = $types[$tag];
            if ($schema['kind'] === 'record') {
                $out[$tag] = ['fields' => $schema['fields'], 'kind' => 'record'];
                foreach ($schema['fields'] as $f) {
                    self::collectReferencedTypes($f['type'], $types, $out);
                }
            } else {
                $out[$tag] = [
                    'backing' => $schema['backing'],
                    'kind' => 'enum',
                    'variants' => $schema['variants'],
                ];
            }
        }
    }

    private static function inspectExports(array $exports, array $types): array
    {
        $native = [];
        $ids = [];
        $names = [];
        foreach ($exports as $entry) {
            $role = $entry['language'] ?? null;
            $id = $entry['id'] ?? null;
            if (!is_string($id) || !preg_match('/^[1-9][0-9]{0,18}$/D', $id)
                || (string) (int) $id !== $id || isset($ids[$id])) {
                throw new \RuntimeException('Invalid or duplicate export ID in LaraBind manifest.');
            }
            $name = $entry['name'] ?? null;
            $params = $entry['params'] ?? null;
            $result = $entry['result'] ?? null;
            if (!is_string($name) || !is_array($params) || !array_is_list($params) || count($params) > 256
                || !is_string($result) || !self::validTypeTag($result, $types, true)) {
                throw new \RuntimeException('Invalid LaraBind manifest export signature.');
            }
            foreach ($params as $tag) {
                if (!is_string($tag) || !self::validTypeTag($tag, $types, false)) {
                    throw new \RuntimeException('Invalid LaraBind manifest parameter tag.');
                }
            }
            $descriptor = ['name' => $name, 'params' => $params, 'result' => $result];
            if (array_key_exists('receiver', $entry)) {
                $receiver = $types[$params[0] ?? ''] ?? null;
                $separator = $role === 'rust' ? '::' : '.';
                $prefix = ($receiver['symbol'] ?? '') . $separator;
                if (!in_array($role, ['rust', 'go'], true)
                    || !in_array($entry['receiver'], $role === 'rust' ? ['value', 'borrow'] : ['value'], true)
                    || ($receiver['language'] ?? null) !== $role
                    || ($receiver['package'] ?? null) !== ($entry['package'] ?? null)
                    || !is_string($entry['symbol'] ?? null) || !str_starts_with($entry['symbol'], $prefix)
                    || !preg_match('/^[A-Za-z_][A-Za-z0-9_]*$/D', substr($entry['symbol'], strlen($prefix)))
                    || $name !== $role . ':' . $entry['package'] . ':' . $entry['symbol']) {
                    throw new \RuntimeException('Invalid native receiver signature.');
                }
                $descriptor['receiver'] = $entry['receiver'];
            }
            if (array_key_exists('instance', $entry)) {
                if ($role !== 'php' || $entry['instance'] !== true || !str_contains($name, '::')) {
                    throw new \RuntimeException('Invalid instance provider signature.');
                }
                $descriptor['instance'] = true;
            }
            if (array_key_exists('fallible', $entry)) {
                if ($entry['fallible'] !== true || !in_array($role, ['rust', 'go'], true)) {
                    throw new \RuntimeException('Invalid fallible provider signature.');
                }
                $descriptor['fallible'] = true;
            }
            $referenced = [];
            foreach ([...$params, $result] as $tag) {
                self::collectReferencedTypes($tag, $types, $referenced);
            }
            if ($referenced !== []) {
                ksort($referenced, SORT_STRING);
                $descriptor['types'] = $referenced;
            }
            $signature = hash('sha256', self::canonical($descriptor) . "\n");
            $expectedId = unpack('J', hex2bin(substr($signature, 0, 16)))[1] & PHP_INT_MAX;
            $identity = $role === 'php' ? strtolower($name) : $name;
            if ($id !== (string) $expectedId || ($entry['signature_sha256'] ?? null) !== $signature
                || isset($names[$identity]) || !is_string($entry['symbol'] ?? null)) {
                throw new \RuntimeException('Invalid or duplicate LaraBind manifest signature.');
            }
            $ids[$id] = true;
            $names[$identity] = true;
            if ($role === 'php') {
                self::phpSignature($entry, $types);
            } elseif ($role === 'rust' || $role === 'go') {
                $native[$role] = true;
            } else {
                throw new \RuntimeException('Unknown provider language in LaraBind manifest.');
            }
        }
        $roles = array_keys($native);
        sort($roles);
        return $roles;
    }

    private static function ignored(ReflectionMethod|ReflectionClass $target): bool
    {
        return (bool) ($target->getAttributes(Attributes\Ignore::class)
            || $target->getAttributes(\PolyBind\Attributes\Ignore::class));
    }

    private static function phpRecordSignature(array $schema, array $types): void
    {
        $symbol = $schema['symbol'];
        if (!class_exists($symbol)) {
            throw new \RuntimeException("PHP DTO class is unavailable: $symbol.");
        }
        $class = new ReflectionClass($symbol);
        $hasDtoAttr = (bool) ($class->getAttributes(Attributes\Dto::class)
            || $class->getAttributes(\PolyBind\Attributes\Dto::class));
        if ($class->isEnum() || $class->isAbstract() || $class->isInterface()
            || self::ignored($class) || (!$class->isReadOnly() && !$hasDtoAttr)) {
            throw new \RuntimeException("PHP DTO class does not match the manifest: $symbol.");
        }
        $props = array_values(array_filter(
            $class->getProperties(),
            static fn (\ReflectionProperty $p): bool => !$p->isStatic()
        ));
        if (count($props) !== count($schema['fields'])) {
            throw new \RuntimeException("PHP DTO field count does not match the manifest: $symbol.");
        }
        $ctor = $class->getConstructor();
        $ctorDoc = $ctor ? ($ctor->getDocComment() ?: '') : '';
        $ns = $class->getNamespaceName();
        $nsPrefix = $ns === '' ? '' : $ns . '\\';
        foreach ($props as $idx => $prop) {
            $expected = $schema['fields'][$idx];
            if (!$prop->isPublic() || $prop->getName() !== $expected['name']) {
                throw new \RuntimeException("PHP DTO property does not match the manifest: $symbol::\${$prop->getName()}.");
            }
            $propDoc = $prop->getDocComment() ?: '';
            $doc = $propDoc !== '' ? $propDoc : $ctorDoc;
            $paramHint = $propDoc !== '' ? '@var' : '$' . $prop->getName();
            if (!self::sameType($prop->getType(), $expected['type'], $doc, $paramHint, $types, $nsPrefix)) {
                throw new \RuntimeException("PHP DTO property type does not match the manifest: $symbol::\${$prop->getName()}.");
            }
        }
    }

    private static function phpEnumSignature(array $schema): void
    {
        $symbol = $schema['symbol'];
        if (!enum_exists($symbol)) {
            throw new \RuntimeException("PHP enum is unavailable: $symbol.");
        }
        $enum = new ReflectionEnum($symbol);
        if (self::ignored($enum)) {
            throw new \RuntimeException("PHP enum is ignored: $symbol.");
        }
        $expectedBacking = $schema['backing'];
        if ($expectedBacking === 'unit') {
            if ($enum->isBacked()) {
                throw new \RuntimeException("PHP enum backing does not match the manifest: $symbol.");
            }
        } else {
            $bt = $enum->getBackingType();
            $expectedPhp = $expectedBacking === 'text' ? 'string' : 'int';
            if (!$bt instanceof ReflectionNamedType || $bt->getName() !== $expectedPhp) {
                throw new \RuntimeException("PHP enum backing does not match the manifest: $symbol.");
            }
        }
        $cases = $enum->getCases();
        if (count($cases) !== count($schema['variants'])) {
            throw new \RuntimeException("PHP enum cases do not match the manifest: $symbol.");
        }
        foreach ($cases as $idx => $case) {
            $expected = $schema['variants'][$idx];
            if ($case->getName() !== $expected['name']) {
                throw new \RuntimeException("PHP enum case name does not match the manifest: $symbol.");
            }
            if ($expectedBacking !== 'unit') {
                if (!$case instanceof ReflectionEnumBackedCase || $case->getBackingValue() !== $expected['value']) {
                    throw new \RuntimeException("PHP enum case value does not match the manifest: $symbol.");
                }
            }
        }
    }

    private static function phpSignature(array $entry, array $types): void
    {
        $symbol = $entry['symbol'];
        if (str_contains($symbol, '::')) {
            [$class, $method] = explode('::', $symbol, 2);
            $function = new ReflectionMethod($class, $method);
            $instance = $entry['instance'] ?? false;
            if ($function->isStatic() === $instance || !$function->isPublic() || $function->isAbstract()
                || ($instance && (str_starts_with($method, '__')
                    || $function->getDeclaringClass()->getName() !== $class
                    || self::ignored($function) || self::ignored($function->getDeclaringClass())
                    || !($function->getDeclaringClass()->getAttributes(Attributes\Service::class)
                        || $function->getDeclaringClass()->getAttributes(\PolyBind\Attributes\Service::class))))) {
                throw new \RuntimeException("PHP export method does not match the manifest: $symbol.");
            }
            $ns = $function->getDeclaringClass()->getNamespaceName();
        } else {
            $function = new ReflectionFunction($symbol);
            $ns = $function->getNamespaceName();
        }
        $nsPrefix = $ns === '' ? '' : $ns . '\\';
        $doc = $function->getDocComment() ?: '';
        if ($function->returnsReference()
            || $function->getNumberOfParameters() !== count($entry['params'])
            || !self::sameType($function->getReturnType(), $entry['result'], $doc, null, $types, $nsPrefix)) {
            throw new \RuntimeException("PHP export signature does not match the manifest: $symbol.");
        }
        foreach ($function->getParameters() as $i => $param) {
            if ($param->isOptional() || $param->isPassedByReference()
                || !self::sameType($param->getType(), $entry['params'][$i], $doc, '$' . $param->getName(), $types, $nsPrefix)) {
                throw new \RuntimeException("PHP export parameter does not match the manifest: $symbol.");
            }
        }
    }

    private static function sameType(
        ?ReflectionType $type,
        string $tag,
        string $doc,
        ?string $parameter,
        array $types = [],
        string $nsPrefix = '',
    ): bool {
        // Unwrap T|null union into named type + nullable flag
        $allowsNull = false;
        $namedName = null;
        if ($type instanceof ReflectionNamedType) {
            $namedName = $type->getName();
            $allowsNull = $type->allowsNull() && $namedName !== 'null';
        } elseif ($type instanceof ReflectionUnionType) {
            $parts = $type->getTypes();
            if (count($parts) !== 2) {
                return false;
            }
            $nonNull = [];
            foreach ($parts as $p) {
                if (!$p instanceof ReflectionNamedType) {
                    return false;
                }
                if ($p->getName() === 'null') {
                    $allowsNull = true;
                } else {
                    $nonNull[] = $p->getName();
                }
            }
            if (!$allowsNull || count($nonNull) !== 1) {
                return false;
            }
            $namedName = $nonNull[0];
        } else {
            return false;
        }

        if ($tag === 'unit') {
            return in_array($namedName, ['void', 'null'], true);
        }

        $isOptionalTag = $tag === 'optional_i64' || $tag === 'optional_text'
            || (str_starts_with($tag, 'optional<') && str_ends_with($tag, '>'));
        if ($allowsNull !== $isOptionalTag) {
            return false;
        }
        $baseTag = match (true) {
            $tag === 'optional_i64' => 'i64',
            $tag === 'optional_text' => 'text',
            $isOptionalTag => substr($tag, 9, -1),
            default => $tag,
        };

        $docExpr = self::extractDocExpr($doc, $parameter);
        $docParsed = $docExpr !== null ? self::parseDocTag($docExpr, $types, $nsPrefix) : null;
        if ($docExpr !== null && $docParsed === null) {
            return false;
        }
        if ($docParsed !== null && $isOptionalTag) {
            if ($docParsed === 'optional_i64') {
                $docParsed = 'i64';
            } elseif ($docParsed === 'optional_text') {
                $docParsed = 'text';
            } elseif (str_starts_with($docParsed, 'optional<') && str_ends_with($docParsed, '>')) {
                $docParsed = substr($docParsed, 9, -1);
            }
        }

        if (in_array($baseTag, ['list_i64', 'list_text', 'map_text'], true)
            || str_starts_with($baseTag, 'list<') || str_starts_with($baseTag, 'map<')) {
            return $namedName === 'array' && $docParsed === $baseTag;
        }
        if (in_array($baseTag, ['i8', 'i16', 'i32', 'u8', 'u16', 'u32'], true)) {
            return $namedName === 'int' && $docParsed === $baseTag;
        }
        if ($baseTag === 'i64') {
            return $namedName === 'int' && ($docParsed === null || $docParsed === 'i64');
        }
        if ($baseTag === 'u64') {
            return in_array($namedName, [UInt64::class, 'PolyBind\\UInt64'], true);
        }
        if ($baseTag === 'f32') {
            return $namedName === 'float' && $docParsed === 'f32';
        }
        if ($baseTag === 'f64') {
            return $namedName === 'float' && ($docParsed === null || $docParsed === 'f64');
        }
        if ($baseTag === 'bytes') {
            return $namedName === 'string' && $docParsed === 'bytes';
        }
        if ($baseTag === 'text') {
            return $namedName === 'string' && ($docParsed === null || $docParsed === 'text');
        }
        if ($baseTag === 'bool') {
            return $namedName === 'bool';
        }
        if ($baseTag === 'instant') {
            return $namedName === \DateTimeImmutable::class;
        }
        if (str_starts_with($baseTag, 'record:') || str_starts_with($baseTag, 'enum:')) {
            $schema = $types[$baseTag] ?? null;
            if ($schema === null) {
                return false;
            }
            $expectedClass = $schema['language'] === 'php'
                ? $schema['symbol']
                : 'LaraBind\\Generated\\' . $schema['alias'];
            return ltrim($namedName, '\\') === ltrim($expectedClass, '\\');
        }
        return false;
    }

    private static function extractDocExpr(string $doc, ?string $parameter): ?string
    {
        if ($doc === '') {
            return null;
        }
        if ($parameter === null) {
            if (preg_match('/@return[ \t]+([^\r\n*]+?)(?:[ \t]+\*\/|\r|\n|$)/', $doc, $m) === 1) {
                return self::leadingType(trim($m[1]));
            }
            return null;
        }
        if ($parameter === '@var') {
            if (preg_match('/@var[ \t]+([^\r\n*]+?)(?:[ \t]+\$[A-Za-z_]|[ \t]+\*\/|\r|\n|$)/', $doc, $m) === 1) {
                return self::leadingType(trim($m[1]));
            }
            return null;
        }
        $pattern = '/@param[ \t]+([^\r\n$]+?)[ \t]+' . preg_quote($parameter, '/') . '\b/';
        if (preg_match($pattern, $doc, $m) === 1) {
            return trim($m[1]);
        }
        return null;
    }

    private static function leadingType(string $raw): string
    {
        $depth = 0;
        $len = strlen($raw);
        for ($i = 0; $i < $len; ++$i) {
            $ch = $raw[$i];
            if ($ch === '<') ++$depth;
            elseif ($ch === '>') --$depth;
            elseif (($ch === ' ' || $ch === "\t") && $depth === 0) {
                $rest = ltrim(substr($raw, $i));
                if ($rest !== '' && $rest[0] !== '|') {
                    return substr($raw, 0, $i);
                }
            }
        }
        return $raw;
    }

    private static function parseDocTag(string $expr, array $types, string $nsPrefix, int $depth = 0): ?string
    {
        if ($depth > 16) {
            return null;
        }
        $expr = trim($expr);
        if ($expr === '') {
            return null;
        }
        if (str_starts_with($expr, '?')) {
            $inner = self::parseDocTag(substr($expr, 1), $types, $nsPrefix, $depth + 1);
            if ($inner === null || $inner === 'unit') return null;
            return match ($inner) {
                'i64' => 'optional_i64',
                'text' => 'optional_text',
                default => "optional<$inner>",
            };
        }
        // Check top-level union T|null
        $union = [];
        $d = 0;
        $start = 0;
        for ($i = 0, $len = strlen($expr); $i < $len; ++$i) {
            if ($expr[$i] === '<') ++$d;
            elseif ($expr[$i] === '>') --$d;
            elseif ($expr[$i] === '|' && $d === 0) {
                $union[] = trim(substr($expr, $start, $i - $start));
                $start = $i + 1;
            }
        }
        $union[] = trim(substr($expr, $start));
        if (count($union) > 1) {
            if (count($union) === 2) {
                $nonNull = array_values(array_filter($union, static fn (string $p): bool => strtolower($p) !== 'null'));
                if (count($nonNull) === 1) {
                    $inner = self::parseDocTag($nonNull[0], $types, $nsPrefix, $depth + 1);
                    if ($inner === null || $inner === 'unit') return null;
                    return match ($inner) {
                        'i64' => 'optional_i64',
                        'text' => 'optional_text',
                        default => "optional<$inner>",
                    };
                }
            }
            return null;
        }
        $compact = preg_replace('/\s+/', '', strtolower($expr));
        if (isset(self::INT_REFINEMENTS[$compact])) {
            return self::INT_REFINEMENTS[$compact];
        }
        $lower = strtolower($expr);
        if ($lower === 'bool' || $lower === 'boolean') return 'bool';
        if ($lower === 'float' || $lower === 'f64' || $lower === 'float64') return 'f64';
        if ($lower === 'f32' || $lower === 'float32') return 'f32';
        if ($lower === 'string') return 'text';
        if ($lower === 'bytes' || $lower === 'binary-string') return 'bytes';
        if ($lower === 'u64' || $lower === 'uint64') return 'u64';
        if (str_starts_with($lower, 'list<') && str_ends_with($expr, '>')) {
            $inner = self::parseDocTag(substr($expr, 5, -1), $types, $nsPrefix, $depth + 1);
            if ($inner === null || $inner === 'unit') return null;
            return match ($inner) {
                'i64' => 'list_i64',
                'text' => 'list_text',
                default => "list<$inner>",
            };
        }
        if (str_starts_with($lower, 'array<') && str_ends_with($expr, '>')) {
            $body = substr($expr, 6, -1);
            $d = 0;
            $comma = null;
            for ($i = 0, $len = strlen($body); $i < $len; ++$i) {
                if ($body[$i] === '<') ++$d;
                elseif ($body[$i] === '>') --$d;
                elseif ($body[$i] === ',' && $d === 0) {
                    $comma = $i;
                    break;
                }
            }
            if ($comma === null) return null;
            $k = self::parseDocTag(substr($body, 0, $comma), $types, $nsPrefix, $depth + 1);
            $v = self::parseDocTag(substr($body, $comma + 1), $types, $nsPrefix, $depth + 1);
            if (!in_array($k, ['text', 'i64'], true) || $v === null || $v === 'unit') return null;
            return ($k === 'text' && $v === 'text') ? 'map_text' : "map<$k,$v>";
        }
        $clean = ltrim($expr, '\\');
        if (strtolower($clean) === 'datetimeimmutable') return 'instant';
        if (in_array(strtolower($clean), ['larabind\\uint64', 'polybind\\uint64', 'uint64'], true)) return 'u64';
        // Match against manifest types (either FQN, short name in same namespace, or generated alias)
        $candidates = str_starts_with($expr, '\\') ? [$clean] : [$nsPrefix . $clean, $clean];
        foreach ($types as $tid => $tdef) {
            if ($tdef['language'] === 'php' && in_array($tdef['symbol'], $candidates, true)) {
                return $tid;
            }
            if ($tdef['alias'] === $clean || 'LaraBind\\Generated\\' . $tdef['alias'] === $clean) {
                return $tid;
            }
        }
        return null;
    }

    private static function file(string $root, string $name): string
    {
        $path = realpath($root . '/' . $name);
        if (preg_match('/^[A-Za-z0-9_.-]+(?:\/[A-Za-z0-9_.-]+)*$/D', $name) !== 1
            || $path === false || $path !== $root . '/' . $name || !is_file($path)) {
            throw new \RuntimeException("Invalid LaraBind bundle path: $name.");
        }
        return $path;
    }

    private static function verify(string $file, mixed $digest): void
    {
        if (!is_string($digest) || !preg_match('/^[0-9a-f]{64}$/D', $digest)
            || !hash_equals($digest, hash_file('sha256', $file) ?: '')) {
            throw new \RuntimeException('LaraBind artifact digest mismatch: ' . basename($file) . '.');
        }
    }

    private static function json(string $path): array
    {
        $result = json_decode(file_get_contents($path), true, flags: JSON_THROW_ON_ERROR);
        if (!is_array($result)) {
            throw new \RuntimeException('Expected a LaraBind manifest object.');
        }
        return $result;
    }

    private static function canonical(mixed $value): string
    {
        // Sort object keys recursively. List ordering is part of the ABI schema.
        $sort = static function (mixed $node) use (&$sort): mixed {
            if (!is_array($node)) {
                return $node;
            }
            if (!array_is_list($node)) {
                ksort($node, SORT_STRING);
            }
            return array_map($sort, $node);
        };
        return json_encode($sort($value), JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
    }
}

class_alias(Bundle::class, 'PolyBind\\Bundle');
