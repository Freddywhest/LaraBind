package binding

import (
	"encoding/binary"
	"fmt"
	"math"
	"slices"
	"sort"
	"time"
	"unicode/utf8"
)

const (
	maxWireBytes = 4 * 1024 * 1024
	maxWireDepth = 16
)

func ConversionError(path, detail string) error {
	return &Failure{
		Status:   1,
		Language: "go",
		Code:     "CONVERSION",
		Message:  fmt.Sprintf("%s: %s", path, detail),
	}
}

// --- Top-level fixed-width scalar & extended primitive codecs ---

func EncodeInt8(v int8) Scalar     { return Scalar{Tag: 2, Data: int64(v)} }
func EncodeInt16(v int16) Scalar   { return Scalar{Tag: 2, Data: int64(v)} }
func EncodeInt32(v int32) Scalar   { return Scalar{Tag: 2, Data: int64(v)} }
func EncodeUint8(v uint8) Scalar   { return Scalar{Tag: 2, Data: int64(v)} }
func EncodeUint16(v uint16) Scalar { return Scalar{Tag: 2, Data: int64(v)} }
func EncodeUint32(v uint32) Scalar { return Scalar{Tag: 2, Data: int64(v)} }

func DecodeInt8(v Scalar, path string) (int8, error) {
	n, ok := v.Data.(int64)
	if !ok || v.Tag != 2 || n < math.MinInt8 || n > math.MaxInt8 {
		return 0, ConversionError(path, "value out of i8 range")
	}
	return int8(n), nil
}

func DecodeInt16(v Scalar, path string) (int16, error) {
	n, ok := v.Data.(int64)
	if !ok || v.Tag != 2 || n < math.MinInt16 || n > math.MaxInt16 {
		return 0, ConversionError(path, "value out of i16 range")
	}
	return int16(n), nil
}

func DecodeInt32(v Scalar, path string) (int32, error) {
	n, ok := v.Data.(int64)
	if !ok || v.Tag != 2 || n < math.MinInt32 || n > math.MaxInt32 {
		return 0, ConversionError(path, "value out of i32 range")
	}
	return int32(n), nil
}

func DecodeUint8(v Scalar, path string) (uint8, error) {
	n, ok := v.Data.(int64)
	if !ok || v.Tag != 2 || n < 0 || n > math.MaxUint8 {
		return 0, ConversionError(path, "value out of u8 range")
	}
	return uint8(n), nil
}

func DecodeUint16(v Scalar, path string) (uint16, error) {
	n, ok := v.Data.(int64)
	if !ok || v.Tag != 2 || n < 0 || n > math.MaxUint16 {
		return 0, ConversionError(path, "value out of u16 range")
	}
	return uint16(n), nil
}

func DecodeUint32(v Scalar, path string) (uint32, error) {
	n, ok := v.Data.(int64)
	if !ok || v.Tag != 2 || n < 0 || n > math.MaxUint32 {
		return 0, ConversionError(path, "value out of u32 range")
	}
	return uint32(n), nil
}

func EncodeUint64(v uint64) Scalar {
	return Scalar{Tag: 5, Data: binary.LittleEndian.AppendUint64(nil, v)}
}

func DecodeUint64(v Scalar, path string) (uint64, error) {
	raw, ok := v.Data.([]byte)
	if !ok || v.Tag != 5 || len(raw) != 8 {
		return 0, ConversionError(path, "expected 8 bytes for u64")
	}
	return binary.LittleEndian.Uint64(raw), nil
}

func EncodeFloat32(v float32, path string) (Scalar, error) {
	f := float64(v)
	if math.IsNaN(f) || math.IsInf(f, 0) {
		return Scalar{}, ConversionError(path, "non-finite f32 rejected")
	}
	return Scalar{Tag: 3, Data: f}, nil
}

func DecodeFloat32(v Scalar, path string) (float32, error) {
	f, ok := v.Data.(float64)
	if !ok || v.Tag != 3 || math.IsNaN(f) || math.IsInf(f, 0) || math.Abs(f) > math.MaxFloat32 {
		return 0, ConversionError(path, "float out of finite f32 range")
	}
	if float64(float32(f)) != f {
		return 0, ConversionError(path, "lossy f32 conversion")
	}
	return float32(f), nil
}

func EncodeFloat64(v float64, path string) (Scalar, error) {
	if math.IsNaN(v) || math.IsInf(v, 0) {
		return Scalar{}, ConversionError(path, "non-finite f64 rejected")
	}
	return Scalar{Tag: 3, Data: v}, nil
}

