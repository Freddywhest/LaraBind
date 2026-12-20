"""Verify extended scalars, u64, UTC instants, recursive collections, records and enums across all six directions."""

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

from generation import CARGO, GO, PHP, ROOT, SUFFIX, TARGET, TOOL, command

PHP_SOURCE = r"""<?php
declare(strict_types=1);

namespace Demo;

use DateTimeImmutable;
use LaraBind\UInt64;

enum OrderState: string
{
    case Pending = 'pending';
    case Paid = 'paid';
    case Cancelled = 'cancelled';
}

enum Priority: int
{
    case Low = -1;
    case Normal = 0;
    case Urgent = 10;
}

enum FlagMode
{
    case Quiet;
    case Verbose;
}

readonly class TreeNode
{
    public function __construct(
        public int $value,
        public ?TreeNode $next,
    ) {}
}

readonly class OrderDto
{
    /**
     * @param u16 $port
     * @param list<list<int>> $matrix
     * @param array<int, list<string>> $buckets
     */
    public function __construct(
        public UInt64 $id,
        public int $port,
        public DateTimeImmutable $createdAt,
        public OrderState $state,
        public Priority $priority,
        public FlagMode $mode,
        public ?float $discount,
        public array $matrix,
        public array $buckets,
    ) {}
}

#[\LaraBind\Attributes\Ignore]
readonly class SecretDto
{
    public function __construct(public string $token) {}
}

function LeakSecret(SecretDto $secret): string
{
    return $secret->token;
}

#[Ignore]
function MistypedIgnore(int $x): int
{
    return $x;
}

function InspectOrder(OrderDto $order): OrderDto
{
    return new OrderDto(
        id: $order->id,
        port: $order->port + 1,
        createdAt: $order->createdAt->modify('+1 second'),
        state: $order->state === OrderState::Pending ? OrderState::Paid : $order->state,
        priority: $order->priority,
        mode: $order->mode,
        discount: $order->discount === null ? 1.5 : null,
        matrix: [...$order->matrix, [99]],
        buckets: $order->buckets,
    );
}

function SumTree(?TreeNode $node): int
{
    $total = 0;
    while ($node !== null) {
        $total += $node->value;
        $node = $node->next;
    }
    return $total;
}

/**
 * @param i8 $a
 * @param u8 $b
 * @param i16 $c
 * @param u16 $d
 * @param i32 $e
 * @param u32 $f
 * @param f32 $ratio
 * @param bytes $raw
 * @return u32
 */
function NarrowMix(int $a, int $b, int $c, int $d, int $e, int $f, UInt64 $big, float $ratio, string $raw): int
{
    if ($big->toDecimal() === '0' || $ratio < -1e38 || strlen($raw) === 999999) {
        return 0;
    }
    return $b + $d + ($a < 0 ? 1 : 0) + ($c < 0 ? 1 : 0) + ($e < 0 ? 1 : 0) + ($f > 0 ? 1 : 0);
}
"""

RUST_SOURCE = r"""use larabind_rust_adapter::Timestamp;
use std::collections::BTreeMap;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Severity {
    Info,
    Warn,
    Critical,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Metric {
    pub label: String,
    pub total: u64,
    pub code: u16,
    pub ratio: f32,
    pub recorded_at: Timestamp,
    pub severity: Severity,
    pub samples: Vec<Option<i32>>,
    pub index: BTreeMap<i64, Vec<String>>,
    pub payload: Vec<u8>,
}

#[larabind::ignore]
pub struct InternalState {
    pub secret: i64,
}

pub fn leak_internal(_s: InternalState) -> i64 {
    0
}

#[larabind::ignore(unexpected)]
pub fn bad_rust_ignore() -> i64 {
    1
}

pub struct Chain {
    pub value: i64,
    pub next: Option<Box<Self>>,
}

impl Chain {
    pub fn sum(&self) -> i64 {
        self.value + self.next.as_ref().map_or(0, |tail| tail.sum())
    }
    pub fn echo(self) -> Self { self }
}

impl Metric {
    pub fn code_plus(&self, delta: u16) -> Result<u16, ()> {
        self.code.checked_add(delta).ok_or(())
    }
    pub fn relabel(mut self, label: String) -> Self {
        self.label = label;
        self
    }
    pub fn mutate(&mut self) { self.code = 0; }
    #[larabind::ignore]
    pub fn hidden(&self) -> bool { true }
}

pub fn transform_metric(mut m: Metric) -> Metric {
    m.label = format!("rs:{}", m.label);
    m.code = m.code.saturating_add(2);
    m.severity = match m.severity {
        Severity::Info => Severity::Warn,
        Severity::Warn => Severity::Critical,
        Severity::Critical => Severity::Info,
    };
    m.samples.push(None);
    m
}

pub fn sub_micro_instant() -> Timestamp {
    Timestamp { seconds: 1700000000, nanos: 123_456_789 }
}

pub fn nested_option(v: Option<Option<i64>>) -> Option<Option<i64>> { v }

pub fn u64_boundary(v: u64) -> u64 {
    v
}

pub fn narrow_widths(a: i8, b: u8, c: i16, d: u16, e: i32, f: u32, g: f32) -> i64 {
    (a as i64) + (b as i64) + (c as i64) + (d as i64) + (e as i64) + (f as i64) + (g as i64)
}
"""

