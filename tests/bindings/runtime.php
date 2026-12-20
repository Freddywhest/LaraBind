<?php
declare(strict_types=1);

use LaraBind\Generated\Bindings;
use LaraBind\NativeFailure;

require __DIR__ . '/../feasibility/laravel/fixture.php';
require __DIR__ . '/fixture/service.php';
require $argv[2] . '/php/Bindings.php';

$runtime = fixtureRuntime($argv[1]);
try {
    foreach (array_slice($argv, 3) as $module) {
        $runtime->load($module);
    }
    require __DIR__.'/../interop/streams.php';
    $closed = 0;
    registerStreamCallbacks($runtime, static function () use (&$closed) { ++$closed; });
    require $argv[2].'/php/Streams.php';
    LaraBind\Generated\registerPhp($runtime);
    $manifest = json_decode(file_get_contents($argv[2] . "/manifest.json"), true, flags: JSON_THROW_ON_ERROR);
    $runtime->scope(static function (int $scope) use ($runtime, $manifest, &$closed): void {
        $reader = new LaraBind\Generated\Streams($runtime, $scope);
        equals(['', "a\0b", 'end'], iterator_to_array($reader->items(6, 3)), 'PHP stream items');
        $bindings = new Bindings($runtime, $scope);
        $bindings->php_Demo_MathService_Reset();
        equals(42, $bindings->php_Demo_MathService_Instance(2), 'fresh receiver');
        equals(42, $bindings->php_Demo_Add(3, 39), 'PHP typed import');
        equals(false, $bindings->php_GlobalFlag(true), 'PHP global export');
        equals(42, $bindings->rust_demo_add(12, 30), 'Rust typed import');
        equals(false, $bindings->rust_demo_flip(true), 'Rust boolean');
        equals("\0\xff", $bindings->rust_demo_echo_bytes("\0\xff"), 'Rust bytes');
        equals(null, $bindings->rust_demo_nested_unit(), 'Rust unit');
        equals(null, $bindings->php_Demo_Done(), 'PHP unit');
        equals(2.5, $bindings->go_larabind_local_binding_fixture_app_Ratio(5.0), 'Go float');
        equals('go:café', $bindings->go_larabind_local_binding_fixture_app_Decorate('café'), 'Go text');
        equals("\0\xff", $bindings->go_larabind_local_binding_fixture_app_Echo("\0\xff"), 'Go bytes');
        equals(null, $bindings->go_larabind_local_binding_fixture_app_Done(), 'Go unit');
        equals(42, $runtime->invoke($scope, 901)->data, 'Generated Go import into PHP and Rust');
        equals('go:php:fixture', $runtime->invoke($scope, 902)->data, 'Generated Rust import into PHP and Go');

        equals(7, $closed, 'exactly one close per PHP, Rust and Go stream before scope exit');
        foreach ([
            ['rust_demo_checked', 'rust_demo_validate', 'rust', 'RESULT_ERR'],
            ['go_larabind_local_binding_fixture_app_Checked', 'go_larabind_local_binding_fixture_app_Validate', 'go', 'GO_ERROR'],
        ] as [$checked, $validate, $language, $code]) {
            foreach ([[$checked, -1], [$validate, false]] as [$method, $input]) {
                try {
                    $bindings->$method($input);
                    throw new RuntimeException('Expected application error');
                } catch (NativeFailure $error) {
                    equals(\LaraBind\ExecutionFailure::class, $error::class, 'typed application failure');
                    equals(match ($method) {
                        'rust_demo_checked' => 'NEGATIVE_AMOUNT',
                        'go_larabind_local_binding_fixture_app_Validate' => 'INVALID_FLAG',
                        default => $code,
                    }, $error->nativeCode, 'application code');
                    equals($language, $error->language, 'application origin');
                    equals(false, str_contains($error->getMessage(), 'private'), 'error redaction');
                }
            }
            equals(5, $bindings->$checked(5), 'success after failure');
            equals(null, $bindings->$validate(true), 'fallible unit');
        }

        foreach (['php_Demo_TextMap', 'rust_demo_text_map', 'go_larabind_local_binding_fixture_app_TextMap'] as $method) {
            equals([], $bindings->$method([]), "$method empty map");
            equals(['' => 'z', '01' => '', 'é' => "a\0b"], $bindings->$method(['é' => "a\0b", '01' => '', '' => 'z']), "$method text map");
        }
        foreach ([['x'], ['x', '', 'x', ''], ['z', '', 'a', ''], ['-1', '']] as $frames) {
            try {
                \LaraBind\BindingCodec::decodeTextMap(\LaraBind\BindingCodec::encodeTextList($frames));
                throw new LogicException('invalid map accepted');
            } catch (UnexpectedValueException) {}
        }
        foreach (['php_Demo_MaybeText', 'rust_demo_maybe_text', 'go_larabind_local_binding_fixture_app_MaybeText'] as $method) {
            foreach ([null, '', "café\0text", str_repeat('x', 524284)] as $input) {
                equals($input, $bindings->$method($input), "$method nullable text");
            }
        }
        try {
            \LaraBind\BindingCodec::decodeOptionalText(\LaraBind\BindingCodec::encodeTextList(['', 'extra']));
            throw new LogicException('multiple nullable text frames accepted');
        } catch (InvalidArgumentException) {}
        foreach (['php_Demo_MathService_Optional', 'rust_demo_optional', 'go_larabind_local_binding_fixture_app_Optional'] as $method) {
            foreach ([null, 0, PHP_INT_MIN, PHP_INT_MAX] as $input) {
                equals($input, $bindings->$method($input), "$method nullable i64");
            }
        }
        foreach (['php_Demo_MathService_Reverse', 'rust_demo_reverse', 'go_larabind_local_binding_fixture_app_Reverse'] as $method) {
            $input = [PHP_INT_MIN, -10, 0, PHP_INT_MAX];
            equals(array_reverse($input), $bindings->$method($input), "$method i64 list");
            equals([], $bindings->$method([]), "$method empty list");
        }
        foreach (['php_Demo_TextList', 'rust_demo_text_list', 'go_larabind_local_binding_fixture_app_TextList'] as $method) {
            foreach ([[], ['', 'café', "a\0b"], [str_repeat('x', 512 * 1024 - 4)]] as $input) {
                equals($input, $bindings->$method($input), "$method text list");
            }
            foreach ([[1], ["\xff"], [str_repeat('x', 512 * 1024 - 3)], array_fill(0, 65537, '')] as $input) {
                try {
                    $bindings->$method($input);
                    throw new RuntimeException('Expected invalid text list rejection');
                } catch (InvalidArgumentException) {
                }
            }
        }
        foreach (['rust_demo_text_list', 'go_larabind_local_binding_fixture_app_TextList'] as $alias) {
            $descriptor = array_values(array_filter($manifest['exports'], static fn (array $entry) => $entry['alias'] === $alias))[0];
            foreach (["x", pack('V', 10) . 'x', pack('V', 1) . "\xff", str_repeat(pack('V', 0), 65537)] as $bytes) {
                try {
                    $runtime->invoke($scope, (int)$descriptor['id'], [new LaraBind\Value(LaraBind\Value::BYTES, $bytes)]);
                    throw new RuntimeException('Expected malformed text list rejection');
                } catch (NativeFailure $error) {
                    equals(1, $error->status, 'invalid packed text list');
                }
            }
        }
        try {
            $bindings->rust_demo_reverse([1, '2']);
            throw new RuntimeException('Expected list element validation');
        } catch (InvalidArgumentException) {
        }
        try {
            $bindings->go_larabind_local_binding_fixture_app_Reverse(array_fill(0, 65537, 0));
            throw new RuntimeException('Expected list size validation');
        } catch (InvalidArgumentException) {
        }
        $descriptor = array_values(array_filter($manifest['exports'], static fn (array $entry) => $entry['alias'] === 'rust_demo_reverse'))[0];
        try {
            $runtime->invoke($scope, (int)$descriptor['id'], [new LaraBind\Value(LaraBind\Value::BYTES, 'broken')]);
            throw new RuntimeException('Expected malformed list payload rejection');
        } catch (NativeFailure $error) {
            equals(1, $error->status, 'invalid packed i64 list');
        }
        try {
            $bindings->go_larabind_local_binding_fixture_app_Decorate("\xff");
            throw new RuntimeException('Expected invalid UTF-8 rejection');
        } catch (NativeFailure $error) {
            equals(1, $error->status, 'text conversion failure');
        }
    });
} finally {
    $runtime->close();
}
echo "$argv[1]: compiled generated bindings passed all six call directions\n";