func DecodeFloat64(v Scalar, path string) (float64, error) {
	f, ok := v.Data.(float64)
	if !ok || v.Tag != 3 || math.IsNaN(f) || math.IsInf(f, 0) {
		return 0, ConversionError(path, "non-finite f64 rejected")
	}
	return f, nil
}

func EncodeInstant(v time.Time) Scalar {
	utc := v.UTC()
	out := make([]byte, 12)
	binary.LittleEndian.PutUint64(out[:8], uint64(utc.Unix()))
	binary.LittleEndian.PutUint32(out[8:], uint32(utc.Nanosecond()))
	return Scalar{Tag: 5, Data: out}
}

func DecodeInstant(v Scalar, path string) (time.Time, error) {
	raw, ok := v.Data.([]byte)
	if !ok || v.Tag != 5 || len(raw) != 12 {
		return time.Time{}, ConversionError(path, "expected 12 bytes for instant")
	}
	seconds := int64(binary.LittleEndian.Uint64(raw[:8]))
	nanos := binary.LittleEndian.Uint32(raw[8:])
	if nanos >= 1_000_000_000 {
		return time.Time{}, ConversionError(path, "timestamp nanoseconds out of range")
	}
	return time.Unix(seconds, int64(nanos)).UTC(), nil
}

// --- Recursive self-delimiting wire writer & reader ---

type WireWriter struct {
	bytes []byte
	seen  map[uintptr]struct{}
}

func (w *WireWriter) checkDepth(depth int, path string) error {
	if depth > maxWireDepth {
		return ConversionError(path, "maximum nesting depth 16 exceeded")
	}
	return nil
}

func (w *WireWriter) push(chunk []byte, path string) error {
	if len(chunk) > maxWireBytes-len(w.bytes) {
		return ConversionError(path, "wire payload exceeds 4 MiB limit")
	}
	w.bytes = append(w.bytes, chunk...)
	return nil
}

func (w *WireWriter) EnterPtr(ptr uintptr, path string) error {
	if ptr == 0 {
		return nil
	}
	if w.seen == nil {
		w.seen = make(map[uintptr]struct{})
	}
	if _, exists := w.seen[ptr]; exists {
		return ConversionError(path, "cyclic pointer graph rejected")
	}
	w.seen[ptr] = struct{}{}
	return nil
}

func (w *WireWriter) LeavePtr(ptr uintptr) {
	if ptr != 0 && w.seen != nil {
		delete(w.seen, ptr)
	}
}

func (w *WireWriter) CheckRecordDepth(path string, depth int) error {
	return w.checkDepth(depth, path)
}

func (w *WireWriter) WriteBool(v bool, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	b := byte(0)
	if v {
		b = 1
	}
	return w.push([]byte{b}, path)
}

func (w *WireWriter) WriteInt8(v int8, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	return w.push([]byte{byte(v)}, path)
}

func (w *WireWriter) WriteUint8(v uint8, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	return w.push([]byte{v}, path)
}

func (w *WireWriter) WriteInt16(v int16, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	return w.push(binary.LittleEndian.AppendUint16(nil, uint16(v)), path)
}

func (w *WireWriter) WriteUint16(v uint16, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	return w.push(binary.LittleEndian.AppendUint16(nil, v), path)
}

func (w *WireWriter) WriteInt32(v int32, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	return w.push(binary.LittleEndian.AppendUint32(nil, uint32(v)), path)
}

func (w *WireWriter) WriteUint32(v uint32, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	return w.push(binary.LittleEndian.AppendUint32(nil, v), path)
}

func (w *WireWriter) WriteInt64(v int64, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	return w.push(binary.LittleEndian.AppendUint64(nil, uint64(v)), path)
}

func (w *WireWriter) WriteUint64(v uint64, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	return w.push(binary.LittleEndian.AppendUint64(nil, v), path)
}

func (w *WireWriter) WriteFloat32(v float32, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	f := float64(v)
	if math.IsNaN(f) || math.IsInf(f, 0) {
		return ConversionError(path, "non-finite f32 rejected")
	}
	return w.push(binary.LittleEndian.AppendUint32(nil, math.Float32bits(v)), path)
}

func (w *WireWriter) WriteFloat64(v float64, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	if math.IsNaN(v) || math.IsInf(v, 0) {
		return ConversionError(path, "non-finite f64 rejected")
	}
	return w.push(binary.LittleEndian.AppendUint64(nil, math.Float64bits(v)), path)
}