GO_SOURCE = r"""package app

import "time"

type Stage string

const (
	StageDraft     Stage = "draft"
	StagePublished Stage = "published"
)

type StepCode int64

const (
	StepCodeInit StepCode = -10
	StepCodeDone StepCode = 200
)

type GeoBatch struct {
	Origin    string
	Seq       uint64
	Port      uint16
	Weight    float32
	Stamp     time.Time
	Stage     Stage
	Step      StepCode
	Tags      map[string][]int32
	Readings  map[int64]*uint16
	Signature []byte
}

//larabind:ignore
type HiddenConfig struct {
	Key string
}

func ExposeHidden(h HiddenConfig) string {
	return h.Key
}

//larabind:ignore invalid trailing text
func BadGoIgnore() int64 {
	return 1
}

func (b GeoBatch) PortPlus(delta uint16) uint16 { return b.Port + delta }
func (b *GeoBatch) Mutate() { b.Port = 0 }
//larabind:ignore
func (b GeoBatch) Hidden() bool { return true }

func AdvanceBatch(b GeoBatch) GeoBatch {
	b.Origin = "go:" + b.Origin
	b.Port += 5
	b.Stamp = b.Stamp.Add(2 * time.Second)
	if b.Stage == StageDraft {
		b.Stage = StagePublished
	}
	b.Step = StepCodeDone
	return b
}

func NestedOption(v **int64) **int64 { return v }

func EchoU64(v uint64) uint64 {
	return v
}

func SubMicroGo() time.Time {
	return time.Unix(1700000000, 987654321).UTC()
}
"""

RUST_CLIENT = r"""use larabind_rust_adapter as pb;
use std::collections::BTreeMap;
use std::ffi::c_void;

#[allow(dead_code)]
mod imports {
    include!("imports.rs");
}

unsafe extern "C" fn probe(
    state: *mut c_void, engine: *mut pb::Engine, scope: u64, args: *const pb::Value,
    count: usize, sink: *mut c_void, emit: pb::Emit, error: pb::Error,
) -> pb::Status {
    unsafe {
        pb::dispatch(state, engine, scope, args, count, sink, emit, error, |call, _| {
            // 1. Rust -> PHP DTO, Enums, UInt64, Instant, nested lists & int maps
            let ts = pb::Timestamp::from_micros(-750_000);
            let order = imports::Php_Demo_OrderDto {
                id: u64::MAX,
                port: 8080,
                createdAt: ts,
                state: imports::Php_Demo_OrderState::Pending,
                priority: imports::Php_Demo_Priority::Urgent,
                mode: imports::Php_Demo_FlagMode::Verbose,
                discount: None,
                matrix: vec![vec![1, 2], vec![]],
                buckets: BTreeMap::from([(-5, vec!["alpha".into(), "a\0b".into()])]),
            };
            let updated = match imports::php_Demo_InspectOrder(call, order) {
                Ok(v) => v,
                Err(e) => return call.emit_binding_error(&e),
            };
            if updated.id != u64::MAX
                || updated.port != 8081
                || updated.createdAt != (pb::Timestamp { seconds: 0, nanos: 250_000_000 })
                || updated.state != imports::Php_Demo_OrderState::Paid
                || updated.priority != imports::Php_Demo_Priority::Urgent
                || updated.mode != imports::Php_Demo_FlagMode::Verbose
                || updated.discount != Some(1.5)
                || updated.matrix.len() != 3
            {
                return pb::EXECUTION_FAILED;
            }

            // 2. Rust -> Go struct, string/int64 enums, u64, sub-microsecond Timestamp
            let go_ts = pb::Timestamp { seconds: 1700000000, nanos: 123_456_789 };
            let batch = imports::Go_example_local_types_app_GeoBatch {
                Origin: "rust".into(),
                Seq: 9_223_372_036_854_775_808,
                Port: 443,
                Weight: 2.25,
                Stamp: go_ts,
                Stage: imports::Go_example_local_types_app_Stage::Draft,
                Step: imports::Go_example_local_types_app_StepCode::Init,
                Tags: BTreeMap::from([("ok".into(), vec![-10, 20])]),
                Readings: BTreeMap::from([(1, Some(65535)), (2, None)]),
                Signature: vec![0, 255, 1],
            };
            if imports::go_example_local_types_app_GeoBatch_PortPlus(call, batch.clone(), 1) != Ok(444) {
                return pb::EXECUTION_FAILED;
            }
            let next_batch = match imports::go_example_local_types_app_AdvanceBatch(call, batch) {
                Ok(v) => v,
                Err(e) => return call.emit_binding_error(&e),
            };
            if next_batch.Origin != "go:rust"
                || next_batch.Seq != 9_223_372_036_854_775_808
                || next_batch.Port != 448
                || next_batch.Stamp != (pb::Timestamp { seconds: 1700000002, nanos: 123_456_789 })
                || next_batch.Stage != imports::Go_example_local_types_app_Stage::Published
                || next_batch.Step != imports::Go_example_local_types_app_StepCode::Done
            {
                return pb::EXECUTION_FAILED;
            }

            call.emit_scalar(&pb::binding::Scalar::I64(777))
        })
    }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn polybind_register_v1(engine: *mut pb::Engine, api: *const pb::Api) -> pb::Status {
    let entries = [pb::Export {
        id: 910,
        name: pb::Span::borrowed(b"fixture:rust:extended_types"),
        tags: std::ptr::null(),
        count: 0,
        result: 2,
        reserved: 0,
        entry: probe,
    }];
    unsafe { pb::register(engine, api, &entries) }
}
"""

