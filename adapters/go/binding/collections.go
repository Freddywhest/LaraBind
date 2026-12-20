package binding

import (
	"encoding/binary"
	"sort"
	"strconv"
	"unicode/utf8"
)

const maxListItems = 65536

func badSignature() error {
	return &Failure{Status: 1, Language: "go", Code: "SIGNATURE", Message: "invalid collection binding payload"}
}

func EncodeOptional(value *int64) Scalar {
	if value == nil {
		return Scalar{Tag: 5, Data: []byte{}}
	}
	return Scalar{Tag: 5, Data: binary.LittleEndian.AppendUint64(nil, uint64(*value))}
}

func DecodeOptional(value Scalar) (*int64, error) {
	bytes, ok := value.Data.([]byte)
	if !ok || value.Tag != 5 || (len(bytes) != 0 && len(bytes) != 8) {
		return nil, badSignature()
	}
	if len(bytes) == 0 {
		return nil, nil
	}
	result := int64(binary.LittleEndian.Uint64(bytes))
	return &result, nil
}

func EncodeList(values []int64) (Scalar, error) {
	if len(values) > maxListItems {
		return Scalar{}, badSignature()
	}
	bytes := make([]byte, 0, len(values)*8)
	for _, value := range values {
		bytes = binary.LittleEndian.AppendUint64(bytes, uint64(value))
	}
	return Scalar{Tag: 5, Data: bytes}, nil
}

func DecodeList(value Scalar) ([]int64, error) {
	bytes, ok := value.Data.([]byte)
	if !ok || value.Tag != 5 || len(bytes)%8 != 0 || len(bytes) > maxListItems*8 {
		return nil, badSignature()
	}
	values := make([]int64, len(bytes)/8)
	for i := range values {
		values[i] = int64(binary.LittleEndian.Uint64(bytes[i*8:]))
	}
	return values, nil
}

const maxTextListBytes = 512 * 1024

func EncodeTextList(values []string) (Scalar, error) {
	if len(values) > maxListItems {
		return Scalar{}, badSignature()
	}
	bytes := []byte{}
	for _, value := range values {
		if len(value) > maxTextListBytes-len(bytes)-4 || !utf8.ValidString(value) {
			return Scalar{}, badSignature()
		}
		bytes = binary.LittleEndian.AppendUint32(bytes, uint32(len(value)))
		bytes = append(bytes, value...)
	}
	return Scalar{Tag: 5, Data: bytes}, nil
}

func DecodeTextList(value Scalar) ([]string, error) {
	bytes, ok := value.Data.([]byte)
	if !ok || value.Tag != 5 || len(bytes) > maxTextListBytes {
		return nil, badSignature()
	}
	values := []string{}
	for len(bytes) != 0 {
		if len(bytes) < 4 || len(values) == maxListItems {
			return nil, badSignature()
		}
		size := binary.LittleEndian.Uint32(bytes)
		bytes = bytes[4:]
		if uint64(size) > uint64(len(bytes)) || !utf8.Valid(bytes[:int(size)]) {
			return nil, badSignature()
		}
		values = append(values, string(bytes[:int(size)]))
		bytes = bytes[int(size):]
	}
	return values, nil
}

func EncodeOptionalText(value *string) (Scalar, error) {
	if value == nil {
		return EncodeTextList(nil)
	}
	return EncodeTextList([]string{*value})
}

func DecodeOptionalText(value Scalar) (*string, error) {
	values, err := DecodeTextList(value)
	if err != nil || len(values) > 1 {
		return nil, badSignature()
	}
	if len(values) == 0 {
		return nil, nil
	}
	return &values[0], nil
}

// Text maps use strictly sorted alternating key and value frames.
func EncodeTextMap(values map[string]string) (Scalar, error) {
	if len(values) > maxListItems/2 {
		return Scalar{}, badSignature()
	}
	keys := make([]string, 0, len(values))
	for key := range values {
		if !portableKey(key) {
			return Scalar{}, badSignature()
		}
		keys = append(keys, key)
	}
	sort.Strings(keys)
	frames := make([]string, 0, len(keys)*2)
	for _, key := range keys {
		frames = append(frames, key, values[key])
	}
	return EncodeTextList(frames)
}

func portableKey(key string) bool {
	i, err := strconv.ParseInt(key, 10, 64)
	return err != nil || strconv.FormatInt(i, 10) != key
}

func DecodeTextMap(value Scalar) (map[string]string, error) {
	frames, err := DecodeTextList(value)
	if err != nil || len(frames)%2 != 0 {
		return nil, badSignature()
	}
	out := make(map[string]string, len(frames)/2)
	for i := 0; i < len(frames); i += 2 {
		if !portableKey(frames[i]) || (i > 0 && frames[i-2] >= frames[i]) {
			return nil, badSignature()
		}
		out[frames[i]] = frames[i+1]
	}
	return out, nil
}