func (w *WireWriter) WriteText(v string, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	if !utf8.ValidString(v) {
		return ConversionError(path, "invalid UTF-8 string")
	}
	if err := w.push(binary.LittleEndian.AppendUint32(nil, uint32(len(v))), path); err != nil {
		return err
	}
	return w.push([]byte(v), path)
}

func (w *WireWriter) WriteBytes(v []byte, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	if err := w.push(binary.LittleEndian.AppendUint32(nil, uint32(len(v))), path); err != nil {
		return err
	}
	return w.push(v, path)
}

func (w *WireWriter) WriteInstant(v time.Time, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	utc := v.UTC()
	var buf [12]byte
	binary.LittleEndian.PutUint64(buf[:8], uint64(utc.Unix()))
	binary.LittleEndian.PutUint32(buf[8:], uint32(utc.Nanosecond()))
	return w.push(buf[:], path)
}

func (w *WireWriter) WriteEnum(index uint32, path string, depth int) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	return w.push(binary.LittleEndian.AppendUint32(nil, index), path)
}

func WriteOptional[T any](w *WireWriter, v *T, path string, depth int, itemFn func(*WireWriter, T, string, int) error) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	if v == nil {
		return w.push([]byte{0}, path)
	}
	if err := w.push([]byte{1}, path); err != nil {
		return err
	}
	return itemFn(w, *v, path, depth+1)
}

func WriteList[T any](w *WireWriter, values []T, path string, depth int, itemFn func(*WireWriter, T, string, int) error) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	if len(values) > maxListItems {
		return ConversionError(path, "list exceeds 65536 items")
	}
	if err := w.push(binary.LittleEndian.AppendUint32(nil, uint32(len(values))), path); err != nil {
		return err
	}
	for idx, item := range values {
		if err := itemFn(w, item, fmt.Sprintf("%s[%d]", path, idx), depth+1); err != nil {
			return err
		}
	}
	return nil
}

func WriteTextMap[V any](w *WireWriter, values map[string]V, path string, depth int, valFn func(*WireWriter, V, string, int) error) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	if len(values) > maxListItems/2 {
		return ConversionError(path, "map exceeds 32768 entries")
	}
	keys := make([]string, 0, len(values))
	for k := range values {
		if !portableKey(k) {
			return ConversionError(path, "map key collides with PHP integer coercion")
		}
		keys = append(keys, k)
	}
	sort.Strings(keys)
	if err := w.push(binary.LittleEndian.AppendUint32(nil, uint32(len(keys))), path); err != nil {
		return err
	}
	for i, k := range keys {
		if err := w.WriteText(k, path, depth+1); err != nil {
			return err
		}
		if err := valFn(w, values[k], fmt.Sprintf("%s[%d]", path, i), depth+1); err != nil {
			return err
		}
	}
	return nil
}

func WriteI64Map[V any](w *WireWriter, values map[int64]V, path string, depth int, valFn func(*WireWriter, V, string, int) error) error {
	if err := w.checkDepth(depth, path); err != nil {
		return err
	}
	if len(values) > maxListItems/2 {
		return ConversionError(path, "map exceeds 32768 entries")
	}
	keys := make([]int64, 0, len(values))
	for k := range values {
		keys = append(keys, k)
	}
	slices.Sort(keys)
	if err := w.push(binary.LittleEndian.AppendUint32(nil, uint32(len(keys))), path); err != nil {
		return err
	}
	for i, k := range keys {
		if err := w.WriteInt64(k, path, depth+1); err != nil {
			return err
		}
		if err := valFn(w, values[k], fmt.Sprintf("%s[%d]", path, i), depth+1); err != nil {
			return err
		}
	}
	return nil
}

type WireReader struct {
	remaining []byte
}

func (r *WireReader) checkDepth(depth int, path string) error {
	if depth > maxWireDepth {
		return ConversionError(path, "maximum nesting depth 16 exceeded")
	}
	return nil
}

func (r *WireReader) CheckRecordDepth(path string, depth int) error {
	return r.checkDepth(depth, path)
}

func (r *WireReader) take(count int, path string) ([]byte, error) {
	if count < 0 || count > len(r.remaining) {
		return nil, ConversionError(path, "truncated wire frame")
	}
	head := r.remaining[:count]
	r.remaining = r.remaining[count:]
	return head, nil
}

func (r *WireReader) ReadBool(path string, depth int) (bool, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return false, err
	}
	b, err := r.take(1, path)
	if err != nil {
		return false, err
	}
	if b[0] > 1 {
		return false, ConversionError(path, "invalid boolean byte")
	}
	return b[0] == 1, nil
}