GO_CLIENT = r"""package main

/*
#include "bridge.h"
*/
import "C"

import (
	"math"
	"time"
	"unsafe"

	bindings "example.local/types/generated/imports"
)

func generatedExport(_ uint64, _ []scalar, _ scopedCaller) (scalar, bool, error) { return scalar{}, false, nil }

//export pb_type_client_probe
func pb_type_client_probe(state unsafe.Pointer, engine *C.pb_engine, scope C.uint64_t,
	sink unsafe.Pointer, emit C.pb_emit_value, failure C.pb_emit_error) (status C.pb_status) {
	defer func() {
		if recover() != nil {
			status = C.pb_go_panic(sink, failure)
		}
	}()
	client := bindings.New(BindingCall{state: state, engine: engine, scope: scope})

	// 1. Go -> PHP DTO, Enums, UInt64, UTC time.Time
	pre := time.Unix(-1, 250_000_000).UTC()
	order := bindings.Php_Demo_OrderDto{
		Id:        math.MaxUint64,
		Port:      9000,
		CreatedAt: pre,
		State:     bindings.Php_Demo_OrderState_Pending,
		Priority:  bindings.Php_Demo_Priority_Low,
		Mode:      bindings.Php_Demo_FlagMode_Quiet,
		Discount:  nil,
		Matrix:    [][]int64{{10, 20}},
		Buckets:   map[int64][]string{7: {"go", "php"}},
	}
	gotOrder, err := client.Php_Demo_InspectOrder(order)
	if err != nil || gotOrder.Id != math.MaxUint64 || gotOrder.Port != 9001 ||
		gotOrder.State != bindings.Php_Demo_OrderState_Paid || gotOrder.Discount == nil || *gotOrder.Discount != 1.5 {
		return C.PB_EXECUTION_FAILED
	}

	// 2. Go -> Rust struct, enum, sub-microsecond time.Time, u64
	chain := bindings.Rust_demo_Chain{Value: 40, Next: &bindings.Rust_demo_Chain{Value: 2}}
	if n, err := client.Rust_demo_Chain_sum(chain); err != nil || n != 42 {
		return C.PB_EXECUTION_FAILED
	}
	sample := int32(-42)
	metric := bindings.Rust_demo_Metric{
		Label:       "from-go",
		Total:       uint64(1) << 63,
		Code:        10,
		Ratio:       0.5,
		Recorded_at:  time.Unix(1700000000, 555_444_333).UTC(),
		Severity:    bindings.Rust_demo_Severity_Info,
		Samples:     []*int32{&sample},
		Index:       map[int64][]string{-1: {"x"}},
		Payload:     []byte{9, 0, 8},
	}
	if code, err := client.Rust_demo_Metric_code_plus(metric, 5); err != nil || code != 15 {
		return C.PB_EXECUTION_FAILED
	}
	gotMetric, err := client.Rust_demo_transform_metric(metric)
	if err != nil || gotMetric.Label != "rs:from-go" || gotMetric.Code != 12 ||
		gotMetric.Severity != bindings.Rust_demo_Severity_Warn || len(gotMetric.Samples) != 2 || gotMetric.Samples[1] != nil ||
		!gotMetric.Recorded_at.Equal(metric.Recorded_at) {
		return C.PB_EXECUTION_FAILED
	}

	return C.pb_go_emit_i64(sink, emit, 888)
}
"""