func (r *WireReader) ReadInt8(path string, depth int) (int8, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return 0, err
	}
	b, err := r.take(1, path)
	if err != nil {
		return 0, err
	}
	return int8(b[0]), nil
}

func (r *WireReader) ReadUint8(path string, depth int) (uint8, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return 0, err
	}
	b, err := r.take(1, path)
	if err != nil {
		return 0, err
	}
	return b[0], nil
}

func (r *WireReader) ReadInt16(path string, depth int) (int16, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return 0, err
	}
	b, err := r.take(2, path)
	if err != nil {
		return 0, err
	}
	return int16(binary.LittleEndian.Uint16(b)), nil
}

func (r *WireReader) ReadUint16(path string, depth int) (uint16, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return 0, err
	}
	b, err := r.take(2, path)
	if err != nil {
		return 0, err
	}
	return binary.LittleEndian.Uint16(b), nil
}

func (r *WireReader) ReadInt32(path string, depth int) (int32, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return 0, err
	}
	b, err := r.take(4, path)
	if err != nil {
		return 0, err
	}
	return int32(binary.LittleEndian.Uint32(b)), nil
}

func (r *WireReader) ReadUint32(path string, depth int) (uint32, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return 0, err
	}
	b, err := r.take(4, path)
	if err != nil {
		return 0, err
	}
	return binary.LittleEndian.Uint32(b), nil
}

func (r *WireReader) ReadInt64(path string, depth int) (int64, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return 0, err
	}
	b, err := r.take(8, path)
	if err != nil {
		return 0, err
	}
	return int64(binary.LittleEndian.Uint64(b)), nil
}

func (r *WireReader) ReadUint64(path string, depth int) (uint64, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return 0, err
	}
	b, err := r.take(8, path)
	if err != nil {
		return 0, err
	}
	return binary.LittleEndian.Uint64(b), nil
}

func (r *WireReader) ReadFloat32(path string, depth int) (float32, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return 0, err
	}
	b, err := r.take(4, path)
	if err != nil {
		return 0, err
	}
	v := math.Float32frombits(binary.LittleEndian.Uint32(b))
	if math.IsNaN(float64(v)) || math.IsInf(float64(v), 0) {
		return 0, ConversionError(path, "non-finite f32 rejected")
	}
	return v, nil
}

func (r *WireReader) ReadFloat64(path string, depth int) (float64, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return 0, err
	}
	b, err := r.take(8, path)
	if err != nil {
		return 0, err
	}
	v := math.Float64frombits(binary.LittleEndian.Uint64(b))
	if math.IsNaN(v) || math.IsInf(v, 0) {
		return 0, ConversionError(path, "non-finite f64 rejected")
	}
	return v, nil
}

func (r *WireReader) ReadText(path string, depth int) (string, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return "", err
	}
	hdr, err := r.take(4, path)
	if err != nil {
		return "", err
	}
	size := binary.LittleEndian.Uint32(hdr)
	if uint64(size) > uint64(len(r.remaining)) {
		return "", ConversionError(path, "truncated wire frame")
	}
	raw, _ := r.take(int(size), path)
	if !utf8.Valid(raw) {
		return "", ConversionError(path, "invalid UTF-8")
	}
	return string(raw), nil
}

func (r *WireReader) ReadBytes(path string, depth int) ([]byte, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return nil, err
	}
	hdr, err := r.take(4, path)
	if err != nil {
		return nil, err
	}
	size := binary.LittleEndian.Uint32(hdr)
	if uint64(size) > uint64(len(r.remaining)) {
		return nil, ConversionError(path, "truncated wire frame")
	}
	raw, _ := r.take(int(size), path)
	out := make([]byte, len(raw))
	copy(out, raw)
	return out, nil
}

func (r *WireReader) ReadInstant(path string, depth int) (time.Time, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return time.Time{}, err
	}
	raw, err := r.take(12, path)
	if err != nil {
		return time.Time{}, err
	}
	seconds := int64(binary.LittleEndian.Uint64(raw[:8]))
	nanos := binary.LittleEndian.Uint32(raw[8:])
	if nanos >= 1_000_000_000 {
		return time.Time{}, ConversionError(path, "timestamp nanoseconds out of range")
	}
	return time.Unix(seconds, int64(nanos)).UTC(), nil
}

func (r *WireReader) ReadEnum(maxVariants uint32, path string, depth int) (uint32, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return 0, err
	}
	raw, err := r.take(4, path)
	if err != nil {
		return 0, err
	}
	idx := binary.LittleEndian.Uint32(raw)
	if idx >= maxVariants {
		return 0, ConversionError(path, fmt.Sprintf("unknown enum discriminant %d", idx))
	}
	return idx, nil
}

func ReadOptional[T any](r *WireReader, path string, depth int, itemFn func(*WireReader, string, int) (T, error)) (*T, error) {
	var zero T
	if err := r.checkDepth(depth, path); err != nil {
		return nil, err
	}
	tag, err := r.take(1, path)
	if err != nil {
		return nil, err
	}
	switch tag[0] {
	case 0:
		return nil, nil
	case 1:
		val, err := itemFn(r, path, depth+1)
		if err != nil {
			_ = zero
			return nil, err
		}
		return &val, nil
	default:
		return nil, ConversionError(path, "invalid optional presence tag")
	}
}

func ReadList[T any](r *WireReader, path string, depth int, itemFn func(*WireReader, string, int) (T, error)) ([]T, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return nil, err
	}
	hdr, err := r.take(4, path)
	if err != nil {
		return nil, err
	}
	count := binary.LittleEndian.Uint32(hdr)
	if count > maxListItems {
		return nil, ConversionError(path, "list count exceeds 65536")
	}
	capHint := int(count)
	if capHint > 1024 {
		capHint = 1024
	}
	out := make([]T, 0, capHint)
	for idx := uint32(0); idx < count; idx++ {
		item, err := itemFn(r, fmt.Sprintf("%s[%d]", path, idx), depth+1)
		if err != nil {
			return nil, err
		}
		out = append(out, item)
	}
	return out, nil
}

func ReadTextMap[V any](r *WireReader, path string, depth int, valFn func(*WireReader, string, int) (V, error)) (map[string]V, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return nil, err
	}
	hdr, err := r.take(4, path)
	if err != nil {
		return nil, err
	}
	count := binary.LittleEndian.Uint32(hdr)
	if count > maxListItems/2 {
		return nil, ConversionError(path, "map count exceeds 32768")
	}
	capHint := int(count)
	if capHint > 1024 {
		capHint = 1024
	}
	out := make(map[string]V, capHint)
	var prev string
	for i := uint32(0); i < count; i++ {
		k, err := r.ReadText(path, depth+1)
		if err != nil {
			return nil, err
		}
		if !portableKey(k) || (i > 0 && prev >= k) {
			return nil, ConversionError(path, "invalid or unsorted string map key")
		}
		prev = k
		v, err := valFn(r, fmt.Sprintf("%s[%d]", path, i), depth+1)
		if err != nil {
			return nil, err
		}
		out[k] = v
	}
	return out, nil
}

func ReadI64Map[V any](r *WireReader, path string, depth int, valFn func(*WireReader, string, int) (V, error)) (map[int64]V, error) {
	if err := r.checkDepth(depth, path); err != nil {
		return nil, err
	}
	hdr, err := r.take(4, path)
	if err != nil {
		return nil, err
	}
	count := binary.LittleEndian.Uint32(hdr)
	if count > maxListItems/2 {
		return nil, ConversionError(path, "map count exceeds 32768")
	}
	capHint := int(count)
	if capHint > 1024 {
		capHint = 1024
	}
	out := make(map[int64]V, capHint)
	var prev int64
	for i := uint32(0); i < count; i++ {
		k, err := r.ReadInt64(path, depth+1)
		if err != nil {
			return nil, err
		}
		if i > 0 && prev >= k {
			return nil, ConversionError(path, "unsorted or duplicate i64 map key")
		}
		prev = k
		v, err := valFn(r, fmt.Sprintf("%s[%d]", path, i), depth+1)
		if err != nil {
			return nil, err
		}
		out[k] = v
	}
	return out, nil
}

func EncodeWire(fn func(*WireWriter) error) (Scalar, error) {
	w := &WireWriter{bytes: []byte{}}
	if err := fn(w); err != nil {
		return Scalar{}, err
	}
	return Scalar{Tag: 5, Data: w.bytes}, nil
}

func DecodeWire[T any](v Scalar, path string, fn func(*WireReader) (T, error)) (T, error) {
	var zero T
	raw, ok := v.Data.([]byte)
	if !ok || v.Tag != 5 || len(raw) > maxWireBytes {
		return zero, ConversionError(path, "invalid or oversized wire payload")
	}
	r := &WireReader{remaining: raw}
	out, err := fn(r)
	if err != nil {
		return zero, err
	}
	if len(r.remaining) != 0 {
		return zero, ConversionError(path, "trailing bytes in wire payload")
	}
	return out, nil
}