GO_CLIENT_C = r"""#include "_cgo_export.h"
#include "larabind_go.h"

static pb_status run_probe(void *state, pb_engine *engine, uint64_t scope,
    const pb_value *args, size_t count, void *sink, pb_emit_value emit, pb_emit_error fail) {
    (void)args;
    (void)count;
    return pb_type_client_probe(state, engine, scope, sink, emit, fail);
}

pb_status polybind_register_v1(pb_engine *engine, const pb_module_api *api) {
    static const pb_export exports[] = {
        {911, {(const uint8_t *)"fixture:go:extended_types", 25}, NULL, 0, PB_I64, 0, run_probe},
    };
    return pb_go_register(engine, api, exports, 1);
}
"""

PHP_RUNNER = r"""<?php
declare(strict_types=1);

use Demo\{FlagMode, OrderDto, OrderState, Priority, TreeNode};
use LaraBind\{BindingCodec, Bundle, ExtensionBackend, FfiBackend, NativeFailure, Runtime, UInt64, Value};
use LaraBind\Generated\{
    Bindings,
    Go_example_local_types_app_GeoBatch,
    Go_example_local_types_app_Stage,
    Go_example_local_types_app_StepCode,
    Rust_demo_Chain,
    Rust_demo_Metric,
    Rust_demo_Severity
};

$root = getenv('LARABIND_ROOT');
require "$root/adapters/php/Runtime.php";
require "$root/adapters/php/Bundle.php";
require $argv[2];

$backendName = $argv[1];
$bundleDir = $argv[3];
$rustClient = $argv[4];
$goClient = $argv[5];

if ($backendName === 'extension') {
    require "$root/php-extension/ExtensionBackend.php";
    $backend = new ExtensionBackend();
} else {
    require "$root/php-ffi/FfiBackend.php";
    $suffix = PHP_OS_FAMILY === 'Darwin' ? 'dylib' : 'so';
    $backend = FfiBackend::open("$root/target/interop/host.$suffix", file_get_contents("$root/target/interop/host.ffi.h"));
}

function assertSame(mixed $expected, mixed $actual, string $label): void
{
    if ($expected !== $actual) {
        throw new RuntimeException("$label mismatch: expected " . var_export($expected, true) . ", got " . var_export($actual, true));
    }
}

$pin = hash_file('sha256', "$bundleDir/bundle.json");
$runtime = Bundle::open($backend, $bundleDir, $pin);
try {
    $runtime->load($rustClient);
    $runtime->load($goClient);
    $runtime->scope(static function (int $scope) use ($runtime): void {
        $api = new Bindings($runtime, $scope);

        // 1. Lossless UInt64 boundaries across PHP, Rust and Go
        foreach (['0', '9223372036854775807', '9223372036854775808', '18446744073709551615'] as $dec) {
            $u = UInt64::fromDecimal($dec);
            assertSame($dec, $api->rust_demo_u64_boundary($u)->toDecimal(), "Rust u64 $dec");
            assertSame($dec, $api->go_example_local_types_app_EchoU64($u)->toDecimal(), "Go u64 $dec");
        }
        $aboveSigned = UInt64::fromDecimal('9223372036854775808');
        try {
            $aboveSigned->toInt();
            throw new LogicException('Expected toInt overflow');
        } catch (RangeException) {}

        foreach (['rust_demo_nested_option', 'go_example_local_types_app_NestedOption'] as $method) {
            assertSame(null, $api->$method(null), 'outer absence');
            foreach ([null, 0, PHP_INT_MAX] as $inner) {
                $result = $api->$method(new \LaraBind\Some($inner));
                assertSame(true, $result instanceof \LaraBind\Some, 'outer presence');
                assertSame($inner, $result->value, 'inner presence');
            }
        }
        try {
            BindingCodec::encodeSchema([PHP_INT_MAX], 'list<f64>');
            throw new LogicException('Lossy integer conversion accepted');
        } catch (InvalidArgumentException $e) {
            assertSame(true, str_contains($e->getMessage(), '[0]'), 'lossy integer path');
        }

        try {
            BindingCodec::encodeSchema(['sensitive-key' => 9876543], 'map<text,u8>');
            throw new LogicException('Invalid map accepted');
        } catch (InvalidArgumentException $e) {
            assertSame(true, str_contains($e->getMessage(), '[0]'), 'map index');
            assertSame(false, str_contains($e->getMessage(), 'sensitive-key'), 'map key redaction');
            assertSame(false, str_contains($e->getMessage(), '9876543'), 'value redaction');
        }
        $extremes = [PHP_INT_MAX => 1, PHP_INT_MAX - 1 => 2, PHP_INT_MIN => 3];
        $encoded = BindingCodec::encodeSchema($extremes, 'map<i64,u8>');
        assertSame([PHP_INT_MIN => 3, PHP_INT_MAX - 1 => 2, PHP_INT_MAX => 1],
            BindingCodec::decodeSchema($encoded, 'map<i64,u8>'), 'integer map key order');

        // 2. Narrow integers & finite floats
        assertSame(300, $api->rust_demo_narrow_widths(-128, 255, -32768, 32941, -100, 100, 0.0), 'Rust narrow widths');
        assertSame(269, $api->php_Demo_NarrowMix(-1, 255, -1, 10, -1, 1, UInt64::fromInt(1), 1.25, "\x00\xff"), 'PHP narrow mix');
        foreach ([[-129, 0], [0, 256]] as [$i8Val, $u8Val]) {
            try {
                $api->rust_demo_narrow_widths($i8Val, $u8Val, 0, 0, 0, 0, 0.0);
                throw new LogicException('Out-of-range narrow integer accepted');
            } catch (InvalidArgumentException $e) {
                assertSame(true, str_contains($e->getMessage(), '$p0') || str_contains($e->getMessage(), '$p1'), 'narrow int path');
            }
        }
        foreach ([NAN, INF, -INF, 1e300, 0.1, 1e-300] as $badFloat) {
            try {
                $api->rust_demo_narrow_widths(0, 0, 0, 0, 0, 0, $badFloat);
                throw new LogicException('Invalid f32 accepted');
            } catch (InvalidArgumentException $e) {
                assertSame(true, str_contains($e->getMessage(), '$p6'), 'float error path');
            }
        }

        // 3. PHP -> Rust struct & enum & UTC instant (with non-UTC input timezone)
        $ny = new DateTimeImmutable('2026-12-19T15:30:45.123456-05:00');
        $metric = new Rust_demo_Metric(
            label: 'latency',
            total: UInt64::fromDecimal('18446744073709551615'),
            code: 65534,
            ratio: 3.5,
            recorded_at: $ny,
            severity: Rust_demo_Severity::Warn,
            samples: [-2147483648, null, 2147483647],
            index: [-99 => ['a', "b\0c"], 0 => []],
            payload: "\x00\x01\xfe",
        );
        assertSame(65535, $api->rust_demo_Metric_code_plus($metric, 1), 'borrow method');
        try {
            $api->rust_demo_Metric_code_plus($metric, 2);
            throw new LogicException('Missing Rust method error');
        } catch (NativeFailure $error) {
            assertSame('RESULT_ERR', $error->nativeCode, 'method error translation');
        }
        assertSame('new', $api->rust_demo_Metric_relabel($metric, 'new')->label, 'owned method');
        assertSame('latency', $metric->label, 'original receiver unchanged');
        $outMetric = $api->rust_demo_transform_metric($metric);
        assertSame('rs:latency', $outMetric->label, 'Rust struct label');
        assertSame('18446744073709551615', $outMetric->total->toDecimal(), 'Rust struct u64');
        assertSame(65535, $outMetric->code, 'Rust struct u16');
        assertSame(Rust_demo_Severity::Critical, $outMetric->severity, 'Rust enum');
        assertSame('UTC', $outMetric->recorded_at->getTimezone()->getName(), 'UTC timezone');
        assertSame('2026-12-19T20:30:45.123456+00:00', $outMetric->recorded_at->format('Y-m-d\TH:i:s.uP'), 'UTC instant');
        assertSame([-2147483648, null, 2147483647, null], $outMetric->samples, 'Rust nullable list field');

        // 4. PHP -> Go struct & backed enums & pre-1970 instant
        $pre1970 = new DateTimeImmutable('1969-12-31T23:59:55.500000+00:00');
        $batch = new Go_example_local_types_app_GeoBatch(
            Origin: 'php',
            Seq: UInt64::fromDecimal('10000000000000000000'),
            Port: 80,
            Weight: -1.5,
            Stamp: $pre1970,
            Stage: Go_example_local_types_app_Stage::Draft,
            Step: Go_example_local_types_app_StepCode::Init,
            Tags: ['west' => [-1, 2]],
            Readings: [10 => 500, 20 => null],
            Signature: "\xff\x00",
        );
        assertSame(81, $api->go_example_local_types_app_GeoBatch_PortPlus($batch, 1), 'Go method');
        $outBatch = $api->go_example_local_types_app_AdvanceBatch($batch);
        assertSame('go:php', $outBatch->Origin, 'Go struct origin');
        assertSame(85, $outBatch->Port, 'Go struct u16');
        assertSame('1969-12-31T23:59:57.500000+00:00', $outBatch->Stamp->format('Y-m-d\TH:i:s.uP'), 'Go pre-1970 instant');
        assertSame(Go_example_local_types_app_Stage::Published, $outBatch->Stage, 'Go string enum');
        assertSame(Go_example_local_types_app_StepCode::Done, $outBatch->Step, 'Go int enum');
        assertSame([10 => 500, 20 => null], $outBatch->Readings, 'Go map<i64, ?u16>');

        // 5. Sub-microsecond loss rejection in PHP DateTimeImmutable
        foreach (['rust_demo_sub_micro_instant', 'go_example_local_types_app_SubMicroGo'] as $fn) {
            try {
                $api->$fn();
                throw new LogicException("Sub-microsecond instant accepted from $fn");
            } catch (UnexpectedValueException $e) {
                assertSame(true, str_contains($e->getMessage(), 'sub-microsecond'), 'sub-microsecond diagnostic');
            }
        }

        // 6. Recursive optional tree, depth limit (16), and cyclic object graph rejection
        $chain = new Rust_demo_Chain(10, new Rust_demo_Chain(32, null));
        $copy = $api->rust_demo_Chain_echo($chain);
        assertSame(42, $api->rust_demo_Chain_sum($copy), 'recursive Rust method');
        assertSame(32, $copy->next->value, 'recursive Rust return');
        assertSame(null, $copy->next->next, 'recursive Rust termination');
        $tree = new TreeNode(10, new TreeNode(20, new TreeNode(12, null)));
        assertSame(42, $api->php_Demo_SumTree($tree), 'recursive optional DTO');
        assertSame(0, $api->php_Demo_SumTree(null), 'nullable top-level DTO');

        $longChain = null;
        for ($i = 0; $i < 20; ++$i) {
            $longChain = new Rust_demo_Chain(1, $longChain);
        }
        try {
            $api->rust_demo_Chain_sum($longChain);
            throw new LogicException('Excessive Rust chain accepted');
        } catch (InvalidArgumentException $e) {
            assertSame(true, str_contains($e->getMessage(), 'depth 16'), 'Rust recursive depth limit');
        }
        $deep = null;
        for ($i = 0; $i < 20; ++$i) {
            $deep = new TreeNode(1, $deep);
        }
        try {
            $api->php_Demo_SumTree($deep);
            throw new LogicException('Excessive nesting depth accepted');
        } catch (InvalidArgumentException $e) {
            assertSame(true, str_contains($e->getMessage(), 'depth 16') && str_contains($e->getMessage(), '.next'), 'depth path');
        }

        // Field/index path reporting on nested invalid element
        $badMetric = new Rust_demo_Metric(
            label: 'bad',
            total: UInt64::fromInt(1),
            code: 70000, // exceeds u16!
            ratio: 1.0,
            recorded_at: $ny,
            severity: Rust_demo_Severity::Info,
            samples: [],
            index: [],
            payload: '',
        );
        try {
            $api->rust_demo_transform_metric($badMetric);
            throw new LogicException('Out-of-range u16 field accepted');
        } catch (InvalidArgumentException $e) {
            assertSame(true, str_contains($e->getMessage(), '$p0.code'), 'record field error path');
        }

        // Cyclic object graph detection via non-readonly mutable wrapper test on BindingCodec
        $nodeA = new stdClass();
        $nodeA->next = $nodeA;
        $cycleTypes = [
            'record:cycle' => [
                'kind' => 'record',
                'php_class' => stdClass::class,
                'fields' => [['name' => 'next', 'type' => 'optional<record:cycle>']],
            ],
        ];
        try {
            BindingCodec::encodeSchema($nodeA, 'record:cycle', $cycleTypes, '$root');
            throw new LogicException('Cyclic object graph accepted');
        } catch (InvalidArgumentException $e) {
            assertSame(true, str_contains($e->getMessage(), 'Cyclic object graph') && str_contains($e->getMessage(), '$root.next'), 'cycle path');
        }

        // 7. Native Rust and Go callers invoking PHP, Go, and Rust with extended types
        assertSame(777, $runtime->invoke($scope, 910)->data, 'Rust client six-direction extended types');
        assertSame(888, $runtime->invoke($scope, 911)->data, 'Go client six-direction extended types');
    });
} finally {
    $runtime->close();
}
echo "$backendName: extended PB-05 types, records, enums, instants and u64 passed all six directions\n";
"""


class ExtendedTypes(unittest.TestCase):
    def test_extended_types_records_enums_and_diagnostics_all_six_directions(self):
        TARGET.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TARGET) as folder:
            root = Path(folder)
            (root / "app.php").write_text(PHP_SOURCE)
            rust_dir = root / "rust"
            (rust_dir / "src").mkdir(parents=True)
            adapter = ROOT / "adapters/rust"
            attrs = ROOT / "adapters/rust-attributes"
            (rust_dir / "Cargo.toml").write_text(
                '[package]\nname = "extended-types-rust"\nversion = "0.1.0"\nedition = "2024"\n'
                '[lib]\ncrate-type = ["cdylib"]\n[workspace]\n[dependencies]\n'
                f'larabind-rust-adapter = {{ path = {json.dumps(str(adapter))} }}\n'
                f'larabind = {{ package = "larabind-attributes", path = {json.dumps(str(attrs))} }}\n'
            )
            # First verify discovery diagnostics including malformed ignore and excluded type dependencies
            (rust_dir / "src/lib.rs").write_text(RUST_SOURCE)
            go_dir = root / "go"
            (go_dir / "app").mkdir(parents=True)
            (go_dir / "go.mod").write_text(
                "module example.local/types\n\ngo 1.27\n"
                "require larabind.local/go-adapter v0.0.0\n"
                f'replace larabind.local/go-adapter => {json.dumps(str(ROOT / "adapters/go"))}\n'
            )
            (go_dir / "app/types.go").write_text(GO_SOURCE)
            project = root / "project.json"
            project.write_text(
                json.dumps({
                    "php": ["app.php"],
                    "rust": [{"crate": "demo", "path": "rust/src/lib.rs"}],
                    "go": ["go/app"],
                })
            )

            discovered = json.loads(command([sys.executable, TOOL, "discover", project]))
            diag_map = {d["export"]: d["reason"] for d in discovered["diagnostics"]}
            self.assertIn("excluded type dependency", diag_map["php:Demo\\LeakSecret"])
            self.assertIn("excluded type dependency", diag_map["rust:demo:leak_internal"])
            self.assertIn("excluded type dependency", diag_map["go:example.local/types/app:ExposeHidden"])
            self.assertIn("malformed", diag_map["php:Demo\\MistypedIgnore"])
            self.assertIn("malformed", diag_map["rust:demo:bad_rust_ignore"])
            self.assertIn("malformed", diag_map["go:example.local/types/app:BadGoIgnore"])

            entries = {e["symbol"]: e for e in discovered["manifest"]["exports"]}
            self.assertEqual(entries["Metric::code_plus"]["receiver"], "borrow")
            self.assertEqual(entries["Metric::relabel"]["receiver"], "value")
            self.assertEqual(entries["GeoBatch.PortPlus"]["receiver"], "value")
            self.assertNotIn("GeoBatch.Hidden", entries)
            self.assertNotIn("Metric::hidden", entries)
            self.assertIn("mutable receiver", diag_map["rust:demo:Metric::mutate"])
            self.assertIn("non-pointer", diag_map["go:example.local/types/app:*GeoBatch.Mutate"])

            # Clean out the intentional Rust proc-macro compile_error! item before cargo build
            clean_rust = RUST_SOURCE.replace("#[larabind::ignore(unexpected)]\npub fn bad_rust_ignore() -> i64 {\n    1\n}\n", "")
            (rust_dir / "src/lib.rs").write_text(
                clean_rust + '\nmod exports { include!(env!("LARABIND_RUST_EXPORTS")); }\n'
            )
            command([CARGO, "generate-lockfile", "--offline"], cwd=rust_dir)

            bundle = Path(
                command([
                    sys.executable,
                    TOOL,
                    "build",
                    project,
                    "--output",
                    root / "dist",
                    "--rust-manifest",
                    rust_dir / "Cargo.toml",
                    "--go-module",
                    go_dir,
                    "--php-bootstrap",
                    root / "app.php",
                    "--extension",
                    ROOT / "target/interop/larabind.so",
                ]).strip()
            )
            generated_src_hash = json.loads((bundle / "build.json").read_text())["source_generation"]
            generated = Path(
                command([sys.executable, TOOL, "generate", project, "--output", root / "gen"]).strip()
            )
            self.assertEqual(generated.name, generated_src_hash)

            # Build Rust and Go native caller modules against the generated imports
            rc_dir = root / "rust-client"
            (rc_dir / "src").mkdir(parents=True)
            (rc_dir / "Cargo.toml").write_text(
                '[package]\nname = "types-rust-client"\nversion = "0.1.0"\nedition = "2024"\n'
                '[lib]\ncrate-type = ["cdylib"]\n[workspace]\n[dependencies]\n'
                f'larabind-rust-adapter = {{ path = {json.dumps(str(adapter))} }}\n'
            )
            (rc_dir / "src/lib.rs").write_text(RUST_CLIENT)
            shutil.copyfile(generated / "rust/imports.rs", rc_dir / "src/imports.rs")
            command([CARGO, "build", "--offline"], cwd=rc_dir, CARGO_TARGET_DIR=str(root / "rc-target"))
            rust_client_lib = root / f"rc-target/debug/libtypes_rust_client.{SUFFIX}"

            shutil.copytree(generated / "go", go_dir / "generated")
            gc_dir = go_dir / "client"
            gc_dir.mkdir()
            shutil.copyfile(generated / "go/bridge.go", gc_dir / "bridge.go")
            shutil.copyfile(generated / "go/bridge.h", gc_dir / "bridge.h")
            (gc_dir / "client.go").write_text(GO_CLIENT)
            (gc_dir / "exports.c").write_text(GO_CLIENT_C)
            flags = shlex.join(["-I" + str(ROOT / p) for p in ("include", "adapters/go")])
            go_client_lib = go_dir / f"client.{SUFFIX}"
            command(
                [GO, "build", "-mod=readonly", "-buildmode=c-shared", "-o", go_client_lib, "./client"],
                cwd=go_dir,
                CGO_CFLAGS=flags,
                CGO_ENABLED="1",
                GOTOOLCHAIN="local",
            )

            runner = root / "runner.php"
            runner.write_text(PHP_RUNNER)
            for backend in ("extension", "ffi"):
                php_flags = ["-d", f"extension={ROOT / 'target/interop/larabind.so'}"] if backend == "extension" else []
                out = command([PHP, *php_flags, runner, backend, root / "app.php", bundle, rust_client_lib, go_client_lib], LARABIND_ROOT=str(ROOT))
                self.assertIn("passed all six directions", out)

            # Verify Bundle::open rejects PHP DTO property drift and PHP Enum case drift
            drifted_dto = root / "drifted_dto.php"
            drifted_dto.write_text(PHP_SOURCE.replace("public int $port,", "public string $port,"))
            bad_dto = subprocess.run(
                [PHP, "-d", f"extension={ROOT / 'target/interop/larabind.so'}", runner, "extension", drifted_dto, bundle, rust_client_lib, go_client_lib],
                capture_output=True,
                text=True, env=os.environ | {"LARABIND_ROOT": str(ROOT)},
            )
            self.assertNotEqual(bad_dto.returncode, 0)
            self.assertIn("PHP DTO property", bad_dto.stderr + bad_dto.stdout)

            drifted_enum = root / "drifted_enum.php"
            drifted_enum.write_text(PHP_SOURCE.replace("case Paid = 'paid';", "case Paid = 'settled';"))
            bad_enum = subprocess.run(
                [PHP, "-d", f"extension={ROOT / 'target/interop/larabind.so'}", runner, "extension", drifted_enum, bundle, rust_client_lib, go_client_lib],
                capture_output=True,
                text=True, env=os.environ | {"LARABIND_ROOT": str(ROOT)},
            )
            self.assertNotEqual(bad_enum.returncode, 0)
            self.assertIn("PHP enum", bad_enum.stderr + bad_enum.stdout)


if __name__ == "__main__":
    unittest.main()
